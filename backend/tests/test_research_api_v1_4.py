"""
Comprehensive Read-Only Research API & Governance Test Suite (Phase 13C.3)
--------------------------------------------------------------------------
Verifies all 30 `/api/research/*` endpoints, all 20 mandatory research governance
controls, invalid IDs/filters, SQL injection resilience, pagination, empty sets,
NULL vs verified-zero semantics, native currencies, reporting boundaries,
provenance, and all 6 governance views.

Strictly read-only: performs zero mutations to the SQLite database.
"""

from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from backend import main as bm


class TestResearchAPIV14(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(bm.app)

    def test_01_overview_exact_baseline_counts_and_country_denominators(self) -> None:
        r = self.client.get("/api/research/overview")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["tracked_entities_total"], 508)
        self.assertEqual(d["verified_operating_entities"], 291)
        self.assertEqual(d["non_operating_or_context_entities"], 217)
        self.assertEqual(d["canonical_operators_total"], 75)
        self.assertEqual(d["jurisdictions_total"], 43)
        self.assertEqual(d["jurisdictions_by_country"], {"India": 36, "Singapore": 1, "United States": 6})
        self.assertEqual(
            d["us_covered_states_only"],
            ["Arizona", "Georgia", "Iowa", "Oklahoma", "Oregon", "Virginia"],
        )
        self.assertIn("Lakshadweep (JUR-IN-35)", d["india_zero_facility_jurisdictions"])
        self.assertEqual(d["coordinates_summary"]["numeric_coordinate_pairs"], 305)
        self.assertEqual(d["coordinates_summary"]["null_coordinate_pairs"], 203)
        self.assertEqual(d["coordinates_summary"]["verified_rooftop_coordinates"], 3)
        self.assertEqual(d["electricity_observation_rows_total"], 51)
        scopes = {x["entity_scope_class"]: x["unique_disclosure_entities"] for x in d["electricity_unique_entity_coverage"]}
        self.assertEqual(scopes, {"OWNED_METRO_CLUSTER": 6, "SINGLE_CAMPUS": 8})
        self.assertEqual(sum(scopes.values()), 14)
        self.assertEqual(
            d["debt_company_status_counts"],
            {"PARTIAL": 6, "REPORTED": 40, "UNAVAILABLE": 28, "VERIFIED_ZERO": 1},
        )
        self.assertEqual(d["debt_instruments_total"], 65)
        self.assertEqual(d["debt_instrument_operators_count"], 38)
        self.assertEqual(d["unique_government_budgets_count"], 10)
        self.assertEqual(d["global_sources_total"], 656)
        self.assertEqual(d["phase_source_citations_total"], 725)

    def test_02_jurisdictions_and_geographic_restrictions(self) -> None:
        r_all = self.client.get("/api/research/jurisdictions?page_size=100")
        self.assertEqual(r_all.status_code, 200)
        j_all = r_all.json()
        self.assertEqual(j_all["pagination"]["total_items"], 43)

        r_in = self.client.get("/api/research/jurisdictions?country=India&page_size=50")
        self.assertEqual(r_in.status_code, 200)
        self.assertEqual(r_in.json()["pagination"]["total_items"], 36)
        lak = [x for x in r_in.json()["items"] if x["jurisdiction_id"] == "JUR-IN-35"]
        self.assertEqual(len(lak), 1)
        self.assertEqual(lak[0]["jurisdiction_name"], "Lakshadweep")
        self.assertEqual(lak[0]["total_tracked_entities"], 0)

        r_us = self.client.get("/api/research/jurisdictions?country=United%20States&page_size=20")
        self.assertEqual(r_us.status_code, 200)
        us_names = sorted(x["jurisdiction_name"] for x in r_us.json()["items"])
        self.assertEqual(us_names, ["Arizona", "Georgia", "Iowa", "Oklahoma", "Oregon", "Virginia"])

    def test_03_data_availability_filters_and_null_vs_zero_separation(self) -> None:
        r = self.client.get("/api/research/data-availability?page_size=10")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["pagination"]["total_items"], 583)

        r_comp = self.client.get("/api/research/data-availability?entity_level=COMPANY&page_size=100")
        self.assertEqual(r_comp.status_code, 200)
        self.assertEqual(r_comp.json()["pagination"]["total_items"], 75)

        r_bad = self.client.get("/api/research/data-availability?entity_level=INVALID")
        self.assertEqual(r_bad.status_code, 400)

    def test_04_facilities_inventory_filters_pagination_and_profile_endpoints(self) -> None:
        r1 = self.client.get("/api/research/facilities?page=1&page_size=25&sort_by=facility_id&sort_order=ASC")
        r2 = self.client.get("/api/research/facilities?page=2&page_size=25&sort_by=facility_id&sort_order=ASC")
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        d1, d2 = r1.json(), r2.json()
        self.assertEqual(d1["pagination"]["total_items"], 508)
        ids1 = {x["facility_id"] for x in d1["items"]}
        ids2 = {x["facility_id"] for x in d2["items"]}
        self.assertEqual(len(ids1), 25)
        self.assertEqual(len(ids2), 25)
        self.assertTrue(ids1.isdisjoint(ids2))

        # Operating vs rooftop verified filters
        r_op = self.client.get("/api/research/facilities?master_segment=Verified_Operating_Physical&page_size=5")
        self.assertEqual(r_op.json()["pagination"]["total_items"], 291)
        r_roof = self.client.get("/api/research/facilities?rooftop_verified_only=true&page_size=10")
        self.assertEqual(r_roof.json()["pagination"]["total_items"], 3)

        # NULL coordinates retained in inventory (203), numeric (305)
        r_null = self.client.get("/api/research/facilities?has_coordinates=false&page_size=5")
        self.assertEqual(r_null.json()["pagination"]["total_items"], 203)
        r_num = self.client.get("/api/research/facilities?has_coordinates=true&page_size=5")
        self.assertEqual(r_num.json()["pagination"]["total_items"], 305)

        # Detail, energy, water, hardware, sources for real records
        self.assertEqual(self.client.get("/api/research/facilities/IN-MH-001").status_code, 200)
        r_en = self.client.get("/api/research/facilities/US-IA-DC-008/energy")
        self.assertEqual(r_en.status_code, 200)
        self.assertGreaterEqual(len(r_en.json()["electricity_observations"]), 1)
        self.assertEqual(r_en.json()["electricity_observations"][0]["standardized_metric"]["classification"], "Operator_Reported")

        r_wt = self.client.get("/api/research/facilities/US-IA-DC-001/water")
        self.assertEqual(r_wt.status_code, 200)
        self.assertGreaterEqual(len(r_wt.json()["water_observations"]), 1)

        r_hw = self.client.get("/api/research/facilities/IN-MH-014/hardware")
        self.assertEqual(r_hw.status_code, 200)
        for hw in r_hw.json()["hardware_records"]:
            self.assertEqual(hw["no_kwh_conversion_flag"], 1)
            self.assertEqual(hw["synthetic_electricity_prohibited_flag"], 1)
            self.assertIsNone(hw["synthetic_electricity_estimate_kwh"])

        r_src = self.client.get("/api/research/facilities/US-IA-DC-008/sources")
        self.assertEqual(r_src.status_code, 200)
        self.assertGreaterEqual(r_src.json()["registered_sources_count"], 1)

    def test_05_map_endpoints_geojson_and_spatial_eligibility(self) -> None:
        r_map = self.client.get("/api/research/map/facilities")
        self.assertEqual(r_map.status_code, 200)
        geo = r_map.json()
        self.assertEqual(geo["type"], "FeatureCollection")
        self.assertEqual(geo["metadata"]["total_inventory_facilities"], 508)
        self.assertEqual(geo["metadata"]["total_numeric_coordinate_pairs"], 305)
        self.assertEqual(geo["metadata"]["excluded_null_coordinate_pairs"], 203)
        self.assertEqual(geo["metadata"]["verified_rooftop_coordinates_total"], 3)
        self.assertEqual(len(geo["features"]), 305)
        for feat in geo["features"]:
            lon, lat = feat["geometry"]["coordinates"]
            self.assertIsInstance(lon, float)
            self.assertIsInstance(lat, float)
            self.assertIn("canonical_nearest_dc_tier", feat["properties"])
            self.assertIn("canonical_gw_spatial_tier", feat["properties"])

        r_map_roof = self.client.get("/api/research/map/facilities?rooftop_verified_only=true")
        self.assertEqual(len(r_map_roof.json()["features"]), 3)

        r_mj = self.client.get("/api/research/map/jurisdictions")
        self.assertEqual(r_mj.status_code, 200)
        self.assertEqual(r_mj.json()["total_jurisdictions"], 43)

    def test_06_company_debt_railtel_keppel_multicurrency_and_instruments(self) -> None:
        r_cos = self.client.get("/api/research/companies?page_size=100")
        self.assertEqual(r_cos.status_code, 200)
        self.assertEqual(r_cos.json()["pagination"]["total_items"], 75)

        # RailTel (COMP-034) verified zero debt = 0.0 distinct from NULL
        r_rt = self.client.get("/api/research/companies/COMP-034/debt")
        self.assertEqual(r_rt.status_code, 200)
        rt = r_rt.json()
        self.assertEqual(rt["debt_summary"]["debt_availability_code"], "VERIFIED_ZERO")
        self.assertEqual(rt["debt_summary"]["total_conventional_borrowings"], 0.0)
        self.assertEqual(rt["standardized_debt_metric"]["value"], 0.0)
        self.assertEqual(rt["standardized_debt_metric"]["availability_status"], "VERIFIED_ZERO")

        # Keppel (COMP-014) 3-entity separation & separate FY2025 vs Sep 2026 debt snapshots
        r_kpl_own = self.client.get("/api/research/companies/COMP-014/ownership")
        self.assertEqual(r_kpl_own.status_code, 200)
        sep = r_kpl_own.json()["entity_boundary_separation"]
        self.assertIn("Keppel Data Centres Holding", sep["operating_entity_legal_name"])
        self.assertIn("Keppel DC REIT", sep["debt_reporting_entity_name"])
        self.assertIn("Keppel Ltd.", sep["ultimate_parent_name"])

        r_kpl_debt = self.client.get("/api/research/companies/COMP-014/debt")
        self.assertEqual(r_kpl_debt.status_code, 200)
        aux_ids = {x["aux_debt_id"]: (x["metric_value_numeric"], x["currency"], x["as_of_date_or_period"]) for x in r_kpl_debt.json()["debt_auxiliary_schedules"]}
        self.assertEqual(aux_ids["AUXD-114"][0], 2375.6)
        self.assertEqual(aux_ids["AUXD-115"][0], 2800.0)

        # COMP-012 Amazon DEBT-BD-013 multi-currency components & undrawn revolver DEBT-LN-013 excluded from additive outstanding view
        r_amz_inst = self.client.get("/api/research/companies/COMP-012/debt-instruments")
        self.assertEqual(r_amz_inst.status_code, 200)
        amz_i = r_amz_inst.json()
        self.assertEqual(len(amz_i["multi_currency_components"]), 3)
        self.assertEqual(
            {c["currency"] for c in amz_i["multi_currency_components"]},
            {"USD", "EUR", "CHF"},
        )
        add_ids = {x["instrument_id"] for x in amz_i["additive_outstanding_instruments_view"]}
        self.assertNotIn("DEBT-LN-013", add_ids)
        self.assertNotIn("DEBT-BD-013", add_ids)

        # Multi-currency company financials (STT GDC COMP-002 INR vs SGD split)
        r_fin = self.client.get("/api/research/companies/COMP-002/financials")
        self.assertEqual(r_fin.status_code, 200)
        self.assertGreaterEqual(len(r_fin.json()["multi_currency_split_observations"]), 1)

        # All other company endpoints succeed
        for suffix in ["", "/facilities", "/financial-history", "/capex-opex", "/debt-history"]:
            resp = self.client.get(f"/api/research/companies/COMP-001{suffix}")
            self.assertEqual(resp.status_code, 200, f"Failed COMP-001{suffix}")

        # Compatible annual debt growth view excludes interim observations (e.g. DBTH-010)
        r_dh = self.client.get("/api/research/companies/COMP-003/debt-history")
        self.assertEqual(r_dh.status_code, 200)
        for pair in r_dh.json()["compatible_annual_growth_pairs"]:
            self.assertEqual(pair["later_fiscal_year_num"] - pair["prior_fiscal_year_num"], 1)

    def test_07_government_budgets_nic_dedup_uttarakhand_and_puducherry(self) -> None:
        r = self.client.get("/api/research/government-budgets")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["unique_budgets_count"], 10)
        self.assertEqual(d["entity_budget_links_count"], 24)
        by_id = {b["unique_budget_id"]: b for b in d["unique_government_budgets"]}
        self.assertEqual(by_id["BUDGET-NIC-001"]["budget_amount_native"], 1595.0)
        self.assertEqual(by_id["BUDGET-NIC-001"]["linked_entities_count"], 3)
        self.assertEqual(by_id["BUDGET-NIC-001"]["counting_flag_sum"], 1)
        self.assertEqual(by_id["BUDGET-UK-001A"]["budget_amount_native"], 40.0)
        self.assertEqual(by_id["BUDGET-UK-001B"]["budget_amount_native"], 25.0)
        self.assertEqual(by_id["BUDGET-PY-001"]["budget_amount_native"], 29.69)
        self.assertEqual(by_id["BUDGET-PY-001"]["actual_expenditure_status"], "UNAVAILABLE")

        r_comp_gf = self.client.get("/api/research/companies/COMP-052/government-funding")
        self.assertEqual(r_comp_gf.status_code, 200)
        self.assertEqual(r_comp_gf.json()["government_budget_links"][0]["unique_budget_amount_counting_flag"], 1)

    def test_08_domain_energy_water_hardware_and_sources_endpoints(self) -> None:
        for dom, expected_total in [("electricity", 51), ("pue_carbon", 71), ("renewables", 41)]:
            resp = self.client.get(f"/api/research/energy?domain={dom}&page_size=5")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["pagination"]["total_items"], expected_total)

        r_wat = self.client.get("/api/research/water?page_size=5")
        self.assertEqual(r_wat.status_code, 200)
        self.assertEqual(r_wat.json()["pagination"]["total_items"], 84)

        r_hw = self.client.get("/api/research/hardware?page_size=5")
        self.assertEqual(r_hw.status_code, 200)
        self.assertEqual(r_hw.json()["pagination"]["total_items"], 82)
        for item in r_hw.json()["items"]:
            self.assertIsNone(item["synthetic_electricity_estimate_kwh"])

        r_src = self.client.get("/api/research/sources?page_size=10")
        self.assertEqual(r_src.status_code, 200)
        self.assertEqual(r_src.json()["pagination"]["total_items"], 656)
        r_s1 = self.client.get("/api/research/sources/GSRC-0001")
        self.assertEqual(r_s1.status_code, 200)
        self.assertGreaterEqual(r_s1.json()["phase_citations_count"], 1)

        r_lim = self.client.get("/api/research/limitations")
        self.assertEqual(r_lim.status_code, 200)
        self.assertEqual(r_lim.json()["total_governance_rules"], 20)

        r_meth = self.client.get("/api/research/methodology")
        self.assertEqual(r_meth.status_code, 200)
        self.assertEqual(len(r_meth.json()["platform_database_architecture"]["governance_views"]), 6)

    def test_09_invalid_ids_filters_empty_results_and_sqli_resilience(self) -> None:
        # 404 unknown IDs
        self.assertEqual(self.client.get("/api/research/facilities/NONEXISTENT-999").status_code, 404)
        self.assertEqual(self.client.get("/api/research/companies/NONEXISTENT-999").status_code, 404)
        self.assertEqual(self.client.get("/api/research/sources/NONEXISTENT-999").status_code, 404)

        # 400 / 422 invalid parameters
        self.assertEqual(self.client.get("/api/research/facilities?sort_by=drop_table").status_code, 400)
        self.assertEqual(self.client.get("/api/research/facilities?sort_order=SIDEWAYS").status_code, 400)
        self.assertEqual(self.client.get("/api/research/energy?domain=nuclear").status_code, 400)
        self.assertEqual(self.client.get("/api/research/facilities?page=0").status_code, 422)
        self.assertEqual(self.client.get("/api/research/facilities?page_size=500").status_code, 422)

        # Empty valid query returns 200 with 0 items cleanly
        r_empty = self.client.get("/api/research/facilities?country=Antarctica")
        self.assertEqual(r_empty.status_code, 200)
        self.assertEqual(r_empty.json()["pagination"]["total_items"], 0)
        self.assertEqual(r_empty.json()["items"], [])

        # SQL injection payloads safely parameterized (never mutate or leak rows)
        sqli = "'; DROP TABLE facilities; --"
        r_sqli1 = self.client.get("/api/research/facilities", params={"search": sqli})
        self.assertEqual(r_sqli1.status_code, 200)
        self.assertEqual(r_sqli1.json()["pagination"]["total_items"], 0)

        r_sqli2 = self.client.get("/api/research/facilities", params={"country": "' OR '1'='1"})
        self.assertEqual(r_sqli2.status_code, 200)
        self.assertEqual(r_sqli2.json()["pagination"]["total_items"], 0)

        self.assertEqual(self.client.get(f"/api/research/companies/{sqli}").status_code, 404)

        # Verify facilities still intact (508 rows)
        with closing(sqlite3.connect(f"file:{bm.DB_PATH}?mode=ro", uri=True)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM facilities").fetchone()[0], 508)


if __name__ == "__main__":
    unittest.main(verbosity=2)
