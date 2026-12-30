import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from open_research import runner as r, provider


class Clock:
    now = 100

    async def sleep(self, seconds):
        self.now += seconds

    def time(self):
        return self.now


class RunTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.clock = Clock()

    def start(self, **options):
        return r.new_run("How do tides work?", mock=True, research=60, sync=20,
                         rounds=2, **options)

    async def run_state(self, state):
        await r.run(state, self.folder, clock=self.clock)
        return json.loads((self.folder / "state.json").read_text())

    async def test_two_rounds_share_cited_findings_and_review(self):
        state = await self.run_state(self.start())
        self.assertEqual(self.clock.now, 260)
        self.assertEqual(state["status"], "complete")
        first, second = state["rounds"]
        self.assertEqual(first["next"], second["directions"])
        self.assertNotEqual(first["directions"], second["directions"])
        for item in (first, second):
            for phase in ("research", "sync"):
                self.assertEqual(sorted(row["agent"] for row in item["results"]
                                        if row["phase"] == phase), list(range(1, 7)))
        self.assertTrue(all(f["urls"] for f in state["findings"]))
        log = (self.folder / "rounds/round-002.md").read_text(encoding="utf-8")
        self.assertIn("Agent 6, sync", log)
        self.assertIn("Agent 1, research", log)
        self.assertIn("MOCK RUN", (self.folder / "morning-report.md").read_text())
        self.assertIn("How do tides work?", r.message(state, 1))
        self.assertIn(state["findings"][-1]["urls"][0], r.message(state, 1))
        self.assertEqual(await self.run_state(state), state)

    async def test_long_research_includes_multiple_passes(self):
        state = self.start()
        state.update(research=800, rounds_cap=1)
        item = (await self.run_state(state))["rounds"][0]
        self.assertGreater(sum(x["phase"] == "research" for x in item["results"]), 6)

    async def test_stop_mid_round(self):
        state = await self.run_state(self.start(until=110))
        self.assertEqual(len(state["rounds"]), 1)
        self.assertEqual(self.clock.now, 110)
        self.assertTrue(state["findings"])

    async def test_resume_after_waking_past_stop_does_no_work(self):
        state = self.start(until=170)
        self.clock.now = 200
        with patch.object(provider, "ask", side_effect=AssertionError):
            saved = await self.run_state(state)
        self.assertEqual(saved["rounds"], [])
        self.assertEqual(saved["status"], "complete")

    async def test_interrupted_partial_pass_resumes_missing_agents_only(self):
        state = self.start()
        original = r.save

        def crash(data, folder):
            original(data, folder)
            if data["rounds"] and len(data["rounds"][0]["results"]) == 2:
                raise RuntimeError("power loss")

        with patch.object(r, "save", crash), self.assertRaisesRegex(RuntimeError, "power loss"):
            await self.run_state(state)
        partial = json.loads((self.folder / "state.json").read_text())
        self.assertEqual(len(partial["rounds"][0]["results"]), 2)
        saved = await self.run_state(partial)
        self.assertEqual(len(saved["rounds"][0]["results"]), 12)

    async def test_throttle_carries_across_rounds(self):
        state = self.start()
        state["mock"] = False
        with patch.object(provider, "ask", side_effect=provider.RateLimit(3600)) as ask, \
                patch.object(provider, "verify_prices"), patch.object(provider, "executable"):
            saved = await self.run_state(state)
        self.assertEqual(ask.await_count, 1)
        self.assertEqual(saved["retry_at"], 3700)
        self.assertEqual(len(saved["rounds"]), 2)
        self.assertIn("429", (self.folder / "morning-report.md").read_text())

    async def test_short_backoff_recovers(self):
        state = self.start(until=155)
        state["mock"] = False
        attempts = []

        async def recover(agent, message):
            attempts.append(self.clock.now)
            if len(attempts) == 1:
                raise provider.RateLimit(10)
            return provider.failure(agent, "no evidence")

        with patch.object(provider, "ask", recover), patch.object(provider, "verify_prices"), \
                patch.object(provider, "executable"):
            await self.run_state(state)
        self.assertGreaterEqual(attempts[1], 110)
        self.assertEqual(len(attempts), 7)

    async def test_price_change_prevents_inference(self):
        state = self.start()
        state["mock"] = False
        with patch.object(provider, "executable"), patch.object(provider, "ask") as ask, \
                patch.object(provider, "verify_prices", side_effect=ValueError("paid")):
            with self.assertRaisesRegex(ValueError, "paid"):
                await self.run_state(state)
            ask.assert_not_awaited()

    async def test_waking_during_sync_skips_remaining_research(self):
        state = self.start(until=180)
        original = self.clock.sleep

        async def suspend(seconds):
            if self.clock.now == 100:
                self.clock.now = 171
            else:
                await original(seconds)

        self.clock.sleep = suspend
        saved = await self.run_state(state)
        self.assertEqual(len(saved["rounds"]), 1)
        self.assertEqual(len(saved["rounds"][0]["results"]), 12)
        self.assertEqual(self.clock.now, 180)

    async def test_tampered_model_on_resume_is_rejected(self):
        state = self.start()
        state["model"] = "opencode-go/muse-ember-1.1"
        with self.assertRaises(ValueError):
            await self.run_state(state)
