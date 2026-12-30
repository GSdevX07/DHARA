"""
Phase 22 Final Dashboard Accuracy — Disjoint Counter Reconciliation Tests
Verifies that scientific classification counts are strictly disjoint from DB insert/dedup stats
(never double-counting existing_observation + deduped_db_count as 4 on 2 extracted rows).
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import automation_router as auto_r
from backend import environmental_ingestion as env_ing

NASA_SAMPLE = {
    "header": {
        "api": {"version": "v2.10.2", "name": "POWER Climatology API"},
        "sources": ["MERRA2", "POWER"],
        "fill_value": -999.0,
        "range": "25-year Meteorological and Solar Monthly & Annual Climatologies (January 2001 - December 2025)",
    },
    "geometry": {"type": "Point", "coordinates": [78.487, 17.385, 494.59]},
    "parameters": {
        "T2M": {"units": "C", "longname": "Temperature at 2 Meters"},
        "RH2M": {"units": "%", "longname": "Relative Humidity at 2 Meters"},
    },
    "properties": {
        "parameter": {
            "T2M": {"JAN": 21.61, "FEB": 24.85, "MAR": 28.67, "APR": 31.73, "MAY": 33.30, "JUN": 28.84, "JUL": 26.52, "AUG": 25.53, "SEP": 25.18, "OCT": 24.08, "NOV": 22.07, "DEC": 20.76, "ANN": 26.10},
            "RH2M": {"JAN": 53.0, "FEB": 44.0, "MAR": 37.41, "APR": 38.2, "MAY": 42.1, "JUN": 66.5, "JUL": 78.2, "AUG": 80.3, "SEP": 79.4, "OCT": 72.0, "NOV": 66.1, "DEC": 62.4, "ANN": 60.3},
        }
    },
}


def _make_temp_conn(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE source_registry(source_key TEXT PRIMARY KEY, name TEXT, url TEXT, last_checked_at TEXT, last_status_code INTEGER);
        CREATE TABLE source_retrieval_history(id INTEGER PRIMARY KEY AUTOINCREMENT, source_key TEXT, url TEXT, http_status INTEGER, accessible INTEGER, content_hash TEXT, etag TEXT, size_bytes INTEGER, classification TEXT, error_message TEXT, retrieved_at TEXT);
        CREATE TABLE validation_findings(id INTEGER PRIMARY KEY AUTOINCREMENT, dedup_key TEXT UNIQUE, workflow_code TEXT, severity TEXT, finding_type TEXT, target_ref TEXT, message TEXT, details_json TEXT, status TEXT, created_at TEXT);
        CREATE TABLE research_activity_log(
            id INTEGER PRIMARY KEY AUTOINCREMENT, execution_id INTEGER, workflow_code TEXT NOT NULL,
            objective TEXT NOT NULL, facilities_json TEXT, parameters_json TEXT, queries_json TEXT,
            sources_retrieved INTEGER NOT NULL DEFAULT 0, sources_unavailable INTEGER NOT NULL DEFAULT 0,
            gemini_model TEXT, gemini_calls INTEGER NOT NULL DEFAULT 0,
            observations_extracted INTEGER NOT NULL DEFAULT 0, genuinely_new_count INTEGER NOT NULL DEFAULT 0,
            duplicate_or_no_change_count INTEGER NOT NULL DEFAULT 0, conflicts_count INTEGER NOT NULL DEFAULT 0,
            no_result_attempts INTEGER NOT NULL DEFAULT 0, duration_ms INTEGER NOT NULL DEFAULT 0,
            summary_note TEXT, created_at TEXT NOT NULL,
            existing_count INTEGER NOT NULL DEFAULT 0, incomplete_metadata_count INTEGER NOT NULL DEFAULT 0,
            unsupported_or_unresolved_count INTEGER NOT NULL DEFAULT 0,
            inserted_db_count INTEGER NOT NULL DEFAULT 0, deduped_db_count INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE automation_errors(id INTEGER PRIMARY KEY AUTOINCREMENT, workflow_code TEXT NOT NULL, execution_id INTEGER, error_type TEXT NOT NULL, message TEXT NOT NULL, retry_count INTEGER NOT NULL DEFAULT 0, resolved INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        INSERT INTO source_registry VALUES ('env_nasa_power', 'NASA POWER Climatology API', 'https://power.larc.nasa.gov/api/temporal/climatology/point', NULL, NULL);
        INSERT INTO source_registry VALUES ('energy_cea', 'Central Electricity Authority (CEA)', 'https://cea.nic.in/', NULL, NULL);
    """)
    return conn


class Phase22FinalCounterTests(unittest.TestCase):
    def test_01_wfg_repeat_run_never_double_counts_existing_and_deduped(self):
        tmpdir = Path(tempfile.mkdtemp(prefix="p22_cnt_g_"))
        try:
            conn = _make_temp_conn(tmpdir / "a.db")
            parsed = env_ing.parse_json_observations(
                json.dumps(NASA_SAMPLE).encode("utf-8"),
                source_name="NASA POWER Climatology API",
                source_url="https://power.larc.nasa.gov/api/temporal/climatology/point",
                domain="climate",
            )
            fake_ing = {"ok": True, "http_status": 200, "classification": "dataset_observations_staged", "bytes_read": 2048, "observations": parsed, "error": None}
            with patch.object(env_ing, "fetch_and_ingest_environmental_source", return_value=fake_ing), \
                 patch.object(auto_r.re_eng, "search_google_news_rss", return_value={"ok": True, "results": []}):
                auto_r._run_env_portal_check(conn, "G", 1, ("env_nasa_power",), "Run 1")
                auto_r._run_env_portal_check(conn, "G", 2, ("env_nasa_power",), "Run 2")

            rows = conn.execute("SELECT * FROM research_activity_log ORDER BY id").fetchall()
            r1, r2 = dict(rows[0]), dict(rows[1])
            for r in (r1, r2):
                total_classified = (
                    r["genuinely_new_count"] + r["existing_count"] + r["conflicts_count"]
                    + r["incomplete_metadata_count"] + r["unsupported_or_unresolved_count"]
                )
                self.assertEqual(r["observations_extracted"], total_classified)
                self.assertEqual(r["duplicate_or_no_change_count"], 2, "Must NEVER become 4 on repeat run!")
            self.assertEqual((r1["inserted_db_count"], r1["deduped_db_count"]), (2, 0))
            self.assertEqual((r2["inserted_db_count"], r2["deduped_db_count"]), (0, 2))
            conn.close()
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_02_wfh_pdf_mentions_reconcile_as_incomplete_metadata_not_existing(self):
        tmpdir = Path(tempfile.mkdtemp(prefix="p22_cnt_h_"))
        try:
            conn = _make_temp_conn(tmpdir / "a.db")
            pdf_obs = [
                {"classification": "preliminary_unverified_mention", "dataset_id": "PDF_CARBON", "domain": "carbon", "page": 7, "matched_value": "0.774", "unit": "tCO2/MWh", "context_excerpt": "from 0.774 tCO2/MWh", "source_url": "https://cea.nic.in/p.pdf"},
                {"classification": "preliminary_unverified_mention", "dataset_id": "PDF_CARBON", "domain": "carbon", "page": 7, "matched_value": "0.774", "unit": "tCO2/MWh", "context_excerpt": "from 0.774 tCO2/MWh dup", "source_url": "https://cea.nic.in/p.pdf"},
                {"classification": "preliminary_unverified_mention", "dataset_id": "PDF_CARBON", "domain": "carbon", "page": 18, "matched_value": "0.675", "unit": "tCO2/MWh", "context_excerpt": "= 0.675 tCO2/MWh", "source_url": "https://cea.nic.in/p.pdf"},
            ]
            def fake_fetch(url, **kw):
                if "view-pdf" in url:
                    return {"ok": True, "http_status": 200, "classification": "dataset_observations_staged", "bytes_read": 5000, "observations": pdf_obs, "error": None}
                return {"ok": True, "http_status": 200, "classification": "announcement", "bytes_read": 1000, "observations": [], "error": None}

            with patch.object(env_ing, "fetch_and_ingest_environmental_source", side_effect=fake_fetch), \
                 patch.object(auto_r.re_eng, "search_google_news_rss", return_value={"ok": True, "results": []}):
                auto_r._run_env_portal_check(conn, "H", 3, ("energy_cea",), "WF-H test")

            r = dict(conn.execute("SELECT * FROM research_activity_log LIMIT 1").fetchone())
            self.assertEqual(r["observations_extracted"], 3)
            self.assertEqual(r["incomplete_metadata_count"], 3)
            self.assertEqual(r["existing_count"], 0)
            self.assertEqual(r["duplicate_or_no_change_count"], 0)
            self.assertEqual(r["inserted_db_count"], 2)
            self.assertEqual(r["deduped_db_count"], 1)
            conn.close()
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
