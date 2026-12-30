"""
Phase 22H — DHARA Final Integration & Acceptance Tests
Covers:
  1. Transport-level DNS-pinned HTTP/HTTPS connection verification (NO mocking of _open_pinned_connection)
     + TLS SNI & cert verification + unsafe redirect blocking + connection failure handling.
  2. Environmental domain-specific metadata validators (CGWB, Climate, CEA) & unit/period comparability.
  3. Isolated DB integration of automation_router._run_env_portal_check (WF-F/G/H):
     separates numerical dataset observations vs announcements, attaches domain_validation,
     tags PDF regex mentions as preliminary_unverified_mention, and enforces auto_published=False.
  4. Effective evidence consistency across Facility Detail API & evidence_overlay (+ clean rollback).
  5. Frontend source checks for ISS-23 mobile map fix, shareable links, .md export, and 32-city disclosure.
  6. Protected baseline SHA-256 verification.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import sqlite3
import ssl
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend import automation_router as auto_r
from backend import environmental_ingestion as env_ing
from backend import evidence_overlay
from backend import secure_fetch as sf
from backend.main import app

BASE = Path(__file__).resolve().parent.parent
EXPECTED_HASHES = {
    BASE / "data/private_research/India_Data_Center_Map_v8.db": "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11",
    BASE / "backend/calculation_engine_v4.py": "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228",
    BASE / "backend/aec_pi_engine.py": "5f097eb791239956a42a0bc31f5ca76bd90fcb071aa4d24dc77c88f5a194c41b",
}


class Phase22HAcceptanceTests(unittest.TestCase):
    def test_01_transport_level_pinned_http_and_https_connections(self):
        """Directly exercise _PinnedHTTPConnection.connect() and _PinnedHTTPSConnection.connect()."""
        fake_sock = MagicMock()
        fake_tls_sock = MagicMock()

        # A) HTTP pinned socket connects directly to validated IP literal
        conn_http = sf._PinnedHTTPConnection(pinned_ip="93.184.216.34", port=80, timeout=5.0)
        with patch("socket.create_connection", return_value=fake_sock) as mock_cc:
            conn_http.connect()
            mock_cc.assert_called_once_with(("93.184.216.34", 80), 5.0, None)
            self.assertIs(conn_http.sock, fake_sock)

        # B) HTTPS pinned socket connects to validated IP AND wraps TLS with original SNI hostname
        conn_https = sf._PinnedHTTPSConnection(
            pinned_ip="93.184.216.34", port=443, tls_hostname="www.example.org", timeout=7.0
        )
        self.assertTrue(conn_https._context.check_hostname)
        self.assertEqual(conn_https._context.verify_mode, ssl.CERT_REQUIRED)
        with patch("socket.create_connection", return_value=fake_sock) as mock_cc, \
             patch.object(conn_https._context, "wrap_socket", return_value=fake_tls_sock) as mock_wrap:
            conn_https.connect()
            mock_cc.assert_called_once_with(("93.184.216.34", 443), 7.0, None)
            mock_wrap.assert_called_once_with(fake_sock, server_hostname="www.example.org")
            self.assertIs(conn_https.sock, fake_tls_sock)

    def test_02_unsafe_redirects_and_connection_failures_blocked(self):
        """Ensure 302 redirects to loopback/metadata are blocked before connecting and OSError is handled."""
        for bad_target in ("http://127.0.0.1:8000/admin", "http://169.254.169.254/latest/meta-data/"):
            fake_resp = MagicMock()
            fake_resp.status = 302
            fake_resp.getheaders.return_value = [("Location", bad_target)]
            fake_resp.read.return_value = b""
            fake_conn = MagicMock()
            fake_conn.getresponse.return_value = fake_resp

            with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]), \
                 patch.object(sf, "_open_pinned_connection", return_value=fake_conn) as mock_open:
                res = sf.fetch_public_bytes_streaming("https://example.org/start", max_bytes=1024)
            self.assertFalse(res["ok"])
            self.assertEqual(mock_open.call_count, 1, f"Must NOT connect to unsafe redirect target {bad_target}")

        # Connection failure returns clean ok=False without crashing
        with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]), \
             patch("socket.create_connection", side_effect=OSError("Connection refused")):
            res_err = sf.fetch_public_bytes_streaming("https://example.org/down", max_bytes=1024)
        self.assertFalse(res_err["ok"])
        self.assertIn("Connection refused", res_err.get("error", ""))

    def test_03_environmental_domain_validators_and_comparability(self):
        cgwb_ok = env_ing.validate_cgwb_observation({
            "assessment_year": "2025",
            "state_ut": "Telangana",
            "district": "Rangareddy",
            "total_extraction": 120.5,
            "extractable_resource": 200.0,
            "stage_pct": 60.25,
            "category": "Safe",
            "unit": "ham",
            "source_url": "https://cgwb.gov.in/report-2025.pdf",
        })
        self.assertTrue(cgwb_ok["valid_for_staging"])
        self.assertEqual(cgwb_ok["warnings"], [])

        cgwb_fac_warn = env_ing.validate_cgwb_observation({
            "assessment_year": "2025",
            "state_ut": "Telangana",
            "district": "Rangareddy",
            "total_extraction": 10.0,
            "extractable_resource": 20.0,
            "stage_pct": 50.0,
            "category": "Safe",
            "unit": "ham",
            "source_url": "https://cgwb.gov.in/report-2025.pdf",
            "facility_id": "NAT-DC-0001",
        })
        self.assertTrue(any("NEVER be attributed" in w for w in cgwb_fac_warn["warnings"]))

        clim_bad = env_ing.validate_climate_observation({
            "location": "Hyderabad", "period": "2025", "parameter": "T2M",
            "unit": "degC", "dataset_version": "v1", "observation_basis": "guessed_value",
            "source_url": "https://power.larc.nasa.gov/",
        })
        self.assertFalse(clim_bad["valid_for_staging"])

        cea_bad = env_ing.validate_cea_observation({
            "financial_year": "2025-26", "publication_version": "v22",
            "factor_type": "invalid_type", "value": 0.675, "unit": "tCO2/MWh",
            "grid_boundary": "India mainland", "source_url": "https://cea.nic.in/",
        })
        self.assertFalse(cea_bad["valid_for_staging"])

        self.assertTrue(env_ing.are_observations_comparable("tCO2/MWh", "FY2025-26", "tco2/mwh", "fy2025-26"))
        self.assertFalse(env_ing.are_observations_comparable("tCO2/MWh", "FY2025-26", "kgCO2/kWh", "FY2025-26"))
        self.assertFalse(env_ing.are_observations_comparable("tCO2/MWh", "FY2024-25", "tCO2/MWh", "FY2025-26"))

    def test_04_env_workflow_pipeline_separates_datasets_and_announcements(self):
        """Exercise automation_router._run_env_portal_check on an isolated SQLite staging DB."""
        tmpdir = Path(tempfile.mkdtemp(prefix="p22h_env_"))
        try:
            db_path = tmpdir / "auto.db"
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row
            conn.executescript("""
                CREATE TABLE source_registry(
                    source_key TEXT PRIMARY KEY, name TEXT, url TEXT,
                    last_checked_at TEXT, last_status_code INTEGER
                );
                CREATE TABLE source_retrieval_history(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, source_key TEXT, url TEXT,
                    http_status INTEGER, accessible INTEGER, content_hash TEXT,
                    etag TEXT, size_bytes INTEGER, classification TEXT,
                    error_message TEXT, retrieved_at TEXT
                );
                CREATE TABLE validation_findings(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, dedup_key TEXT UNIQUE,
                    workflow_code TEXT, severity TEXT, finding_type TEXT,
                    target_ref TEXT, message TEXT, details_json TEXT,
                    status TEXT, created_at TEXT
                );
                CREATE TABLE research_activity_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    execution_id INTEGER,
                    workflow_code TEXT NOT NULL,
                    objective TEXT NOT NULL,
                    facilities_json TEXT,
                    parameters_json TEXT,
                    queries_json TEXT,
                    sources_retrieved INTEGER NOT NULL DEFAULT 0,
                    sources_unavailable INTEGER NOT NULL DEFAULT 0,
                    gemini_model TEXT,
                    gemini_calls INTEGER NOT NULL DEFAULT 0,
                    observations_extracted INTEGER NOT NULL DEFAULT 0,
                    genuinely_new_count INTEGER NOT NULL DEFAULT 0,
                    duplicate_or_no_change_count INTEGER NOT NULL DEFAULT 0,
                    conflicts_count INTEGER NOT NULL DEFAULT 0,
                    no_result_attempts INTEGER NOT NULL DEFAULT 0,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    summary_note TEXT,
                    created_at TEXT NOT NULL,
                    existing_count INTEGER NOT NULL DEFAULT 0,
                    incomplete_metadata_count INTEGER NOT NULL DEFAULT 0,
                    unsupported_or_unresolved_count INTEGER NOT NULL DEFAULT 0,
                    inserted_db_count INTEGER NOT NULL DEFAULT 0,
                    deduped_db_count INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE automation_errors (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workflow_code TEXT NOT NULL,
                    execution_id INTEGER,
                    error_type TEXT NOT NULL,
                    message TEXT NOT NULL,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    resolved INTEGER NOT NULL DEFAULT 0 CHECK (resolved IN (0, 1)),
                    created_at TEXT NOT NULL
                );
                INSERT INTO source_registry VALUES ('env_nasa_power', 'NASA POWER API', 'https://power.larc.nasa.gov/api/temporal/climatology/point', NULL, NULL);
            """)
            fake_ing = {
                "ok": True,
                "http_status": 200,
                "classification": "dataset_observations_staged",
                "bytes_read": 1024,
                "observation_count": 2,
                "observations": [
                    {
                        "parameter": "T2M",
                        "official_annual_value": 26.1,
                        "monthly_observations": {"JAN": 21.61, "FEB": 24.85},
                        "monthly_count": 12,
                        "unit": "C",
                        "dataset_id": "NASA_POWER_CLIMATOLOGY",
                        "dataset_version": "v2.10.2",
                        "reporting_period": "25-year Meteorological and Solar Monthly & Annual Climatologies (January 2001 - December 2025)",
                        "geographic_boundary": "point(17.385,78.487)",
                        "observation_basis": "reanalysis",
                        "source_url": "https://power.larc.nasa.gov/api/test",
                    },
                    {"matched_value": "24.1", "page": 3, "context_excerpt": "Mean temp 24.1 C", "source_url": "https://example.org/r.pdf"},
                ],
                "error": None,
            }
            fake_rss = {
                "ok": True,
                "results": [{"url": "https://news.example.org/imd-2026", "title": "IMD 2026 Climate Summary", "publisher": "IMD", "published_at": "2026-04-01"}],
            }
            with patch.object(env_ing, "fetch_and_ingest_environmental_source", return_value=fake_ing), \
                 patch.object(auto_r.re_eng, "search_google_news_rss", return_value=fake_rss):
                res = auto_r._run_env_portal_check(conn, "G", 999, ("env_nasa_power",), "Controlled 22H test.")

            self.assertFalse(res["summary"]["auto_published"])
            self.assertEqual(res["summary"]["numerical_dataset_observations_staged"], 2)
            self.assertEqual(res["summary"]["new_announcements_staged"], 1)

            rows = conn.execute("SELECT finding_type, details_json FROM validation_findings").fetchall()
            types = [r["finding_type"] for r in rows]
            self.assertEqual(types.count("environmental_dataset_observation"), 2)
            self.assertEqual(types.count("environmental_release_watch"), 1)

            obs_details = [json.loads(r["details_json"]) for r in rows if r["finding_type"] == "environmental_dataset_observation"]
            stages = {d["evidence_stage"] for d in obs_details}
            self.assertIn("validated_metadata_complete", stages)
            self.assertIn("preliminary_unverified_mention", stages)
            conn.close()
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_05_effective_evidence_consistency_facility_overlay_and_rollback(self):
        tmpdir = Path(tempfile.mkdtemp(prefix="p22h_cons_"))
        try:
            c_tmp = tmpdir / "c.db"
            u_tmp = tmpdir / "uploads"
            u_tmp.mkdir()
            salt, pw = "p22h_salt", "Dhara22H!2026"
            dk_hex = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120000).hex()
            env_patch = {
                "CONTRIBUTIONS_DB_PATH": str(c_tmp),
                "CONTRIBUTIONS_UPLOAD_DIR": str(u_tmp),
                "CONTRIB_ADMIN_PASSWORD_HASH": f"pbkdf2_sha256$120000${salt}${dk_hex}",
            }
            orig_gai = socket.getaddrinfo
            def mock_gai(host, *args, **kwargs):
                if isinstance(host, str) and host.endswith("example.org"):
                    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
                return orig_gai(host, *args, **kwargs)

            with patch.dict(os.environ, env_patch), patch("socket.getaddrinfo", side_effect=mock_gai):
                client = TestClient(app)
                tok = client.post("/api/v1/contributions/admin/login", json={"password": pw}).json()["token"]
                hdrs = {"Authorization": f"Bearer {tok}"}

                r_sub = client.post("/api/v1/contributions/submit", json={
                    "category": "missing_data", "canonical_entity_id": "NAT-DC-0599",
                    "parameter_key": "cooling_technology", "proposed_value": "Adiabatic hybrid tower",
                    "measurement_boundary": "design_specification",
                    "explanation": "Phase 22H isolated effective evidence consistency check.", "source_url": "https://www.example.org/del3-cooling",
                    "is_anonymous": True, "recognition_consent": False,
                })
                self.assertEqual(r_sub.status_code, 200, r_sub.text)
                sub = client.get("/api/v1/contributions/admin/submissions", headers=hdrs).json()["items"][0]
                r_rev = client.post(
                    f"/api/v1/contributions/admin/submissions/{sub['id']}/review",
                    headers=hdrs,
                    json={"action": "approve", "verification_notes": "Phase 22H isolated approval test."},
                )
                self.assertEqual(r_rev.status_code, 200, r_rev.text)
                ov = client.get("/api/v1/contributions/admin/overlay", headers=hdrs).json()["items"][0]
                r_pub = client.post(f"/api/v1/contributions/admin/overlay/{ov['id']}/publish", headers=hdrs)
                self.assertEqual(r_pub.status_code, 200, r_pub.text)

                pub_list = evidence_overlay.get_published_for_facility("NAT-DC-0599")
                self.assertTrue(any(p["parameter_key"] == "cooling_technology" and p["new_value"] == "Adiabatic hybrid tower" for p in pub_list))
                det = client.get("/api/v8/india-map/facilities/NAT-DC-0599").json()
                self.assertTrue(det["aecpi_assessment"]["per_model_eligibility"]["M4_water"])
                self.assertTrue(any(p["new_value"] == "Adiabatic hybrid tower" for p in det.get("published_community_updates", [])))

                client.post(f"/api/v1/contributions/admin/overlay/{ov['id']}/rollback", headers=hdrs, json={"reason": "22H done"})
                self.assertEqual(evidence_overlay.get_published_for_facility("NAT-DC-0599"), [])
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_06_frontend_iss23_and_research_convenience_checks(self):
        map_jsx = (BASE / "frontend/src/components/IndiaNationalMapPanel.jsx").read_text(encoding="utf-8")
        self.assertNotIn("maxHeight: 300", map_jsx, "ISS-23 inline maxHeight: 300 must stay removed!")
        self.assertIn("map-matching-table-wrap", map_jsx)

        calc_jsx = (BASE / "frontend/src/components/ResourceCalculatorPage.jsx").read_text(encoding="utf-8")
        self.assertIn("copyShareLink", calc_jsx)
        self.assertIn("downloadMarkdownSummary", calc_jsx)

        cmp_jsx = (BASE / "frontend/src/components/IndiaComparePage.jsx").read_text(encoding="utf-8")
        self.assertIn("compare=", cmp_jsx)

        nearby_jsx = (BASE / "frontend/src/components/NearbyFinderPage.jsx").read_text(encoding="utf-8")
        self.assertIn("32 predefined", nearby_jsx)

    def test_07_protected_baselines_unchanged(self):
        for p, expected in EXPECTED_HASHES.items():
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            self.assertEqual(h, expected, f"Protected file changed: {p}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
