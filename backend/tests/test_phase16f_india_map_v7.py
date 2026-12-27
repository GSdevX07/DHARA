"""
Automated Tests for India Data Center Map V7 API Integration (/api/v7/*)
Verifies 675 records, 378 pins, 136 public, 242 context, 297 index-only,
1,661 unique nearby pairs, 36 parameter groups, 24,300 matrix rows,
prior water-source preservation, value_type honesty, and privacy guards.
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

EXPECTED_V7_SHA = "90406a5ce61f8ac20dd1769320544254463ba18f9fedf7314729ba0dd98f4cf8"
EXPECTED_CE_SHA = "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228"


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def test_hashes():
    assert _sha256(ROOT / "data" / "private_research" / "India_Data_Center_Map_v7.db") == EXPECTED_V7_SHA
    assert _sha256(ROOT / "backend" / "calculation_engine_v4.py") == EXPECTED_CE_SHA


def test_v7_bootstrap_and_counts():
    r = client.get("/api/v7/india-map/bootstrap")
    assert r.status_code == 200, r.text
    d = r.json()
    s = d["summary"]
    assert d["database_sha256"] == EXPECTED_V7_SHA
    assert d["restricted_archival_coordinates_exposed"] is False
    assert s["total_records"] == 675
    assert s["displayed_locations_total"] == 378
    assert s["public_facility_markers"] == 136
    assert s["research_context_markers"] == 242
    assert s["inventory_only_records"] == 297
    assert s["nearby_unique_pairs"] == 1661
    assert s["nearby_directed_pairs"] == 3322
    assert s["granular_parameter_groups"] == 36
    assert s["granular_matrix_rows"] == 24300
    assert s["states_and_uts"] == 36
    assert s["actual_production_eligibility"] is None
    assert len(d["parameter_completeness_v7"]) == 36
    assert len(d["state_parameter_availability_v7"]) == 36
    for bad in ('"source_lat"', '"source_lon"', '"raw_state_json"'):
        assert bad not in r.text


def test_v7_detail_36_params_and_accuracy():
    # PDG MU1 Airoli (NAT-DC-0271) — has water source, IGBC Platinum/OCP, unavailable measured consumption
    r = client.get("/api/v7/india-map/facilities/NAT-DC-0271")
    assert r.status_code == 200
    d = r.json()
    assert len(d["parameter_matrix"]) == 36
    pmap = {p["parameter_id"]: p for p in d["parameter_matrix"]}
    assert pmap["G22_WATER_SOURCE"]["value_text"]
    assert pmap["G23_WATER_CONSUMPTION_WITHDRAWAL"]["availability_status"] == "UNAVAILABLE_AFTER_RESEARCH"
    assert d["actual_production_eligibility"] is None

    # Check G23 design/estimated rows never mislabelled as ACTUAL_MEASURED
    r_ap = client.get("/api/v7/india-map/facilities/NAT-DC-0002").json()
    g23 = {p["parameter_id"]: p for p in r_ap["parameter_matrix"]}["G23_WATER_CONSUMPTION_WITHDRAWAL"]
    assert g23["availability_status"] in ("REPORTED_ESTIMATE", "REPORTED_DESIGN", "UNAVAILABLE_AFTER_RESEARCH")

    # Nearby, compare, regional stats & audit
    rn = client.get("/api/v7/facilities/NAT-DC-0412/nearby?radius_km=25")
    assert rn.status_code == 200 and rn.json()["count"] >= 5
    rp = client.get("/api/v7/india-map/nearby-point?lat=19.11&lon=73.01&radius_km=25")
    assert rp.status_code == 200 and rp.json()["stored_user_location"] is False
    rc = client.get("/api/v7/india-map/compare?ids=NAT-DC-0246,NAT-DC-0412,NAT-DC-0497")
    assert rc.status_code == 200 and rc.json()["count"] == 3
    ra = client.get("/api/v7/audit/multi-website-conflicts")
    assert ra.status_code == 200 and len(ra.json()["v7_site_audit"]) == 6
    assert client.get("/api/v7/facilities/NAT-DC-0412/nearby?radius_km=99").status_code == 400


if __name__ == "__main__":
    test_hashes()
    test_v7_bootstrap_and_counts()
    test_v7_detail_36_params_and_accuracy()
    print("ALL_V7_API_TESTS_PASS")
