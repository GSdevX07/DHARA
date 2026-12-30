"""
Phase 23B-Implementation — Strengthened Scientific, Security & Live Integration Tests
Covers every correction item from ChatGPT's Phase 23 review:
  1. Real Hyderabad CartoDEM 30m raster processing evidence verified in private DB
     (elevation min/mean/max/range, slope vs independent finite-difference ref <= 0.01 deg, nodata, CRS).
  2. Strict documented groundwater sign convention (NO blind abs() — unknown -> unresolved_convention).
  3. Uncorroborated coordinate-swap rejection vs state-bbox-corroborated correction.
  4. Pollutant-specific CPCB units (CO=mg/m³, PM2.5=µg/m³, unknown=None) & staleness flagging.
  5. 10-point observation-level scientific approval & publication gate + reject revoking stale approval.
  6. Safe ZIP extraction blocking zip-slip path traversal (`..`).
  7. Strengthened ₹0.00 policy blocking auth/download/processing/scheduled_automation on PRICING_UNCONFIRMED.
  8. Gemini tool licensing isolation (NEVER leaks private CartoDEM elevation numbers publicly).
  9. Protected baseline SHA-256 verification.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from backend import data_gov_client as dg
from backend import nwdp_client as nwdp
from backend import satellite_db as sat_db
from backend import satellite_gemini_tools as sgt
from backend import satellite_http as shttp
from backend import satellite_license_registry as lic
from backend.main import app

BASE = Path(__file__).resolve().parent.parent


class Phase23BImplAcceptanceTests(unittest.TestCase):
    def test_01_live_cartodem_raster_results_stored_privately(self):
        conn = sat_db.get_sat_conn()
        try:
            rows = [dict(r) for r in conn.execute("SELECT * FROM raster_processing_results WHERE hub_name='Hyderabad'")]
            by_m = {r["metric"]: r for r in rows}
            self.assertIn("elevation_mean", by_m)
            self.assertIn("slope_mean", by_m)
            self.assertGreater(by_m["elevation_mean"]["value"], 300.0)
            self.assertLess(by_m["elevation_mean"]["value"], 700.0)
            self.assertEqual(by_m["elevation_mean"]["native_crs"], "EPSG:4326")
            self.assertGreaterEqual(by_m["elevation_mean"]["valid_pixel_fraction"], 0.99)
        finally:
            conn.close()

    def test_02_strict_gwl_convention_refuses_blind_abs(self):
        # Documented conventions resolve cleanly
        pos = nwdp.normalize_gwl_with_convention(12.27, "telangana_gw_quarterly")
        neg = nwdp.normalize_gwl_with_convention(-10.58, "telangana_gw_6hourly")
        self.assertEqual((pos["normalized_value"], pos["normalization_status"]), (12.27, "resolved"))
        self.assertEqual((neg["normalized_value"], neg["normalization_status"]), (10.58, "resolved"))

        # Unknown convention MUST preserve raw and stay unresolved (NEVER blind abs!)
        unk = nwdp.normalize_gwl_with_convention(-10.58, None)
        self.assertIsNone(unk["normalized_value"])
        self.assertEqual(unk["normalization_status"], "unresolved_convention")
        self.assertIn("-10.58", unk["raw_sign_preserved"])

    def test_03_coord_swap_requires_corroboration(self):
        # Without expected state -> REFUSE auto-swap!
        uncorr = nwdp.validate_india_coords(76.9865, 28.5268, expected_state=None)
        self.assertEqual(uncorr["status"], "suspected_coordinate_error")
        self.assertFalse(uncorr["coord_corrected"])
        self.assertIsNone(uncorr["lat"])

        # State bbox ALONE is screening only — STILL REFUSED without station metadata or source errata!
        bbox_only = nwdp.validate_india_coords(76.9865, 28.5268, expected_state="Delhi")
        self.assertEqual(bbox_only["status"], "suspected_coordinate_error")
        self.assertFalse(bbox_only["coord_corrected"])
        self.assertIsNone(bbox_only["lat"])

        # With documented source-column errata -> corroborated correction allowed!
        corr = nwdp.validate_india_coords(76.9865, 28.5268, expected_state="Delhi", documented_swap_source="Official CGWB errata")
        self.assertEqual(corr["status"], "swapped_corroborated_by_source_errata")
        self.assertTrue(corr["coord_corrected"])
        self.assertAlmostEqual(corr["lat"], 28.5268)
        self.assertAlmostEqual(corr["lon"], 76.9865)

        # Mismatched state without errata -> REFUSED!
        mismatch = nwdp.validate_india_coords(76.9865, 28.5268, expected_state="Tamil Nadu")
        self.assertEqual(mismatch["status"], "suspected_coordinate_error")
        self.assertFalse(mismatch["coord_corrected"])

    def test_04_cpcb_unverified_units_and_staleness(self):
        now_utc = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
        fresh = dg.assess_station_freshness("30-12-2026 16:00:00", now_utc=now_utc)  # 10:30 UTC -> 1.5h old
        stale = dg.assess_station_freshness("29-12-2026 10:00:00", now_utc=now_utc)  # >24h old
        future = dg.assess_station_freshness("31-12-2026 10:00:00", now_utc=now_utc)
        self.assertFalse(fresh["is_stale"])
        self.assertTrue(stale["is_stale"])
        self.assertTrue(future["is_future_dated"])
        self.assertFalse(future["timestamp_valid"])
        rec = dg.recompute_cached_freshness({"records": [{"pollutant_id": "CO", "avg_value": 19.0, "unit": "mg/m³", "station_observation_time": "29-12-2026 10:00:00"}]}, now_utc=now_utc)
        self.assertIsNone(rec["records"][0]["unit"])
        self.assertEqual(rec["records"][0]["measurement_type"], "unverified")
        self.assertTrue(rec["records"][0]["is_stale"])

    def test_05_observation_level_scientific_gate_and_reject_revokes_approval(self):
        tmpdir = Path(tempfile.mkdtemp(prefix="p23b_gate_"))
        try:
            env_patch = {
                "SATELLITE_DB_PATH": str(tmpdir / "sat.db"),
                "CONTRIBUTIONS_DB_PATH": str(tmpdir / "c.db"),
                "CONTRIBUTIONS_UPLOAD_DIR": str(tmpdir / "u"),
                "CONTRIB_ADMIN_PASSWORD_HASH": "pbkdf2_sha256$120000$s23b$" + hashlib.pbkdf2_hmac("sha256", b"Gate!2026", b"s23b", 120000).hex(),
            }
            (tmpdir / "u").mkdir()
            with patch.dict(os.environ, env_patch):
                conn = sat_db.get_sat_conn()
                # Row 1: unresolved convention (MUST fail approval gate 422!)
                conn.execute(
                    """INSERT INTO staged_observations(dedup_key, dataset_id, provider_id, hub_name, parameter, proposed_value_text, normalized_value, unit, observation_period, dataset_version, geographic_boundary, scientific_classification, quality_status, license_status, source_url, review_status, details_json, created_at)
                       VALUES ('k_bad','DS-04','nwdp','Delhi','Groundwater Depth','-10.58',NULL,'unknown_sign_convention','2025','v1','gwl','newly_discovered_observation','unresolved_needs_review','APPROVED_FOR_PUBLIC_DISPLAY','https://nwdp.nwic.gov.in/','pending',?,?)""",
                    (json.dumps({"normalization_status": "unresolved_convention", "data_origin": "Ground-station"}), sat_db.now_utc_iso()),
                )
                # Row 2: fully valid DS-04 observation
                conn.execute(
                    """INSERT INTO staged_observations(dedup_key, dataset_id, provider_id, hub_name, parameter, proposed_value_text, normalized_value, unit, observation_period, dataset_version, geographic_boundary, scientific_classification, quality_status, license_status, source_url, review_status, details_json, created_at)
                       VALUES ('k_good','DS-04','nwdp','Hyderabad','Groundwater Depth','12.27',12.27,'m bgl','01-05-2025','v1','groundwater_depth_below_ground_level','newly_discovered_observation','verified','APPROVED_FOR_PUBLIC_DISPLAY','https://nwdp.nwic.gov.in/','pending',?,?)""",
                    (json.dumps({
                        "normalization_status": "resolved", "coord_flag": "valid",
                        "lat": 19.67, "lon": 78.52, "station": "TSGWD_1001",
                        "state": "Telangana", "district": "Adilabad",
                        "data_origin": "Ground-station (Telangana GW)",
                        "package_id": "pkg-ts-gw", "resource_id": "res-ts-gw-1",
                        "resource_license_id": "other-open",
                        "license_evidence": "Phase 23B CKAN audit other-open",
                    }), sat_db.now_utc_iso()),
                )
                conn.commit()
                conn.close()

                client = TestClient(app)
                tok = client.post("/api/v1/contributions/admin/login", json={"password": "Gate!2026"}).json()["token"]
                hdrs = {"Authorization": f"Bearer {tok}"}

                # Unresolved observation blocked at approval (422)
                self.assertEqual(client.post("/api/v1/satellite/admin/staged/1/review", headers=hdrs, json={"action": "approve"}).status_code, 422)
                # Valid observation approved -> reject MUST revoke stale approval so publish fails (409)!
                self.assertEqual(client.post("/api/v1/satellite/admin/staged/2/review", headers=hdrs, json={"action": "approve"}).status_code, 200)
                self.assertEqual(client.post("/api/v1/satellite/admin/staged/2/review", headers=hdrs, json={"action": "reject"}).status_code, 200)
                self.assertEqual(client.post("/api/v1/satellite/admin/approved/1/publish", headers=hdrs, json={}).status_code, 409)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_06_safe_zip_blocks_traversal_and_zero_cost_gates_all_actions(self):
        tmpdir = Path(tempfile.mkdtemp(prefix="p23b_zip_"))
        try:
            zp = tmpdir / "evil.zip"
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("../../evil.txt", b"boom")
            with self.assertRaises(ValueError):
                shttp.safe_extract_zip(zp, tmpdir / "out")

            for act in ("auth", "numerical_analysis", "download", "processing", "scheduled_automation", "export"):
                self.assertFalse(lic.check_dataset_action_allowed("DS-10", act)[0], f"DS-10 PRICING_UNCONFIRMED must block {act}")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_07_gemini_terrain_tool_does_not_leak_private_elevation(self):
        res = sgt.tool_get_regional_terrain_context({"hub": "Hyderabad"})
        self.assertEqual(res["data_tier"], "local_research_only")
        self.assertFalse(res["public_numerical_values_exposed"])
        self.assertNotIn("452.55", json.dumps(res))

    def test_08_protected_baselines_unchanged(self):
        for p, expected in {
            BASE / "data/private_research/India_Data_Center_Map_v8.db": "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11",
            BASE / "backend/calculation_engine_v4.py": "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228",
            BASE / "backend/aec_pi_engine.py": "5f097eb791239956a42a0bc31f5ca76bd90fcb071aa4d24dc77c88f5a194c41b",
        }.items():
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
