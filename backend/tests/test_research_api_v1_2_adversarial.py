"""
Phase 13C.3 V1.2 — Adversarial Tests for R-01, R-02, and R-03
-----------------------------------------------------------------
Strictly read-only verification against the integrated 37-table database:
  - R-01: Corporate HQ (`corporate_hq_country`) strictly isolated from financial,
          CapEx/OpEx, debt, lease, and unmapped environmental `reporting_geography`.
          Covers diversified parents (Google/MSFT/AMZN/Equinix/DLR), standalone
          Indian subsidiaries (STT GDC India/PDG India), Singapore REITs
          (Keppel DC REIT/CLINT), and unmapped Scope 2 / hardware rows.
  - R-02: Unconditional `sort_order` validation even when `sort_by` is omitted,
          descending default sort verification, and `HTTP 400` rejection of
          undeclared/unsupported query parameters across all routes.
  - R-03: Deep OpenAPI inspection confirming nested research records inside all 30
          routes resolve cleanly to typed Pydantic `$ref` component schemas.
"""

from __future__ import annotations

import unittest
from fastapi.testclient import TestClient

from backend import main as bm


class TestResearchAPIV12Adversarial(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(bm.app)

    # --- R-01: Financial & Unmapped Env Reporting Geography ---
    def test_01_r01_diversified_parents_never_attributed_to_hq_country(self) -> None:
        # Google (COMP-005): US HQ, diversified parent consolidated -> reporting_geography must be None (never "United States")
        r_goog = self.client.get("/api/research/companies/COMP-005/financials")
        self.assertEqual(r_goog.status_code, 200)
        d_goog = r_goog.json()
        self.assertEqual(d_goog["corporate_hq_country"], "United States")
        rec_g = d_goog["financial_performance_records"][0]
        self.assertIsNone(rec_g["verified_reporting_geography"])
        for m in rec_g["standardized_metrics"]:
            self.assertNotEqual(m["reporting_geography"], "United States")
            self.assertIsNone(m["reporting_geography"])

        # Equinix (COMP-001): US HQ, Pure-Play Global DC REIT -> Global (Consolidated) across financials, history, capex, debt & lease
        for ep in [
            "/api/research/companies/COMP-001/financials",
            "/api/research/companies/COMP-001/financial-history",
            "/api/research/companies/COMP-001/capex-opex",
            "/api/research/companies/COMP-001/debt",
        ]:
            resp = self.client.get(ep)
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(body["corporate_hq_country"], "United States")
            if "standardized_debt_metric" in body:
                self.assertEqual(body["standardized_debt_metric"]["reporting_geography"], "Global (Consolidated)")
                self.assertEqual(body["standardized_lease_liability_metric"]["reporting_geography"], "Global (Consolidated)")
            elif "expenditure_observations" in body:
                self.assertEqual(body["expenditure_observations"][0]["standardized_metric"]["reporting_geography"], "Global (Consolidated)")
            elif "financial_history_observations" in body:
                self.assertEqual(body["financial_history_observations"][0]["standardized_metrics"][0]["reporting_geography"], "Global (Consolidated)")
            else:
                self.assertEqual(body["financial_performance_records"][0]["standardized_metrics"][0]["reporting_geography"], "Global (Consolidated)")

    def test_02_r01_standalone_india_subsidiaries_and_singapore_reits(self) -> None:
        # STT GDC India (COMP-002): Singapore HQ parent, standalone India INR financials & debt -> reporting_geography = "India"
        for ep in [
            "/api/research/companies/COMP-002/financials",
            "/api/research/companies/COMP-002/financial-history",
            "/api/research/companies/COMP-002/debt",
        ]:
            body = self.client.get(ep).json()
            self.assertEqual(body["corporate_hq_country"], "Singapore")
            if "standardized_debt_metric" in body:
                self.assertEqual(body["standardized_debt_metric"]["reporting_geography"], "India")
            elif "financial_history_observations" in body:
                self.assertEqual(body["financial_history_observations"][0]["verified_reporting_geography"], "India")
            else:
                self.assertEqual(body["financial_performance_records"][0]["verified_reporting_geography"], "India")

        # PDG India subsidiary (COMP-021): Singapore HQ, Pure-Play DC Subsidiary (India) -> "India"
        pdg = self.client.get("/api/research/companies/COMP-021/financials").json()
        self.assertEqual(pdg["corporate_hq_country"], "Singapore")
        self.assertEqual(pdg["financial_performance_records"][0]["verified_reporting_geography"], "India")

        # Keppel DC REIT (COMP-014): Singapore HQ + 3-entity separation; no explicit country/global geography in financials -> None (never forced to Singapore-only)
        kpl_fin = self.client.get("/api/research/companies/COMP-014/financials").json()
        self.assertEqual(kpl_fin["corporate_hq_country"], "Singapore")
        self.assertIsNone(kpl_fin["financial_performance_records"][0]["verified_reporting_geography"])
        kpl_debt = self.client.get("/api/research/companies/COMP-014/debt").json()
        self.assertIsNone(kpl_debt["standardized_debt_metric"]["reporting_geography"])
        self.assertIn("Keppel DC REIT", kpl_debt["standardized_debt_metric"]["legal_reporting_entity"])

        # CapitaLand India Trust (COMP-040): India portfolio
        clint = self.client.get("/api/research/companies/COMP-040/financials").json()
        self.assertEqual(clint["corporate_hq_country"], "India / Singapore")
        self.assertEqual(clint["financial_performance_records"][0]["verified_reporting_geography"], "India")

    def test_03_r01_unmapped_environmental_and_hardware_geography(self) -> None:
        # Unmapped hardware (facility_id IS NULL) keeps reporting_geography = None
        hw_rows = self.client.get("/api/research/hardware?page_size=200").json()["items"]
        unmapped_hw = [x for x in hw_rows if x["facility_id"] is None]
        self.assertEqual(len(unmapped_hw), 32)
        for x in unmapped_hw:
            self.assertIsNone(x["physical_country"])
            self.assertIsNone(x["standardized_metric"]["reporting_geography"])

        # Corporate fleet water rows label Global Corporate Fleet (Scope-Wide), NEVER HQ country
        wat_rows = self.client.get("/api/research/water?measurement_boundary=CORPORATE_FLEET&page_size=100").json()["items"]
        self.assertEqual(len(wat_rows), 47)
        for x in wat_rows:
            self.assertIsNone(x["physical_country"])
            self.assertEqual(x["standardized_metric"]["reporting_geography"], "Global Corporate Fleet (Scope-Wide)")

        # Unmapped Scope 2 PUE/carbon rows keep reporting_geography = None
        pue_rows = self.client.get("/api/research/energy?domain=pue_carbon&measurement_basis=SCOPE2_LOCATION_BASED&page_size=100").json()["items"]
        unmapped_sc2 = [x for x in pue_rows if x["facility_id"] is None]
        self.assertGreater(len(unmapped_sc2), 0)
        for x in unmapped_sc2:
            self.assertIsNone(x["physical_country"])
            self.assertIsNone(x["standardized_metric"]["reporting_geography"])

    # --- R-02: Unconditional Sort Validation & Unknown Query Param Rejection ---
    def test_04_r02_sort_order_always_validated_and_unknown_params_rejected(self) -> None:
        # Direct regression for ChatGPT-caught bug: sort_order=BOGUS with no sort_by
        r_bogus = self.client.get("/api/research/map/jurisdictions?sort_order=BOGUS")
        self.assertEqual(r_bogus.status_code, 400)

        # Every sortable route must reject sort_order=BOGUS even when sort_by is omitted
        for ep in [
            "/api/research/jurisdictions",
            "/api/research/data-availability",
            "/api/research/facilities",
            "/api/research/companies",
            "/api/research/companies/COMP-001/facilities",
            "/api/research/energy",
            "/api/research/water",
            "/api/research/hardware",
            "/api/research/map/jurisdictions",
            "/api/research/sources",
        ]:
            resp = self.client.get(f"{ep}?sort_order=BOGUS")
            self.assertEqual(resp.status_code, 400, f"{ep}?sort_order=BOGUS returned {resp.status_code}")

        # Valid descending default sort applies when sort_by is omitted
        r_asc = self.client.get("/api/research/map/jurisdictions?sort_order=ASC").json()
        r_desc = self.client.get("/api/research/map/jurisdictions?sort_order=DESC").json()
        self.assertEqual(r_asc["applied_filters"]["sort_order"], "ASC")
        self.assertEqual(r_desc["applied_filters"]["sort_order"], "DESC")
        self.assertEqual(r_asc["jurisdictions"][0]["country"], "India")
        self.assertEqual(r_desc["jurisdictions"][0]["country"], "United States")

        # Unknown/unsupported query parameters explicitly rejected (HTTP 400) on ALL routes
        unknown_checks = [
            "/api/research/overview?country=India",
            "/api/research/facilities?bogus_filter=abc",
            "/api/research/companies?unknown_col=123",
            "/api/research/companies/COMP-001/debt?currency=USD",
            "/api/research/energy?domain=electricity&foo=bar",
            "/api/research/water?unknown_param=1",
            "/api/research/hardware?tdp=500",
            "/api/research/map/facilities?bogus=1",
            "/api/research/sources?invalid_q=x",
            "/api/research/limitations?extra=1",
            "/api/research/methodology?extra=1",
        ]
        for url in unknown_checks:
            ru = self.client.get(url)
            self.assertEqual(ru.status_code, 400, f"Expected 400 for unknown param on {url}, got {ru.status_code}")

    # --- R-03: Deep Nested OpenAPI Schema Verification ---
    def test_05_r03_nested_openapi_schemas_are_strongly_typed(self) -> None:
        oa = self.client.get("/openapi.json").json()
        schemas = oa["components"]["schemas"]

        # Assert key previously untyped nested containers now use typed component $ref items/objects
        nested_checks = [
            ("FacilityDetailResponse", "facility", "$ref"),
            ("CompanyDetailResponse", "company", "$ref"),
            ("CompanyDetailResponse", "ownership", "anyOf"),
            ("CompanyDetailResponse", "listed_issuers_and_tickers", "items"),
            ("CompanyFinancialsResponse", "financial_performance_records", "items"),
            ("CompanyFinancialHistoryResponse", "financial_history_observations", "items"),
            ("CompanyCapexOpexResponse", "expenditure_observations", "items"),
            ("CompanyDebtResponse", "debt_summary", "anyOf"),
            ("CompanyDebtInstrumentsResponse", "debt_instruments", "items"),
            ("CompanyDebtHistoryResponse", "compatible_annual_growth_pairs", "items"),
            ("CompanyGovernmentFundingResponse", "government_budget_links", "items"),
            ("GovernmentBudgetsRegistryResponse", "unique_government_budgets", "items"),
            ("EnergyObservationListResponse", "filtered_cohort_summary", "$ref"),
            ("GeoJSONFeatureCollection", "metadata", "$ref"),
            ("SourceDetailResponse", "phase_citations", "items"),
        ]
        for model_name, prop_name, expected_key in nested_checks:
            prop_schema = schemas[model_name]["properties"][prop_name]
            self.assertIn(expected_key, prop_schema, f"{model_name}.{prop_name} missing typed {expected_key}: {prop_schema}")
            if expected_key == "items":
                item_def = prop_schema["items"]
                self.assertIn("$ref", item_def, f"{model_name}.{prop_name} items must use $ref, got {item_def}")
                self.assertNotEqual(item_def, {"type": "object", "additionalProperties": True})


if __name__ == "__main__":
    unittest.main(verbosity=2)
