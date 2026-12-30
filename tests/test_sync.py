import copy
import json
import unittest

from open_research.sync import MAX_FINDINGS, MAX_REPLY, MAX_TEXT, parse_reply, synchronize

URL = "https://example.com/a"


def finding(claim="Solar costs fell", *urls):
    return {"claim": claim, "urls": list(urls or (URL,))}


def payload(**changes):
    data = {"findings": [finding()], "questions": ["Why did costs fall?"],
            "next": "Investigate solar supply chains"}
    return json.dumps(data | changes)


def result(agent, claim="", next_="", questions=(), url=URL):
    return {"agent": agent, "findings": [finding(claim, url)] if claim else [],
            "questions": list(questions), "next": next_, "error": ""}


def state(*rounds):
    return {"prompt": "Solar?", "model": "m", "mock": True, "status": "running",
            "findings": [], "questions": [], "rounds": [
                {"number": n, "directions": list(d), "results": list(r), "next": []}
                for n, d, r in rounds]}


START = ("Original angle one", "Original angle two", "Original angle three")


class ParseReplyTests(unittest.TestCase):
    def test_plain_fenced_and_surrounding_prose(self):
        expected = {"agent": 2, "error": "", **json.loads(payload())}
        for text in (payload(), f"```json\n{payload()}\n```",
                     f"Notes {{draft}}:\n```\n{payload()}\n```\nDone {{ok}}."):
            with self.subTest(text=text):
                self.assertEqual(parse_reply(text, 2), expected)

    def test_last_reply_object_wins(self):
        text = payload(next="An example direction") + payload(next="The final direction")
        self.assertEqual(parse_reply(text, 1)["next"], "The final direction")

    def test_malformed_replies_report_errors(self):
        for text in ("", None, "no json", "[]", '{"findings": [', '{"a": 1}',
                     '{"a":' * 5000, '{"findings": ' + "[" * 100_000,
                     '{"findings": ' + "9" * 5000 + "}", "x" * (MAX_REPLY + 1)):
            with self.subTest(text=str(text)[:30]):
                reply = parse_reply(text, 1)
                self.assertTrue(reply["error"])
                self.assertEqual(reply["findings"], [])

    def test_bad_fields_report_error_but_keep_valid_findings(self):
        reply = parse_reply(payload(questions="why?", next=None), 1)
        self.assertIn("questions, next", reply["error"])
        self.assertEqual((reply["questions"], reply["next"]), ([], ""))
        self.assertEqual(len(reply["findings"]), 1)

    def test_unsourced_and_invalid_findings_are_ignored(self):
        items = [None, {"claim": "none"}, {"claim": "empty", "urls": []},
                 {"claim": 3, "urls": [URL]}, {"claim": "bad", "urls": [None, {}, "nope"]},
                 finding("kept", "http://localhost", URL)]
        reply = parse_reply(payload(findings=items), 1)
        self.assertEqual(reply["findings"], [finding("kept")])
        self.assertEqual(reply["error"], "")

    def test_rejects_nonpublic_or_invalid_urls(self):
        for url in ("ftp://example.com", "javascript:alert(1)", "//example.com", "https://",
                    "http://localhost/x", "http://intranet", "http://box.local",
                    "http://127.0.0.1", "http://127.1", "http://2130706433", "http://0x7f.0.0.1",
                    "http://10.0.0.1", "http://169.254.169.254", "http://[::1]",
                    "http://[::ffff:127.0.0.1]", "http://224.0.0.1", "http://[bad",
                    "https://user:pw@example.com", "https://example.com:99999",
                    "https://example.com:x", "https://a..com", "https://-a.com",
                    "https://example.com/a b", "https://example.com/\nb",
                    "https://example.com\\@evil.com", "https://example.com/\ud800"):
            with self.subTest(url=url):
                reply = parse_reply(payload(findings=[finding("x", url)]), 1)
                self.assertEqual(reply["findings"], [])

    def test_accepts_and_normalizes_public_urls(self):
        for url, expected in {
            "HTTPS://Example.COM:443": "https://example.com/",
            "http://8.8.8.8:8080/x": "http://8.8.8.8:8080/x",
            "https://[2606:4700:4700::1111]/": "https://[2606:4700:4700::1111]/",
            "https://bücher.de/Ä?q=1#s": "https://xn--bcher-kva.de/Ä?q=1#s",
            "https://en.wikipedia.org/wiki/A_(b)": "https://en.wikipedia.org/wiki/A_(b)",
        }.items():
            with self.subTest(url=url):
                reply = parse_reply(payload(findings=[finding("x", url)]), 1)
                self.assertEqual(reply["findings"][0]["urls"], [expected])

    def test_limits_and_cleans_text(self):
        items = [finding(f"\x1b[31m{i}\n{'x' * 5000}") for i in range(MAX_FINDINGS + 5)]
        reply = parse_reply(payload(findings=items, next="a\ud800\u202eb"), 1)
        self.assertEqual(len(reply["findings"]), MAX_FINDINGS)
        self.assertEqual(len(reply["findings"][0]["claim"]), MAX_TEXT)
        self.assertTrue(reply["findings"][0]["claim"].startswith("[31m0 x"))
        self.assertEqual(reply["next"], "ab")

    def test_invalid_agent_is_a_caller_error(self):
        for agent in (0, 7, True, "1"):
            with self.subTest(agent=agent), self.assertRaises(ValueError):
                parse_reply(payload(), agent)


class SynchronizeTests(unittest.TestCase):
    def test_merges_duplicates_with_provenance(self):
        data = state(
            (1, START, [result(3, "Costs fell.", questions=["Why now?"]),
                        result(1, "costs  FELL", url="https://b.org/")]),
            (2, START, [result(1, "Costs fell", questions=["why now"]), result(1, "Costs fell")]))
        data["findings"] = [{"claim": "stale"}]
        synchronize(data)
        self.assertEqual(data["findings"], [{
            "claim": "costs FELL", "urls": ["https://b.org/", URL],
            "agents": [1, 3], "rounds": [1, 2]}])
        self.assertEqual(data["questions"], ["Why now?"])

    def test_different_numbers_are_not_merged(self):
        data = state((1, START, [result(1, "Growth was 1.5%"), result(2, "Growth was 15%"),
                                 result(3, "Growth was -15%")]))
        synchronize(data)
        self.assertEqual(len(data["findings"]), 3)

    def test_teams_follow_their_latest_sourced_proposals(self):
        data = state((1, START, [
            result(1, "A", "Old battery proposal"), result(1, "B", "Study battery recycling"),
            result(3, "C", "Compare regional grid costs"),
            result(5, "D", questions=["Which policies changed demand?"]),
            result(6, next_="An unsourced speculative proposal")]))
        synchronize(data)
        self.assertEqual(data["rounds"][0]["next"], [
            "Study battery recycling", "Compare regional grid costs",
            "Which policies changed demand?"])

    def test_sync_review_outranks_earlier_research_from_teammate(self):
        data = state((1, START, [
            result(2, "A", "Early speculative direction") | {"phase": "research", "batch": 5},
            result(1, "B", "Verify the new regional measurement") | {"phase": "sync", "batch": 1},
        ]))
        synchronize(data)
        self.assertEqual(data["rounds"][0]["next"][0], "Verify the new regional measurement")

    def test_used_and_repeated_directions_fall_back_to_findings(self):
        data = state((1, START, [result(1, "Claim A", START[0] + "."),
                                 result(3, "Claim B", "Study battery recycling"),
                                 result(5, "Claim C", "study battery  recycling!")]))
        synchronize(data)
        directions = data["rounds"][0]["next"]
        self.assertEqual(directions[1], "Study battery recycling")
        self.assertIn("Claim C", directions[0])
        self.assertIn("Claim B", directions[2])

    def test_always_three_new_directions_without_evidence(self):
        data, directions, seen = state(), list(START), set(START)
        for number in range(1, 6):
            data["rounds"].append({"number": number, "directions": directions,
                                   "results": [result(1, next_="Unsourced idea to ignore")],
                                   "next": []})
            synchronize(data)
            directions = data["rounds"][-1]["next"]
            self.assertEqual(len(set(directions)), 3)
            self.assertFalse(seen & set(directions))
            seen.update(directions)

    def test_idempotent_order_independent_and_preserves_earlier_rounds(self):
        results = [result(a, f"Claim {a}", f"Investigate topic number {a}") for a in range(1, 7)]
        data = state((1, START, results), (2, START, results))
        data["rounds"][0]["next"] = ["keep"]
        shuffled = copy.deepcopy(data)
        shuffled["rounds"][1]["results"].reverse()
        synchronize(data)
        once = copy.deepcopy(data)
        synchronize(data)
        synchronize(shuffled)
        self.assertEqual(data, once)
        self.assertEqual(shuffled["rounds"][1]["next"], once["rounds"][1]["next"])
        self.assertEqual(shuffled["findings"], once["findings"])
        self.assertEqual(data["rounds"][0]["next"], ["keep"])

    def test_no_rounds(self):
        data = state()
        synchronize(data)
        self.assertEqual((data["findings"], data["questions"]), ([], []))


if __name__ == "__main__":
    unittest.main()
