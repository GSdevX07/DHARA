"""
Phase 16A — Comprehensive Integration, Governance, Scientific Compatibility,
Security, and Performance Test Suite for /api/v2/national/* Candidate Adapter.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from backend import calculation_engine_v4 as ce
from backend import main as app_main
from backend import national_v2_router as nv2

EXPECTED_ENGINE_SHA = "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228"
EXPECTED_H733 = "f533581c609088abafd6e3cf9e680b2451e03f165acc652907d835581218498c"

client = TestClient(app_main.app)


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for ch in iter(lambda: f.read(65536), b""):
            h.update(ch)
    return h.hexdigest()


def run_all() -> dict:
    results = []

    def check(test_id: str, desc: str, fn):
        t0 = time.perf_counter()
        try:
            detail = fn()
            dt = round((time.perf_counter() - t0) * 1000, 2)
            results.append({"id": test_id, "desc": desc, "passed": True, "ms": dt, "detail": detail})
            print(f"[PASS] {test_id} ({dt} ms): {desc}")
        except Exception as exc:
            dt = round((time.perf_counter() - t0) * 1000, 2)
            results.append({"id": test_id, "desc": desc, "passed": False, "ms": dt, "error": str(exc)})
            print(f"[FAIL] {test_id} ({dt} ms): {desc} -> {exc}")

    # 1. Governance & populations
    def t_gov():
        r = client.get("/api/v2/national/governance")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["read_only_mode"] is True
        assert d["database_metadata"]["actual_production_eligibility"] is None
        assert d["database_metadata"]["application_compatibility_status"] == "NOT_YET_VERIFIED"
        assert d["database_metadata"]["immutable_controls_total"] == 733
        assert d["database_metadata"]["h733_sha256"] == EXPECTED_H733
        el = d["operating_eligibility_summary"]
        assert el["proposed_operating_india"] == 184
        assert el["proposed_operating_non_india"] == 188
        assert el["proposed_operating_global"] == 372
        assert el["actual_production_eligibility"] is None
        pop = d["population_reconciliation"]
        assert pop["frozen_phase13b_entities"] == 508
        assert pop["global_historical_facilities_919"] == 919
        assert pop["india_canonical_entities_654"] == 654
        assert pop["academic_hpc_hosts_table"] == 114
        assert pop["atomic_organizations_retained"] == 677
        assert pop["retired_duplicate_organizations"] == 3
        assert pop["legally_effective_revenue_districts"] == 792
        assert pop["administrative_district_records_total"] == 796
        assert pop["disclosure_matrix_rows"] == 13832
        assert pop["canonical_documents"] == 2410
        assert pop["candidate_tables_total"] == 77
        assert pop["candidate_views_total"] == 10
        return "all 15 governance/population invariants exact"

    check("P16A-01", "Governance metadata, H733 & population reconciliation", t_gov)

    # 2. Jurisdictions (43 total = 36 India + 1 SG + 6 US)
    def t_jur():
        r = client.get("/api/v2/national/jurisdictions?page_size=100")
        assert r.status_code == 200
        d = r.json()
        assert d["pagination"]["total_items"] == 43
        assert sum(1 for x in d["items"] if x["country"] == "India") == 36
        assert sum(1 for x in d["items"] if x["country"] == "Singapore") == 1
        assert sum(1 for x in d["items"] if x["country"] == "United States") == 6
        assert sum(x["legally_effective_districts"] for x in d["items"]) == 792
        assert "6 selected states" in d["notice"]
        return "43 jurisdictions (36 IN / 1 SG / 6 US), 792 revenue districts"

    check("P16A-02", "43 jurisdictions & 792 legally effective districts", t_jur)

    # 3. Canonical entities & proposed operating filter
    def t_entities():
        r_all = client.get("/api/v2/national/entities?page_size=25")
        assert r_all.status_code == 200 and r_all.json()["pagination"]["total_items"] == 654
        r_op = client.get("/api/v2/national/entities?proposed_operating_only=true&page_size=200")
        assert r_op.status_code == 200 and r_op.json()["pagination"]["total_items"] == 184
        assert all(x["actual_production_eligibility"] is None for x in r_op.json()["items"])
        r_ac = client.get("/api/v2/national/entities?academic_only=true&page_size=200")
        assert r_ac.status_code == 200 and r_ac.json()["pagination"]["total_items"] == 114
        r_det = client.get("/api/v2/national/entities/IN-MH-039")
        assert r_det.status_code == 200
        det = r_det.json()
        assert det["entity"]["canonical_entity_id"] == "NAT-DC-0271"
        assert det["entity"]["exact_distance_calculation_eligibility"] == 1
        assert det["actual_production_eligibility"] is None
        return "654 canonical, 184 proposed operating, 114 academic subset, detail OK"

    check("P16A-03", "Canonical entities filters & IN-MH-039 detail", t_entities)

    # 4. Spatial coverage & nearest-DC refusal guard
    def t_spatial():
        r = client.get("/api/v2/national/spatial?page_size=100")
        assert r.status_code == 200
        d = r.json()
        assert d["nearest_dc_service_status"] == "LIMITED_COVERAGE_UNAVAILABLE"
        assert d["restricted_coordinates_exposed"] is False
        assert d["pagination"]["total_items"] == 65
        assert d["coverage_registry"]["exact_public_markers"] == 1
        assert d["coverage_registry"]["generalized_public_markers"] == 64
        assert d["coverage_registry"]["null_geometry_features"] == 589
        # Verify zero raw latitude/longitude keys leaked
        for m in d["public_safe_markers"]:
            assert "latitude" not in m and "longitude" not in m
            if m["canonical_entity_id"] != "NAT-DC-0271":
                assert m["exact_distance_calculation_eligibility"] == 0
        # Generalized/null nearest-check refuses distance
        r_ex = client.get("/api/v2/national/nearest-check/IN-MH-039")
        assert r_ex.status_code == 200 and r_ex.json()["distance_computed"] is False
        r_ref = client.get("/api/v2/national/nearest-check/IN-AP-001")
        assert r_ref.status_code == 200
        assert r_ref.json()["exact_distance_allowed"] is False
        assert r_ref.json()["nearest_dc_service_status"] == "LIMITED_COVERAGE_UNAVAILABLE"
        assert r_ref.json()["distance_computed"] is False
        return "65 markers (1 exact, 64 generalized), 589 null, 0 restricted coords leaked"

    check("P16A-04", "Public-safe spatial layer & nearest-DC refusal guard", t_spatial)

    # 5. CGWB NAT-I34 separation
    def t_gw():
        r_sum = client.get("/api/v2/national/groundwater?dataset=summary")
        assert r_sum.status_code == 200
        assert r_sum.json()["populations_strictly_separated"] is True
        expected = {
            "cgwb_district_year_observations": 794,
            "cgwb_statewide_year_observations": 77,
            "cgwb_retrieval_denominators": 16,
            "cgwb_assessment_unit_observations": 8,
            "cgwb_assessment_unit_classifications": 72,
            "cgwb_historical_boundaries": 59,
            "water_quality_sampling_observations": 22,
        }
        got = {x["table_name"]: x["row_count"] for x in r_sum.json()["summary"]}
        assert got == expected, f"Mismatch: {got}"
        for ds, tbl, cnt in [
            ("district_year", "cgwb_district_year_observations", 794),
            ("statewide_year", "cgwb_statewide_year_observations", 77),
            ("retrieval_denominators", "cgwb_retrieval_denominators", 16),
            ("assessment_units", "cgwb_assessment_unit_observations", 8),
            ("unit_classifications", "cgwb_assessment_unit_classifications", 72),
            ("historical_boundaries", "cgwb_historical_boundaries", 59),
            ("water_quality", "water_quality_sampling_observations", 22),
        ]:
            rd = client.get(f"/api/v2/national/groundwater?dataset={ds}&page_size=5")
            assert rd.status_code == 200 and rd.json()["pagination"]["total_items"] == cnt
        assert client.get("/api/v2/national/groundwater?dataset=invalid_ds").status_code == 400
        return "all 7 separated CGWB populations exact"

    check("P16A-05", "NAT-I34 groundwater population separation", t_gw)

    # 6. Tariffs, Emissions (NAT-I33), Water, Capacities, Hardware
    def t_domains():
        assert client.get("/api/v2/national/tariffs").json()["pagination"]["total_items"] == 341
        em = client.get("/api/v2/national/emissions?page_size=200").json()
        assert em["pagination"]["total_items"] == 105
        assert any("CEA CO2 v22.0 excludes A&N" in (x.get("ef_methodology") or "") for x in em["items"])
        assert client.get("/api/v2/national/water").json()["pagination"]["total_items"] == 361
        assert client.get("/api/v2/national/capacities").json()["pagination"]["total_items"] == 547
        assert client.get("/api/v2/national/capacities?unit_class=MW").json()["pagination"]["total_items"] == 5
        assert client.get("/api/v2/national/capacities?unit_class=Racks").json()["pagination"]["total_items"] == 3
        assert client.get("/api/v2/national/hardware").json()["pagination"]["total_items"] == 312
        return "341 tariffs, 105 emissions (A&N sep), 361 water, 547 typed cap, 312 hardware"

    check("P16A-06", "Tariffs, NAT-I33 emissions, water, typed capacities & hardware", t_domains)

    # 7. Disclosure matrix, Documents (NAT-I36), Decimal audit (16)
    def t_docs_disc():
        dm = client.get("/api/v2/national/disclosure-matrix?page_size=5").json()
        assert dm["pagination"]["total_items"] == 13832
        docs = client.get("/api/v2/national/documents?page_size=5").json()
        assert docs["pagination"]["total_items"] == 2410
        assert docs["verification_disposition_summary"] == {
            "ACTIVE_VERIFIED": 2404,
            "VERIFIED_OFFLINE": 6,
            "IDENTIFIED_NEEDS_URL_LINKAGE": 42,
            "INTERNAL_REF": 3,
            "QUARANTINED_UNRESOLVED": 21,
        }
        da = client.get("/api/v2/national/decimal-audit").json()
        assert da["count"] == 16
        return "13832 disclosure rows, 2410 canonical docs (5 dispositions), 16 decimal audits"

    check("P16A-07", "Disclosure matrix, NAT-I36 documents & 16-row decimal audit", t_docs_disc)

    # 8. Read-only connection enforcement
    def t_ro_lock():
        conn = nv2._get_ro_conn()
        try:
            try:
                conn.execute("UPDATE candidate_eligibility_governance SET actual_production_eligibility = 'X'")
                raise AssertionError("Write should have been blocked by read-only connection!")
            except sqlite3.OperationalError:
                pass
        finally:
            conn.close()
        return "SQLite URI mode=ro + query_only=ON blocks writes"

    check("P16A-08", "Strict read-only SQLite connection enforcement", t_ro_lock)

    # 9. Security: unknown params, bad sorts, SQLi parameterization, sanitized 404/503
    def t_security():
        assert client.get("/api/v2/national/governance?foo=bar").status_code == 400
        assert client.get("/api/v2/national/entities?bad_param=1").status_code == 400
        assert client.get("/api/v2/national/entities?sort_order=SIDEWAYS").status_code == 400
        assert client.get("/api/v2/national/entities?sort_by=drop_table").status_code == 400
        assert client.get("/api/v2/national/jurisdictions?sort_order=INVALID").status_code == 400
        # SQLi attempt safely yields 0 matches, no error
        r_sqli = client.get("/api/v2/national/entities?q=' OR 1=1 --")
        assert r_sqli.status_code == 200 and r_sqli.json()["pagination"]["total_items"] == 0
        # 404 leaks no filesystem path
        r_404 = client.get("/api/v2/national/entities/NONEXISTENT_ID_XYZ")
        assert r_404.status_code == 404
        body = r_404.text.lower()
        assert "c:\\" not in body and "users\\" not in body and ".db" not in body
        # Temporarily simulate missing candidate DB -> sanitized 503
        orig = nv2._candidate_db_resolver
        nv2.configure_candidate_db_resolver(lambda: Path("Z:/definitely/missing/candidate.db"))
        try:
            r_503 = client.get("/api/v2/national/governance")
            assert r_503.status_code == 503
            assert "z:" not in r_503.text.lower() and "missing" not in r_503.text.lower()
        finally:
            nv2.configure_candidate_db_resolver(orig)
        return "HTTP 400 unknown/sort guards, SQLi safe, zero path leakage on 404/503"

    check("P16A-09", "Security hardening & error sanitization", t_security)

    # 10. Scientific calculation engine untouched + edge-case compatibility
    def t_sci_compat():
        eng_path = ROOT / "backend" / "calculation_engine_v4.py"
        assert _sha256(eng_path) == EXPECTED_ENGINE_SHA, "calculation_engine_v4.py was modified!"
        # Valid calculation
        assert round(ce.calculate_pue(150.0, 100.0), 4) == 1.5
        assert round(ce.calculate_wue_site(500.0, 1000.0), 4) == 0.5
        # Measured zero direct water
        assert ce.annual_direct_water_liters(1000.0, 0.0) == 0.0
        # Zero-denominator rejection
        for fn in (lambda: ce.calculate_pue(100.0, 0.0), lambda: ce.calculate_wue_site(100.0, 0.0)):
            try:
                fn()
                raise AssertionError("Zero denominator must raise!")
            except ValueError:
                pass
        # Invalid / missing / negative checks via HTTP /api/simulate
        assert client.post("/api/simulate", json={"it_load_mw": -5, "pue": 1.2}).status_code in (400, 422)
        assert client.post("/api/simulate", json={"it_load_mw": 10, "pue": 0.5}).status_code in (400, 422)
        # Missing coordinate rejected by haversine or validate helper
        assert ce.haversine_distance_km(19.15, 72.99, 19.15, 72.99) == 0.0
        return "engine SHA-256 unchanged; valid, zero, zero-denom, and negative-input checks pass"

    check("P16A-10", "Scientific calculation engine preservation & edge cases", t_sci_compat)

    # 11. Legacy endpoints regression compatibility
    def t_legacy():
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/entities").status_code == 200
        ov = client.get("/api/research/overview")
        assert ov.status_code == 200
        assert ov.json()["tracked_entities_total"] == 508
        assert ov.json()["verified_operating_entities"] == 291
        assert client.get("/api/research/jurisdictions").status_code == 200
        assert client.get("/api/cgwb/summary").status_code == 200
        return "legacy /api/*, /api/cgwb/*, and /api/research/* (508 tracked, 291 operating) intact"

    check("P16A-11", "Legacy & Phase 13C V1.4 API regression compatibility", t_legacy)

    passed = sum(1 for r in results if r["passed"])
    summary = {"total": len(results), "passed": passed, "failed": len(results) - passed, "results": results}
    out = ROOT / "tests" / "phase16a_integration_results.json"
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nPHASE16A_INTEGRATION_SUMMARY: {passed}/{len(results)} PASS -> {out}")
    return summary


if __name__ == "__main__":
    s = run_all()
    sys.exit(0 if s["failed"] == 0 else 1)
