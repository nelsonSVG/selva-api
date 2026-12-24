"""Modelos que no responden dejan de aparecer en el catalogo visible."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import auto_sync
import chatgpt_plan
import health


class AvailabilityHideTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "availability.json"
        self.patch = patch.object(health, "AVAILABILITY_PATH", self.path)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_hard_failures_hide_the_model(self):
        for status in ("missing", "auth", "no_credit", "blocked"):
            health.record_availability("kilo", "dead", {"status": status, "ts": 1})
            self.assertTrue(health.availability_hidden("kilo", "dead"), status)

    def test_transient_failures_keep_the_model(self):
        for status in ("timeout", "rate_limited", "overloaded", "error"):
            health.record_availability("kilo", "slow", {"status": status, "ts": 1})
            self.assertFalse(health.availability_hidden("kilo", "slow"), status)

    def test_clear_availability_restores_the_model(self):
        health.record_availability("kilo", "dead", {"status": "missing", "ts": 1})
        health.clear_availability("kilo", "dead")
        self.assertFalse(health.availability_hidden("kilo", "dead"))

    def test_effective_model_skips_hidden(self):
        meta = {"pricing": "free", "enabled": True}
        with patch.object(health, "availability_hidden", return_value=True):
            self.assertIsNone(auto_sync.effective_model("kilo", "m", meta, {}))
        with patch.object(health, "availability_hidden", return_value=False):
            self.assertIsNotNone(auto_sync.effective_model("kilo", "m", meta, {}))

    def test_404_html_is_not_a_missing_model(self):
        import json as _json
        body = b"<html><body>404 page not found</body></html>"
        error = HTTPError("https://example.invalid/v1/chat/completions", 404,
                          "Not Found", {}, io.BytesIO(body))
        with patch.object(health, "urlopen", side_effect=error):
            result = health._availability_post("https://example.invalid/v1", "k", "m")
        self.assertEqual(result["status"], "error")
        self.assertFalse(health.availability_hidden("p", "m"))

    def test_404_json_model_error_is_missing(self):
        body = b'{"error":{"message":"model not found"}}'
        error = HTTPError("https://example.invalid/v1/chat/completions", 404,
                          "Not Found", {}, io.BytesIO(body))
        with patch.object(health, "urlopen", side_effect=error):
            result = health._availability_post("https://example.invalid/v1", "k", "m")
        self.assertEqual(result["status"], "missing")

    def test_due_only_free_or_promo_models(self):
        catalog = {"providers": {"kilo": {"base_url": "https://example.invalid/v1", "models": {
            "free-one": {"pricing": "free", "enabled": True},
            "promo-one": {"pricing": "promo", "enabled": True},
            "paid-one": {"pricing": "paid", "enabled": True},
            "verify-one": {"pricing": "verify", "enabled": True},
        }}}}
        due = health.availability_due(catalog, lambda pid: ["k"], now=1000)
        ids = sorted(mid for _, mid, _, _ in due)
        self.assertEqual(ids, ["free-one", "promo-one"])


class ChatGptLimitTests(unittest.TestCase):
    def test_usage_limit_is_a_limit_not_a_bad_model(self):
        line = (b'data: {"type":"error","error":{"message":"The ChatGPT user has '
                b'reached their Subscription Sharing usage limit."}}\n')
        with self.assertRaises(chatgpt_plan.LimitReached):
            list(chatgpt_plan.chunks([line], "chatgpt/x"))

    def test_missing_completion_stays_a_value_error(self):
        with self.assertRaises(ValueError):
            list(chatgpt_plan.chunks([], "chatgpt/x"))


if __name__ == "__main__":
    unittest.main()
