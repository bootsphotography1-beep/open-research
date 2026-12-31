import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from open_research import nightly as n, provider as p


class NightTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_page_does_not_use_up_source_budget(self):
        with tempfile.TemporaryDirectory() as path:
            folder = Path(path)
            row = {"claim": "Original evidence", "urls": ["https://example.org/evidence"]}
            with patch.object(n.sources, "read", side_effect=[[], [], [row]]), \
                    patch.object(p, "discover", return_value=[]):
                await n.run(folder, time.time() + 2, "Topic", [["a", "b", "c"]],
                            folder / "quota", spacing=6)
            data = n.read_json(folder / "state.json", {})
            self.assertEqual(data["findings"][0]["claim"], "Original evidence")
            self.assertEqual(data["stop_reason"], "deadline")

    async def test_stop_finishes_report_and_skips_inference(self):
        with tempfile.TemporaryDirectory() as path:
            folder = Path(path)
            (folder / "STOP").touch()
            with patch.object(p, "ask") as ask:
                await n.run(folder, time.time()+100, "Topic", [], folder / "quota")
                ask.assert_not_awaited()
            self.assertEqual(n.read_json(folder / "state.json", {})["stop_reason"], "STOP")
            self.assertTrue((folder / "morning-report.md").exists())

    def test_throttle_increases_and_honors_server_delay(self):
        quota = {}
        n.throttle(quota, p.MODEL, 0, 0)
        first = quota[p.MODEL]["until"]
        n.throttle(quota, p.MODEL, 0, 0)
        self.assertGreater(quota[p.MODEL]["until"], first)
        n.throttle(quota, p.MODEL, 12000, 0)
        self.assertGreater(quota[p.MODEL]["until"], 12000)

    def test_refuses_private_reading_list_before_fetch(self):
        for url in ("http://example.org", "https://localhost", "https://127.0.0.1"):
            with self.assertRaises(ValueError):
                n.sources.public(url)

    def test_uses_retry_header_when_ms_missing(self):
        with self.assertRaises(p.RateLimit) as caught:
            p.decode('{"type":"error","error":{"status":429,"response":{"headers":{"Retry-After":"600"}}}}', 1)
        self.assertEqual(caught.exception.delay, 600)

    def test_glimmer_first_only_with_zero_cost(self):
        def row(name, cost):
            return {"id": name, "cost": {"text": {"input": {"price": cost},
                                                   "output": {"price": 0}}}}
        preferred = row("muse-ember-1.5-glimmer-free", 0)
        fallback = row("muse-ember-1.1-free", 0)
        self.assertEqual(p.available({"opencode": {"data": [fallback, preferred]}}),
                         ["opencode/muse-ember-1.5-glimmer-free", p.MODEL])
        self.assertEqual(p.available({"opencode-go": {"data": [row(preferred["id"], 1)]},
                                      "opencode": {"data": [fallback]}}), [p.MODEL])

    async def test_glimmer_limit_falls_back_and_stays_cooled(self):
        first = "opencode/muse-ember-1.5-glimmer-free"
        quota = {}
        calls = []

        async def ask(agent, msg, model):
            calls.append(model)
            if model == first:
                raise p.RateLimit(5000)
            return {"findings": [1], "error": ""}

        with patch.object(p, "ask", ask):
            now = time.time()
            result = await n.infer([first, p.MODEL], quota, 1, "message")
            self.assertEqual(result["model"], p.MODEL)
            self.assertGreaterEqual(quota[first]["until"], now + 5000)
            self.assertEqual(calls, [first, p.MODEL])
            self.assertIsNone(await n.infer([first, p.MODEL], quota, 2, "message"))

    async def test_stop_cancels_inflight(self):
        with tempfile.TemporaryDirectory() as path:
            folder = Path(path)
            async def slow():
                (folder / "STOP").touch()
                await asyncio.sleep(90)
            start = time.time()
            with self.assertRaises(n.Stopped):
                await n.interruptible(slow(), folder, time.time() + 60)
            self.assertLess(time.time() - start, 4)

    def test_central_window_uses_start_date(self):
        from datetime import datetime, timezone
        try:
            start, end = n.window(datetime(2026, 12, 31, 6, tzinfo=timezone.utc))
        except KeyError:
            self.skipTest("install tzdata on Windows")
        self.assertEqual(start, "2026-12-30")
        self.assertEqual(end, datetime(2026, 12, 31, 14, tzinfo=timezone.utc).timestamp())
        self.assertIsNone(n.window(datetime(2026, 12, 31, 14, tzinfo=timezone.utc)))
