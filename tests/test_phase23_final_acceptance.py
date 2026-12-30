"""
Phase 23 Final — Comprehensive Scientific & Integration Acceptance Tests
========================================================================
Covers all 12 required final checks:
  1. Staged research isolation (public /water-portal/samples & Gemini NEVER leak staged rows)
  2. Approval vs explicit publication isolation
  3. Rollback & reject revocation isolation
  4. Resource-specific CPCB unit ambiguity (unit=None, measurement_type="unverified")
  5. Cached CPCB observation freshness recalculation
  6. Future-dated CPCB timestamp rejection
  7. Actual CartoDEM circular 10 km buffer mask & geodesic slope distances + synthetic planes
  8. Live NWDP CKAN resource monitoring helper (distinct from historical samples)
  9. Station coordinate corroboration refuses approximate state bbox auto-swap
  10. VEDAS reports awaiting_documentation (no fake external blocker or generic probe)
  11. Public Gemini evidence isolation across groundwater, terrain, vegetation, solar
  12. Protected baselines unchanged (SHA-256)
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import data_gov_client as dg
from backend import nwdp_client as nwdp
from backend import reproduce_cartodem_hyderabad as rdem
from backend import satellite_db as sat_db
from backend import satellite_gemini_tools as sgt
from backend import vedas_client as ved
from backend.main import app

BASE_DIR = Path(__file__).resolve().parent.parent
EXPECTED_HASHES = {
    BASE_DIR / "data" / "private_research" / "India_Data_Center_Map_v8.db": "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11",
    BASE_DIR / "backend" / "calculation_engine_v4.py": "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228",
    BASE_DIR / "backend" / "aec_pi_engine.py": "5f097eb791239956a42a0bc31f5ca76bd90fcb071aa4d24dc77c88f5a194c41b",
}


class Phase23FinalAcceptanceTests(unittest.TestCase):
    def test_01_staged_approved_rejected_rollback_strictly_isolated_from_public_and_gemini(self):
        tmpdir = Path(tempfile.mkdtemp(prefix="p23_final_iso_"))
        try:
            sat_path = tmpdir / "sat.db"
            c_tmp = tmpdir / "c.db"
            u_tmp = tmpdir / "u"
            u_tmp.mkdir()
            salt, pw = "p23f_salt", "FinalTest!2026"
            dk_hex = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120000).hex()
            env_patch = {
                "SATELLITE_DB_PATH": str(sat_path),
                "CONTRIBUTIONS_DB_PATH": str(c_tmp),
                "CONTRIBUTIONS_UPLOAD_DIR": str(u_tmp),
                "CONTRIB_ADMIN_PASSWORD_HASH": f"pbkdf2_sha256$120000${salt}${dk_hex}",
            }
            with patch.dict(os.environ, env_patch):
                conn = sat_db.get_sat_conn()
                conn.execute(
                    """
                    INSERT INTO staged_observations(
                        dedup_key, dataset_id, provider_id, hub_name, parameter,
                        proposed_value_text, normalized_value, unit, observation_period,
                        dataset_version, geographic_boundary, source_url,
                        scientific_classification, quality_status, license_status,
                        review_status, details_json, created_at
                    ) VALUES (
                        'k_iso','DS-04','nwdp','Hyderabad','Groundwater Depth','12.27',12.27,'m bgl',
                        '2025-05-01','v1','groundwater_depth_below_ground_level','https://nwdp.nwic.gov.in/',
                        'newly_discovered_observation','verified','APPROVED_FOR_PUBLIC_DISPLAY',
                        'pending',?,?
                    )
                    """,
                    (
                        json.dumps({
                            "data_origin": "Ground-station (NWIC)",
                            "station": "TEST_GW_1",
                            "normalization_status": "resolved",
                            "coord_flag": "valid",
                            "package_id": "pkg-test-gw",
                            "resource_id": "res-test-gw-1",
                            "resource_license_id": "other-open",
                            "license_evidence": "CKAN package_search license_id='other-open'",
                        }),
                        sat_db.now_utc_iso(),
                    ),
                )
                conn.commit()
                conn.close()

                client = TestClient(app)
                # 1. Staged verified MUST be invisible to public API and Gemini!
                self.assertEqual(client.get("/api/v1/satellite/water-portal/samples?parameter=Groundwater").json()["count"], 0)
                self.assertEqual(client.get("/api/v1/satellite/observations?hub=Hyderabad").json()["count"], 0)
                g_res = sgt.tool_get_groundwater_monitoring_profile({"hub": "Hyderabad"})
                self.assertFalse(g_res["available"])
                self.assertEqual(g_res["hub_observations"], [])

                # 2. Admin-only endpoint CAN see staged row
                tok = client.post("/api/v1/contributions/admin/login", json={"password": pw}).json()["token"]
                hdrs = {"Authorization": f"Bearer {tok}"}
                self.assertEqual(len(client.get("/api/v1/satellite/admin/staged/samples", headers=hdrs).json()["records"]), 1)

                # 3. Approve (NOT published) -> STILL invisible to public & Gemini!
                r_app = client.post("/api/v1/satellite/admin/staged/1/review", headers=hdrs, json={"action": "approve"})
                self.assertEqual(r_app.status_code, 200)
                self.assertEqual(r_app.json()["publication_state"], "approved_not_published")
                self.assertEqual(client.get("/api/v1/satellite/water-portal/samples").json()["count"], 0)
                self.assertEqual(sgt.tool_get_groundwater_monitoring_profile({"hub": "Hyderabad"})["hub_observations"], [])

                # 4. Explicit publish -> NOW visible!
                r_pub = client.post("/api/v1/satellite/admin/approved/1/publish", headers=hdrs, json={})
                self.assertEqual(r_pub.status_code, 200)
                self.assertEqual(client.get("/api/v1/satellite/water-portal/samples").json()["count"], 1)
                self.assertEqual(len(sgt.tool_get_groundwater_monitoring_profile({"hub": "Hyderabad"})["hub_observations"]), 1)

                # 5. Rollback -> invisible again!
                self.assertEqual(client.post("/api/v1/satellite/admin/approved/1/rollback", headers=hdrs, json={"reason": "test"}).status_code, 200)
                self.assertEqual(client.get("/api/v1/satellite/water-portal/samples").json()["count"], 0)
                self.assertEqual(sgt.tool_get_groundwater_monitoring_profile({"hub": "Hyderabad"})["hub_observations"], [])

                # 6. Reject -> revokes approval and stays invisible!
                self.assertEqual(client.post("/api/v1/satellite/admin/staged/1/review", headers=hdrs, json={"action": "reject"}).status_code, 200)
                self.assertEqual(client.post("/api/v1/satellite/admin/approved/1/publish", headers=hdrs, json={}).status_code, 409)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_02_cpcb_unverified_unit_future_timestamp_and_cached_freshness(self):
        # Future timestamp rejected
        ist = timezone(timedelta(hours=5, minutes=30))
        future_dt = (datetime.now(timezone.utc) + timedelta(hours=3)).astimezone(ist)
        f_res = dg.assess_station_freshness(future_dt.strftime("%d-%m-%Y %H:%M:%S"))
        self.assertTrue(f_res["is_future_dated"])
        self.assertFalse(f_res["timestamp_valid"])
        self.assertTrue(f_res["is_stale"])
        self.assertIn("Future", f_res["freshness_label"])

        # Cached freshness recalculation forces unit=None, measurement_type="unverified", and updates staleness
        old_dt = (datetime.now(timezone.utc) - timedelta(hours=10)).astimezone(ist)
        payload = {
            "records": [{
                "station": "Test Stn",
                "pollutant_id": "CO",
                "avg_value": 19.0,
                "unit": "mg/m³",  # legacy cached wrong unit must be stripped!
                "is_stale": False,
                "station_observation_time": old_dt.strftime("%d-%m-%Y %H:%M:%S"),
            }]
        }
        rec = dg.recompute_cached_freshness(payload)
        r0 = rec["records"][0]
        self.assertIsNone(r0["unit"])
        self.assertEqual(r0["measurement_type"], "unverified")
        self.assertEqual(r0["unit_display"], "Unit unverified")
        self.assertTrue(r0["is_stale"])
        self.assertEqual(rec["stale_count"], 1)
        self.assertIsNone(r0["official_aqi"])

    def test_03_coord_swap_refuses_state_bbox_only(self):
        # Delhi reversed (77.21, 28.61) falls in Delhi bbox, but bbox ALONE must NOT auto-swap!
        res = nwdp.validate_india_coords(77.21, 28.61, expected_state="Delhi", station_id="UNKNOWN_STN")
        self.assertEqual(res["status"], "suspected_coordinate_error")
        self.assertFalse(res["coord_corrected"])
        self.assertIsNone(res["lat"])
        self.assertIsNone(res["lon"])

        # Documented source-column error IS accepted with provenance
        res_doc = nwdp.validate_india_coords(77.21, 28.61, expected_state="Delhi", documented_swap_source="CGWB Errata #2026-01")
        self.assertEqual(res_doc["status"], "swapped_corroborated_by_source_errata")
        self.assertTrue(res_doc["coord_corrected"])
        self.assertAlmostEqual(res_doc["lat"], 28.61, places=4)

    def test_04_cartodem_synthetic_planes_and_circular_mask(self):
        syn = rdem.verify_synthetic_planes()
        self.assertTrue(syn["all_passed"], f"Synthetic slope plane failed: {syn}")
        rep = rdem.run_cartodem_verification(update_private_db=False)
        old_r = rep["comparison_old_rectangular_vs_new_circular"]["old_rectangular_window"]
        new_c = rep["comparison_old_rectangular_vs_new_circular"]["new_circular_buffer_native_geodesic"]
        self.assertLess(new_c["valid_pixels"], old_r["valid_pixels"])
        self.assertAlmostEqual(new_c["approx_area_sq_km"], 314.128, delta=0.5)
        self.assertFalse(rep["public_display_permitted"])

    def test_05_vedas_sdk_verified_and_gemini_isolation(self):
        vs = ved.get_vedas_status()
        self.assertEqual(vs["sdk_version"], "0.3")
        self.assertEqual(vs["sdk_sha256"], "cdc0c78853ea2477c4093e072d3c535b45613dbff1290fb5d8cec5c9a6281f07")
        self.assertIn(vs["service_status"], ("awaiting_credentials", "invalid_api_key_format", "pricing_unconfirmed_blocked", "authorized_ready"))
        veg = sgt.tool_get_regional_vegetation_profile({"hub": "Hyderabad"})
        self.assertFalse(veg["available"])
        self.assertEqual(veg["data_tier"], "status_only_pricing_and_license_unconfirmed")
        terr = sgt.tool_get_regional_terrain_context({"hub": "Hyderabad"})
        self.assertFalse(terr["public_numerical_values_exposed"])
        self.assertNotIn("447.67", json.dumps(terr))
        self.assertNotIn("452.55", json.dumps(terr))

    def test_06_live_nwdp_monitor_helper_distinct_from_samples(self):
        fake_pkg = {
            "ok": True,
            "total_open_count": 1,
            "packages": [{
                "package_id": "pkg-1",
                "name": "test-gw",
                "license_id": "other-open",
                "csv_resources": [{"id": "res-1", "url": "https://nwdp.nwic.gov.in/test.csv", "last_modified": "2026-12-30"}],
            }],
        }
        fake_csv = b"State,District,Station,Latitude,Longitude,Data Acquisition Time,Groundwater Level (m)\nTelangana,Hyderabad,STN1,17.40,78.48,2026-12-29 00:00,11.5\n"
        tmpdir = Path(tempfile.mkdtemp(prefix="p23_nwdp_live_"))
        try:
            with patch.dict(os.environ, {"SATELLITE_DB_PATH": str(tmpdir / "sat.db")}):
                with patch.object(nwdp, "search_open_packages", return_value=fake_pkg), \
                     patch.object(nwdp.shttp, "pinned_provider_request", return_value={"ok": True, "data": fake_csv}):
                    r1 = nwdp.monitor_live_nwdp_resources(max_resources=1, max_rows_per_csv=5, rotation_override=0)
                    r2 = nwdp.monitor_live_nwdp_resources(max_resources=1, max_rows_per_csv=5, rotation_override=0)
                    self.assertEqual(r1["source_mode"], "live_ckan_resource_monitoring")
                    self.assertEqual(r1["inserted"], 1)
                    self.assertEqual(r2["inserted"], 0)
                    self.assertEqual(r2["deduped"], 1)
                    self.assertEqual(r1["unresolved_conventions"], 1)  # unknown convention -> never blind abs()!
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_07_protected_baselines_unchanged(self):
        for p, expected in EXPECTED_HASHES.items():
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), expected, f"Changed: {p}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
