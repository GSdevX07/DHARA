"""
Phase 16C — Independent Comprehensive India Research Map & Security Test Suite.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from backend.main import app  # noqa: E402
from backend import india_research_router  # noqa: E402


class TestPhase16CIndiaResearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_01_baseline_coverage_exact_counts(self) -> None:
        r = self.client.get("/api/v2/research/india/coverage?include_enrichment=false")
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertEqual(d["jurisdictions_total"], 36)
        self.assertEqual(d["states_count"], 28)
        self.assertEqual(d["union_territories_count"], 8)
        self.assertEqual(d["revenue_districts"], 792)
        self.assertEqual(d["total_admin_district_records"], 796)
        self.assertEqual(d["canonical_india_records"], 654)
        self.assertEqual(d["deduplicated_tracked_entities_reconciled"], 639)
        self.assertEqual(len(d["excluded_or_external_hosted_15"]), 15)
        self.assertEqual(d["national_proposed_operating"], 184)
        self.assertEqual(d["commercial_operating_physical"], 131)
        self.assertEqual(d["government_operating_physical"], 53)
        self.assertEqual(d["academic_hpc_subset"], 114)
        self.assertEqual(d["public_location_records"], 65)
        self.assertEqual(d["additional_research_references"], 169)
        self.assertEqual(d["alternate_coordinate_overrides"], 5)
        self.assertEqual(d["baseline_display_locations"], 234)
        self.assertEqual(d["display_locations_total"], 234)
        self.assertEqual(d["baseline_distinct_coordinates"], 155)
        self.assertEqual(d["distinct_coordinates_total"], 155)
        self.assertEqual(d["baseline_index_only_records"], 420)
        self.assertEqual(d["index_only_records_total"], 420)
        self.assertEqual(d["exact_location_records"], 1)
        self.assertEqual(d["web_evidence_linked_records"], 132)
        self.assertEqual(d["reconciled_district_assignments"], 634)
        self.assertEqual(d["unresolved_or_multi_district"], 20)
        self.assertEqual(d["flag_disagreements_original"], 91)
        self.assertIsNone(d["actual_production_eligibility"])

    def test_02_enriched_coverage_delta(self) -> None:
        r = self.client.get("/api/v2/research/india/coverage?include_enrichment=true")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["baseline_display_locations"], 234)
        self.assertEqual(d["phase16c_enrichment_applied"], 7)
        self.assertEqual(d["display_locations_total"], 241)
        self.assertEqual(d["index_only_records_total"], 413)
        self.assertEqual(d["exact_location_records"], 1)

    def test_03_map_geojson_no_duplicates_and_alternates(self) -> None:
        r = self.client.get("/api/v2/research/india/map?include_enrichment=false")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        feats = d["features"]
        self.assertEqual(len(feats), 654)
        cids = [f["properties"]["canonical_entity_id"] for f in feats]
        self.assertEqual(len(cids), len(set(cids)))
        plotted = [f for f in feats if f["geometry"] is not None]
        self.assertEqual(len(plotted), 234)
        coords = {tuple(f["geometry"]["coordinates"]) for f in plotted}
        self.assertEqual(len(coords), 155)
        self.assertEqual(len(d["alternate_overrides"]), 5)
        # Ensure labels never count as facility points
        labels = d["region_labels"]["features"]
        self.assertEqual(len(labels), 36)
        self.assertFalse(any(l["properties"].get("facility_point") for l in labels))
        # Ensure zero academic or sensitive display points
        for f in plotted:
            p = f["properties"]
            self.assertEqual(int(p.get("academic_subset") or 0), 0)
            self.assertFalse(str(p.get("coordinate_status") or "").startswith("SENSITIVE"))
        # Maharashtra & Lakshadweep exact baseline verification
        mh = [f for f in feats if f["properties"]["jurisdiction_id"] == "JUR-IN-14"]
        self.assertEqual(len(mh), 73)
        self.assertEqual(sum(1 for f in mh if f["properties"]["is_public_marker"]), 32)
        self.assertEqual(sum(1 for f in mh if f["geometry"] is not None), 58)
        ld = [f for f in feats if f["properties"]["jurisdiction_id"] == "JUR-IN-35"]
        self.assertEqual(len(ld), 5)
        self.assertEqual(sum(1 for f in ld if f["geometry"] is not None), 0)

    def test_04_public_map_contract_untouched(self) -> None:
        r = self.client.get("/api/v2/national/map/geojson")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(len(d["features"]), 654)
        non_null = [f for f in d["features"] if f.get("geometry") is not None]
        self.assertEqual(len(non_null), 65)
        self.assertEqual(len(d["features"]) - len(non_null), 589)
        exact = [f for f in non_null if int(f["properties"].get("exact_distance_calculation_eligibility") or 0) == 1]
        self.assertEqual(len(exact), 1)
        # Ensure zero private overlay fields leaked into public endpoint
        sample_p = d["features"][0]["properties"]
        self.assertNotIn("raw_state_json", sample_p)
        self.assertNotIn("enrichment_locality", sample_p)
        self.assertNotIn("local_override_coords_lonlat", sample_p)

    def test_05_chandigarh_transfers_no_double_count(self) -> None:
        r = self.client.get("/api/v2/research/india/facilities?jurisdiction_id=JUR-IN-30&page_size=50")
        self.assertEqual(r.status_code, 200)
        ch_fids = {x["historical_facility_id"] for x in r.json()["items"]}
        self.assertIn("IN-HR-005", ch_fids)
        self.assertIn("IN-HR-014", ch_fids)
        r_hr = self.client.get("/api/v2/research/india/facilities?jurisdiction_id=JUR-IN-08&page_size=50")
        hr_fids = {x["historical_facility_id"] for x in r_hr.json()["items"]}
        self.assertNotIn("IN-HR-005", hr_fids)
        self.assertNotIn("IN-HR-014", hr_fids)

    def test_06_district_exact_key_and_unresolved_bucket(self) -> None:
        rd = self.client.get("/api/v2/research/india/districts")
        self.assertEqual(rd.status_code, 200)
        dd = rd.json()
        self.assertEqual(dd["total_items"], 792)
        self.assertEqual(dd["reconciled_records_sum"], 634)
        self.assertEqual(dd["unresolved_or_multi_area_records"], 20)
        ru = self.client.get("/api/v2/research/india/facilities?district_key=__UNRESOLVED__&page_size=100")
        self.assertEqual(ru.status_code, 200)
        self.assertEqual(ru.json()["pagination"]["total_items"], 20)

    def test_07_facility_detail_no_raw_private_json(self) -> None:
        for fid in ("IN-MH-039", "IN-WB-002", "IN-DL-001", "IN-HR-014", "IN-KA-020"):
            r = self.client.get(f"/api/v2/research/india/facilities/{fid}")
            self.assertEqual(r.status_code, 200, fid)
            txt = r.text
            self.assertNotIn("raw_state_json", txt)
            d = r.json()
            self.assertIsNone(d["actual_production_eligibility"])
            self.assertIn("identity", d)
            self.assertIn("technical_capacity", d)
            self.assertIn("electricity_and_sustainability", d)
            self.assertIn("water_and_groundwater", d)
            self.assertIn("financial_and_corporate", d)
            self.assertIn("research_verification", d)
        # Verify IN-WB-002 has flag reconciliation entry
        wb = self.client.get("/api/v2/research/india/facilities/IN-WB-002").json()
        self.assertIsNotNone(wb["research_verification"]["flag_reconciliation"])
        self.assertEqual(wb["research_verification"]["flag_reconciliation"]["original_national_flag"], 1)
        self.assertEqual(wb["research_verification"]["flag_reconciliation"]["original_state_flag"], 0)
        # Verify IN-DL-001 reports alternate override
        dl = self.client.get("/api/v2/research/india/facilities/IN-DL-001").json()
        self.assertTrue(dl["identity"]["is_alternate_override"])
        self.assertIsNotNone(dl["identity"]["public_coords_lonlat"])
        self.assertIsNotNone(dl["identity"]["local_override_coords_lonlat"])

    def test_08_zero_truncation_up_and_tripura(self) -> None:
        # UP has 150 CGWB district-year rows (previously truncated at LIMIT 120)
        r_up = self.client.get("/api/v2/research/india/state-resources/JUR-IN-26")
        self.assertEqual(r_up.status_code, 200)
        self.assertEqual(r_up.json()["section_totals"]["groundwater_district_year"], 150)
        self.assertEqual(len(r_up.json()["groundwater_district_year"]), 150)
        # Tripura has 55 IMD climate rows (previously truncated at LIMIT 30)
        r_tr = self.client.get("/api/v2/research/india/state-resources/JUR-IN-25")
        self.assertEqual(r_tr.status_code, 200)
        self.assertEqual(r_tr.json()["section_totals"]["climate"], 55)
        self.assertEqual(len(r_tr.json()["climate"]), 55)
        # Also verify national_v2_router state-detail no longer truncates UP or Tripura
        rn_up = self.client.get("/api/v2/national/state-detail/JUR-IN-26")
        self.assertEqual(rn_up.status_code, 200)
        self.assertEqual(len(rn_up.json()["groundwater_district_year"]), 150)
        rn_tr = self.client.get("/api/v2/national/state-detail/JUR-IN-25")
        self.assertEqual(rn_tr.status_code, 200)
        self.assertEqual(len(rn_tr.json()["climate"]), 55)

    def test_09_all_36_states_and_csv_export(self) -> None:
        rs = self.client.get("/api/v2/research/india/states")
        self.assertEqual(rs.status_code, 200)
        items = rs.json()["items"]
        self.assertEqual(len(items), 36)
        rc = self.client.get("/api/v2/research/india/export-csv?jurisdiction_id=JUR-IN-14&include_enrichment=false")
        self.assertEqual(rc.status_code, 200)
        lines = [ln for ln in rc.text.splitlines() if ln.strip()]
        self.assertEqual(len(lines), 74)  # header + 73 Maharashtra records

    def test_10_security_loopback_origin_and_param_guards(self) -> None:
        # Untrusted Origin rejected
        r_org = self.client.get("/api/v2/research/india/coverage", headers={"Origin": "https://evil.example.com"})
        self.assertEqual(r_org.status_code, 403)
        # Untrusted Host rejected
        r_host = self.client.get("/api/v2/research/india/coverage", headers={"Host": "public.example.com"})
        self.assertEqual(r_host.status_code, 403)
        # Unknown query param rejected
        r_unk = self.client.get("/api/v2/research/india/facilities?bogus_param=1")
        self.assertEqual(r_unk.status_code, 400)
        # Global disable toggle respected
        old = os.environ.get("ENABLE_PRIVATE_INDIA_RESEARCH")
        try:
            os.environ["ENABLE_PRIVATE_INDIA_RESEARCH"] = "false"
            r_dis = self.client.get("/api/v2/research/india/coverage")
            self.assertEqual(r_dis.status_code, 403)
        finally:
            if old is None:
                os.environ.pop("ENABLE_PRIVATE_INDIA_RESEARCH", None)
            else:
                os.environ["ENABLE_PRIVATE_INDIA_RESEARCH"] = old
        # Remote IP rejected
        remote_client = TestClient(app, client=("203.0.113.55", 54321))
        r_rem = remote_client.get("/api/v2/research/india/coverage")
        self.assertEqual(r_rem.status_code, 403)

    def test_11_flag_and_location_audit_endpoints(self) -> None:
        rf = self.client.get("/api/v2/research/india/flag-reconciliation")
        self.assertEqual(rf.status_code, 200)
        self.assertEqual(rf.json()["total_discrepancies"], 91)
        rl = self.client.get("/api/v2/research/india/location-audit")
        self.assertEqual(rl.status_code, 200)
        self.assertEqual(rl.json()["baseline_missing_total"], 420)
        self.assertEqual(rl.json()["phase16c_recovered_count"], 7)

    def test_12_hash_guard_detects_bad_sha256(self) -> None:
        old = os.environ.get("INDIA_RESEARCH_DB_SHA256")
        try:
            os.environ["INDIA_RESEARCH_DB_SHA256"] = "0" * 64
            india_research_router._verified_hash_cache.clear()
            r = self.client.get("/api/v2/research/india/coverage")
            self.assertEqual(r.status_code, 503)
        finally:
            if old is None:
                os.environ.pop("INDIA_RESEARCH_DB_SHA256", None)
            else:
                os.environ["INDIA_RESEARCH_DB_SHA256"] = old
            india_research_router._verified_hash_cache.clear()


if __name__ == "__main__":
    unittest.main(verbosity=2)
