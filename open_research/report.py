"""Render research state to Markdown and JSONL. All agent text is untrusted."""

import json
import os
import re
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote, urlsplit

TEAMS = ((1, 2), (3, 4), (5, 6))
MOCK = "> **MOCK RUN: simulated output, not real research.**"
_ENTITIES = {"&": "&amp;", "<": "&lt;", ">": "&gt;"}


def render(state: dict, folder: Path) -> None:
    """Write the round files, findings.jsonl and morning-report.md into folder."""
    folder = Path(folder)
    for item in state.get("rounds") or []:
        _write(folder / "rounds" / _round_name(item), _round(state, item))
    _write(folder / "findings.jsonl", _jsonl(state))
    # Last, so a new report never links to round files that do not exist yet.
    _write(folder / "morning-report.md", _report(state))


def _report(state: dict) -> str:
    rounds = state.get("rounds") or []
    # Most corroborated first; the sort is stable, so ties keep discovery order.
    findings = sorted(
        state.get("findings") or [],
        key=lambda f: (-len(set(f.get("agents") or [])), -len(_links(f)[0])),
    )
    sources: dict[str, int] = {}
    for finding in findings:
        for url in _links(finding)[0]:
            sources.setdefault(url, len(sources) + 1)

    out = _header("Morning report", state)
    out += [_quote(state.get("prompt")), ""]
    out += [
        f"**Status:** {_text(state.get('status')) or 'unknown'} | "
        f"**Model:** {_text(state.get('model')) or 'unknown'} | "
        f"**Rounds:** {len(rounds)} | **Findings:** {len(findings)} | "
        f"**Sources:** {len(sources)}",
        "",
    ]
    out += _section(
        "Key findings",
        [
            f"{_finding(f, sources)} ({_numbers('agent', f.get('agents'))}; "
            f"{_numbers('round', f.get('rounds'))})"
            for f in findings
        ],
    )
    out += ["## Branch tree", "", *_tree(state, rounds), ""]
    out += _section("Open questions", [_text(q) for q in state.get("questions") or []])
    out += _section("Gaps and errors", _gaps(rounds, findings, state.get("teams", TEAMS)))
    out += ["## Sources", ""]
    out += [f"{n}. [{_text(url)}]({_dest(url)})" for url, n in sources.items()] or ["None."]
    return "\n".join(out) + "\n"


def _tree(state: dict, rounds: list) -> list[str]:
    teams = state.get("teams", TEAMS)
    out = [f"- **Prompt:** {_text(state.get('prompt'), 160)}"]
    for item in rounds:
        out.append(f"  - [Round {int(item['number'])}](rounds/{_round_name(item)})")
        for index, team in enumerate(item.get("teams", teams)):
            results = [r for r in item.get("results") or [] if r.get("agent") in team]
            found = sum(len(r.get("findings") or []) for r in results)
            errors = sum(bool(r.get("error")) for r in results)
            note = f"{found} finding{'' if found == 1 else 's'}"
            if errors:
                note += f", {errors} error{'' if errors == 1 else 's'}"
            out.append(f"    - Team {index + 1}: {_at(item.get('directions'), index)} ({note})")
    # Earlier rounds' next steps are the directions of the round that follows.
    if rounds and rounds[-1].get("next"):
        out.append("  - Next")
        out += [
            f"    - Team {i + 1}: {_at(rounds[-1]['next'], i)}" for i in range(len(rounds[-1]["next"]))
        ]
    return out


def _gaps(rounds: list, findings: list, teams=TEAMS) -> list[str]:
    out = [] if rounds else ["No rounds were recorded."]
    for item in rounds:
        label = f"Round {int(item['number'])}"
        results = item.get("results") or []
        missing = sorted({a for team in item.get("teams", teams) for a in team}
                         - {r.get("agent") for r in results})
        if missing:
            out.append(f"{label}: no result from {_numbers('agent', missing)}.")
        out += [
            f"{label}, agent {_text(r.get('agent'))}: {_text(r['error'])}"
            for r in results
            if r.get("error")
        ]
    unsourced = sum(not _links(f)[0] for f in findings)
    if unsourced:
        out.append(f"Findings without a usable source link: {unsourced}.")
    return out


def _round(state: dict, item: dict) -> str:
    teams = item.get("teams", state.get("teams", TEAMS))
    out = _header(f"Round {int(item['number'])}", state)
    out += ["[Morning report](../morning-report.md)", ""]
    for index, team in enumerate(teams):
        out += [f"## Team {index + 1}", ""]
        out += [f"**Direction:** {_at(item.get('directions'), index)}", ""]
        for agent in team:
            results = [r for r in item.get("results") or [] if r.get("agent") == agent]
            if not results:
                out += [f"### Agent {agent}", "", "No result.", ""]
            for number, result in enumerate(results, 1):
                suffix = f", pass {number}" if len(results) > 1 else ""
                if "phase" in result:
                    suffix = f", {_text(result['phase'])} pass {int(result['batch'])}"
                out += [f"### Agent {agent}{suffix}", ""]
                if result.get("error"):
                    out += [f"**Error:** {_text(result['error'])}", ""]
                out += [f"- {_finding(f)}" for f in result.get("findings") or []] or [
                    "No findings."
                ]
                out.append("")
                if result.get("questions"):
                    out += ["**Questions:**", ""]
                    out += [f"- {_text(q)}" for q in result["questions"]] + [""]
                if result.get("next"):
                    out += [f"**Suggested next:** {_text(result['next'])}", ""]
    chosen = item.get("next") or []
    out += _section(
        "Next directions",
        [f"Team {i + 1}: {_at(chosen, i)}" for i in range(len(teams))] if chosen else [],
        "Not decided.",
    )
    return "\n".join(out).rstrip() + "\n"


def _jsonl(state: dict) -> str:
    # ASCII output keeps U+2028 and lone surrogates from breaking line readers.
    extra = {"mock": True} if state.get("mock") else {}
    return "".join(
        json.dumps({**finding, **extra}, sort_keys=True) + "\n"
        for finding in state.get("findings") or []
    )


def _header(title: str, state: dict) -> list[str]:
    if state.get("mock"):
        return [f"# {title} (mock)", "", MOCK, ""]
    return [f"# {title}", ""]


def _section(title: str, items: list[str], empty: str = "None.") -> list[str]:
    return [f"## {title}", "", *([f"- {item}" for item in items] or [empty]), ""]


def _finding(finding: dict, sources: dict[str, int] | None = None) -> str:
    urls, rejected = _links(finding)
    parts = [_text(finding.get("claim")) or "(empty claim)"]
    for url in urls:
        number = f"{sources[url]}: " if sources else ""
        parts.append(f"[{number}{_text(urlsplit(url).hostname)}]({_dest(url)})")
    parts += [f"(unlinked source: {_text(url, 200)})" for url in rejected]
    if not urls and not rejected:
        parts.append("(no source)")
    return " ".join(parts)


def _links(finding: dict) -> tuple[list[str], list[str]]:
    """Split a finding's URLs into unique safe web links and everything else."""
    safe, rejected = [], []
    for raw in finding.get("urls") or []:
        url = _safe_url(raw)
        target, value = (safe, url) if url else (rejected, raw)
        if value not in target:
            target.append(value)
    return safe, rejected


def _safe_url(value) -> str | None:
    url = str(value).strip()
    if any(c.isspace() or unicodedata.category(c)[0] == "C" for c in url):
        return None
    try:
        parts = urlsplit(url)
        parts.port  # Raises ValueError when malformed.
    except ValueError:
        return None
    # Userinfo is refused because it can disguise the real host.
    if parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc:
        return None
    return quote(url, safe="%/:?#[]@!$&*+,;=~")


def _dest(url: str) -> str:
    return url.replace("&", "&amp;")


def _text(value, limit: int = 0) -> str:
    """Flatten untrusted text to one line that Markdown renders literally."""
    chars = []
    for char in "" if value is None else str(value):
        category = unicodedata.category(char)
        if category == "Cs":
            chars.append("\ufffd")
        elif category == "Cc":
            chars.append(" ")
        elif category != "Cf" or char in "\u200c\u200d":  # Drops bidi overrides.
            chars.append(char)
    text = " ".join("".join(chars).split())
    if limit and len(text) > limit:
        text = text[: limit - 3].rstrip() + "..."
    text = re.sub(
        r"[\\`*_\[\]|~$@&<>]", lambda m: _ENTITIES.get(m[0], "\\" + m[0]), text
    )
    text = re.sub(r"^([#+=-])", r"\\\1", text)
    text = re.sub(r"^(\d+)([.)])", r"\1\\\2", text)
    # Stop bare URLs from becoming links that skipped _safe_url.
    text = text.replace("://", "\\://")
    return re.sub(r"(?i)\b(www)\.", r"\1\\.", text)


def _quote(value) -> str:
    return "\n".join(f"> {_text(line)}".rstrip() for line in str(value or "").splitlines()) or ">"


def _numbers(noun: str, values) -> str:
    values = sorted(set(values or []))
    return f"{noun}{'' if len(values) == 1 else 's'} {', '.join(map(str, values)) or 'unknown'}"


def _at(items, index: int) -> str:
    return _text(items[index]) if items and index < len(items) else "(none)"


def _round_name(item: dict) -> str:
    return f"round-{int(item['number']):03d}.md"


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    try:
        with open(temp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(5):
            try:
                os.replace(temp, path)
                break
            except PermissionError:  # Windows: a reader may briefly hold the file.
                if attempt == 4:
                    raise
                time.sleep(0.05)
    finally:
        temp.unlink(missing_ok=True)
