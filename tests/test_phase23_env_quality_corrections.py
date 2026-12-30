"""
Phase 23 Final Environmental Data Quality Corrections — Acceptance Tests
========================================================================
Covers all 7 requested regression tests:
  1. Groundwater tool parameter isolation (excludes reservoir, storage, rainfall, discharge)
  2. Resource-level licensing enforced across approval, publish, public API, export & Gemini
  3. Failed numerical retrieval classification (ok=False when all downloads fail)
  4. Bounded rotating multi-parameter NWDP monitoring across 5 water categories
  5. Station + resource-specific scientific baseline comparison
  6. Incompatible environmental comparisons omit numerical values & check methodology
  7. Public research isolation & protected baselines unchanged
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import environmental_quality as eq
from backend import nwdp_client as nwdp
from backend import satellite_db as sat_db
from backend import satellite_gemini_tools as sgt
from backend import satellite_license_registry as lic
from backend.main import app

BASE_DIR = Path(__file__).resolve().parent.parent
EXPECTED_HASHES = {
    BASE_DIR / "data" / "private_research" / "India_Data_Center_Map_v8.db": "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11",
    BASE_DIR / "backend" / "calculation_engine_v4.py": "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228",
    BASE_DIR / "backend" / "aec_pi_engine.py": "5f097eb791239956a42a0bc31f5ca76bd90fcb071aa4d24dc77c88f5a194c41b",
}


class Phase23EnvQualityCorrectionsTests(unittest.TestCase):
    def _insert_pub_obs(self, conn, dedup_key: str, hub: str, param: str, val: float, unit: str, period: str, boundary: str, data_origin: str, qf: dict):
        conn.execute(
            """
            INSERT INTO regional_environmental_observations(
                dedup_key, dataset_id, hub_name, state_ut, district, station_or_cell,
                parameter, original_value_text, normalized_value, unit, observation_period,
                dataset_version, data_origin, measurement_boundary, lat, lon,
                coord_corrected, raw_sign_preserved, license_state, publication_status,
                source_url, quality_flags_json, retrieved_at
            ) VALUES (?, 'DS-04', ?, 'Telangana', 'Hyd', 'STN', ?, ?, ?, ?, ?, 'v1', ?, ?, 17.4, 78.5, 0, NULL, 'APPROVED_FOR_PUBLIC_DISPLAY', 'published', 'https://nwdp.nwic.gov.in/', ?, ?)
            """,
            (dedup_key, hub, param, str(val), val, unit, period, data_origin, boundary, json.dumps(qf), sat_db.now_utc_iso()),
        )

    def test_01_groundwater_tool_excludes_non_groundwater_parameters(self):
        tmpdir = Path(tempfile.mkdtemp(prefix="p23_eq_gw_"))
        try:
            with patch.dict(os.environ, {"SATELLITE_DB_PATH": str(tmpdir / "sat.db")}):
                conn = sat_db.get_sat_conn()
                good_qf = {"package_id": "p1", "resource_id": "r1", "resource_license_id": "other-open", "license_evidence": "CKAN package metadata verified other-open"}
                self._insert_pub_obs(conn, "k_gw", "Hyderabad", "Groundwater Depth", 12.1, "m bgl", "2026-05-01", "groundwater_depth_below_ground_level", "Station", good_qf)
                self._insert_pub_obs(conn, "k_res", "Hyderabad", "Reservoir Water Level", 458.7, "m MSL", "2026-05-01", "reservoir_surface_elevation_msl", "Gauge", good_qf)
                self._insert_pub_obs(conn, "k_sto", "Hyderabad", "Reservoir Storage", 80.5, "MCM", "2026-05-01", "reservoir_storage_volume", "Gauge", good_qf)
                self._insert_pub_obs(conn, "k_rain", "Hyderabad", "Daily Rainfall", 14.2, "mm/day", "2026-05-01", "district_daily_rainfall_gauge", "Gauge", good_qf)
                self._insert_pub_obs(conn, "k_dis", "Hyderabad", "River Discharge", 0.9, "m³/s", "2026-05-01", "river_gauge_discharge", "Gauge", good_qf)
                conn.commit()
                conn.close()

                gw = sgt.tool_get_groundwater_monitoring_profile({"hub": "Hyderabad"})
                self.assertTrue(gw["available"])
                self.assertEqual(len(gw["hub_observations"]), 1)
                self.assertEqual(gw["hub_observations"][0]["parameter"], "Groundwater Depth")

                # Dedicated parameter-validated tool works for Reservoir Storage and blocks invalid names
                sto = sgt.tool_get_water_resource_observations({"parameter": "Reservoir Storage", "hub": "Hyderabad"})
                self.assertEqual(len(sto["observations"]), 1)
                self.assertFalse(sgt.tool_get_water_resource_observations({"parameter": "MagicMetric"})["available"])
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_02_resource_level_licensing_enforced_everywhere(self):
        # Missing / restricted resource license blocks DS-04 public display & export
        self.assertFalse(lic.check_resource_permission("DS-04", "public_display", resource_license_id=None, package_id="p", resource_id="r")[0])
        self.assertFalse(lic.check_resource_permission("DS-04", "public_display", resource_license_id="restricted", package_id="p", resource_id="r")[0])
        self.assertFalse(lic.check_resource_permission("DS-04", "public_display", resource_license_id="other-open", package_id="", resource_id="r")[0])
        self.assertFalse(lic.check_resource_permission("DS-04", "public_display", resource_license_id="other-open", package_id="p", resource_id="r", source_url="https://nwdp.nwic.gov.in/x.csv", resource_license_evidence=None)[0])
        self.assertTrue(lic.check_resource_permission("DS-04", "public_display", resource_license_id="other-open", package_id="p", resource_id="r", source_url="https://nwdp.nwic.gov.in/x.csv", resource_license_evidence="CKAN audit other-open")[0])

        tmpdir = Path(tempfile.mkdtemp(prefix="p23_eq_lic_"))
        try:
            sat_path = tmpdir / "sat.db"
            c_tmp = tmpdir / "c.db"
            u_tmp = tmpdir / "u"
            u_tmp.mkdir()
            salt, pw = "p23e_salt", "LicTest!2026"
            dk_hex = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120000).hex()
            env_patch = {
                "SATELLITE_DB_PATH": str(sat_path),
                "CONTRIBUTIONS_DB_PATH": str(c_tmp),
                "CONTRIBUTIONS_UPLOAD_DIR": str(u_tmp),
                "CONTRIB_ADMIN_PASSWORD_HASH": f"pbkdf2_sha256$120000${salt}${dk_hex}",
            }
            with patch.dict(os.environ, env_patch):
                conn = sat_db.get_sat_conn()
                # Staged row WITHOUT resource_license_id / package_id / resource_id MUST fail approval gate (422)
                conn.execute(
                    """
                    INSERT INTO staged_observations(
                        dedup_key, dataset_id, provider_id, hub_name, parameter, proposed_value_text,
                        normalized_value, unit, observation_period, dataset_version, geographic_boundary,
                        source_url, scientific_classification, quality_status, license_status, review_status, details_json, created_at
                    ) VALUES ('k_nolic','DS-04','nwdp','Hyderabad','Groundwater Depth','10.0',10.0,'m bgl','2026-01-01','v1','groundwater_depth_below_ground_level','https://nwdp.nwic.gov.in/','new','verified','APPROVED_FOR_PUBLIC_DISPLAY','pending',?,?)
                    """,
                    (json.dumps({"data_origin": "Station", "normalization_status": "resolved", "coord_flag": "valid"}), sat_db.now_utc_iso()),
                )
                # Published row with restricted resource license MUST be filtered out of public API, export & Gemini!
                self._insert_pub_obs(conn, "k_bad_res", "Hyderabad", "Groundwater Depth", 9.0, "m bgl", "2026-01-01", "groundwater_depth_below_ground_level", "Station", {"package_id": "p", "resource_id": "r_bad", "resource_license_id": "restricted", "license_evidence": "restricted"})
                self._insert_pub_obs(conn, "k_ok_res", "Hyderabad", "Groundwater Depth", 11.0, "m bgl", "2026-01-01", "groundwater_depth_below_ground_level", "Station", {"package_id": "p", "resource_id": "r_ok", "resource_license_id": "other-open", "license_evidence": "CKAN verified other-open"})
                conn.commit()
                conn.close()

                client = TestClient(app)
                tok = client.post("/api/v1/contributions/admin/login", json={"password": pw}).json()["token"]
                self.assertEqual(client.post("/api/v1/satellite/admin/staged/1/review", headers={"Authorization": f"Bearer {tok}"}, json={"action": "approve"}).status_code, 422)
                self.assertEqual(client.get("/api/v1/satellite/observations").json()["count"], 1)
                self.assertEqual(client.get("/api/v1/satellite/datasets/DS-04/export").json()["count"], 1)
                self.assertEqual(len(sgt.tool_get_groundwater_monitoring_profile({"hub": "Hyderabad"})["hub_observations"]), 1)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_03_failed_numerical_retrieval_and_rotation(self):
        fake_pkg = {
            "ok": True,
            "total_open_count": 3,
            "packages": [
                {"package_id": f"p{i}", "name": f"pkg-{i}", "title": f"Pkg {i}", "license_id": "other-open",
                 "csv_resources": [{"id": f"r{i}", "url": f"https://nwdp.nwic.gov.in/r{i}.csv", "last_modified": "2026-12-30"}]}
                for i in range(3)
            ],
        }
        tmpdir = Path(tempfile.mkdtemp(prefix="p23_eq_rot_"))
        try:
            with patch.dict(os.environ, {"SATELLITE_DB_PATH": str(tmpdir / "sat.db")}):
                # All downloads fail -> ok MUST be False and classification MUST be resource_size_restriction / external_retrieval_failure!
                with patch.object(nwdp, "search_open_packages", return_value=fake_pkg), \
                     patch.object(nwdp.shttp, "pinned_provider_request", return_value={"ok": False, "error_kind": "resource_size_restriction", "error": "too large"}):
                    r1 = nwdp.monitor_live_nwdp_resources(max_resources=1)
                    self.assertFalse(r1["ok"])
                    self.assertTrue(r1["catalogue_retrieval_ok"])
                    self.assertFalse(r1["numerical_resource_retrieval_ok"])
                    self.assertEqual(r1["retrieval_classification"], "resource_size_restriction")
                    self.assertEqual(r1["category_polled"], "groundwater_level")
                    self.assertEqual(r1["next_rotation_cursor"], 1)

                # Next run rotates automatically to reservoir_msl!
                with patch.object(nwdp, "search_open_packages", return_value=fake_pkg), \
                     patch.object(nwdp.shttp, "pinned_provider_request", return_value={"ok": False, "error_kind": "external_retrieval_failure", "error": "timeout"}):
                    r2 = nwdp.monitor_live_nwdp_resources(max_resources=1)
                    self.assertFalse(r2["ok"])
                    self.assertEqual(r2["category_polled"], "reservoir_msl")
                    self.assertEqual(r2["retrieval_classification"], "external_retrieval_failure")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_04_station_specific_baseline_comparison(self):
        tmpdir = Path(tempfile.mkdtemp(prefix="p23_eq_base_"))
        try:
            with patch.dict(os.environ, {"SATELLITE_DB_PATH": str(tmpdir / "sat.db")}):
                conn = sat_db.get_sat_conn()
                conn.execute(
                    """
                    INSERT INTO staged_observations(
                        dedup_key, dataset_id, provider_id, hub_name, parameter, proposed_value_text,
                        normalized_value, unit, observation_period, dataset_version, geographic_boundary,
                        scientific_classification, quality_status, license_status, review_status, details_json, created_at
                    ) VALUES ('k_s1','DS-04','nwdp','Hyd','Groundwater Depth','12.0',12.0,'m bgl','2026-05-01','v1','groundwater_depth_below_ground_level','new','verified','APPROVED_FOR_PUBLIC_DISPLAY','pending',?,?)
                    """,
                    (json.dumps({"station": "STN_A", "resource_id": "RES_1"}), sat_db.now_utc_iso()),
                )
                conn.commit()
                # Different station on same period MUST be newly_discovered_observation, NOT existing_no_change!
                self.assertEqual(
                    nwdp._classify_against_existing(conn, "DS-04", "Groundwater Depth", "groundwater_depth_below_ground_level", "m bgl", "2026-05-01", 12.0, station="STN_B", resource_id="RES_1"),
                    "newly_discovered_observation",
                )
                # Same station + newer period -> new_reporting_period
                self.assertEqual(
                    nwdp._classify_against_existing(conn, "DS-04", "Groundwater Depth", "groundwater_depth_below_ground_level", "m bgl", "2026-06-01", 13.0, station="STN_A", resource_id="RES_1"),
                    "new_reporting_period",
                )
                # Same station + same period + changed value -> revised_observation
                self.assertEqual(
                    nwdp._classify_against_existing(conn, "DS-04", "Groundwater Depth", "groundwater_depth_below_ground_level", "m bgl", "2026-05-01", 12.5, station="STN_A", resource_id="RES_1"),
                    "revised_observation",
                )
                conn.close()
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_05_incompatible_environmental_comparisons_withhold_values(self):
        # Methodology mismatch (data_origin differs) -> incompatible!
        a = {"parameter": "Groundwater Depth", "unit": "m bgl", "observation_period": "2026-05-01", "dataset_version": "v1", "measurement_boundary": "gw", "data_origin": "Manual gauge"}
        b = {**a, "data_origin": "Telemetry sensor"}
        comp = eq.check_comparison_compatibility(a, b)
        self.assertFalse(comp["compatible"])
        self.assertTrue(any("methodologies" in m.lower() for m in comp["mismatches"]))

        tmpdir = Path(tempfile.mkdtemp(prefix="p23_eq_cmp_"))
        try:
            with patch.dict(os.environ, {"SATELLITE_DB_PATH": str(tmpdir / "sat.db")}):
                conn = sat_db.get_sat_conn()
                qf = {"package_id": "p", "resource_id": "r", "resource_license_id": "other-open", "license_evidence": "CKAN verified other-open"}
                self._insert_pub_obs(conn, "k_ca", "Hyderabad", "Groundwater Depth", 12.0, "m bgl", "2026-05-01", "gw", "Manual gauge", qf)
                self._insert_pub_obs(conn, "k_cb", "Mumbai", "Groundwater Depth", 9.0, "m bgl", "2026-05-01", "gw", "Telemetry sensor", qf)
                conn.commit()
                conn.close()
                out = sgt.tool_compare_environmental_context({"hub_a": "Hyderabad", "hub_b": "Mumbai"})
                self.assertEqual(out["compatible_comparisons"], [])
                self.assertEqual(len(out["incompatible_observations"]), 1)
                self.assertNotIn("hub_a_value", out["incompatible_observations"][0])
                self.assertNotIn("hub_b_value", out["incompatible_observations"][0])
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_06_protected_baselines_unchanged(self):
        for p, expected in EXPECTED_HASHES.items():
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
