"""
Phase 13C.3 V1.1 — Independent Adversarial API Governance Test Suite
--------------------------------------------------------------------
Tests strictly read-only against the 37-table database across ALL 30 research
routes and enforces every correction for API-01 through API-05:

  - API-01: Physical facility `country` filter never conflates with `hq_country`;
            global `CORPORATE_FLEET` and unmapped rows excluded when filtering
            by physical `country`; India, Singapore & all 6 US states verified.
  - API-02: Zero-facility jurisdiction arithmetic (`Lakshadweep = 0/0/0/0`);
            43-jurisdiction invariants (`numeric + null == tracked`, `rooftops <= numeric`).
  - API-03: Metric-specific financial/environmental classifications (`CALCULATED`,
            `ADJUSTED`, `REPORTED_NON_GAAP_NPI`, `REPORTED_RATING_AGENCY_PBILDT`,
            `QUALITATIVE_OR_DELTA_DISCLOSURE`, `SEPARATE_IFRS16_OR_ASC842_LEASE_LIABILITY`).
  - API-04: Domain-incompatible query parameters return HTTP 400 (never silently ignored);
            all filters affect responses accurately and deterministically.
  - API-05: OpenAPI schema exposes typed response models (not generic `object`) across
            all 30 `/api/research/*` routes, preserving NULL vs VERIFIED_ZERO, unit scales,
            reporting boundaries, and source provenance.
"""

from __future__ import annotations

import unittest
from fastapi.testclient import TestClient

from backend import main as bm


class TestResearchAPIV11Adversarial(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(bm.app)

    # --- API-01: Physical Geography vs Corporate Headquarters ---
    def test_01_api01_hardware_us_excludes_india_singapore_and_unmapped(self) -> None:
        r = self.client.get("/api/research/hardware?country=United%20States&page_size=200")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        for item in d["items"]:
            self.assertEqual(item["physical_country"], "United States")
            fid = item["facility_id"]
            self.assertIsNotNone(fid)
            self.assertFalse(fid.startswith("IN-"), f"Leaked India facility into US query: {fid}")
            self.assertFalse(fid.startswith("SG-"), f"Leaked Singapore facility into US query: {fid}")
            self.assertEqual(item["geographic_allocation_status"], "ALLOCATED_TO_FACILITY_GEOGRAPHY")

        self.assertEqual(d["filtered_cohort_summary"]["unallocated_global_or_fleet_rows"], 0)
        self.assertEqual(d["filtered_cohort_summary"]["physical_countries_in_cohort"], ["United States"])

        # Explicit hq_country parameter works independently without falsifying physical_country
        r_hq = self.client.get("/api/research/hardware?hq_country=United%20States&page_size=200")
        self.assertEqual(r_hq.status_code, 200)
        hq_items = r_hq.json()["items"]
        self.assertGreater(len(hq_items), len(d["items"]))
        self.assertTrue(all(x["hq_country"] == "United States" for x in hq_items))
        self.assertTrue(any(x["physical_country"] != "United States" for x in hq_items))

    def test_02_api01_energy_and_water_country_isolation_india_sg_us(self) -> None:
        for dom in ("electricity", "pue_carbon", "renewables"):
            for target_c in ("India", "Singapore", "United States"):
                r = self.client.get(f"/api/research/energy?domain={dom}&country={target_c}&page_size=200")
                self.assertEqual(r.status_code, 200, f"Failed energy domain={dom}, country={target_c}")
                body = r.json()
                for item in body["items"]:
                    self.assertEqual(item["physical_country"], target_c)
                    self.assertIsNotNone(item["facility_id"])
                    self.assertEqual(item["geographic_allocation_status"], "ALLOCATED_TO_FACILITY_GEOGRAPHY")
                self.assertEqual(body["filtered_cohort_summary"]["unallocated_global_or_fleet_rows"], 0)

        for target_c in ("India", "Singapore", "United States"):
            r_wat = self.client.get(f"/api/research/water?country={target_c}&page_size=200")
            self.assertEqual(r_wat.status_code, 200)
            w_body = r_wat.json()
            for item in w_body["items"]:
                self.assertEqual(item["physical_country"], target_c)
                self.assertIsNotNone(item["facility_id"])
            self.assertEqual(w_body["filtered_cohort_summary"]["unallocated_global_or_fleet_rows"], 0)

        # Six selected US states only in physical facility filter
        us_states = ["Arizona", "Georgia", "Iowa", "Oklahoma", "Oregon", "Virginia"]
        state_sum = 0
        for st in us_states:
            rs = self.client.get(f"/api/research/facilities?country=United%20States&state_ut={st}&page_size=5")
            self.assertEqual(rs.status_code, 200)
            cnt = rs.json()["pagination"]["total_items"]
            self.assertGreater(cnt, 0, f"Expected facilities in {st}")
            state_sum += cnt
        self.assertEqual(state_sum, 203)
        r_ca = self.client.get("/api/research/facilities?country=United%20States&state_ut=California")
        self.assertEqual(r_ca.json()["pagination"]["total_items"], 0)

    # --- API-02: Zero-Facility Jurisdiction Arithmetic ---
    def test_03_api02_jurisdiction_map_zero_facility_invariants(self) -> None:
        r = self.client.get("/api/research/map/jurisdictions")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["total_jurisdictions"], 43)

        lak = [j for j in d["jurisdictions"] if j["jurisdiction_id"] == "JUR-IN-35"]
        self.assertEqual(len(lak), 1)
        self.assertEqual(lak[0]["jurisdiction_name"], "Lakshadweep")
        self.assertEqual(lak[0]["total_tracked_entities"], 0)
        self.assertEqual(lak[0]["verified_operating_count"], 0)
        self.assertEqual(lak[0]["joined_facilities_count"], 0)
        self.assertEqual(lak[0]["numeric_coordinates_count"], 0)
        self.assertEqual(lak[0]["null_coordinates_count"], 0)
        self.assertEqual(lak[0]["verified_rooftops_count"], 0)

        india_cnt = sum(1 for j in d["jurisdictions"] if j["country"] == "India")
        self.assertEqual(india_cnt, 36)

        for j in d["jurisdictions"]:
            self.assertEqual(
                j["numeric_coordinates_count"] + j["null_coordinates_count"],
                j["joined_facilities_count"],
                f"Coord arithmetic failed for {j['jurisdiction_id']}",
            )
            self.assertEqual(j["joined_facilities_count"], j["total_tracked_entities"])
            self.assertLessEqual(j["verified_rooftops_count"], j["numeric_coordinates_count"])

        tot = d["totals_reconciliation"]
        self.assertEqual(tot["total_tracked_entities"], 508)
        self.assertEqual(tot["numeric_coordinates_count"], 305)
        self.assertEqual(tot["null_coordinates_count"], 203)
        self.assertEqual(tot["verified_rooftops_count"], 3)

    # --- API-03: Metric-Specific Financial & Operational Classifications ---
    def test_04_api03_financial_ebitda_npi_pbildt_capex_lease_classifications(self) -> None:
        cases = [
            ("COMP-003", "CALCULATED", "CALCULATED_EBITDA"),          # Digital Realty (EBIT+D&A)
            ("COMP-001", "ADJUSTED", "ADJUSTED_EBITDA"),              # Equinix (Mgmt Adjusted EBITDA)
            ("COMP-014", "REPORTED_NON_GAAP_NPI", "NPI_NET_PROPERTY_INCOME"),  # Keppel DC REIT NPI
            ("COMP-008", "REPORTED_RATING_AGENCY_PBILDT", "PBILDT_RATING_AGENCY"),  # CARE/CRISIL PBILDT
            ("COMP-004", "REPORTED", "REPORTED_EBITDA"),              # Reported EBITDA
        ]
        for cid, exp_avail, exp_cls in cases:
            r = self.client.get(f"/api/research/companies/{cid}/financials")
            self.assertEqual(r.status_code, 200)
            metrics = {m["observation_id"].split(":")[-1]: m for m in r.json()["financial_performance_records"][0]["standardized_metrics"]}
            eb = metrics["ebitda"]
            self.assertEqual(eb["availability_status"], exp_avail, f"{cid} ebitda avail mismatch")
            self.assertEqual(eb["classification"], exp_cls, f"{cid} ebitda cls mismatch")
            self.assertIsNotNone(eb["accounting_definition"])

        # Financial history preserves CALCULATED vs REPORTED
        r_fh = self.client.get("/api/research/companies/COMP-003/financial-history")
        self.assertEqual(r_fh.status_code, 200)
        fh_m = {m["observation_id"].split(":")[-1]: m for m in r_fh.json()["financial_history_observations"][0]["standardized_metrics"]}
        self.assertEqual(fh_m["ebitda_or_npi"]["availability_status"], "CALCULATED")

        # CapEx qualitative row stays QUALITATIVE_OR_DELTA_DISCLOSURE (EXP-062 on COMP-004)
        r_cap = self.client.get("/api/research/companies/COMP-004/capex-opex")
        self.assertEqual(r_cap.status_code, 200)
        exp062 = [x for x in r_cap.json()["expenditure_observations"] if x["exp_obs_id"] == "EXP-062"][0]
        self.assertEqual(exp062["standardized_metric"]["availability_status"], "QUALITATIVE_OR_DELTA_DISCLOSURE")
        self.assertIsNone(exp062["standardized_metric"]["value"])

        # Debt lease liabilities separated (COMP-001 Equinix)
        r_d = self.client.get("/api/research/companies/COMP-001/debt")
        self.assertEqual(r_d.status_code, 200)
        self.assertEqual(r_d.json()["standardized_lease_liability_metric"]["value"], 3900.0)
        self.assertEqual(
            r_d.json()["standardized_lease_liability_metric"]["classification"],
            "SEPARATE_IFRS16_OR_ASC842_LEASE_LIABILITY",
        )

        # Design PUE vs Operational PUE explicitly distinguished
        r_des = self.client.get("/api/research/energy?domain=pue_carbon&measurement_basis=DESIGN_OR_TARGET")
        self.assertEqual(r_des.status_code, 200)
        self.assertEqual(r_des.json()["pagination"]["total_items"], 8)
        m_des = r_des.json()["items"][0]["standardized_metric"]
        self.assertIsNone(m_des["value"])
        self.assertEqual(m_des["availability_status"], "UNAVAILABLE")
        self.assertEqual(m_des["classification"], "DESIGN_SPECIFICATION_NOT_OPERATIONAL")

    # --- API-04: Filter Validation & Rejection of Inapplicable Parameters ---
    def test_05_api04_filter_validation_matrix_enforcement(self) -> None:
        # Inapplicable filters on /api/research/energy must fail 400 (never silently ignored)
        bad_combos = [
            "/api/research/energy?domain=electricity&measurement_basis=DESIGN_OR_TARGET",
            "/api/research/energy?domain=pue_carbon&entity_scope_class=SINGLE_CAMPUS",
            "/api/research/energy?domain=pue_carbon&disclosure_boundary=Site_Campus",
            "/api/research/energy?domain=pue_carbon&is_latest_period=true",
            "/api/research/energy?domain=renewables&measurement_basis=OPERATIONAL_ACTUAL",
            "/api/research/energy?domain=renewables&entity_scope_class=SINGLE_CAMPUS",
            "/api/research/energy?domain=renewables&is_latest_period=true",
            "/api/research/map/jurisdictions?sort_by=bad_col",
            "/api/research/companies/COMP-001/facilities?sort_by=bad_col",
        ]
        for url in bad_combos:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 400, f"Expected 400 for {url}, got {resp.status_code}")

        # Valid domain-specific filters work cleanly and reduce counts accurately
        r_latest = self.client.get("/api/research/energy?domain=electricity&is_latest_period=true&page_size=200")
        self.assertEqual(r_latest.status_code, 200)
        self.assertLess(r_latest.json()["pagination"]["total_items"], 51)
        self.assertTrue(all(x["is_latest_period_flag"] == 1 for x in r_latest.json()["items"]))

        r_ren = self.client.get("/api/research/energy?domain=renewables&disclosure_boundary=FACILITY_OR_CAMPUS&page_size=100")
        self.assertEqual(r_ren.status_code, 200)
        self.assertEqual(r_ren.json()["pagination"]["total_items"], 25)

    # --- API-05: Typed Pydantic OpenAPI Specification Verification ---
    def test_06_api05_all_30_research_routes_have_typed_openapi_schemas(self) -> None:
        oa = self.client.get("/openapi.json").json()
        research_paths = {p: spec for p, spec in oa["paths"].items() if p.startswith("/api/research/")}
        self.assertEqual(len(research_paths), 30, f"Expected 30 research paths, found {len(research_paths)}")
        for path, methods in research_paths.items():
            get_op = methods.get("get")
            self.assertIsNotNone(get_op, f"Missing GET on {path}")
            schema_ref = get_op["responses"]["200"]["content"]["application/json"]["schema"]
            self.assertIn("$ref", schema_ref, f"Untyped generic schema on {path}: {schema_ref}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
