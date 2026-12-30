"""Validate agent replies and merge them between research rounds. No model calls."""

import ipaddress
import json
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit

MAX_REPLY = 200_000
MAX_JSON_ATTEMPTS = 500
MAX_FINDINGS = 30
MAX_URLS = 10
MAX_QUESTIONS = 20
MAX_TEXT = 1_000
MAX_DIRECTION = 600
MAX_URL = 2_048

_LABEL = re.compile(r"(?!-)[a-z0-9_-]{1,63}(?<!-)")
_TLD = re.compile(r"[a-z]{2,63}|xn--[a-z0-9-]{1,59}")
_PRIVATE_TLDS = {
    "arpa", "corp", "example", "home", "internal", "invalid", "lan", "local",
    "localdomain", "localhost", "onion", "test",
}
_FALLBACKS = (
    "Find primary sources that directly address the original research question",
    "Look for credible evidence against the leading answer to the original research question",
    "Identify the largest evidence gap in the original research question and investigate it",
)


def parse_reply(text: str, agent: int) -> dict:
    """Return a safe reply; `error` is set if malformed, keeping any usable parts."""
    if type(agent) is not int or not 1 <= agent <= 6:
        raise ValueError("agent must be an integer from 1 to 6")
    reply = {"agent": agent, "findings": [], "questions": [], "next": "", "error": ""}
    if not isinstance(text, str) or not text.strip():
        return reply | {"error": "empty or non-text reply"}
    if len(text) > MAX_REPLY:
        return reply | {"error": f"reply exceeds {MAX_REPLY} characters"}
    data = _extract(text)
    if data is None:
        return reply | {"error": "no valid JSON object with 'findings' in reply"}

    bad = [name for name, kind in (("findings", list), ("questions", list), ("next", str))
           if not isinstance(data.get(name), kind)]
    return reply | {
        "findings": _findings(data.get("findings")),
        "questions": _questions(data.get("questions")),
        "next": _clean(data.get("next"), MAX_DIRECTION),
        "error": f"missing or invalid fields: {', '.join(bad)}" if bad else "",
    }


def synchronize(state: dict) -> None:
    """Rebuild merged findings/questions and the latest round's three directions."""
    rounds = sorted(state.get("rounds", []), key=lambda item: item["number"])
    findings, questions = {}, {}
    sourced = []  # One list per round of replies backed by at least one finding.
    for round_ in rounds:
        replies = []
        # Keep later passes and peer reviews last. Break ties by agent, never finish time.
        def order(item):
            return item.get("phase") == "sync", item.get("batch", 0), item["agent"]

        for result in sorted(round_.get("results", []), key=order):
            reply = {
                "agent": result["agent"],
                "findings": _findings(result.get("findings")),
                "questions": _questions(result.get("questions")),
                "next": _clean(result.get("next"), MAX_DIRECTION),
            }
            for finding in reply["findings"]:
                merged = findings.setdefault(_key(finding["claim"]), {
                    "claim": finding["claim"], "urls": [], "agents": [], "rounds": [],
                })
                merged["urls"] = list(dict.fromkeys(merged["urls"] + finding["urls"]))
                merged["agents"] = sorted({*merged["agents"], reply["agent"]})
                merged["rounds"] = sorted({*merged["rounds"], round_["number"]})
            for question in reply["questions"]:
                questions.setdefault(_key(question), question)
            if reply["findings"]:
                replies.append(reply)
        sourced.append(replies)

    state["findings"] = list(findings.values())
    state["questions"] = list(questions.values())
    if rounds:
        rounds[-1]["next"] = _directions(rounds, sourced, state["findings"])


def _directions(rounds: list, sourced: list, findings: list) -> list[str]:
    used = [text for round_ in rounds for text in round_.get("directions", [])]
    picks = [None, None, None]

    def fill(slot: int, candidates: list[str]) -> None:
        for text in candidates:
            if len(_key(text)) >= 12 and not any(_similar(text, old) for old in used):
                picks[slot] = text
                used.append(text)
                return

    # Each team first follows its own evidence, preferring its most recent reply.
    for team in range(3):
        own = [r for r in sourced[-1] if (r["agent"] - 1) // 2 == team]
        fill(team, _proposals(own))
    # Gaps borrow from other teams, then from earlier rounds.
    pool = [text for replies in reversed(sourced) for text in _proposals(replies)]
    for slot in range(3):
        if picks[slot] is None:
            fill(slot, pool)

    # Fallbacks share template wording, so compare them exactly, not by similarity.
    seen = {_key(text) for text in used}
    thin_first = sorted(reversed(findings), key=lambda item: len(item["urls"]))
    fallbacks = [
        f"Find independent evidence that confirms or contradicts: {item['claim'][:400]}"
        for item in thin_first
    ]
    fallbacks += _FALLBACKS
    fallbacks += [f"{text} (after round {rounds[-1]['number']})" for text in _FALLBACKS]
    unused = iter([text for text in dict.fromkeys(fallbacks) if _key(text) not in seen])
    return [pick or next(unused) for pick in picks]


def _proposals(replies: list) -> list[str]:
    latest = replies[::-1]
    return [r["next"] for r in latest] + [
        question[:MAX_DIRECTION] for r in latest for question in r["questions"]
    ]


def _extract(text: str) -> dict | None:
    """Return the last top-level object with findings, ignoring prose and fences."""
    decoder = json.JSONDecoder()
    found, position = None, text.find("{")
    for _ in range(MAX_JSON_ATTEMPTS):
        if position < 0:
            break
        try:
            value, end = decoder.raw_decode(text, position)
        except (ValueError, RecursionError):
            end = position + 1
        else:
            if "findings" in value:
                found = value
        position = text.find("{", end)
    return found


def _findings(value: object) -> list[dict]:
    findings = []
    for item in value[:MAX_FINDINGS] if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        claim, raw_urls = _clean(item.get("claim")), item.get("urls")
        urls = [_url(url) for url in raw_urls[:MAX_URLS]] if isinstance(raw_urls, list) else []
        urls = list(dict.fromkeys(url for url in urls if url))
        if claim and urls:
            findings.append({"claim": claim, "urls": urls})
    return findings


def _questions(value: object) -> list[str]:
    items = value[:MAX_QUESTIONS] if isinstance(value, list) else []
    return list({_key(q): q for q in reversed([_clean(i) for i in items]) if q}.values())[::-1]


def _clean(value: object, limit: int = MAX_TEXT) -> str:
    """Collapse whitespace, drop control/invisible characters and cap length."""
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    return "".join(c for c in text if unicodedata.category(c)[0] != "C")[:limit].strip()


def _url(value: object) -> str:
    """Normalize a public web URL, or return an empty string. Does not fetch it."""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if (not value.isprintable() or len(value) > MAX_URL
            or re.search(r'[\s<>"`{}|\\^]', value)):
        return ""
    try:
        parts = urlsplit(value)
        host, port = (parts.hostname or "").rstrip("."), parts.port
        if parts.scheme not in ("http", "https") or "@" in parts.netloc or port == 0:
            return ""
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            host = host.encode("idna").decode("ascii").lower()
            labels = host.split(".")
            if (len(labels) < 2 or len(host) > 253 or labels[-1] in _PRIVATE_TLDS
                    or not _TLD.fullmatch(labels[-1])
                    or not all(_LABEL.fullmatch(label) for label in labels)):
                return ""
        else:
            if not address.is_global or address.is_multicast:
                return ""
            host = f"[{address}]" if address.version == 6 else str(address)
    except ValueError:  # Includes malformed ports, brackets and IDNA names.
        return ""
    if port and port != {"http": 80, "https": 443}[parts.scheme]:
        host += f":{port}"
    return urlunsplit((parts.scheme, host, parts.path or "/", parts.query, parts.fragment))


def _key(text: str) -> str:
    """Match case/spacing/end-punctuation variants without merging different numbers."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split()).rstrip(" .!?;")


def _similar(left: str, right: str) -> bool:
    if _key(left) == _key(right):
        return True
    a, b = (set(re.findall(r"\w+", _key(text))) for text in (left, right))
    return bool(a and b) and len(a & b) / len(a | b) >= 0.85
