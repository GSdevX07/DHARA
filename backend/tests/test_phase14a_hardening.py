"""
Phase 14A Executable Hardening Tests:
  - DEP-01: Production authentication mode, fail-fast placeholder rejection, timing-safe check
  - DEP-04: Chatbot enable/disable, blank/oversize message rejection, rate limit, scope disclosure, secret redaction
"""

import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import backend.main as bm


class TestPhase14AHardening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(bm.app)

    def test_01_dep01_production_rejects_missing_blank_placeholder_and_short_keys(self):
        for bad_key in [None, "", "   ", "dev-local-ingest-key-change-me", "replace-with-strong-local-secret", "short123"]:
            with self.assertRaises(RuntimeError, msg=f"Should reject key={bad_key!r}"):
                bm.validate_runtime_security_config("production", bad_key, enable_public_ingest=True)

    def test_02_dep01_production_allows_disabled_ingest_without_key_and_strong_key_when_enabled(self):
        self.assertEqual(
            bm.validate_runtime_security_config("production", "", enable_public_ingest=False),
            "",
        )
        strong = "prod-strong-random-key-9876543210"
        self.assertEqual(
            bm.validate_runtime_security_config("production", strong, enable_public_ingest=True),
            strong,
        )

    def test_03_dep01_invalid_app_env_rejected(self):
        with self.assertRaises(RuntimeError):
            bm.validate_runtime_security_config("staging_invalid", "abc", enable_public_ingest=False)

    def test_04_dep01_production_disables_ingest_by_default_and_checks_credentials(self):
        with patch.object(bm, "APP_ENV", "production"), patch.object(bm, "ENABLE_PUBLIC_INGEST", False):
            r = self.client.post("/api/environmental/refresh-matches", headers={"X-Ingest-Key": "anything"})
            self.assertEqual(r.status_code, 403)
            self.assertIn("disabled in production", r.json()["detail"].lower())

        # Missing & wrong credentials in enabled mode
        with patch.object(bm, "APP_ENV", "production"), patch.object(bm, "ENABLE_PUBLIC_INGEST", True), patch.object(
            bm, "INGEST_API_KEY", "prod-valid-ingest-token-123456"
        ):
            r_miss = self.client.post("/api/environmental/refresh-matches")
            self.assertEqual(r_miss.status_code, 401)
            r_wrong = self.client.post(
                "/api/environmental/refresh-matches", headers={"X-Ingest-Key": "wrong-token-123456"}
            )
            self.assertEqual(r_wrong.status_code, 403)

    def test_05_dep04_chat_scope_disclosure_and_secret_redaction(self):
        bm._chat_rate_hits.clear()
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            r = self.client.post("/api/chat", json={"message": "What is Google Pryor water consumption?"})
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertEqual(body["mode"], "deterministic_sqlite_fallback")
            self.assertIn("supported_scope", body)
            self.assertIn("29 entity records", body["supported_scope"])
            self.assertIn("Does NOT query all 508", body["supported_scope"])
        redacted = bm._redact_secrets("https://example.com/api?key=SUPER_SECRET_KEY&foo=bar")
        self.assertNotIn("SUPER_SECRET_KEY", redacted)
        self.assertIn("key=[REDACTED]", redacted)

    def test_06_dep04_chat_disabled_blank_oversize_and_rate_limit(self):
        bm._chat_rate_hits.clear()
        with patch.object(bm, "ENABLE_CHATBOT", False):
            r_off = self.client.post("/api/chat", json={"message": "hello"})
            self.assertEqual(r_off.status_code, 503)

        r_blank = self.client.post("/api/chat", json={"message": "   "})
        self.assertEqual(r_blank.status_code, 400)

        with patch.object(bm, "CHAT_MAX_MESSAGE_LENGTH", 50):
            r_long = self.client.post("/api/chat", json={"message": "x" * 60})
            self.assertEqual(r_long.status_code, 400)

        bm._chat_rate_hits.clear()
        with patch.object(bm, "CHAT_RATE_LIMIT_PER_MINUTE", 2), patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            self.assertEqual(self.client.post("/api/chat", json={"message": "test 1"}).status_code, 200)
            self.assertEqual(self.client.post("/api/chat", json={"message": "test 2"}).status_code, 200)
            self.assertEqual(self.client.post("/api/chat", json={"message": "test 3"}).status_code, 429)


if __name__ == "__main__":
    unittest.main()
