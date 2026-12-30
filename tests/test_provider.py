import json
import unittest
from pathlib import Path
from unittest.mock import patch

from open_research import provider as p

MODEL = "opencode/muse-ember-1.1-free"


def catalog(price=0):
    return {"data": [{"id": "muse-ember-1.1-free", "cost": {"text": {
        "input": {"price": 0, "cache": {"read": price}}, "output": {"price": 0}}}}]}


class ProviderTests(unittest.TestCase):
    def test_exact_allowlist_even_for_aliases(self):
        for value in ("opencode-go/muse-ember-1.1", MODEL + "#high", "other/free", "", None):
            with self.assertRaises(ValueError):
                p.validate(value)
        p.validate(MODEL)

    def test_catalog_fails_closed(self):
        for data in ({}, {"data": []}, catalog(.01), catalog("0"), catalog(False),
                     {"data": [{"id": MODEL.split("/")[1], "cost": {"text": {}}}]}):
            with self.assertRaises(ValueError):
                p.check_prices(data)
        p.check_prices(catalog())

    def test_no_inherited_secrets_or_paid_tools(self):
        with patch.dict("os.environ", {"OPENCODE_API_KEY": "sentinel", "OPENAI_API_KEY": "sentinel",
                                       "OPENCODE_CONFIG": "sentinel", "OPENCODE_SERVER_URL": "sentinel"}):
            env = p.environment(Path.cwd())
        self.assertNotIn("sentinel", env.values())
        config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        self.assertEqual(config["model"], MODEL)
        self.assertEqual(config["small_model"], MODEL)
        self.assertIs(config["websearch"], False)
        self.assertEqual(config["permissions"], [
            {"action": "*", "resource": "*", "effect": "deny"},
            {"action": "webfetch", "resource": "https://*", "effect": "allow"},
        ])

    def test_structured_free_limit(self):
        event = {"type": "error", "error": {"status": 429, "type": "provider.free-limit",
                                             "retryAfterMs": 3636000}}
        with self.assertRaises(p.RateLimit) as caught:
            p.decode(json.dumps(event), 3)
        self.assertEqual(caught.exception.delay, 3636)

    def test_stderr_throttle_and_errors(self):
        with self.assertRaises(p.RateLimit):
            p.decode("HTTP 429 Too Many Requests", 1)
        self.assertTrue(p.decode("invalid", 1)["error"])

    def test_require_successful_fetch_for_each_url(self):
        urls = ["https://docs.python.org/3/", "https://unread.org/", "https://failed.org/"]
        reply = {"findings": [{"claim": "A", "urls": urls}, {"claim": "B", "urls": urls[1:]}],
                 "questions": [], "next": "Verify evidence"}
        def fetch(url, status):
            return {"type": "tool_use", "part": {"tool": "webfetch",
                    "state": {"status": status, "input": {"url": url}}}}
        events = [fetch(urls[0], "completed"), fetch(urls[2], "error"),
                  {"type": "text", "part": {"text": json.dumps(reply)}}]
        result = p.decode("\n".join(map(json.dumps, events)), 2)
        self.assertEqual(result["findings"], [{"claim": "A", "urls": urls[:1]}])
        self.assertEqual(result["agent"], 2)
