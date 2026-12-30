"""
Phase 22 Final — End-to-End Database -> API -> UI Counter Consistency Integration Test
Verifies:
  1. Live research_automation_v1.db has ALL historical rows reconciling exactly:
       observations_extracted == genuinely_new + existing_count + conflicts +
                                 incomplete_metadata + unsupported_or_unresolved
  2. GET /api/v1/automation/admin/staged?kind=activity_log returns:
       - Cache-Control: no-store
       - Exact SQLite values for every new counter column (including #30, #31, #32, #33, #34)
       - Latest executions ordered DESC (#34, #33, #32 visible at top!)
  3. Frontend ResearchAutomationTab.jsx binds directly to the authoritative new columns
     with cache: "no-store" and NO fallback to legacy duplicate_or_no_change_count.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import automation_router as auto_r
from backend.main import app

BASE = Path(__file__).resolve().parent.parent


class DbApiUiCounterConsistencyTests(unittest.TestCase):
    def test_01_all_live_db_rows_reconcile_and_api_matches_sqlite_verbatim(self):
        db_path = auto_r._db_path()
        self.assertTrue(db_path.exists())

        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        db_rows = [dict(r) for r in conn.execute("SELECT * FROM research_activity_log ORDER BY id DESC")]
        conn.close()

        self.assertGreaterEqual(len(db_rows), 34)
        for r in db_rows:
            rhs = (
                r["genuinely_new_count"]
                + r["existing_count"]
                + r["conflicts_count"]
                + r["incomplete_metadata_count"]
                + r["unsupported_or_unresolved_count"]
            )
            self.assertEqual(r["observations_extracted"], rhs, f"Row id={r['id']} failed reconciliation: {r}")

        # Verify API returns exact SQLite rows verbatim with no-store header (using temp admin creds only!)
        tmpdir = Path(tempfile.mkdtemp(prefix="p22_dbapi_"))
        try:
            salt, pw = "dbapi_salt", "DbApiUi!2026"
            dk_hex = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120000).hex()
            env_patch = {
                "CONTRIBUTIONS_DB_PATH": str(tmpdir / "c.db"),
                "CONTRIBUTIONS_UPLOAD_DIR": str(tmpdir / "u"),
                "CONTRIB_ADMIN_PASSWORD_HASH": f"pbkdf2_sha256$120000${salt}${dk_hex}",
            }
            (tmpdir / "u").mkdir()
            with patch.dict(os.environ, env_patch):
                client = TestClient(app)
                tok = client.post("/api/v1/contributions/admin/login", json={"password": pw}).json()["token"]
                resp = client.get(
                    "/api/v1/automation/admin/staged?kind=activity_log",
                    headers={"Authorization": f"Bearer {tok}"},
                )
            self.assertEqual(resp.status_code, 200)
            self.assertIn("no-store", resp.headers.get("cache-control", "").lower())
            api_items = resp.json()["items"]
            self.assertEqual(api_items[0]["id"], db_rows[0]["id"], "Latest activity row MUST be first!")

            api_by_id = {x["id"]: x for x in api_items}
            for check_id in (30, 31, 32, 33, 34):
                self.assertIn(check_id, api_by_id, f"Row #{check_id} missing from API response!")
                db_r = next(x for x in db_rows if x["id"] == check_id)
                for col in (
                    "observations_extracted",
                    "genuinely_new_count",
                    "existing_count",
                    "incomplete_metadata_count",
                    "conflicts_count",
                    "unsupported_or_unresolved_count",
                    "inserted_db_count",
                    "deduped_db_count",
                ):
                    self.assertEqual(api_by_id[check_id][col], db_r[col], f"Mismatch on #{check_id}.{col}")

            # Spot-check exact reported rows #30 (WF-G 2:25:05 PM IST) and #31 (WF-H 2:25:16 PM IST)
            self.assertEqual((api_by_id[30]["existing_count"], api_by_id[30]["deduped_db_count"]), (2, 2))
            self.assertEqual((api_by_id[31]["existing_count"], api_by_id[31]["incomplete_metadata_count"], api_by_id[31]["inserted_db_count"], api_by_id[31]["deduped_db_count"]), (0, 7, 6, 1))
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_02_frontend_uses_authoritative_columns_and_no_store(self):
        jsx = (BASE / "frontend/src/components/ResearchAutomationTab.jsx").read_text(encoding="utf-8")
        self.assertIn('cache: "no-store"', jsx)
        self.assertNotIn("a.duplicate_or_no_change_count", jsx, "UI must NOT fall back to legacy duplicate_or_no_change_count!")
        self.assertNotIn("a.existing_count ?? a.duplicate_or_no_change_count", jsx)
        for field in (
            "a.observations_extracted",
            "a.genuinely_new_count",
            "a.existing_count",
            "a.conflicts_count",
            "a.incomplete_metadata_count",
            "a.unsupported_or_unresolved_count",
            "a.inserted_db_count",
            "a.deduped_db_count",
        ):
            self.assertIn(field, jsx, f"Missing UI binding for {field}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
