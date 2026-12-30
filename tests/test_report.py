import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from open_research import report


def result(agent, claims=(), error="", questions=(), next=""):
    return {
        "agent": agent,
        "findings": [{"claim": c, "urls": list(u)} for c, u in claims],
        "questions": list(questions),
        "next": next,
        "error": error,
    }


def sample():
    return {
        "prompt": "How do tides work?\nBe brief.",
        "model": "test-model",
        "mock": False,
        "status": "complete",
        "rounds": [
            {
                "number": 1,
                "directions": ["moon", "sun", "coast"],
                "results": [
                    result(2, [("Second agent", [])]),
                    result(1, [("Moon pulls", ["https://a.example/x"])], next="dig deeper"),
                    result(1, [("Again", ["https://b.example/"])], questions=["Why two?"]),
                    result(3, error="timed out"),
                    result(4),
                    result(5),
                ],
                "next": ["spring", "neap", "bays"],
            },
            {"number": 2, "directions": ["spring", "neap", "bays"], "results": [], "next": []},
        ],
        "findings": [
            {"claim": "Weak", "urls": [], "agents": [2], "rounds": [1]},
            {
                "claim": "Strong",
                "urls": ["https://a.example/x", "https://b.example/"],
                "agents": [1, 3],
                "rounds": [1, 2],
            },
        ],
        "questions": ["Why two?"],
    }


class ReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "run"

    def render(self, state):
        report.render(state, self.folder)
        return self.read("morning-report.md")

    def read(self, name):
        return (self.folder / name).read_text(encoding="utf-8")

    def files(self):
        return {
            p.relative_to(self.folder).as_posix(): p.read_bytes()
            for p in self.folder.rglob("*")
            if p.is_file()
        }

    def test_report_sections(self):
        text = self.render(sample())
        self.assertIn("> How do tides work?\n> Be brief.", text)
        self.assertIn(
            "- Strong [1: a.example](https://a.example/x) [2: b.example](https://b.example/) "
            "(agents 1, 3; rounds 1, 2)",
            text,
        )
        self.assertLess(text.index("- Strong"), text.index("- Weak (no source)"))
        self.assertIn("  - [Round 1](rounds/round-001.md)\n    - Team 1: moon (3 findings)", text)
        self.assertIn("    - Team 2: sun (0 findings, 1 error)", text)
        self.assertIn("## Open questions\n\n- Why two?", text)
        self.assertIn("- Round 1, agent 3: timed out", text)
        self.assertIn("- Round 1: no result from agent 6.", text)
        self.assertIn("- Findings without a usable source link: 1.", text)
        self.assertIn("1. [https\\://a.example/x](https://a.example/x)", text)
        self.assertNotIn("mock", text.lower())

    def test_round_files(self):
        self.render(sample())
        first = self.read("rounds/round-001.md")
        self.assertLess(first.index("### Agent 1, pass 1"), first.index("### Agent 1, pass 2"))
        self.assertLess(first.index("### Agent 1, pass 2"), first.index("### Agent 2\n"))
        self.assertIn("**Error:** timed out", first)
        self.assertIn("**Suggested next:** dig deeper", first)
        self.assertIn("- Team 3: bays", first)
        self.assertIn("## Next directions\n\nNot decided.", self.read("rounds/round-002.md"))

    def test_final_next_is_in_tree(self):
        state = sample()
        state["rounds"].pop()
        self.assertIn("  - Next\n    - Team 1: spring", self.render(state))

    def test_jsonl_matches_merged_findings(self):
        state = sample()
        state["findings"][0]["claim"] = "line\nbreak \u2028 \ud800"
        self.render(state)
        lines = self.read("findings.jsonl").splitlines()
        self.assertEqual([json.loads(line) for line in lines], state["findings"])

    def test_mock_is_marked_everywhere(self):
        state = sample()
        state["mock"] = True
        for text in (self.render(state), self.read("rounds/round-001.md")):
            self.assertIn("(mock)", text.splitlines()[0])
            self.assertIn(report.MOCK, text)
        for line in self.read("findings.jsonl").splitlines():
            self.assertIs(json.loads(line)["mock"], True)

    def test_deterministic_and_does_not_mutate(self):
        state = sample()
        before = copy.deepcopy(state)
        self.render(state)
        first = self.files()
        self.render(state)
        self.assertEqual(self.files(), first)
        self.assertEqual(state, before)
        self.assertEqual(
            set(first),
            {"morning-report.md", "findings.jsonl", "rounds/round-001.md", "rounds/round-002.md"},
        )

    def test_untrusted_text_is_inert(self):
        cases = {
            "x\n\n# Fake\r\n- item": "x # Fake - item",
            "# Head": "\\# Head",
            "- item": "\\- item",
            "12. item": "12\\. item",
            "<script>&amp;": "&lt;script&gt;&amp;amp;",
            "![i](javascript:x)": "!\\[i\\](javascript:x)",
            "`c` *b* _i_ a|b": "\\`c\\` \\*b\\* \\_i\\_ a\\|b",
            "\\[x](y)": "\\\\\\[x\\](y)",
            "http://evil.example www.evil.example": "http\\://evil.example www\\.evil.example",
            "a\u202eb\ud800\x00c": "ab\ufffd c",
            None: "",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(report._text(raw), expected)

    def test_untrusted_text_is_escaped_in_every_field(self):
        evil = "ok\n\n<img src=x>\n# Fake"
        state = sample()
        state.update(prompt=evil, model=evil, status=evil, questions=[evil])
        state["findings"][0].update(claim=evil, urls=[evil])
        item = state["rounds"][0]
        item.update(directions=[evil] * 3, next=[evil] * 3)
        item["results"][0] = result(2, [(evil, [evil])], evil, [evil], evil)
        self.render(state)
        for name, data in self.files().items():
            if name.endswith(".md"):
                self.assertNotIn(b"<img", data)
                self.assertNotIn(b"\n# Fake", data)

    def test_only_safe_urls_become_links(self):
        for bad in (
            "javascript:alert(1)",
            "data:text/html,x",
            "file:///etc/passwd",
            "//a.example",
            "https://",
            "https://good.example@evil.example/",
            "https://a.example/a b",
            "https://a.example:bad/",
            "https://[broken",
        ):
            with self.subTest(url=bad):
                self.assertIsNone(report._safe_url(bad))
        self.assertEqual(
            report._safe_url("https://a.example/x_(y)<z>?a=1&b=%20"),
            "https://a.example/x_%28y%29%3Cz%3E?a=1&b=%20",
        )
        state = sample()
        state["findings"] = [
            {
                "claim": "C",
                "urls": ["javascript:alert(1)", "https://a.example/?a=1&copy=2"],
                "agents": [1],
                "rounds": [1],
            }
        ]
        text = self.render(state)
        self.assertIn("(unlinked source: javascript:alert(1))", text)
        self.assertNotIn("](javascript:", text)
        self.assertIn("](https://a.example/?a=1&amp;copy=2)", text)

    def test_failed_replace_keeps_old_file_and_cleans_up(self):
        self.render(sample())
        before = self.files()
        changed = sample()
        changed["rounds"][0]["directions"][0] = "changed"
        with (
            mock.patch.object(report.os, "replace", side_effect=PermissionError),
            mock.patch.object(report.time, "sleep"),
            self.assertRaises(PermissionError),
        ):
            self.render(changed)
        self.assertEqual(self.files(), before)

    def test_empty_state(self):
        state = dict(
            prompt="", model="m", mock=False, status="running", rounds=[], findings=[], questions=[]
        )
        text = self.render(state)
        self.assertIn("No rounds were recorded.", text)
        self.assertEqual(self.read("findings.jsonl"), "")


if __name__ == "__main__":
    unittest.main()
