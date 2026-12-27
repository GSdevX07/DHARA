"""
Automated Tests for India Data Center Map V6 API Integration (/api/v6/*)
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from backend import main  # noqa: E402

client = TestClient(main.app)

EXPECTED_V6_SHA = "9f1ccf1d9e982ba9d0e3d404485405f13278caaf31628595072018780230be97"
EXPECTED_CE_SHA = "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228"


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def test_hashes():
    assert _sha256(ROOT / "data" / "private_research" / "India_Data_Center_Map_v6.db") == EXPECTED_V6_SHA
    assert _sha256(ROOT / "backend" / "calculation_engine_v4.py") == EXPECTED_CE_SHA


def test_v6_bootstrap_and_privacy():
    r = client.get("/api/v6/india-map/bootstrap")
    assert r.status_code == 200, r.text
    d = r.json()
    s = d["summary"]
    assert d["database_sha256"] == EXPECTED_V6_SHA
    assert d["restricted_archival_coordinates_exposed"] is False
    assert s["total_records"] == 675
    assert s["displayed_locations_total"] == 378
    assert s["public_facility_markers"] == 136
    assert s["research_context_markers"] == 242
    assert s["inventory_only_records"] == 297
    assert s["nearby_unique_pairs"] == 1661
    assert s["nearby_directed_pairs"] == 3322
    assert s["parameter_matrix_rows"] == 9450
    assert s["states_and_uts"] == 36
    assert s["actual_production_eligibility"] is None
    for bad in ('"source_lat"', '"source_lon"', '"raw_state_json"'):
        assert bad not in r.text


def test_v6_nearby_contracts_and_point_search():
    # Eligible public facility (Siruseri Chennai NAT-DC-0412)
    r = client.get("/api/v6/facilities/NAT-DC-0412/nearby?radius_km=25&include_cross_state=true")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["eligible"] is True
    assert d["count"] >= 5
    assert any(x["shared_generalized_coords_flag"] for x in d["results"])
    assert d["actual_production_eligibility"] is None

    # Radius guard
    assert client.get("/api/v6/facilities/NAT-DC-0412/nearby?radius_km=33").status_code == 400
    assert client.get("/api/v6/facilities/NAT-DC-0412/nearby?bogus=1").status_code == 400

    # Map-point search (Navi Mumbai) does not store user coords
    rp = client.get("/api/v6/india-map/nearby-point?lat=19.11&lon=73.01&radius_km=25")
    assert rp.status_code == 200, rp.text
    pd = rp.json()
    assert pd["stored_user_location"] is False
    assert pd["count"] >= 10


def test_v6_regional_stats_conflicts_compare_and_detail():
    for lvl, exp_min in [("state", 36), ("district", 100), ("city", 50)]:
        r = client.get(f"/api/v6/stats/regional?level={lvl}")
        assert r.status_code == 200
        assert r.json()["count"] >= exp_min
    assert client.get("/api/v6/stats/regional?level=planet").status_code == 400

    rc = client.get("/api/v6/audit/multi-website-conflicts")
    assert rc.status_code == 200
    cd = rc.json()
    assert len(cd["directories"]) == 5
    assert len(cd["conflicts"]) == 8
    assert len(cd["new_facilities"]) == 11

    rm = client.get("/api/v6/india-map/compare?ids=NAT-DC-0246,NAT-DC-0412,NAT-DC-0497")
    assert rm.status_code == 200
    assert rm.json()["count"] == 3
    assert client.get("/api/v6/india-map/compare?ids=NAT-DC-0246").status_code == 400

    # New V6 operating facility detail (Sify Lucknow 01)
    rd = client.get("/api/v6/india-map/facilities/NAT-DC-0665")
    assert rd.status_code == 200
    assert rd.json()["v6_new_facility"]["canonical_entity_id"] == "NAT-DC-0665"


if __name__ == "__main__":
    test_hashes()
    test_v6_bootstrap_and_privacy()
    test_v6_nearby_contracts_and_point_search()
    test_v6_regional_stats_conflicts_compare_and_detail()
    print("ALL_V6_API_TESTS_PASS")
