"""
Phase 18 — Gemini AI Chatbot Tool & Security Integration Test Suite.
Tests all 15 read-only tools, M1–M8 scientific calculation delegation,
groundwater/city accuracy, security guards, and backward compatibility.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from backend.main import app  # noqa: E402
from backend import gemini_chat_router as gcr  # noqa: E402


class TestPhase18GeminiChat(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_01_status_and_tools_registered(self) -> None:
        rs = self.client.get("/api/v2/chat/status")
        self.assertEqual(rs.status_code, 200)
        d = rs.json()
        self.assertEqual(d["tools_count"], 15)
        rt = self.client.get("/api/v2/chat/tools")
        self.assertEqual(rt.status_code, 200)
        self.assertEqual(len(rt.json()["tools"]), 15)

    def test_02_national_overview_v8(self) -> None:
        ctx = gcr.ToolContext()
        res = gcr.tool_get_national_overview({}, ctx)
        self.assertEqual(res["total_research_records"], 675)
        self.assertEqual(res["states_and_uts"], 36)
        self.assertEqual(res["revenue_districts"], 792)
        self.assertEqual(res["indian_metered_facility_electricity_rows"], 0)
        self.assertEqual(res["indian_metered_facility_water_rows"], 0)
        self.assertEqual(res["cea_v22_mainland_factors_fy2526_tco2_per_mwh"]["weighted_avg"], 0.675)

    def test_03_telangana_exact_operating_count(self) -> None:
        ctx = gcr.ToolContext()
        res = gcr.tool_count_facilities_by_region({"state_ut": "TG", "status_filter": "operating"}, ctx)
        self.assertEqual(res["total_research_records"], 44)
        self.assertEqual(res["operating_commercial_dcs"], 10)
        self.assertEqual(res["operating_government_dcs"], 3)
        self.assertEqual(res["total_proposed_operating_dcs"], 13)
        self.assertEqual(res["under_construction_projects"], 8)
        self.assertEqual(res["planned_or_proposed_projects"], 12)

    def test_04_hyderabad_nearby_and_search(self) -> None:
        ctx = gcr.ToolContext()
        nb = gcr.tool_find_nearby_data_centers({"location_or_entity_id": "Hyderabad", "radius_km": 50}, ctx)
        self.assertGreaterEqual(nb["mapped_nearby_count"], 5)
        self.assertGreaterEqual(nb["total_metro_records_incl_unmapped"], 25)
        sr = gcr.tool_search_data_centers({"city": "Hyd", "status_filter": "commercial"}, ctx)
        self.assertGreaterEqual(sr["total_india_v8_matches"], 5)

    def test_04b_nearby_geocoded_towns_no_hyderabad_substitution(self) -> None:
        ctx = gcr.ToolContext()
        # Suryapet within 50 km -> 0 facilities, must suggest larger radius & NOT substitute Hyderabad
        s50 = gcr.tool_find_nearby_data_centers({"location_or_entity_id": "Suryapet", "radius_km": 50}, ctx)
        self.assertIn("suryapet", s50["origin"].lower())
        self.assertEqual(s50["mapped_nearby_count"], 0)
        self.assertEqual(s50.get("suggested_larger_radius_km"), 250)
        # Suryapet within 250 km -> distances measured from Suryapet (~121.9 km to PDG HY1, NOT ~12 km!)
        s250 = gcr.tool_find_nearby_data_centers({"location_or_entity_id": "Suryapet", "radius_km": 250}, ctx)
        self.assertGreaterEqual(s250["mapped_nearby_count"], 5)
        self.assertGreater(s250["nearby_facilities"][0]["distance_km"], 100.0)
        # Kodad within 250 km -> nearest facility should be Vijayawada (~89 km), closer than Hyderabad (~160+ km)
        k250 = gcr.tool_find_nearby_data_centers({"location_or_entity_id": "Kodad", "radius_km": 250}, ctx)
        self.assertGreaterEqual(k250["mapped_nearby_count"], 5)
        self.assertGreater(k250["nearby_facilities"][0]["distance_km"], 70.0)
        self.assertLess(k250["nearby_facilities"][0]["distance_km"], 115.0)
        # Chennai & Bengaluru
        ch = gcr.tool_find_nearby_data_centers({"location_or_entity_id": "Chennai", "radius_km": 50}, ctx)
        bl = gcr.tool_find_nearby_data_centers({"location_or_entity_id": "Bengaluru", "radius_km": 50}, ctx)
        self.assertGreaterEqual(ch["mapped_nearby_count"], 10)
        self.assertGreaterEqual(bl["mapped_nearby_count"], 10)
        # Unresolvable bogus place -> asks clarification, never substitutes another city
        unk = gcr.tool_find_nearby_data_centers({"location_or_entity_id": "Zxqnonexistentplace999", "radius_km": 50}, ctx)
        self.assertEqual(unk.get("status"), "LOCATION_UNRESOLVED")

    def test_05_chennai_groundwater_no_singapore_leak(self) -> None:
        ctx = gcr.ToolContext()
        gw = gcr.tool_get_groundwater_conditions({"location_name": "Chennai"}, ctx)
        self.assertEqual(gw["classification"], "REGIONAL_CONTEXT")
        corr = gw["v8_recovered_2025_cgwb_records"]
        ch = next((r for r in corr if r["district_name"] == "Chennai"), None)
        self.assertIsNotNone(ch)
        self.assertEqual(ch["stage_of_extraction_pct"], 121.7)
        self.assertEqual(ch["cgwb_category"], "Over-Exploited")
        self.assertNotIn("singapore", str(gw).lower())

    def test_06_all_eight_models_and_math_delegation(self) -> None:
        ctx = gcr.ToolContext()
        # Registry
        mods = gcr.tool_get_mathematical_models({}, ctx)
        ids = {m["model_id"] for m in mods["models"]}
        for mid in ("M1", "M2", "M3", "M4", "M4-DYN", "M5", "M6", "M7", "M8"):
            self.assertIn(mid, ids)
        # M1 proxy capacity
        m1 = gcr.tool_run_scientific_calculation({"model_id": "M1", "racks": 1000}, ctx)
        self.assertIn("m1_capacity", m1)
        # M2 50 MW electricity — exact conventional 657,000 at 100% load + 427,050 at 65% + envelope explanation
        m2 = gcr.tool_run_scientific_calculation({"model_id": "M2", "it_mw": 50, "load_factor": 0.65, "pue": 1.5, "hours": 8760}, ctx)
        self.assertAlmostEqual(m2["m2_electricity"]["result"]["facility_electricity_mwh"], 427050.0, delta=5.0)
        self.assertAlmostEqual(m2["m2_conventional_reference"]["by_load_factor_mwh_yr"]["100_pct"], 657000.0, delta=1.0)
        self.assertIn("635,100", m2["m2_conventional_reference"]["envelope_explanation"])
        m2_100 = gcr.tool_run_scientific_calculation({"model_id": "M2", "it_mw": 50, "load_factor": 1.0, "pue": 1.5, "hours": 8760}, ctx)
        self.assertAlmostEqual(m2_100["m2_electricity"]["result"]["conventional_at_requested_load_mwh"], 657000.0, delta=1.0)
        # M6 location-based Scope 2 must NOT subtract renewable PPAs
        m6_0 = gcr.tool_run_scientific_calculation({"model_id": "M6", "it_mw": 20, "load_factor": 0.65, "pue": 1.5, "renewable_share_pct": 0, "state_ut": "Maharashtra"}, ctx)
        m6_30 = gcr.tool_run_scientific_calculation({"model_id": "M6", "it_mw": 20, "load_factor": 0.65, "pue": 1.5, "renewable_share_pct": 30, "state_ut": "Maharashtra"}, ctx)
        self.assertEqual(m6_0["m6_carbon"]["scope2_tonnes_co2_yr"], m6_30["m6_carbon"]["scope2_tonnes_co2_yr"])
        self.assertIn("market_based_separate_sensitivity", m6_30["m6_carbon"])
        # Chennai arithmetic discrepancy check (NOT claimed as confirmed rounding!)
        gw = gcr.tool_get_groundwater_conditions({"location_name": "Chennai"}, ctx)
        ch = next(r for r in gw["v8_recovered_2025_cgwb_records"] if r["district_name"] == "Chennai")
        self.assertEqual(ch["calculated_stage_from_rounded_mcm_pct"], 122.2)
        self.assertEqual(ch["rounding_difference_pp"], 0.5)
        self.assertIn("unverified", ch["arithmetic_difference_note"].lower())
        self.assertIn("Over-Exploited", gw["official_cgwb_classification_bands"])
        # Validation 4-tier taxonomy + no NREL ESIF in purged summary + V8 vs Recovery V1 separation
        val = gcr.tool_get_validation_results({}, ctx)
        self.assertIn("validation_tiers", val)
        t4 = val["validation_tiers"]["4_indian_facility_level_validation"]
        self.assertEqual(t4["original_v8_db_counts"]["verified_metered_electricity_rows"], 0)
        self.assertEqual(t4["scientific_input_recovery_v1_overlay"]["recovered_electricity_rows_count"], 8)
        self.assertEqual(t4["scientific_input_recovery_v1_overlay"]["recovered_water_rows_count"], 8)
        self.assertEqual(t4["scientific_input_recovery_v1_overlay"]["indian_lhs_rhs_validation_checks_count"], 5)
        for row in val["validation_tiers"]["1_international_validation_untouched_holdout"]["purged_holdout_summary"]:
            self.assertNotIn("nrel", str(row).lower())
            self.assertNotIn("esif", str(row).lower())
        # M3 climate PUE
        m3 = gcr.tool_run_scientific_calculation({"model_id": "M3", "city_hub": "Hyderabad", "load_factor": 0.65}, ctx)
        self.assertIn("m3_pue", m3)
        # M4 + M5 + M6 + M7 + M8 pipeline
        all_m = gcr.tool_run_scientific_calculation({
            "model_id": "ALL", "it_mw": 20, "load_factor": 0.65, "pue": 1.5,
            "city_hub": "Chennai", "state_ut": "Tamil Nadu", "planned_it_mw": 30,
        }, ctx)
        self.assertIn("m4_water", all_m)
        self.assertIn("m5_indirect_water", all_m)
        self.assertIn("m6_carbon", all_m)
        self.assertIn("m7_groundwater", all_m)
        self.assertIn("m8_future_demand", all_m)
        # Island restriction on M6
        isl = gcr.tool_run_scientific_calculation({
            "model_id": "M6", "it_mw": 5, "state_ut": "Andaman and Nicobar Islands",
        }, ctx)
        self.assertIn("m6_carbon", isl)
        self.assertIsNone(isl["m6_carbon"].get("result"))
        # Missing input abstention
        abst = gcr.tool_run_scientific_calculation({"model_id": "M2"}, ctx)
        self.assertEqual(abst["classification"], "INSUFFICIENT_DATA")
        self.assertIn("Insufficient input data", abst["message"])

    def test_07_compare_company_climate_sources_validation_eligibility(self) -> None:
        ctx = gcr.ToolContext()
        comp = gcr.tool_compare_facilities({"entity_ids": ["CtrlS Hyderabad DC1", "STTGDC HYD1"]}, ctx)
        self.assertEqual(len(comp["compared_ids"]), 2)
        co = gcr.tool_get_company_profile({"company_name": "Sify"}, ctx)
        self.assertGreaterEqual(len(co["indian_measured_portfolio_disclosures"]), 1)
        clim = gcr.tool_get_climate_and_environment({"location_name": "Chennai"}, ctx)
        self.assertGreaterEqual(len(clim["v8_regional_climate_hubs"]), 1)
        src = gcr.tool_get_research_sources({"topic_or_entity_id": "CEA"}, ctx)
        self.assertGreaterEqual(len(src["scientific_literature_coefficients"]), 1)
        val = gcr.tool_get_validation_results({}, ctx)
        self.assertIn("0.35 L/kWh", val["key_failure_note"])
        elig = gcr.tool_check_facility_model_eligibility({"entity_id": "NAT-DC-0447"}, ctx)
        self.assertIn("eligibility", elig)
        concerns = gcr.tool_get_global_community_concerns({}, ctx)
        self.assertGreaterEqual(concerns["count"], 5)

    def test_08_security_and_fallback_guards(self) -> None:
        gcr._chat_v2_rate_hits.clear()
        self.assertEqual(self.client.post("/api/v2/chat", json={"message": "   "}).status_code, 400)
        self.assertEqual(self.client.post("/api/v2/chat", json={"message": "x" * 2100}).status_code, 400)
        self.assertEqual(self.client.get("/api/v2/chat/status", headers={"Origin": "https://evil.example"}).status_code, 403)
        remote = TestClient(app, client=("203.0.113.99", 50000))
        self.assertEqual(remote.get("/api/v2/chat/status").status_code, 403)
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            fb = self.client.post("/api/v2/chat", json={"message": "How many operating data centers are in Telangana?"})
            self.assertEqual(fb.status_code, 200)
            self.assertEqual(fb.json()["mode"], "deterministic_sqlite_fallback")
            self.assertIn("10", fb.json()["answer"])
        # Rate limit check
        gcr._chat_v2_rate_hits.clear()
        with patch.object(gcr, "CHAT_V2_RATE_LIMIT", 2), patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            self.assertEqual(self.client.post("/api/v2/chat", json={"message": "hi 1"}).status_code, 200)
            self.assertEqual(self.client.post("/api/v2/chat", json={"message": "hi 2"}).status_code, 200)
            self.assertEqual(self.client.post("/api/v2/chat", json={"message": "hi 3"}).status_code, 429)


if __name__ == "__main__":
    unittest.main(verbosity=2)
