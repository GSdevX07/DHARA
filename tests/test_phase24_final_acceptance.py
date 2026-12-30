"""
Phase 24 — DHARA Final System Acceptance, Scientific, Security & Availability Tests
===================================================================================
Verifies:
  1. Mandatory resource_license_evidence enforced (None and empty rejected)
  2. VEDAS point-profile timestamp validation (valid formats accepted; invalid rejected)
  3. Accurate Gemini tool availability messages (VEDAS auth succeeded, blocked on pricing/licensing;
     CPCB described as raw reported readings with unverified measurement conventions)
  4. Conventional M2 calculator reference math:
       50 MW × 100% × 1.50 PUE × 8,760 hrs = 657,000 MWh/yr (NO crash at load_factor=1.0!)
       50 MW ×  65% × 1.50 PUE × 8,760 hrs = 427,050 MWh/yr
  5. M6 location-based carbon NEVER subtracts contractual PPAs/RECs; island grids abstain
  6. Missing scientific inputs abstain honestly (never substituted as zero)
  7. Local security checks (unauthorized admin routes, SSRF private/loopback block, SQLi input safety)
  8. Protected baseline SHA-256 hashes strictly unchanged
"""

from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend import aecpi_accounting_v22f as acc
from backend import satellite_gemini_tools as sgt
from backend import satellite_license_registry as lic
from backend import secure_fetch
from backend import vedas_client as ved
from backend.main import app

BASE_DIR = Path(__file__).resolve().parent.parent
EXPECTED_HASHES = {
    BASE_DIR / "data" / "private_research" / "India_Data_Center_Map_v8.db": "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11",
    BASE_DIR / "backend" / "calculation_engine_v4.py": "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228",
    BASE_DIR / "backend" / "aec_pi_engine.py": "5f097eb791239956a42a0bc31f5ca76bd90fcb071aa4d24dc77c88f5a194c41b",
}


class Phase24FinalAcceptanceTests(unittest.TestCase):
    def test_01_mandatory_resource_license_evidence(self):
        self.assertFalse(
            lic.check_resource_permission(
                "DS-04", "public_display",
                resource_license_id="other-open", package_id="p1", resource_id="r1",
                source_url="https://nwdp.nwic.gov.in/x.csv", resource_license_evidence=None,
            )[0]
        )
        self.assertFalse(
            lic.check_resource_permission(
                "DS-04", "export",
                resource_license_id="other-open", package_id="p1", resource_id="r1",
                source_url="https://nwdp.nwic.gov.in/x.csv", resource_license_evidence="   ",
            )[0]
        )
        self.assertTrue(
            lic.check_resource_permission(
                "DS-04", "public_display",
                resource_license_id="other-open", package_id="p1", resource_id="r1",
                source_url="https://nwdp.nwic.gov.in/x.csv", resource_license_evidence="Phase 23B CKAN audit other-open",
            )[0]
        )

    def test_02_vedas_point_timestamp_validation(self):
        self.assertTrue(ved.validate_vapi_timestamp("20261229"))
        self.assertTrue(ved.validate_vapi_timestamp("2026-12-29"))
        self.assertTrue(ved.validate_vapi_timestamp("2026-12-29 12:00:00"))
        self.assertTrue(ved.validate_vapi_timestamp("Tue, 29 Dec 2026 12:00:00 GMT"))
        self.assertFalse(ved.validate_vapi_timestamp(""))
        self.assertFalse(ved.validate_vapi_timestamp("20261399"))
        self.assertFalse(ved.validate_vapi_timestamp("not-a-timestamp"))
        res = ved._classify_point_response("NDVI", [["20261399", [0.4]], ["bad-ts", [0.5]], ["20261229", [0.42]]])
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["valid_records"]), 1)
        self.assertEqual(res["invalid_count"], 2)

    def test_03_accurate_gemini_availability_and_cpcb_messages(self):
        veg = sgt.tool_get_regional_vegetation_profile({"hub": "Hyderabad"})
        self.assertFalse(veg["available"])
        self.assertTrue(veg["previous_authentication_succeeded"])
        self.assertIn("NOT an invalid API key", veg["reason"])
        self.assertIn("PRICING_UNCONFIRMED", veg["reason"])

        sol = sgt.tool_get_solar_forecast({})
        self.assertFalse(sol["available"])
        self.assertTrue(sol["vedas_previous_authentication_succeeded"])
        self.assertIn("NOT an invalid API key", sol["vedas_status"])

        lim = " ".join(sgt.tool_get_environmental_data_limitations({})["limitations"])
        self.assertIn("previously succeeded", lim)
        self.assertIn("NOT an invalid API key", lim)
        self.assertIn("raw reported readings with unverified measurement conventions", lim)

    def test_04_calculator_reference_math_100pct_and_65pct(self):
        client = TestClient(app)
        r100 = client.post("/api/v8/aecpi/calculate", json={
            "it_mw": 50.0, "load_factor": 1.0, "pue": 1.50, "hours": 8760.0,
            "elec_mode": "conventional", "city_hub": "Hyderabad", "state_ut": "Telangana",
        })
        self.assertEqual(r100.status_code, 200, r100.text)
        j100 = r100.json()
        self.assertAlmostEqual(j100["m2_electricity"]["result"]["facility_electricity_mwh"], 657000.0, places=1)

        r65 = client.post("/api/v8/aecpi/calculate", json={
            "it_mw": 50.0, "load_factor": 0.65, "pue": 1.50, "hours": 8760.0,
            "elec_mode": "conventional", "city_hub": "Hyderabad", "state_ut": "Telangana",
        })
        self.assertEqual(r65.status_code, 200, r65.text)
        j65 = r65.json()
        self.assertAlmostEqual(j65["m2_electricity"]["result"]["facility_electricity_mwh"], 427050.0, places=1)

    def test_05_carbon_accounting_and_missing_input_abstention(self):
        c = acc.compute_m6_carbon_v22f(
            purchased_grid_electricity_mwh=100000.0,
            contractual_re_share_pct=50.0,
            ef_choice="weighted_avg",
            state_ut="Maharashtra",
        )
        self.assertAlmostEqual(c["location_based_scope2_tco2_yr"], 67500.0, places=1)
        self.assertAlmostEqual(c["market_based_sensitivity"]["market_based_tonnes_co2_yr"], 33750.0, places=1)

        isl = acc.compute_m6_carbon_v22f(purchased_grid_electricity_mwh=100000.0, state_ut="Lakshadweep")
        self.assertEqual(isl["classification"], "INSUFFICIENT_DATA")
        self.assertIsNone(isl["location_based_scope2_tco2_yr"])

        miss = acc.compute_m6_carbon_v22f(purchased_grid_electricity_mwh=None, state_ut="Telangana")
        self.assertEqual(miss["classification"], "INSUFFICIENT_DATA")
        self.assertEqual(miss["value_state"], "MISSING_VALUE")
        self.assertIsNone(miss["location_based_scope2_tco2_yr"])

    def test_06_security_admin_auth_ssrf_and_sqli(self):
        client = TestClient(app)
        # Unauthorized admin endpoints must return 401/403
        for path in (
            "/api/v1/satellite/admin/status",
            "/api/v1/satellite/admin/staged/samples",
            "/api/v1/contributions/admin/submissions",
        ):
            r = client.get(path)
            self.assertIn(r.status_code, (401, 403), f"{path} returned {r.status_code}")

        # SSRF private/loopback/metadata blocked
        for bad_url in (
            "http://127.0.0.1:8000/api/health",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/secret",
        ):
            ok, _reason, _ips = secure_fetch.validate_public_url(bad_url)
            self.assertFalse(ok, f"SSRF guard failed to block {bad_url}")

        # SQLi input returns safe HTTP 200 (never 500 or syntax leak)
        sqli = client.get("/api/v8/facilities", params={"search": "' OR 1=1 --"})
        self.assertIn(sqli.status_code, (200, 404))
        self.assertNotIn("sqlite", sqli.text.lower())

    def test_07_protected_baselines_unchanged(self):
        for p, expected in EXPECTED_HASHES.items():
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
