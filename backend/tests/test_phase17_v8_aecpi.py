"""
Phase 17 Final Validation Suite — India Map V8 + AEC-PI V1.7/V1.8 + Primary Validation.

Uses standard-library unittest so it runs directly inside the project's .venv.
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


class TestPhase17V8Aecpi(unittest.TestCase):
    def test_untouched_v4_engine_and_v8_db_hashes(self):
        self.assertEqual(_sha256(BASE / "backend" / "calculation_engine_v4.py"), EXPECTED_V4_ENGINE_SHA)
        self.assertEqual(_sha256(BASE / "data" / "private_research" / "India_Data_Center_Map_v8.db"), EXPECTED_V8_SHA)

    def test_v8_bootstrap_counts_and_null_production_eligibility(self):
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
        self.assertEqual(s["verified_operational_it_facilities"], 84)
        self.assertAlmostEqual(s["verified_operational_it_mw"], 1732.12, delta=0.1)
        self.assertEqual(s["verified_planned_uc_projects"], 62)
        self.assertAlmostEqual(s["verified_planned_uc_mw"], 6754.1, delta=0.2)
        self.assertIsNone(s["actual_production_eligibility"])
        self.assertTrue(all(e["actual_production_eligibility"] is None for e in d["entities"]))

    def test_v8_scientific_corrections_in_db(self):
        conn = sqlite3.connect(
            f"file:{(BASE / 'data' / 'private_research' / 'India_Data_Center_Map_v8.db').as_posix()}?mode=ro",
            uri=True,
        )
        try:
            r248 = conn.execute(
                "SELECT operational_it_mw FROM v8_verified_capacity_inventory WHERE canonical_entity_id='NAT-DC-0248'"
            ).fetchone()
            r246 = conn.execute(
                "SELECT operational_it_mw FROM v8_verified_capacity_inventory WHERE canonical_entity_id='NAT-DC-0246'"
            ).fetchone()
            self.assertIsNotNone(r248)
            self.assertAlmostEqual(float(r248[0]), 2.0, delta=0.01)
            self.assertIsNotNone(r246)
            self.assertAlmostEqual(float(r246[0]), 30.4, delta=0.01)

            cap_counts = conn.execute(
                "SELECT COUNT(operational_it_mw), ROUND(SUM(operational_it_mw), 2), COUNT(planned_or_uc_mw), ROUND(SUM(planned_or_uc_mw), 2) FROM v8_verified_capacity_inventory"
            ).fetchone()
            self.assertEqual(cap_counts[0], 134)
            self.assertAlmostEqual(cap_counts[1], 1732.12, delta=0.1)
            self.assertEqual(cap_counts[2], 74)
            self.assertAlmostEqual(cap_counts[3], 6754.1, delta=0.2)

            mis = conn.execute(
                """
                SELECT COUNT(*) FROM v7_granular_parameter_matrix
                WHERE granular_param_id IN ('G16_ELECTRICITY_CONSUMPTION','G23_WATER_CONSUMPTION_WITHDRAWAL','G26_WUE')
                  AND v7_status='AVAILABLE'
                  AND UPPER(COALESCE(value_type,'')) IN ('REPORTED_MEASURED','MEASURED','ACTUAL')
                  AND UPPER(COALESCE(observation_level,''))='FACILITY'
                """
            ).fetchone()[0]
            self.assertEqual(mis, 0)
        finally:
            conn.close()

    def test_v8_facility_detail_includes_abstention_and_null_eligibility(self):
        r = client.get("/api/v8/india-map/facilities/NAT-DC-0248")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIsNone(d["actual_production_eligibility"])
        self.assertIn("aecpi_assessment", d)
        self.assertIn(
            d["aecpi_assessment"]["overall_outcome"],
            ("REPORTED_MEASUREMENT", "CONDITIONAL_ESTIMATE_RANGE", "INSUFFICIENT_DATA"),
        )
        self.assertEqual(
            d["aecpi_assessment"]["abstention_message"],
            "Insufficient input data to calculate a reliable estimate.",
        )

    def test_v8_nearby_and_compare_endpoints(self):
        rn = client.get("/api/v8/facilities/NAT-DC-0412/nearby?radius_km=25")
        self.assertEqual(rn.status_code, 200)
        dn = rn.json()
        self.assertIsNone(dn["actual_production_eligibility"])
        self.assertTrue(dn["eligible"])
        self.assertGreaterEqual(dn["count"], 0)

        rp = client.get("/api/v8/india-map/nearby-point?lat=19.11&lon=73.01&radius_km=25")
        self.assertEqual(rp.status_code, 200)
        self.assertIsNone(rp.json()["actual_production_eligibility"])

        rc = client.get("/api/v8/india-map/compare?ids=NAT-DC-0246,NAT-DC-0412")
        self.assertEqual(rc.status_code, 200)
        self.assertEqual(len(rc.json()["facilities"]), 2)

    def test_aecpi_all_models_m1_to_m8_and_m4_conservation(self):
        m1 = aec.run_m1_capacity(racks=1000, gross_mw=15.0, hall_sqft=50000.0, building_sqft=100000.0)
        self.assertEqual(m1["model_id"], "M1")
        self.assertIn(m1["classification"], ("USER_SCENARIO", "INSUFFICIENT_DATA"))

        m2 = aec.run_m2_electricity(it_mw=20.0, load_factor=0.65, pue=1.5, hours=8760.0)
        self.assertEqual(m2["model_id"], "M2")
        self.assertGreater(m2["result"]["facility_electricity_mwh"], 0)
        self.assertAlmostEqual(m2["result"]["effective_pue"], 1.5, delta=1e-4)

        # Zero-load PUE behavior: must return None, never divide by zero or Inf
        m2_zero = aec.run_m2_electricity(it_mw=20.0, load_factor=0.0, pue=1.5, hours=8760.0, mode="affine")
        self.assertIsNone(m2_zero["result"]["effective_pue"])
        self.assertEqual(m2_zero["result"]["it_energy_mwh"], 0.0)

        res_calc = client.post(
            "/api/v8/aecpi/calculate",
            json={
                "it_mw": 20.0,
                "load_factor": 0.65,
                "pue": 1.5,
                "hours": 8760.0,
                "city_hub": "Mumbai",
                "cooling_mode": "open_cooling_tower",
                "coc": 4.5,
                "state_ut": "Maharashtra",
                "planned_it_mw": 10.0,
            },
        )
        self.assertEqual(res_calc.status_code, 200)
        payload = res_calc.json()
        self.assertEqual(payload["m3_pue"]["model_id"], "M3")
        self.assertEqual(payload["m4_water"]["model_id"], "M4")
        mb = payload["m4_water"]["result"]
        self.assertLess(abs(float(mb["mass_balance_residual_ml"])), 1e-6)
        self.assertLess(abs(float(mb["tds_balance_residual_kg"])), 1e-4)
        self.assertEqual(payload["m6_carbon"]["model_id"], "M6")
        self.assertEqual(payload["m8_future_demand"]["model_id"], "M8")

    def test_aecpi_island_grid_m6_exclusion_and_negative_rejection(self):
        island = aec.run_m5_m6_m7_m8(
            facility_mwh=100000.0,
            grid_wcf_cons_l_per_kwh=1.25,
            grid_wcf_withdraw_l_per_kwh=2.4,
            td_loss_pct=15.0,
            renewable_share_pct=0.0,
            ef_choice="weighted_avg",
            state_ut="Andaman and Nicobar Islands",
            district_extractable_mcm=None,
            district_existing_mcm=None,
            gw_share_pct=0.0,
            direct_water_ml_yr=0.0,
            planned_it_mw=5.0,
        )
        self.assertEqual(island["m6_carbon"]["classification"], "INSUFFICIENT_DATA")
        self.assertIsNone(island["m8_future_demand"]["future_carbon_tco2_yr"])

        bad = client.post("/api/v8/aecpi/calculate", json={"it_mw": -5.0, "load_factor": 0.65, "pue": 1.5})
        self.assertIn(bad.status_code, (400, 422))
        with self.assertRaises(ValueError):
            aec.run_m2_electricity(it_mw=float("nan"), load_factor=0.65, pue=1.5)
        with self.assertRaises(ValueError):
            aec.run_m2_electricity(it_mw=10.0, load_factor=-0.1, pue=1.5)

    def test_aecpi_model_registry_m4_dyn_research_only_and_purged_holdout(self):
        reg = client.get("/api/v8/aecpi/models")
        self.assertEqual(reg.status_code, 200)
        models = reg.json()["models"]
        dyn = [m for m in models if "DYN" in m["model_id"]]
        self.assertGreaterEqual(len(dyn), 1)
        self.assertTrue(all("RESEARCH ONLY" in m["status"].upper() for m in dyn))

        val = client.get("/api/v8/validation/actual-vs-calculated")
        self.assertEqual(val.status_code, 200)
        vd = val.json()
        holdout_names = " ".join(str(p.get("facility_name", "")) for p in vd.get("purged_holdout_points", []))
        self.assertNotIn("NREL", holdout_names.upper())
        self.assertGreaterEqual(len(vd.get("disclaimers", [])), 1)


if __name__ == "__main__":
    unittest.main()
