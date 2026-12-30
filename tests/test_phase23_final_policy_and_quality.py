"""
Phase 23 Final — Cost Policy, Scientific Validation & Register Acceptance Tests
================================================================================
Verifies every independent audit defect is permanently fixed:
  1. ZERO authenticated VEDAS requests occur when DS-10 is PRICING_UNCONFIRMED
     (point, polygon, cloud mask, WRF, Temp, pilot, monitor, and WF-N all blocked!).
  2. ZERO production pricing-gate bypass parameters exist on VEDAS functions.
  3. Parameter-specific scientific validation (NDVI, NDMI, MODIS unverified scale,
     WRF irradiance bounds, temperature bounds, cloud mask, forecast issue/valid time).
  4. check_resource_permission() strictly rejects source_url=None and empty URL.
  5. Live staged counts strictly separate: 40 NWDP eligible, 90 NWDP blocked,
     10 VEDAS private research (140 total staged, 0 published).
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import satellite_license_registry as lic
from backend import satellite_router as sr
from backend import vedas_client as ved

BASE_DIR = Path(__file__).resolve().parent.parent
EXPECTED_HASHES = {
    BASE_DIR / "data" / "private_research" / "India_Data_Center_Map_v8.db": "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11",
    BASE_DIR / "backend" / "calculation_engine_v4.py": "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228",
    BASE_DIR / "backend" / "aec_pi_engine.py": "5f097eb791239956a42a0bc31f5ca76bd90fcb071aa4d24dc77c88f5a194c41b",
}


class Phase23FinalPolicyAndQualityTests(unittest.TestCase):
    def test_01_no_production_pricing_bypass_parameters_exist(self):
        for fn in (
            ved.get_vapi_chart_data,
            ved.get_vapi_polygon_chart_data,
            ved.get_vapi_cloud_mask,
            ved.run_hyderabad_local_research_pilot,
            ved.run_vedas_regional_monitor,
        ):
            params = inspect.signature(fn).parameters
            self.assertNotIn("bypass_pricing_gate_for_test", params)
            self.assertNotIn("allow_local_research_auth", params)

    def test_02_zero_authenticated_vedas_calls_while_pricing_unconfirmed(self):
        poly5 = ved.build_geodesic_polygon(17.385, 78.4867, 5.0)
        with patch.dict(os.environ, {"SATELLITE_FREE_ONLY": "true", "VEDAS_API_KEY": "VALID_SINGLE_TOKEN_KEY"}), \
             patch.object(ved.shttp, "pinned_provider_request") as mock_http:
            for res in (
                ved.get_vapi_chart_data(78.4867, 17.385, "NDVI", "20261101", "20261201"),
                ved.get_vapi_chart_data(78.4867, 17.385, "WRF", "20261229", "20261231"),
                ved.get_vapi_chart_data(78.4867, 17.385, "TEMPERATURE_FORECAST", "20261229", "20261231"),
                ved.get_vapi_polygon_chart_data(poly5, "NDVI", "20261101", "20261201"),
                ved.get_vapi_polygon_chart_data(poly5, "NDMI", "20261101", "20261201"),
                ved.get_vapi_cloud_mask(78.4867, 17.385, "20261101", "20261201"),
                ved.run_hyderabad_local_research_pilot(),
                ved.run_vedas_regional_monitor(),
            ):
                self.assertFalse(res["ok"])
                self.assertEqual(res["classification"], "pricing_restriction")
            # ZERO upstream network calls allowed!
            mock_http.assert_not_called()

    def test_03_parameter_specific_scientific_validation(self):
        # Byte-scaled NDVI must NOT be treated as validated physical index
        b = ved.validate_parameter_value("NDVI", 145)
        self.assertFalse(b["valid"])
        self.assertIsNone(b["normalized_value"])
        # MODIS scaled integer must NOT blindly divide by 10000
        m = ved.validate_parameter_value("modis_ndvi", 2681.0)
        self.assertFalse(m["valid"])
        self.assertEqual(m["raw_value"], 2681.0)
        self.assertIsNone(m["normalized_value"])
        # WRF irradiance > 1400 W/m2 rejected
        self.assertFalse(ved.validate_parameter_value("WRF", 1800.0)["valid"])
        self.assertTrue(ved.validate_parameter_value("WRF", 837.6)["valid"])
        # Temperature bounds
        self.assertFalse(ved.validate_parameter_value("TEMPERATURE_FORECAST", 95.0)["valid"])
        self.assertTrue(ved.validate_parameter_value("TEMPERATURE_FORECAST", 26.7)["valid"])
        # Cloud mask flag
        self.assertTrue(ved.validate_parameter_value("CLOUD_MASK", 1)["valid"])
        self.assertFalse(ved.validate_parameter_value("CLOUD_MASK", 99)["valid"])
        # Empty & provider error classification
        self.assertEqual(ved._classify_point_response("NDVI", [])["classification"], "empty_response")
        self.assertEqual(ved._classify_point_response("NDVI", {"error": "bad"})["classification"], "provider_parameter_error")
        # Forecast preserves valid_time & issue_time=None separately
        fc = ved._classify_point_response("WRF", [["Tue, 29 Dec 2026 12:00:00 GMT", [500.0]]])
        self.assertTrue(fc["ok"])
        self.assertIn("valid_time", fc["valid_records"][0])
        self.assertIsNone(fc["valid_records"][0]["issue_time"])

    def test_04_resource_permission_rejects_none_or_empty_source_url(self):
        self.assertFalse(lic.check_resource_permission("DS-04", "public_display", resource_license_id="other-open", package_id="p", resource_id="r", source_url=None)[0])
        self.assertFalse(lic.check_resource_permission("DS-04", "public_display", resource_license_id="other-open", package_id="p", resource_id="r", source_url="")[0])
        self.assertFalse(lic.check_resource_permission("DS-04", "public_display", resource_license_id="other-open", package_id="p", resource_id="r", source_url="http://nwdp.nwic.gov.in/x.csv")[0])
        self.assertFalse(lic.check_resource_permission("DS-04", "public_display", resource_license_id="other-open", package_id="p", resource_id="r", source_url="https://nwdp.nwic.gov.in/x.csv", resource_license_evidence=None)[0])
        self.assertFalse(lic.check_resource_permission("DS-04", "public_display", resource_license_id="other-open", package_id="p", resource_id="r", source_url="https://nwdp.nwic.gov.in/x.csv", resource_license_evidence="")[0])
        self.assertTrue(lic.check_resource_permission("DS-04", "public_display", resource_license_id="other-open", package_id="p", resource_id="r", source_url="https://nwdp.nwic.gov.in/x.csv", resource_license_evidence="CKAN audit other-open")[0])

    def test_05_live_140_staged_classification_exact_separation(self):
        db = BASE_DIR / "data" / "satellite" / "dhara_satellite_environment_v1.db"
        if not db.exists():
            self.skipTest("Live satellite DB not present")
        c = sqlite3.connect(str(db))
        c.row_factory = sqlite3.Row
        rows = [dict(r) for r in c.execute("SELECT * FROM staged_observations ORDER BY id")]
        pub_cnt = c.execute("SELECT COUNT(*) FROM regional_environmental_observations WHERE publication_status='published'").fetchone()[0]
        c.close()
        nwdp_elig = 0
        nwdp_blocked = 0
        vedas_priv = 0
        for r in rows:
            if r["dataset_id"] == "DS-10":
                vedas_priv += 1
            elif r["dataset_id"] == "DS-04":
                ok, _ = sr._validate_observation_scientific_gate(r)
                if ok:
                    nwdp_elig += 1
                else:
                    nwdp_blocked += 1
        self.assertEqual(len(rows), 140)
        self.assertEqual(nwdp_elig, 40)
        self.assertEqual(nwdp_blocked, 90)
        self.assertEqual(vedas_priv, 10)
        self.assertEqual(pub_cnt, 0)

    def test_06_protected_baselines_unchanged(self):
        for p, expected in EXPECTED_HASHES.items():
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
