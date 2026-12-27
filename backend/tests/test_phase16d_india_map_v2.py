"""
Phase 16D — Regression & Invariant Test Suite for India Map Database V2
(/api/v2/india-map/*) covering 357 individual pins, 654 records, zero clusters,
overlapping coord groups, 6-tab detail resolution, semantic audit notes,
loopback/security guards, and calculation_engine_v4.py SHA-256 preservation.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from backend import main as bm

EXPECTED_ENGINE_SHA = "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228"
EXPECTED_V2_DB_SHA = "cf897d05eaaf87207b97a1cd32ff45b2901cb052ed9977ef776c09c829162ac9"


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for ch in iter(lambda: f.read(65536), b""):
            h.update(ch)
    return h.hexdigest()


def run() -> int:
    c = TestClient(bm.app)
    r = c.get("/api/v2/india-map/bootstrap")
    assert r.status_code == 200, r.text
    b = r.json()
    s = b["summary"]

    assert b["database_sha256"] == EXPECTED_V2_DB_SHA
    assert b["restricted_archival_coordinates_exposed"] is False
    assert s["total_historical_records"] == 654
    assert s["deduplicated_tracked_entities"] == 639
    assert s["physical_facility_eligible"] == 236
    assert s["other_research_records"] == 418
    assert s["proposed_operating_physical"] == 184
    assert s["displayed_locations_total"] == 357
    assert s["public_facility_markers"] == 85
    assert s["research_context_markers"] == 272
    assert s["distinct_coordinate_positions"] == 272
    assert s["overlapping_coordinate_groups"] == 41
    assert s["max_overlap_at_position"] == 12
    assert s["inventory_only_records"] == 297
    assert s["approximate_displayed_locations"] == 356
    assert s["exact_distance_eligible_markers"] == 1
    assert s["states_and_uts"] == 36
    assert s["revenue_districts"] == 792
    assert s["new_web_sources_v2"] == 27
    assert s["actual_production_eligibility"] is None

    # No duplicate canonical or historical IDs
    ents = b["entities"]
    assert len(ents) == 654
    assert len({e["canonical_entity_id"] for e in ents}) == 654
    assert len({e["historical_facility_id"] for e in ents}) == 654

    # All 357 displayed pins resolve to 6-tab detail with zero archival leak
    displayed = [e for e in ents if e["display_lat"] is not None]
    assert len(displayed) == 357
    for e in displayed:
        rd = c.get(f"/api/v2/india-map/facilities/{e['canonical_entity_id']}")
        assert rd.status_code == 200
        dd = rd.json()
        assert dd["overview"]["canonical_entity_id"] == e["canonical_entity_id"]
        assert "raw_state_json" not in dd and "source_lat" not in str(dd)

    # Check inventory-only record lookup works without inventing coordinates
    inv_only = [e for e in ents if e["display_lat"] is None][0]
    ri = c.get(f"/api/v2/india-map/facilities/{inv_only['canonical_entity_id']}")
    assert ri.status_code == 200
    assert ri.json()["overview"]["display_lat"] is None

    # Semantic transition audit notes (92 academic, 20 new public)
    ta = c.get("/api/v2/india-map/transition-audit").json()
    notes = " ".join(x.get("phase16d_semantic_correction", "") for x in ta["transition_audit_rows"])
    assert "92" in notes and "20" in notes

    # Web sources count
    assert c.get("/api/v2/india-map/web-sources").json()["count"] == 27

    # Input validation
    assert c.get("/api/v2/india-map/bootstrap?foo=bar").status_code == 400
    assert c.get("/api/v2/india-map/facilities/DOES_NOT_EXIST").status_code == 404

    # Calculation engine & V2 DB untouched
    assert _sha256(ROOT / "backend" / "calculation_engine_v4.py") == EXPECTED_ENGINE_SHA
    assert _sha256(ROOT / "data" / "private_research" / "India_Data_Center_Map_v2.db") == EXPECTED_V2_DB_SHA

    print("PHASE16D_TESTS_PASS|entities=654|pins=357|pub=85|ctx=272|distinct=272|inv_only=297|states=36|districts=792|web_sources=27|detail_checks=358")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
