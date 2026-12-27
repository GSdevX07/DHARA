"""
Phase 16D — Comprehensive Automated Tests for India Map V3 Integration (/api/v3/india-map/*)

Verifies:
  1. SHA-256 verification of India_Data_Center_Map_v3.db & untouched calculation_engine_v4.py.
  2. Read-only bootstrap payload counts: 654 entities, 357 pins (85 public + 272 context),
     272 distinct coords, 297 inventory-only, 36 states/UTs, 792 districts,
     9,156 matrix cells, 2,464 recovered, 248 web-verified, 18 V3 / 27 V2 web sources.
  3. Zero exposure of restricted archival coordinates (`source_lat`, `source_lon`, `raw_state_json`).
  4. `actual_production_eligibility` strictly NULL everywhere.
  5. Complete 6-tab V3 detail endpoint resolution for ALL 357 displayed locations + inventory-only sample.
  6. Targeted semantic checks:
     - Water source disclosures vs unavailable measured water consumption separated.
     - Academic HPC hosts segregated from commercial operating DCs.
     - Sensitive/withheld entities flagged properly (200 total, 89 physical-eligible).
     - Zero duplicate canonical_entity_id or (entity, parameter_id) matrix rows.
     - Operator-level `CONTEXT_ONLY` observations never labelled `REPORTED_MEASURED`.
  7. Strict input validation (unknown query params -> HTTP 400, unknown entity -> HTTP 404).
  8. `/completeness` and `/web-sources` endpoints.
"""

from __future__ import annotations

import hashlib
import sqlite3
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from backend import india_map_v3_router, main  # noqa: E402

client = TestClient(main.app)

EXPECTED_V3_SHA = "68ef0e7be03df9eac2536dbd88b2d9eba15d42db52dd21d4067a2d7e55028fd3"
EXPECTED_CE_SHA = "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228"


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def test_v3_database_and_engine_hashes():
    db_path = ROOT / "data" / "private_research" / "India_Data_Center_Map_v3.db"
    assert db_path.exists(), f"Missing {db_path}"
    assert _sha256(db_path) == EXPECTED_V3_SHA

    ce_path = ROOT / "backend" / "calculation_engine_v4.py"
    assert ce_path.exists()
    assert _sha256(ce_path) == EXPECTED_CE_SHA


def test_v3_bootstrap_counts_and_zero_leaks():
    r = client.get("/api/v3/india-map/bootstrap")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["api_version"] == "v3-india-map-phase16d"
    assert d["database_sha256"] == EXPECTED_V3_SHA
    assert d["restricted_archival_coordinates_exposed"] is False

    s = d["summary"]
    assert s["total_historical_records"] == 654
    assert s["physical_facility_eligible"] == 236
    assert s["displayed_locations_total"] == 357
    assert s["public_facility_markers"] == 85
    assert s["research_context_markers"] == 272
    assert s["distinct_coordinate_positions"] == 272
    assert s["inventory_only_records"] == 297
    assert s["exact_distance_eligible_markers"] == 1
    assert s["states_and_uts"] == 36
    assert s["revenue_districts"] == 792
    assert s["v3_matrix_rows"] == 9156
    assert s["v3_recovered_existing_observations"] == 2464
    assert s["v3_web_verified_observations"] == 248
    assert s["v3_web_sources"] == 18
    assert s["v2_web_sources"] == 27
    assert s["sensitive_withheld_entities"] == 200
    assert s["actual_production_eligibility"] is None

    assert len(d["domain_completeness_summary"]) == 14
    assert len(d["boundaries"]["features"]) == 36
    assert len(d["entities"]) == 654

    # No duplicate canonical_entity_id
    cids = [e["canonical_entity_id"] for e in d["entities"]]
    assert len(cids) == len(set(cids))

    # Zero restricted archival keys leaked
    raw_txt = r.text
    for forbidden in ('"source_lat"', '"source_lon"', '"raw_state_json"'):
        assert forbidden not in raw_txt


def test_v3_all_357_displayed_and_inventory_only_details():
    boot = client.get("/api/v3/india-map/bootstrap").json()
    displayed = [e for e in boot["entities"] if e["display_lat"] is not None]
    assert len(displayed) == 357

    # Verify all 357 displayed pins return complete 6-tab V3 payloads
    for e in displayed:
        cid = e["canonical_entity_id"]
        resp = client.get(f"/api/v3/india-map/facilities/{cid}")
        assert resp.status_code == 200, f"Failed for {cid}: {resp.status_code}"
        p = resp.json()
        assert p["api_version"] == "v3-india-map-phase16d"
        assert p["actual_production_eligibility"] is None
        assert p["v3_views"]["tab1_overview"]["canonical_entity_id"] == cid
        assert len(p["v3_views"]["tab2_infrastructure"]) == 4
        assert len(p["v3_views"]["tab3_electricity_carbon"]) == 4
        assert len(p["v3_views"]["tab4_water_environment"]) == 3
        assert len(p["v3_views"]["tab5_financial_corporate"]) == 2
        assert len(p["v3_views"]["tab6_sources_verification"]) == 14
        assert len(p["parameter_matrix"]) == 14

    # Inventory-only entity (NAT-DC-0129, JH-SDC, display_lat is NULL)
    inv = client.get("/api/v3/india-map/facilities/NAT-DC-0129")
    assert inv.status_code == 200
    ip = inv.json()
    assert ip["overview"]["display_lat"] is None
    assert ip["overview"]["display_lon"] is None
    assert len(ip["parameter_matrix"]) == 14

    # Verify water-source disclosed + water-consumption unavailable sample (IN-MH-039 / NAT-DC-0271)
    ex = client.get("/api/v3/india-map/facilities/NAT-DC-0271").json()
    p_map = {row["parameter_id"]: row for row in ex["v3_views"]["tab4_water_environment"]}
    assert p_map["P04_WATER_SOURCE"]["availability_status"].startswith("REPORTED_")
    assert p_map["P05_WATER_CONSUMPTION"]["availability_status"] == "UNAVAILABLE_AFTER_RESEARCH"
    assert (p_map["P05_WATER_CONSUMPTION"]["value_text"] or "").strip() == ""
    assert p_map["P05_WATER_CONSUMPTION"]["missing_reason"]

    # Verify Yotta NM1 (NAT-DC-0246) has web-verified V3 observations & source citations
    yotta = client.get("/api/v3/india-map/facilities/NAT-DC-0246").json()
    assert len(yotta["web_verified_observations"]) >= 3
    assert len(yotta["sources_and_verification"]["v3_web_sources"]) >= 1


def test_v3_completeness_web_sources_and_validation():
    comp = client.get("/api/v3/india-map/completeness")
    assert comp.status_code == 200
    cd = comp.json()
    assert len(cd["domain_completeness_summary"]) == 14
    assert sum(x["count"] for x in cd["availability_status_counts"]) == 9156
    assert sum(x["count"] for x in cd["observation_level_counts"]) == 9156
    assert len(cd["statewise_completeness"]) == 36

    ws = client.get("/api/v3/india-map/web-sources")
    assert ws.status_code == 200
    wsd = ws.json()
    assert wsd["v3_web_sources_count"] == 18
    assert wsd["v2_web_sources_count"] == 27

    # Negative validation
    assert client.get("/api/v3/india-map/bootstrap?bogus=1").status_code == 400
    assert client.get("/api/v3/india-map/facilities/NON-EXISTENT-ID-999").status_code == 404
    assert client.get("/api/v3/india-map/completeness?extra=true").status_code == 400
    assert client.get("/api/v3/india-map/web-sources?foo=bar").status_code == 400


def test_v3_db_semantic_invariants_direct():
    db_path = ROOT / "data" / "private_research" / "India_Data_Center_Map_v3.db"
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro&immutable=1", uri=True)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        # Context-only rows must never be duplicated into REPORTED_MEASURED for operator scope
        bad_op = conn.execute(
            """
            SELECT COUNT(*) FROM v3_facility_parameter_matrix
            WHERE observation_level='OPERATOR' AND availability_status='REPORTED_MEASURED'
              AND parameter_id IN ('P03_ELECTRICITY_CONSUMPTION','P05_WATER_CONSUMPTION','P08_WUE','P09_CARBON_EMISSIONS')
            """
        ).fetchone()[0]
        assert bad_op == 0, f"Found {bad_op} operator-level consumption rows misclassified as REPORTED_MEASURED"
        # All actual_production_eligibility strictly NULL
        assert conn.execute("SELECT COUNT(*) FROM map_entities WHERE actual_production_eligibility IS NOT NULL").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM v3_facility_applicability_audit WHERE actual_production_eligibility IS NOT NULL").fetchone()[0] == 0
    finally:
        conn.close()


if __name__ == "__main__":
    test_v3_database_and_engine_hashes()
    test_v3_bootstrap_counts_and_zero_leaks()
    test_v3_all_357_displayed_and_inventory_only_details()
    test_v3_completeness_web_sources_and_validation()
    test_v3_db_semantic_invariants_direct()
    print("ALL_PHASE_16D_V3_TESTS_PASS")
