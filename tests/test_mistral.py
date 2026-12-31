import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from open_research import mistral as m, nightly as n, provider


class FlashTests(unittest.IsolatedAsyncioTestCase):
    def test_payment_block_remembers_server_reset(self):
        until = m.retry_after(402, {}, {"message": "resets 2027-01-01 00:00 UTC."}, 1798698000)
        self.assertEqual(until, 1798761600 - 1798698000)
        self.assertEqual(m.retry_after(429, {"retry-after": "600"}, {}, 0), 600)

    def test_capacity_reserves_headroom(self):
        self.assertEqual(m.capacity({}), 1)
        self.assertEqual(m.capacity({"x-ratelimit-limit-req-sec": "10",
                                     "x-ratelimit-remaining-req-min": "30"}), 6)
        self.assertEqual(m.capacity({"x-ratelimit-limit-req-sec": "2"}), 2)
        self.assertEqual(m.capacity({"x-ratelimit-limit-req-sec": "20",
                                     "x-ratelimit-remaining-tokens-min": "5000"}), 1)

    def test_high_only_verified_sources_and_no_thoughts(self):
        url = "https://example.org/a"
        content = json.dumps({"findings": [{"claim": "one", "urls": [url]},
                                           {"claim": "two", "urls": ["https://unknown.org/"]}],
                              "questions": [], "next": "Compare the examples"})
        answer = {"choices": [{"message": {"content": [
            {"type": "thinking", "thinking": "private notes"},
            {"type": "text", "text": content}]}}]}
        with patch.object(m, "post", return_value=(200, {}, answer)) as post:
            reply, limits = m.ask(1, "focus", [{"claim": "quote", "urls": [url]}], [])
        payload = post.call_args.args[0]
        self.assertEqual(payload["model"], "mistral-5-0-flash")
        self.assertEqual(payload["reasoning_effort"], "high")
        self.assertEqual([f["claim"] for f in reply["findings"]], ["one"])
        self.assertNotIn("private notes", json.dumps(reply))

    async def test_paid_quota_block_skips_primary_and_only_uses_free_muse(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            n.write_json(root / "quota.json", {m.MODEL: {"until": time.time()+900, "status": 402}})
            with patch.object(m, "ask", side_effect=AssertionError), \
                    patch.object(provider, "discover", return_value=["opencode/ember-1.5-glimmer-free",
                                                                    provider.MODEL]), \
                    patch.object(provider, "ask", return_value=provider.failure(1, "no source")) as ask:
                await n.run(root, time.time()+2, "Tin", [], root / "quota.json", spacing=10)
            self.assertEqual(ask.await_args.args[2], provider.MODEL)

    async def test_rollout_first_serial_then_three_teams(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            calls = []
            def respond(agent, direction, notes, board):
                calls.append(agent)
                reply = provider.failure(agent, "") | {"model": m.MODEL}
                return reply, {"x-ratelimit-limit-req-sec": "6"}
            with patch.object(m, "ask", side_effect=respond), \
                    patch.object(provider, "ask", side_effect=AssertionError):
                await n.run(root, time.time()+5, "1. first\n2. second\n3. third", [], root/"quota.json")
            state = n.read_json(root/"state.json", {})
            self.assertEqual(calls[0], 1)
            self.assertEqual(sorted(calls), list(range(1, 7)))
            self.assertEqual(state["rounds"][0]["teams"], [[1, 2], [3, 4], [5, 6]])
            self.assertIn("Agent 6", (root/"rounds/round-001.md").read_text(encoding="utf8"))
