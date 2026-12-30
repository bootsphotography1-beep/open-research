import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from open_research import __main__ as cli


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "run"
        self.config = self.root / "research.json"

    def test_next_local_morning(self):
        now = datetime(2026, 8, 1, 23)
        self.assertEqual(cli.stop_time("07:30", now), datetime(2026, 8, 2, 7, 30).timestamp())
        self.assertEqual(cli.stop_time("23:59", now), datetime(2026, 8, 1, 23, 59).timestamp())
        with self.assertRaises(ValueError):
            cli.stop_time("27:00", now)

    def test_config_and_override_and_resume(self):
        self.config.write_text(json.dumps(dict(prompt="Question", mock=True, research=1, sync=1,
                                               rounds=5, output=str(self.out))))
        cli.main(["--config", str(self.config), "--rounds", "1"])
        report = self.out / "morning-report.md"
        self.assertIn("Question", report.read_text(encoding="utf-8"))
        self.assertEqual(len(list((self.out / "rounds").glob("*.md"))), 1)
        report.unlink()
        cli.main(["--resume", str(self.out)])
        self.assertTrue(report.exists())
        with self.assertRaises(ValueError):
            cli.main(["--config", str(self.config)])

    def test_bad_settings_do_not_create_run(self):
        for config in ({"model": "paid"}, {"modle": "bad"}, {"research": -1}, {"sync": 0},
                       {"mock": "false"}, {"rounds": 0}):
            self.config.write_text(json.dumps({"prompt": "x", "output": str(self.out)} | config))
            with self.assertRaises(ValueError):
                cli.main(["--config", str(self.config)])
            self.assertFalse(self.out.exists())

    def test_simultaneous_runner_refused(self):
        with cli.lock(self.root):
            with self.assertRaises(ValueError), cli.lock(self.root):
                pass
        with cli.lock(self.root):
            pass
