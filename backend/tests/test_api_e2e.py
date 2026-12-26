"""
Phase 6 Patched End-to-End Integration Test Suite
Covers all Phase 4 + Phase 5 + Phase 6 requirements:
  - Frozen v4 baseline integrity (29 records, 24 unique entities, 110 provenance rows, 5 US concerns)
  - Preservation of all 128+ live n8n environmental records + 25 IMD 0.25° historical rainfall rows (>=153)
  - Zero NULL observation_type classifications
  - Singapore PUB national water context isolation (/api/regional-water-context)
  - Historical groundwater monitoring time series & non-causal caution (/api/groundwater-timeseries/{id})
  - IMD 0.25° GeoJSON layer & strict separation from NASA POWER climatology
  - Auto-classification & automatic spatial-match refresh on /api/environmental/ingest
"""

import json
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import INGEST_API_KEY, app


class TestPlatformPhase6E2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_01_health_baseline_and_live_env_counts(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["total_entity_records"], 29)
        self.assertEqual(d["unique_physical_or_regional_entities"], 24)
        self.assertEqual(d["verified_nearest_dc_eligible_records"], 19)
        self.assertEqual(d["measurement_provenance_rows"], 110)
        self.assertEqual(d["documented_us_concerns"], 5)
        self.assertGreaterEqual(d["environmental_records_total"], 153)
        self.assertGreaterEqual(d["facility_environmental_matches"], 90)
        self.assertGreaterEqual(d["regional_water_context_rows"], 59)
        self.assertGreaterEqual(d["groundwater_timeseries_rows"], 16)
        self.assertNotIn("Unclassified", d["environmental_records_by_type"])

    def test_02_parent_child_relationships_and_env_matches(self):
        self.assertEqual(self.client.get("/api/entities").json()["count"], 29)
        self.assertEqual(self.client.get("/api/entities?top_level_only=true").json()["count"], 24)

        cd = self.client.get("/api/entities/US-IA-01A").json()
        self.assertEqual(cd["parent_campus"]["record_id"], "US-IA-01C")
        self.assertGreaterEqual(len(cd["measurement_provenance"]), 4)
        self.assertGreaterEqual(len(cd["environmental_matches"]), 1)

    def test_03_two_facility_pair_comparison_comparable_and_incompatible(self):
        r1 = self.client.get("/api/compare/pair?left_id=US-IA-01C&right_id=US-OR-01D")
        self.assertEqual(r1.status_code, 200)
        d1 = r1.json()
        self.assertEqual(len(d1["comparison_rows"]), 19)
        self.assertTrue(any("Council Bluffs" in f and "more than" in f for f in d1["comparable_findings"]))
        self.assertIn("does NOT prove data-center-caused groundwater depletion", d1["scientific_caution"])

        r2 = self.client.get("/api/compare/pair?left_id=US-IA-01A&right_id=IN-MH-01")
        self.assertEqual(r2.status_code, 200)
        d2 = r2.json()
        self.assertTrue(any("Not directly comparable" in x for x in d2["incompatible_or_unavailable"]))

        r3 = self.client.get("/api/compare/pair?left_id=SG-01&right_id=SG-01")
        self.assertEqual(r3.status_code, 400)

    def test_04_nearest_verified_dc_excludes_approximate_and_centroids(self):
        r = self.client.get("/api/nearest?lat=1.3521&lon=103.8198&limit=5")
        self.assertEqual(r.status_code, 200)
        nearest = r.json()["nearest"]
        self.assertNotIn("SG-03", [n["record_id"] for n in nearest])
        for n in nearest:
            self.assertIn(n["coordinate_classification"], ("Exact Facility", "Verified Campus"))

    def test_05_metric_compatible_comparisons_accuracy(self):
        d = self.client.get("/api/comparisons").json()
        self.assertEqual(d["group_a_operational_ttm_pue_q2_2026"]["count"], 9)
        self.assertAlmostEqual(d["group_a_operational_ttm_pue_q2_2026"]["homogeneous_mean_ttm_pue"], 1.1000, places=4)
        self.assertEqual(d["group_b_cy2025_direct_campus_water"]["count"], 3)
        self.assertAlmostEqual(d["group_b_cy2025_direct_campus_water"]["total_consumption_mgal"], 2209.3, places=1)

    def test_06_simulate_valid_and_boundary_rejection(self):
        payload = {
            "rated_it_power_mw": 40.0, "load_factor": 0.65, "pue": 1.35,
            "wue_site_l_per_kwh": 1.80, "grid_wcf_l_per_kwh": 1.25, "grid_ef_kg_co2_per_kwh": 0.675,
        }
        self.assertEqual(self.client.post("/api/simulate", json=payload).status_code, 200)
        bad = dict(payload, wcf_accounting_boundary="Freshwater Withdrawal", allow_proxy_scenario=False)
        self.assertEqual(self.client.post("/api/simulate", json=bad).status_code, 400)

    def test_07_geojson_layers_including_wri_and_imd(self):
        self.assertEqual(len(self.client.get("/api/geojson/verified_facilities").json()["features"]), 19)
        self.assertEqual(len(self.client.get("/api/geojson/approximate_regions").json()["features"]), 10)
        self.assertEqual(len(self.client.get("/api/geojson/us_community_concerns").json()["features"]), 5)
        self.assertEqual(len(self.client.get("/api/geojson/wri_aqueduct40_basins").json()["features"]), 10)
        imd = self.client.get("/api/geojson/imd_rainfall_grid_points").json()
        self.assertEqual(len(imd["features"]), 5)
        self.assertIn("2025", imd["features"][0]["properties"]["annual_series"])

    def test_08_authenticated_and_idempotent_ingestion_with_auto_refresh(self):
        sample = [{
            "source_system": "Phase4 E2E Auth Test",
            "category": "Rainfall",
            "station_id": "TEST-ST-01",
            "station_name": "Auth Idempotency Test Station",
            "country": "Singapore",
            "latitude": 1.3521,
            "longitude": 103.7026,
            "parameter": "rainfall_5min",
            "value": 0.4,
            "unit": "mm",
            "observed_at": "2026-12-16T00:00:00Z",
            "source_url": "https://api-open.data.gov.sg/v2/real-time/api/rainfall",
        }]
        self.assertEqual(self.client.post("/api/environmental/ingest", json=sample).status_code, 401)
        self.assertEqual(self.client.post("/api/environmental/ingest", json=sample, headers={"X-Ingest-Key": "wrong"}).status_code, 403)
        null_sample = [dict(sample[0], value=None)]
        self.assertEqual(self.client.post("/api/environmental/ingest", json=null_sample, headers={"X-Ingest-Key": INGEST_API_KEY}).status_code, 400)
        r1 = self.client.post("/api/environmental/ingest", json=sample, headers={"X-Ingest-Key": INGEST_API_KEY})
        self.assertEqual(r1.status_code, 200)
        r2 = self.client.post("/api/environmental/ingest", json=sample, headers={"X-Ingest-Key": INGEST_API_KEY})
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["duplicates_ignored"], 1)

        # Authenticated manual refresh endpoint
        self.assertEqual(self.client.post("/api/environmental/refresh-matches").status_code, 401)
        rf = self.client.post("/api/environmental/refresh-matches", headers={"X-Ingest-Key": INGEST_API_KEY})
        self.assertEqual(rf.status_code, 200)
        self.assertGreaterEqual(rf.json()["facility_environmental_matches"], 90)

    def test_09_grounded_chat_factual_and_missing_data_scenarios(self):
        r1 = self.client.post("/api/chat", json={"message": "What is Council Bluffs water consumption?"})
        self.assertEqual(r1.status_code, 200)
        d1 = r1.json()
        self.assertIn("mode_label", d1)
        self.assertIn("1346.0", d1["answer"])
        self.assertTrue(len(d1["sources"]) >= 1)

        r2 = self.client.post("/api/chat", json={"message": "What is CtrlS Mumbai water consumption and server count?", "entity_id": "IN-MH-01"})
        self.assertEqual(r2.status_code, 200)
        self.assertIn("UNAVAILABLE", r2.json()["answer"])

    def test_10_n8n_workflow_json_phase6_metadata(self):
        wf_path = Path(__file__).resolve().parent.parent.parent / "workflows" / "n8n_usgs_nea_ingestion_workflow.json"
        raw = wf_path.read_text(encoding="utf-8")
        wf = json.loads(raw)
        self.assertGreaterEqual(len(wf["nodes"]), 5)
        self.assertIn("api.waterdata.usgs.gov/ogcapi/v1", raw)
        self.assertIn("observation_type", raw)
        self.assertIn("X-Ingest-Key", raw)
        self.assertIn("NEVER convert missing/null rainfall into 0", raw)

    def test_11_spatial_eligibility_and_imd_vs_nasa_separation(self):
        or2 = self.client.get("/api/entities/US-OR-02").json()
        surf = [m for m in or2["environmental_matches"] if m["category"] == "Surface Water"]
        self.assertEqual(len(surf), 0, "Distant streamgage >50 km must be excluded")
        ia = self.client.get("/api/entities/US-IA-01C").json()
        gw = [m for m in ia["environmental_matches"] if m["category"] == "Groundwater"]
        self.assertTrue(gw and gw[0]["distance_warning"] and "DISTANT STATION WARNING" in gw[0]["distance_warning"])

        # CtrlS Hyderabad must carry BOTH NASA POWER climatology AND separate IMD 0.25° historical rainfall
        hyd = self.client.get("/api/entities/IN-TG-01").json()
        rain_params = {m["parameter"] for m in hyd["environmental_matches"] if m["category"] == "Rainfall"}
        self.assertIn("annual_mean_rainfall_climatology", rain_params)
        self.assertIn("imd_annual_rainfall_025deg", rain_params)

    def test_12_phase5_wri_aqueduct_structured_fields_and_singapore_note(self):
        hyd = self.client.get("/api/entities/IN-TG-01").json()
        wri = hyd["wri_aqueduct"]
        self.assertIsNotNone(wri)
        self.assertEqual(wri["bws_score_display"], "5.0/5")
        self.assertEqual(wri["bws_label"], "Extremely High (>80%)")
        self.assertEqual(wri["official_source"], "WRI Aqueduct 4.0")

        sg = self.client.get("/api/entities/SG-01").json()
        self.assertIn("444055", sg["wri_aqueduct"]["singapore_limitation_note"])

    def test_13_phase5_pair_comparison_vintage_diff_ctrls_pue_and_regional_gw(self):
        d = self.client.get("/api/compare/pair?left_id=IN-TG-01&right_id=SG-01").json()
        self.assertTrue(any("FY 2025-26" in f and "CY 2024" in f for f in d["comparable_findings"]))
        rows_by_metric = {r["metric"]: r for r in d["comparison_rows"]}
        self.assertIn("Operator-Wide Corporate Design Target", rows_by_metric["Power Usage Effectiveness (PUE)"]["left"])
        self.assertIn("CGWB / India-WRIS", rows_by_metric["Historical Groundwater Observation (USGS 72019, ft)"]["left"])
        self.assertIn("PUB Singapore", rows_by_metric["Historical Groundwater Observation (USGS 72019, ft)"]["right"])

    def test_14_phase5_simulator_10mw_exact_mathematical_verification(self):
        payload = {
            "rated_it_power_mw": 10.0, "load_factor": 0.80, "pue": 1.30,
            "wue_site_l_per_kwh": 0.50, "grid_wcf_l_per_kwh": 1.25,
            "grid_ef_kg_co2_per_kwh": 0.675, "hours_per_year": 8760.0,
        }
        b = self.client.post("/api/simulate", json=payload).json()["result"]["baseline"]
        self.assertAlmostEqual(b["annual_it_energy_mwh"], 70080.0, places=2)
        self.assertAlmostEqual(b["annual_facility_electricity_mwh"], 91104.0, places=2)
        self.assertAlmostEqual(b["direct_water_m3"], 35040.0, places=2)
        self.assertAlmostEqual(b["indirect_water_m3"], 113880.0, places=2)
        self.assertAlmostEqual(b["combined_water_m3"], 148920.0, places=2)
        self.assertAlmostEqual(b["scope2_tonnes_co2"], 61495.2, places=2)
        self.assertAlmostEqual(b["wue_source_l_per_kwh"], 2.125, places=3)

    def test_15_phase6_singapore_pub_regional_context_isolation(self):
        r = self.client.get("/api/regional-water-context?country=Singapore")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(len(d["four_national_taps"]), 4)
        self.assertGreaterEqual(len(d["annual_sales"]), 55)
        self.assertIn("DO NOT assign national figures to individual data centers", d["non_attribution_note"])

    def test_16_phase6_groundwater_timeseries_and_non_causal_caution(self):
        us = self.client.get("/api/groundwater-timeseries/US-IA-01C").json()
        self.assertGreaterEqual(len(us["wells"]), 1)
        self.assertIn("do NOT prove data-center-caused groundwater depletion", us["scientific_caution"])

        ind = self.client.get("/api/groundwater-timeseries/IN-TG-01").json()
        self.assertEqual(len(ind["wells"]), 0)
        self.assertIn("import_phase6_manual_portals.py", ind["status_note"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
