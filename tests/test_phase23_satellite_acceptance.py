"""
Phase 23 — DHARA Satellite & Environmental Intelligence Acceptance Tests
Covers security, ₹0.00 free-only policy, licensing gates, token reuse/expiry,
HTTP 402/429 handling, scientific NDVI/NDMI/DEM/buffer math, NWDP BOM/swap/sign ETL,
CPCB 'NA' coercion, isolated DB publication/rollback, Gemini tools, and baseline SHA-256.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from backend import bhoonidhi_client as bh
from backend import data_gov_client as dg
from backend import environmental_quality as eq
from backend import gemini_chat_router as gcr
from backend import mosdac_client as mos
from backend import nwdp_client as nwdp
from backend import satellite_db as sat_db
from backend import satellite_license_registry as lic
from backend import satellite_processing as sp
from backend.main import app

BASE = Path(__file__).resolve().parent.parent
EXPECTED_HASHES = {
    BASE / "data/private_research/India_Data_Center_Map_v8.db": "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11",
    BASE / "backend/calculation_engine_v4.py": "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228",
    BASE / "backend/aec_pi_engine.py": "5f097eb791239956a42a0bc31f5ca76bd90fcb071aa4d24dc77c88f5a194c41b",
}


class Phase23SatelliteAcceptanceTests(unittest.TestCase):
    def test_01_zero_cost_policy_and_licensing_gates_enforced(self):
        self.assertTrue(lic.is_free_only_enforced())
        self.assertEqual(lic.get_cost_policy_summary()["permitted_additional_expenditure_inr"], 0.0)
        # Bhuvan WMS & Flood Hazard & IMD GeoServer MUST be blocked for public display/proxy/export
        for blocked_ds in ("DS-01", "DS-02", "DS-03", "DS-06"):
            self.assertFalse(lic.check_dataset_action_allowed(blocked_ds, "public_display")[0])
            self.assertFalse(lic.check_dataset_action_allowed(blocked_ds, "proxy")[0])
            self.assertFalse(lic.check_dataset_action_allowed(blocked_ds, "export")[0])
        # IMD Pune rainfall: numerical local research OK, raw public export BLOCKED
        self.assertTrue(lic.check_dataset_action_allowed("DS-05", "numerical_analysis")[0])
        self.assertFalse(lic.check_dataset_action_allowed("DS-05", "export")[0])
        # CPCB GODL-India & NWDP other-open permitted for public display
        self.assertTrue(lic.check_dataset_action_allowed("DS-07", "public_display")[0])
        self.assertTrue(lic.check_dataset_action_allowed("DS-04", "public_display")[0])
        # Backend export route blocks restricted dataset with HTTP 403
        client = TestClient(app)
        self.assertEqual(client.get("/api/v1/satellite/datasets/DS-05/export").status_code, 403)
        self.assertEqual(client.get("/api/v1/satellite/datasets/DS-08/export").status_code, 403)

    def test_02_bhoonidhi_token_reuse_redaction_paid_block_and_online_gate(self):
        with patch.dict(os.environ, {"BHOONIDHI_USER_ID": "test_u", "BHOONIDHI_PASSWORD": "super_secret_pw_123"}):
            bh._token_state.update({"access_token": "tok_xyz_999", "refresh_token": "ref_abc", "expires_at": time.monotonic() + 600})
            self.assertEqual(bh._redact("err super_secret_pw_123 tok_xyz_999"), "err [REDACTED] [REDACTED]")
            res = bh.get_valid_token()
            self.assertTrue(res["ok"])
            self.assertTrue(res["reused"])
            # Reset state after test
            bh._token_state.update({"access_token": None, "refresh_token": None, "expires_at": 0.0})

            # Unconfirmed/paid collection blocked under ₹0.00 policy
            paid_res = bh.search_catalogue("Paid_HighRes_0.3m", [78.3, 17.2, 78.7, 17.6])
            self.assertFalse(paid_res["ok"])
            self.assertEqual(paid_res.get("status"), 402)
            # Delayed/offline product download blocked
            off_res = bh.download_free_online_product("ITEM1", "CartoSat-1_PAN_CartoDEM_30m", online_flag="N")
            self.assertFalse(off_res["ok"])
            self.assertIn("Online='Y'", off_res["error"])
            # Allowlist blocks untrusted path/host redirect logic
            bad_path = bh._bhoonidhi_request("GET", "https://evil.example/steal")
            self.assertFalse(bad_path["ok"])

    def test_03_mosdac_remains_disabled_pending_approval(self):
        st = mos.get_mosdac_status()
        self.assertFalse(st["enabled"])
        self.assertEqual(st["display_message"], "Awaiting MOSDAC account approval")
        self.assertFalse(mos.fetch_mosdac_product()["ok"])

    def test_04_ndvi_ndmi_cloud_mask_nodata_and_zero_denominator(self):
        nir = np.array([[0.8, 0.0, -9999.0, 0.6], [0.5, 0.7, 0.4, 0.9]])
        red = np.array([[0.2, 0.0, 0.2, 0.2], [0.1, 0.3, 0.4, 0.1]])
        cm = np.array([[False, False, False, True], [False, False, False, False]])
        res = sp.compute_ndvi(nir, red, cloud_mask=cm, nodata_values=[-9999.0])
        self.assertAlmostEqual(res["valid_pixel_fraction"], 5 / 8, places=4)
        self.assertAlmostEqual(res["cloud_cover_pct"], 12.5, places=2)
        self.assertGreater(res["mean"], 0.0)
        self.assertIn("NOT direct vegetation coverage %", res["scientific_note"])

        swir = np.array([[0.2, 0.0, 0.1, 0.1], [0.2, 0.5, 0.4, 0.3]])
        ndmi = sp.compute_ndmi(nir, swir, cloud_mask=cm, nodata_values=[-9999.0])
        self.assertIn("NOT groundwater availability", ndmi["scientific_note"])

    def test_05_dem_terrain_and_geodesic_buffer_accuracy(self):
        dem = np.array([[500.0, 503.0, 506.0], [500.0, 503.0, 506.0], [500.0, 503.0, 506.0]])
        t = sp.compute_dem_terrain_metrics(dem, pixel_size_m=30.0)
        self.assertTrue(t["ok"])
        self.assertEqual(t["elevation_range_m"], 6.0)
        self.assertGreater(t["slope_mean_deg"], 5.0)
        self.assertIn("NEVER facility flood probability", t["scientific_note"])

        buf10 = sp.build_geodesic_buffer(17.385, 78.4867, 10.0)
        self.assertAlmostEqual(buf10["area_sq_km"], buf10["expected_circle_area_sq_km"], delta=1.5)
        self.assertLess(buf10["bbox_lonlat"][0], buf10["bbox_lonlat"][2])  # lon ordering preserved

    def test_06_nwdp_bom_embedded_newline_coord_swap_and_sign_norm(self):
        # Swapped Delhi coordinates + negative telemetry mbgl + UTF-8 BOM + embedded header newline
        raw_csv = (
            '\ufeffSlNo,Station,Agency,State,District,Latitude,Longitude,"Data\nAcquisition Time",Groundwater Level (m)\n'
            '1,Badusarai,Delhi SW GW,Delhi,New Delhi,76.9865,28.5268,01-05-2025,-10.58\n'
            '2,TSGWD_1001,Telangana GW,Telangana,Adilabad,19.67,78.52,01-05-2025,12.27\n'
        ).encode("utf-8")
        # Without documented convention -> unresolved (NO blind abs()!)
        out_unk = nwdp.parse_nwdp_csv_stream(raw_csv, dataset_kind="groundwater_level", convention_key=None)
        self.assertEqual(out_unk["records_parsed"], 2)
        self.assertEqual(out_unk["suspected_coordinate_errors"], 1)  # State bbox alone MUST NOT auto-swap!
        self.assertEqual(out_unk["swapped_coords_corroborated"], 0)
        self.assertEqual(out_unk["unresolved_conventions"], 2)
        self.assertIsNone(out_unk["records"][0]["normalized_value"])
        self.assertEqual(out_unk["records"][0]["normalization_status"], "unresolved_convention")
        self.assertEqual(out_unk["records"][0]["coord_flag"], "suspected_coordinate_error")

        # With documented Telangana quarterly positive convention -> resolves cleanly!
        out_ok = nwdp.parse_nwdp_csv_stream(raw_csv, dataset_kind="groundwater_level", convention_key="telangana_gw_quarterly")
        self.assertEqual(out_ok["unresolved_conventions"], 0)
        self.assertEqual(out_ok["records"][1]["normalized_value"], 12.27)
        self.assertEqual(out_ok["records"][1]["raw_sign_preserved"], "documented_positive_mbgl")

    def test_07_cpcb_na_coercion_and_comparison_compatibility(self):
        self.assertIsNone(dg.parse_cpcb_value("NA"))
        self.assertIsNone(dg.parse_cpcb_value("-"))
        self.assertIsNone(dg.parse_cpcb_value(""))
        self.assertAlmostEqual(dg.parse_cpcb_value("84.5"), 84.5)

        a = {"parameter": "pm2.5", "unit": "ug/m3", "observation_period": "2026-12-30", "dataset_version": "v1", "measurement_boundary": "station"}
        b = {**a, "unit": "mg/m3"}
        self.assertFalse(eq.check_comparison_compatibility(a, b)["compatible"])

    def test_08_isolated_sat_db_staging_approve_publish_rollback_and_backup(self):
        tmpdir = Path(tempfile.mkdtemp(prefix="p23_sat_"))
        try:
            sat_path = tmpdir / "sat.db"
            c_tmp = tmpdir / "c.db"
            u_tmp = tmpdir / "u"
            u_tmp.mkdir()
            salt, pw = "p23_salt", "SatTest!2026"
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
                        dedup_key, dataset_id, provider_id, hub_name, parameter, proposed_value_text,
                        normalized_value, unit, observation_period, dataset_version, geographic_boundary,
                        source_url, scientific_classification, quality_status, license_status,
                        review_status, details_json, created_at
                    ) VALUES (
                        'k_pub','DS-07','data_gov_in','Hyderabad','PM2.5','42.5',42.5,'µg/m³',
                        '2026-12-30','v1','station','https://api.data.gov.in/resource/3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69',
                        'new_observation','verified','APPROVED_FOR_PUBLIC_DISPLAY','pending',?,?
                    )
                    """,
                    (
                        json.dumps({"data_origin": "Ground-station CAAQMS (CPCB)", "normalization_status": "resolved", "coord_flag": "valid"}),
                        sat_db.now_utc_iso(),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO staged_observations(
                        dedup_key, dataset_id, provider_id, hub_name, parameter, proposed_value_text,
                        normalized_value, unit, observation_period, dataset_version, geographic_boundary,
                        source_url, scientific_classification, quality_status, license_status,
                        review_status, details_json, created_at
                    ) VALUES (
                        'k_blk','DS-05','imd_pune','Hyderabad','Rainfall','858.9',858.9,'mm',
                        '2024','v1','grid_0.25','https://www.imdpune.gov.in/cmpg/Griddata/Rainfall_25_NetCDF.html',
                        'new_observation','verified','LOCAL_RESEARCH_ONLY','pending',?,?
                    )
                    """,
                    (
                        json.dumps({"data_origin": "Gridded rain-gauge reanalysis (IMD)", "normalization_status": "resolved", "coord_flag": "valid"}),
                        sat_db.now_utc_iso(),
                    ),
                )
                conn.commit()
                conn.close()

                client = TestClient(app)
                tok = client.post("/api/v1/contributions/admin/login", json={"password": pw}).json()["token"]
                hdrs = {"Authorization": f"Bearer {tok}"}

                # Approve both -> neither auto-published!
                r1 = client.post("/api/v1/satellite/admin/staged/1/review", headers=hdrs, json={"action": "approve"})
                r2 = client.post("/api/v1/satellite/admin/staged/2/review", headers=hdrs, json={"action": "approve"})
                self.assertEqual(r1.json()["publication_state"], "approved_not_published")
                self.assertEqual(client.get("/api/v1/satellite/observations").json()["count"], 0)

                # Publishing LOCAL_RESEARCH_ONLY DS-05 MUST be blocked (HTTP 403)!
                self.assertEqual(client.post("/api/v1/satellite/admin/approved/2/publish", headers=hdrs, json={}).status_code, 403)
                # Publishing GODL-India DS-07 succeeds!
                self.assertEqual(client.post("/api/v1/satellite/admin/approved/1/publish", headers=hdrs, json={}).status_code, 200)
                self.assertEqual(client.get("/api/v1/satellite/observations?hub=Hyderabad").json()["count"], 1)
                # Rollback restores public count to 0
                self.assertEqual(client.post("/api/v1/satellite/admin/approved/1/rollback", headers=hdrs, json={"reason": "test"}).status_code, 200)
                self.assertEqual(client.get("/api/v1/satellite/observations?hub=Hyderabad").json()["count"], 0)

                # SQLite backup & restore integrity verification
                bk = sat_db.backup_and_verify_sat_db(tmpdir / "backups")
                self.assertTrue(bk["restore_verified"])
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_09_gemini_registers_all_9_phase23_tools(self):
        for name in (
            "get_satellite_dataset_metadata",
            "get_regional_vegetation_profile",
            "get_regional_terrain_context",
            "get_groundwater_monitoring_profile",
            "get_water_resource_observations",
            "get_regional_air_quality",
            "get_regional_rainfall_history",
            "get_solar_forecast",
            "compare_environmental_context",
            "get_environmental_data_limitations",
        ):
            self.assertIn(name, gcr.TOOL_DISPATCH)
            self.assertTrue(any(d["name"] == name for d in gcr.GEMINI_FUNCTION_DECLARATIONS))
        self.assertEqual(len(gcr.TOOL_DISPATCH), 25)

    def test_10_protected_baselines_unchanged(self):
        for p, expected in EXPECTED_HASHES.items():
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            self.assertEqual(h, expected, f"Protected baseline changed: {p}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
