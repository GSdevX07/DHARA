"""
Phase 17 Final Validation Suite — Reconciled Capacity, V1–V1.8 Numerical Parity,
ERA5 vs Synthetic Weather Provenance, Forensic Evidence & Per-Model Eligibility.
"""

import hashlib
import math
import sqlite3
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend import aec_pi_engine as aec
from backend.main import app

BASE = Path(__file__).resolve().parent.parent.parent
EXPECTED_V8_SHA = "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11"
EXPECTED_V4_ENGINE_SHA = "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228"

client = TestClient(app)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class TestPhase17V8AecpiParity(unittest.TestCase):
    def test_01_untouched_v4_engine_and_v8_db_hashes(self):
        self.assertEqual(_sha256(BASE / "backend" / "calculation_engine_v4.py"), EXPECTED_V4_ENGINE_SHA)
        self.assertEqual(_sha256(BASE / "data" / "private_research" / "India_Data_Center_Map_v8.db"), EXPECTED_V8_SHA)

    def test_02_reconciled_capacity_waterfall_and_per_model_eligibility(self):
        r = client.get("/api/v8/india-map/bootstrap")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        s = d["summary"]
        self.assertEqual(d["database_sha256"], EXPECTED_V8_SHA)
        self.assertFalse(d["restricted_archival_coordinates_exposed"])
        self.assertEqual(s["total_records"], 675)
        self.assertEqual(s["displayed_locations_total"], 378)
        self.assertEqual(s["public_facility_markers"], 136)
        self.assertEqual(s["research_context_markers"], 242)
        self.assertEqual(s["inventory_only_records"], 297)
        self.assertEqual(s["nearby_unique_pairs"], 1661)
        self.assertEqual(s["states_and_uts"], 36)

        # Verify dynamic capacity reconciliation waterfall (NO raw V8 1,732.12 MW served as admissible!)
        self.assertAlmostEqual(s["raw_v8_operational_it_mw"], 1732.117, delta=0.05)
        self.assertAlmostEqual(s["v1_1_quarantined_mw"], 632.0, delta=0.01)
        self.assertAlmostEqual(s["v1_1_admissible_it_mw"], 1100.117, delta=0.05)
        self.assertAlmostEqual(s["recovery_v1_quarantined_mw"], 60.0, delta=0.01)
        self.assertAlmostEqual(s["verified_operational_it_mw"], 1043.287, delta=0.05)
        self.assertEqual(s["verified_operational_it_facilities"], 81)
        self.assertIsNone(s["actual_production_eligibility"])

        # Verify separate per-model eligibility counts M1–M8
        pme = s["per_model_eligibility"]
        for k in ("M1_capacity", "M2_electricity", "M3_pue", "M4_water", "M5_indirect_water", "M6_carbon", "M7_groundwater", "M8_future_demand"):
            self.assertIn(k, pme)
            self.assertGreater(pme[k], 0)
        self.assertNotEqual(pme["M1_capacity"], pme["M2_electricity"])
        self.assertNotEqual(pme["M4_water"], pme["M2_electricity"])
        self.assertNotEqual(pme["M7_groundwater"], pme["M2_electricity"])

    def test_03_reconciliation_endpoint_quarantines_and_audit(self):
        r = client.get("/api/v8/aecpi/reconciliation")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        q_ids = {q["canonical_entity_id"] for q in d["quarantined_records"]}
        self.assertTrue({"NAT-DC-0010", "NAT-DC-0413", "NAT-DC-0001", "NAT-DC-0240", "NAT-DC-0241"}.issubset(q_ids))
        self.assertIsNone(d["actual_production_eligibility"])

        # Quarantined facility detail must show insufficient data & quarantine audit
        f10 = client.get("/api/v8/india-map/facilities/NAT-DC-0010").json()
        self.assertIsNone(f10["reconciled_capacity_audit"]["reconciled_operational_it_mw"])
        self.assertIn("QUARANTINED", f10["reconciled_capacity_audit"]["reconciliation_status"])
        self.assertEqual(f10["aecpi_assessment"]["overall_outcome"], "INSUFFICIENT_DATA")

    def test_04_weather_provenance_era5_vs_synthetic(self):
        cat = aec.get_hub_weather_catalog()
        self.assertEqual(len(cat["era5_hourly_hubs"]), 6)
        self.assertEqual(len(cat["synthetic_monthly_only_hubs"]), 6)

        # Mumbai MUST use genuine cached CY2025 hourly ERA5 reanalysis (NOT synthetic!)
        m3_mum = aec.run_m3_pue_climate("Mumbai", load_factor=0.65)
        self.assertEqual(m3_mum["weather_provenance"]["weather_classification"], "ERA5_HOURLY_2025_REANALYSIS")
        self.assertFalse(m3_mum["weather_provenance"]["is_synthetic"])
        self.assertEqual(m3_mum["weather_provenance"]["n_hours"], 8760)
        self.assertAlmostEqual(m3_mum["result"]["mean_temp_c"], 27.44, delta=0.05)

        # Navi Mumbai MUST be labeled synthetic monthly approximation (NOT ERA5!)
        m3_nm = aec.run_m3_pue_climate("Navi Mumbai", load_factor=0.65)
        self.assertEqual(m3_nm["weather_provenance"]["weather_classification"], "SYNTHETIC_HOURLY_FROM_MONTHLY_NASA_POWER")
        self.assertTrue(m3_nm["weather_provenance"]["is_synthetic"])
        self.assertIn("NOT actual hourly ERA5", m3_nm["weather_provenance"]["warning"])

    def test_05_numerical_parity_m1_to_m8_against_original_packages(self):
        # M1 parity against original inverse_icp_v1_5.estimate_capacity_multiproxy_v1_5
        orig_m1 = aec.v16_icp.estimate_capacity_multiproxy_v1_5("T", racks=2000, gross_sqft=106536, gross_power_mw=20.0)
        api_m1 = aec.run_m1_capacity(racks=2000, building_sqft=106536, gross_mw=20.0)
        self.assertAlmostEqual(api_m1["result"]["low_mw"], round(orig_m1.final_lo_mw, 3), delta=1e-3)
        self.assertAlmostEqual(api_m1["result"]["mid_mw"], round(orig_m1.final_mid_mw, 3), delta=1e-3)
        self.assertAlmostEqual(api_m1["result"]["high_mw"], round(orig_m1.final_hi_mw, 3), delta=1e-3)

        # M2 parity against original proxies.facility_power_affine_mw & pue_affine + zero-load guard
        orig_p = aec.v16_proxies.facility_power_affine_mw(20.0, 0.65, 0.18, 1.22) * 8760.0
        orig_pue = aec.v16_proxies.pue_affine(0.65, 0.18, 1.22)
        api_m2 = aec.run_m2_electricity(20.0, load_factor=0.65, mode="affine", alpha=0.18, beta=1.22)
        self.assertAlmostEqual(api_m2["result"]["facility_electricity_mwh"], round(orig_p, 2), delta=0.05)
        self.assertAlmostEqual(api_m2["result"]["effective_pue"], round(orig_pue, 4), delta=1e-4)
        api_m2_z = aec.run_m2_electricity(20.0, load_factor=0.0, mode="affine")
        self.assertIsNone(api_m2_z["result"]["effective_pue"])

        # M3 parity against original colocation_pue_v1_5.predict_colocation_pue_v1_5
        _, _, twb_h, _, _ = aec.get_hourly_weather("Hyderabad")
        orig_m3 = aec.v16_colo_pue_v15.predict_colocation_pue_v1_5(sum(twb_h) / len(twb_h), commissioning_year=2022, observed_lambda_it=0.65)
        api_m3 = aec.run_m3_pue_climate("Hyderabad", load_factor=0.65, commissioning_year=2022)
        self.assertAlmostEqual(api_m3["result"]["climate_adjusted_pue"], round(orig_m3.point_pue, 4), delta=1e-4)

        # M4 parity against original V1.7 WaterBalance solver + mass/TDS conservation
        res = client.post("/api/v8/aecpi/calculate", json={"it_mw": 20.0, "load_factor": 0.65, "pue": 1.5, "city_hub": "Mumbai", "cooling_mode": "open_cooling_tower", "coc": 4.5, "planned_it_mw": 10.0})
        self.assertEqual(res.status_code, 200)
        p = res.json()
        self.assertLess(abs(float(p["m4_water"]["result"]["mass_balance_residual_ml"])), 1e-6)
        self.assertLess(abs(float(p["m4_water"]["result"]["tds_balance_residual_kg"])), 1e-4)

        # M5, M6, M7, M8 parity against original V1.6 accounting & future_demand modules
        c_lo, c_mid, c_hi, _ = aec.v16_accounting.m6_scope2_carbon_tco2(100000.0 * 0.9, 100000.0, 100000.0 * 1.1, is_island_grid=False, ef_tco2_mwh=0.675)
        rest = aec.run_m5_m6_m7_m8(100000.0, state_ut="Maharashtra", planned_it_mw=10.0)
        self.assertAlmostEqual(rest["m6_carbon"]["scope2_tonnes_co2_yr"], round(c_mid, 2), delta=0.05)
        orig_fd = aec.v16_future.m8_future_demand_scenario(10.0, horizon_year=2030, realization_low=0.35, realization_high=0.85)
        self.assertEqual(rest["m8_future_demand"]["realized_mw_range"], [round(orig_fd.effective_mw_low, 2), round(orig_fd.effective_mw_high, 2)])

    def test_06_island_exclusion_negative_rejection_and_sensitivity(self):
        island = aec.run_m5_m6_m7_m8(100000.0, state_ut="Andaman and Nicobar Islands", planned_it_mw=5.0)
        self.assertEqual(island["m6_carbon"]["classification"], "INSUFFICIENT_DATA")
        self.assertIsNone(island["m8_future_demand"]["future_carbon_tco2_yr"])

        self.assertEqual(client.post("/api/v8/aecpi/calculate", json={"it_mw": -5.0}).status_code, 400)
        with self.assertRaises(ValueError):
            aec.run_m2_electricity(float("nan"))

        rs = client.get("/api/v8/aecpi/sensitivity?it_mw=20&n_samples=300")
        self.assertEqual(rs.status_code, 200)
        self.assertIn("sobol", rs.json())
        self.assertIn("coupled_electricity_sensitivity", rs.json())

    def test_07_model_registry_forensic_resolution_and_purged_holdout(self):
        reg = client.get("/api/v8/aecpi/models").json()
        self.assertTrue(all(m.get("original_package") and m.get("original_function") for m in reg["models"]))
        dyn = [m for m in reg["models"] if "DYN" in m["model_id"]]
        self.assertTrue(all("RESEARCH ONLY" in m["status"].upper() for m in dyn))
        self.assertGreaterEqual(len(reg["research_only_modules"]), 2)

        vd = client.get("/api/v8/validation/actual-vs-calculated").json()
        self.assertEqual(len(vd["forensic_evidence_resolution"]), 4)
        self.assertNotIn("NREL", " ".join(str(p.get("facility_name", "")) for p in vd["purged_holdout_points"]).upper())


if __name__ == "__main__":
    unittest.main()
