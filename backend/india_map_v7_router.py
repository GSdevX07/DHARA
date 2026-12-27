"""
Read-Only India Data Center Map V7 API Router (/api/v7/*)

Connects strictly read-only (`?mode=ro&immutable=1` + `PRAGMA query_only = ON`)
to the verified V7 database:
  data/private_research/India_Data_Center_Map_v7.db
  SHA-256: 90406a5ce61f8ac20dd1769320544254463ba18f9fedf7314729ba0dd98f4cf8

Guarantees:
  - Exposes all 36 granular V7 parameters (24,300 rows) across 6 simple facility tabs.
  - Preserves non-sensitive V3/V6 water-source observations whenever G22 is blank.
  - Never mislabels COMPANY_WIDE, REGIONAL_CONTEXT, DESIGN_SPEC, or ESTIMATED values as facility-measured consumption.
  - Preserves WITHHELD_SENSITIVE redaction for restricted records.
  - Zero exposure of `map_private_state_details` / `raw_state_json`.
  - Loopback-only, SHA-256 locked, parameterized SQL, unknown params HTTP 400.
  - Never stores user-picked coordinates; `actual_production_eligibility` stays NULL.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request

BASE_DIR = Path(__file__).resolve().parent.parent
PRIVATE_DIR = BASE_DIR / "data" / "private_research"
DEFAULT_V7_DB = PRIVATE_DIR / "India_Data_Center_Map_v7.db"
EXPECTED_V7_DB_SHA256 = "90406a5ce61f8ac20dd1769320544254463ba18f9fedf7314729ba0dd98f4cf8"
STATE_BOUNDARIES_PATH = BASE_DIR / "data" / "geojson" / "india_states_36_geoboundaries_wgs84.geojson"

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
_ALLOWED_ORIGIN_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
_VALID_RADII = frozenset({5, 10, 25, 50, 100, 250})

_DEFAULT_RESOLVER: Callable[[], Path] = lambda: Path(
    os.getenv("INDIA_MAP_V7_DB_PATH", str(DEFAULT_V7_DB))
)
_v7_db_resolver: Callable[[], Path] = _DEFAULT_RESOLVER
_sha_cache: Dict[str, Tuple[int, int, str]] = {}


def _require_loopback(request: Request) -> None:
    if os.getenv("ENABLE_PRIVATE_INDIA_RESEARCH", "true").strip().lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=403, detail="India Map V7 routes are disabled in this environment.")
    client_host = (request.client.host if request.client else "") or ""
    if client_host not in _LOOPBACK_HOSTS and client_host != "testclient":
        raise HTTPException(status_code=403, detail="India Map V7 routes accept loopback connections only.")
    origin = request.headers.get("origin")
    if origin:
        parsed = urlparse(origin)
        if parsed.hostname not in _ALLOWED_ORIGIN_HOSTS and parsed.hostname != "testserver":
            raise HTTPException(status_code=403, detail="Untrusted Origin for loopback research endpoint.")


def _allow_params(*allowed_names: str) -> Callable[[Request], None]:
    allowed = frozenset(allowed_names)

    def _check(request: Request) -> None:
        unknown = sorted(set(request.query_params.keys()) - allowed)
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unsupported query parameter(s): {unknown}")

    return _check


def _sha256_cached(db_path: Path) -> str:
    st = db_path.stat()
    key = str(db_path)
    cached = _sha_cache.get(key)
    if cached and cached[0] == st.st_size and cached[1] == st.st_mtime_ns:
        return cached[2]
    h = hashlib.sha256()
    with open(db_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    digest = h.hexdigest()
    _sha_cache[key] = (st.st_size, st.st_mtime_ns, digest)
    return digest


def _get_v7_conn() -> sqlite3.Connection:
    raw = Path(_v7_db_resolver())
    if ".." in raw.parts or raw.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
        raise HTTPException(status_code=503, detail="India Map V7 database configuration rejected.")
    db_path = raw.resolve()
    if not db_path.exists():
        raise HTTPException(status_code=503, detail="India Map V7 database is unavailable.")
    if _v7_db_resolver is _DEFAULT_RESOLVER:
        try:
            db_path.relative_to(PRIVATE_DIR.resolve())
        except ValueError:
            raise HTTPException(status_code=503, detail="India Map V7 DB path must stay under private_research.")
    expected = os.getenv("INDIA_MAP_V7_DB_SHA256", EXPECTED_V7_DB_SHA256).strip().lower()
    if expected and _sha256_cached(db_path) != expected:
        raise HTTPException(status_code=503, detail="India Map V7 database SHA-256 verification failed.")
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro&immutable=1", uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON;")
        return conn
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Failed to open India Map V7 database read-only.")


def _rows(cur: sqlite3.Cursor) -> List[Dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def _safe_query(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    try:
        return _rows(conn.execute(sql, params))
    except sqlite3.Error:
        return []


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _classify_pin_category(row: Dict[str, Any]) -> str:
    if int(row.get("academic_subset") or 0) == 1 or row.get("national_lifecycle") == "Academic_Scientific_HPC_Host":
        return "academic"
    if int(row.get("national_proposed_operating") or 0) == 1:
        if row.get("national_lifecycle") == "Commercial_Operating_Physical":
            return "operating_commercial"
        return "operating_other"
    lc = row.get("national_lifecycle") or ""
    if lc == "Verified_Construction_Pipeline":
        return "construction"
    if lc in ("Pre_Construction_or_Uncommitted_Proposal", "Procurement_Stage_Project"):
        return "proposal"
    if lc == "Conditional_Physical_Candidate":
        return "conditional"
    return "context"


def _row_to_public_pin(
    r: Dict[str, Any],
    overlap_counts: Counter,
    nearby_counts: Dict[str, int],
    v7_avail_counts: Dict[str, int],
    v6_new_ids: set,
) -> Dict[str, Any]:
    lat = r.get("display_lat")
    lon = r.get("display_lon")
    has_coords = lat is not None and lon is not None
    coord_key = f"{round(float(lat), 5)},{round(float(lon), 5)}" if has_coords else None
    cid = r["canonical_entity_id"]
    return {
        "canonical_entity_id": cid,
        "historical_facility_id": r["historical_facility_id"],
        "jurisdiction_id": r["jurisdiction_id"],
        "state_ut": r["state_ut"],
        "iso_code": r["iso_code"],
        "district_key": r["district_key"],
        "district": r["district"],
        "entity_name": r["entity_name"],
        "operator_label": r["operator_label"],
        "national_lifecycle": r["national_lifecycle"],
        "national_proposed_operating": int(r["national_proposed_operating"] or 0),
        "academic_subset": int(r["academic_subset"] or 0),
        "public_marker": int(r["public_marker"] or 0),
        "map_layer": r["map_layer"],
        "precision_class": r["precision_class"],
        "display_lat": lat,
        "display_lon": lon,
        "location_basis": r["location_basis"],
        "web_place": r["web_place"],
        "web_url": r["web_url"],
        "location_category": r.get("location_category"),
        "physical_facility_eligible": int(r.get("physical_facility_eligible") or 0),
        "public_map_marker_eligible": int(r.get("public_map_marker_eligible") or 0),
        "approximate_location_flag": int(r.get("approximate_location_flag") or 0),
        "exact_distance_eligible": int(r.get("exact_distance_eligible") or 0),
        "verification_confidence": r.get("verification_confidence"),
        "applicability_class": r.get("applicability_class"),
        "is_sensitive_withheld": int(r.get("is_sensitive_withheld") or 0),
        "nearby_within_250km": nearby_counts.get(cid, 0),
        "nearby_eligible": cid in nearby_counts,
        "v7_available_params": v7_avail_counts.get(cid, 0),
        "added_in_v6": cid in v6_new_ids,
        "pin_category": _classify_pin_category(r),
        "coord_group_key": coord_key,
        "overlap_count": overlap_counts[coord_key] if coord_key else 0,
        "actual_production_eligibility": None,
    }


router = APIRouter(
    prefix="/api/v7",
    tags=["India Data Center Map V7 (Read-Only)"],
    dependencies=[Depends(_require_loopback)],
)


# ---------------------------------------------------------------------------
# 1. Bootstrap Map Payload (675 records, 378 pins, 36 param groups, 24,300 rows)
# ---------------------------------------------------------------------------

@router.get("/india-map/bootstrap", dependencies=[Depends(_allow_params())])
def v7_bootstrap():
    conn = _get_v7_conn()
    try:
        raw_entities = _rows(
            conn.execute(
                """
                SELECT
                    m.canonical_entity_id, m.historical_facility_id, m.jurisdiction_id,
                    m.state_ut, m.iso_code, m.district_key, m.district, m.entity_name,
                    m.operator_label, m.national_lifecycle, m.national_proposed_operating,
                    m.academic_subset, m.public_marker, m.map_layer, m.precision_class,
                    m.display_lat, m.display_lon, m.location_basis, m.web_place, m.web_url,
                    v.location_category, v.physical_facility_eligible,
                    v.public_map_marker_eligible, v.approximate_location_flag,
                    v.exact_distance_eligible, v.verification_confidence,
                    a.applicability_class, a.is_sensitive_withheld
                FROM map_entities m
                LEFT JOIN map_location_verification_v2 v ON v.canonical_entity_id = m.canonical_entity_id
                LEFT JOIN v3_facility_applicability_audit a ON a.canonical_entity_id = m.canonical_entity_id
                ORDER BY m.state_ut ASC, m.entity_name ASC
                """
            )
        )

        nearby_counts = {
            r["origin_facility_id"]: int(r["nearby_within_250km"] or 0)
            for r in conn.execute("SELECT origin_facility_id, nearby_within_250km FROM v_v5_nearby_summary_by_origin")
        }
        v7_avail_counts = {
            r[0]: int(r[1])
            for r in conn.execute(
                "SELECT canonical_entity_id, COUNT(*) FROM v7_granular_parameter_matrix WHERE v7_status IN ('AVAILABLE','COMPANY_CONTEXT_AVAILABLE') GROUP BY canonical_entity_id"
            )
        }
        v6_new_ids = {r[0] for r in conn.execute("SELECT canonical_entity_id FROM v6_new_verified_facilities")}

        overlap_counts: Counter = Counter()
        for r in raw_entities:
            if r["display_lat"] is not None and r["display_lon"] is not None:
                overlap_counts[f"{round(float(r['display_lat']), 5)},{round(float(r['display_lon']), 5)}"] += 1

        entities = [
            _row_to_public_pin(r, overlap_counts, nearby_counts, v7_avail_counts, v6_new_ids)
            for r in raw_entities
        ]
        displayed = [e for e in entities if e["display_lat"] is not None and e["display_lon"] is not None]
        inv_only = [e for e in entities if e["display_lat"] is None or e["display_lon"] is None]
        cat_counts = Counter(e["pin_category"] for e in displayed)

        states = _rows(conn.execute("SELECT * FROM map_states ORDER BY state_ut ASC"))
        state_stats_v5 = {r["state_ut"]: dict(r) for r in conn.execute("SELECT * FROM v5_regional_state_stats ORDER BY state_ut ASC")}
        state_avail_v7 = _rows(conn.execute("SELECT * FROM v7_state_parameter_availability ORDER BY state_ut ASC"))
        districts = _rows(conn.execute("SELECT * FROM map_districts ORDER BY state_ut ASC, district ASC"))
        district_stats = _rows(conn.execute("SELECT * FROM v5_regional_district_stats ORDER BY total_research_records DESC, district ASC"))
        city_stats = _rows(conn.execute("SELECT * FROM v5_regional_city_stats ORDER BY available_public_locations DESC, city_or_locality ASC"))
        param_summary = _rows(conn.execute("SELECT * FROM v7_parameter_completeness_summary ORDER BY granular_param_id ASC"))
        domain_completeness = _rows(conn.execute("SELECT * FROM v3_domain_completeness_summary ORDER BY parameter_id ASC"))
        transition_rows = _rows(conn.execute("SELECT * FROM v7_transition_summary"))

        for st in states:
            v5s = state_stats_v5.get(st["state_ut"], {})
            st["v7_total"] = v5s.get("total_research_records", st.get("records", 0))
            st["v7_operating_commercial"] = v5s.get("operating_commercial_dcs", 0)
            st["v7_public_markers"] = v5s.get("available_public_locations", 0)

        boundaries = None
        if STATE_BOUNDARIES_PATH.exists():
            gj = json.loads(STATE_BOUNDARIES_PATH.read_text(encoding="utf-8"))
            st_by_jid = {s["jurisdiction_id"]: s for s in states}
            feats = []
            for f in gj.get("features") or []:
                p = dict(f.get("properties") or {})
                p.update(st_by_jid.get(p.get("jurisdiction_id"), {}))
                feats.append({"type": "Feature", "geometry": f.get("geometry"), "properties": p})
            boundaries = {"type": "FeatureCollection", "metadata": gj.get("metadata", {}), "features": feats}

        summary = {
            "total_records": len(entities),
            "displayed_locations_total": len(displayed),
            "public_facility_markers": sum(1 for e in displayed if e["public_marker"] == 1),
            "research_context_markers": sum(1 for e in displayed if e["public_marker"] == 0),
            "inventory_only_records": len(inv_only),
            "distinct_coordinate_positions": len(overlap_counts),
            "overlapping_coordinate_groups": sum(1 for _, c in overlap_counts.items() if c > 1),
            "approximate_displayed_locations": sum(1 for e in displayed if e["approximate_location_flag"] == 1),
            "exact_distance_eligible_markers": sum(1 for e in displayed if e["exact_distance_eligible"] == 1),
            "operating_commercial_dcs": sum(int(s.get("operating_commercial_dcs") or 0) for s in state_stats_v5.values()),
            "under_construction_projects": sum(int(s.get("under_construction_projects") or 0) for s in state_stats_v5.values()),
            "proposed_or_planned_projects": sum(int(s.get("proposed_or_planned_projects") or 0) for s in state_stats_v5.values()),
            "states_and_uts": len(states),
            "revenue_districts": len(districts),
            "granular_parameter_groups": len(param_summary),
            "granular_matrix_rows": conn.execute("SELECT COUNT(*) FROM v7_granular_parameter_matrix").fetchone()[0],
            "parameter_matrix_rows": conn.execute("SELECT COUNT(*) FROM v3_facility_parameter_matrix").fetchone()[0],
            "new_v7_observations": conn.execute("SELECT COUNT(*) FROM v7_new_verified_observations").fetchone()[0],
            "nearby_directed_pairs": conn.execute("SELECT COUNT(*) FROM v5_nearby_facilities_distance").fetchone()[0],
            "nearby_unique_pairs": conn.execute("SELECT COUNT(*) FROM v5_nearby_facilities_distance").fetchone()[0] // 2,
            "nearby_eligible_origins": len(nearby_counts),
            "web_sources_v7": conn.execute("SELECT COUNT(*) FROM v7_web_sources").fetchone()[0],
            "web_sources_v6": conn.execute("SELECT COUNT(*) FROM v6_web_sources").fetchone()[0],
            "pin_category_counts": dict(cat_counts),
            "actual_production_eligibility": None,
        }

        return {
            "database_sha256": EXPECTED_V7_DB_SHA256,
            "restricted_archival_coordinates_exposed": False,
            "summary": summary,
            "parameter_completeness_v7": param_summary,
            "state_parameter_availability_v7": state_avail_v7,
            "domain_completeness_summary": domain_completeness,
            "transition_summary": transition_rows,
            "states": states,
            "districts": districts,
            "state_stats": list(state_stats_v5.values()),
            "district_stats": district_stats,
            "city_stats": city_stats,
            "boundaries": boundaries,
            "entities": entities,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Complete Six-Tab Facility Detail Endpoint (ALL 36 granular V7 params!)
# ---------------------------------------------------------------------------

def _normalize_v7_param(row: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a v7_granular_parameter_matrix row into the clean unified frontend contract."""
    v7_st = (row.get("v7_status") or "").upper()
    vtype = (row.get("value_type") or "").upper()
    lvl = (row.get("observation_level") or "FACILITY").upper()

    if v7_st == "WITHHELD_SENSITIVE":
        status = "WITHHELD_SENSITIVE"
    elif v7_st == "NOT_APPLICABLE":
        status = "NOT_APPLICABLE"
    elif v7_st == "COMPANY_CONTEXT_AVAILABLE":
        status = "CONTEXT_ONLY"
    elif v7_st == "REGIONAL_CONTEXT_ONLY":
        status = "CONTEXT_ONLY"
    elif v7_st == "AVAILABLE":
        if vtype == "DESIGN_SPEC":
            status = "REPORTED_DESIGN"
        elif vtype == "PLANNED":
            status = "REPORTED_PLANNED"
        elif vtype == "ESTIMATED":
            status = "REPORTED_ESTIMATE"
        else:
            status = "REPORTED_MEASURED"
    else:
        status = "UNAVAILABLE_AFTER_RESEARCH"

    val = row.get("final_v7_value")
    if status == "WITHHELD_SENSITIVE":
        val = None

    return {
        "parameter_id": row["granular_param_id"],
        "parameter_name": row["granular_param_name"],
        "facility_group": row["facility_group"],
        "parent_domain_id": row["parent_domain_id"],
        "value_text": val,
        "unit": row.get("unit"),
        "value_type": row.get("value_type"),
        "observation_level": lvl,
        "availability_status": status,
        "reporting_period": row.get("reporting_period"),
        "source_name": row.get("source_name"),
        "source_url": row.get("source_url"),
        "verification_status": row.get("verification_status"),
        "missing_reason": row.get("missing_reason"),
    }


@router.get("/india-map/facilities/{entity_id}", dependencies=[Depends(_allow_params())])
def v7_facility_detail(entity_id: str):
    eid = entity_id.strip()
    if not eid:
        raise HTTPException(status_code=400, detail="Facility ID must not be empty.")
    conn = _get_v7_conn()
    try:
        m = conn.execute(
            """
            SELECT
                m.canonical_entity_id, m.historical_facility_id, m.jurisdiction_id,
                m.state_ut, m.iso_code, m.district_key, m.district, m.source_district,
                m.entity_name, m.operator_label, m.national_lifecycle,
                m.national_proposed_operating, m.state_operating_flag, m.state_segment,
                m.state_status, m.academic_subset, m.state_current_flag, m.public_marker,
                m.map_layer, m.precision_class, m.display_lat, m.display_lon,
                m.location_basis, m.web_place, m.web_url, m.area_url, m.review_note,
                m.source_id, m.sheet, m.source_row, m.source_url, m.actual_production_eligibility,
                v.was_mapped_in_v1, v.transition_category, v.location_category,
                v.physical_facility_eligible, v.public_map_marker_eligible,
                v.approximate_location_flag, v.exact_distance_eligible,
                v.verification_confidence, v.location_evidence_summary, v.conflicting_evidence
            FROM map_entities m
            LEFT JOIN map_location_verification_v2 v ON v.canonical_entity_id = m.canonical_entity_id
            WHERE m.canonical_entity_id = ? OR m.historical_facility_id = ?
            LIMIT 1
            """,
            (eid, eid),
        ).fetchone()
        if not m:
            raise HTTPException(status_code=404, detail="Facility not found.")
        ent = dict(m)
        cid = ent["canonical_entity_id"]
        hid = ent["historical_facility_id"]
        jid = ent["jurisdiction_id"]
        dist_name = (ent.get("district") or "").strip()

        raw_v7_params = _safe_query(
            conn,
            "SELECT * FROM v7_granular_parameter_matrix WHERE canonical_entity_id = ? ORDER BY granular_param_id ASC",
            (cid,),
        )
        all_v7_params = [_normalize_v7_param(r) for r in raw_v7_params]

        # Accuracy guard: preserve non-sensitive V3/V6 P04_WATER_SOURCE if G22 happens to be blank!
        v3_ws_rows = _safe_query(
            conn,
            "SELECT value_text, unit, observation_level, availability_status, reporting_period, source_url FROM v3_facility_parameter_matrix WHERE canonical_entity_id = ? AND parameter_id = 'P04_WATER_SOURCE' LIMIT 1",
            (cid,),
        )
        if v3_ws_rows:
            v3_ws = v3_ws_rows[0]
            if (v3_ws.get("availability_status") or "").upper() != "WITHHELD_SENSITIVE" and (v3_ws.get("value_text") or "").strip():
                for p in all_v7_params:
                    if p["parameter_id"] == "G22_WATER_SOURCE" and p["availability_status"] == "UNAVAILABLE_AFTER_RESEARCH" and not (p["value_text"] or "").strip():
                        p["value_text"] = v3_ws["value_text"]
                        p["unit"] = v3_ws.get("unit")
                        p["observation_level"] = v3_ws.get("observation_level") or "FACILITY"
                        p["availability_status"] = v3_ws["availability_status"]
                        p["reporting_period"] = v3_ws.get("reporting_period")
                        p["source_name"] = "Prior verified water source record"
                        p["source_url"] = v3_ws.get("source_url")

        by_group: Dict[str, List[Dict[str, Any]]] = {}
        for p in all_v7_params:
            by_group.setdefault(p["facility_group"], []).append(p)

        def group_rows(prefix: str) -> List[Dict[str, Any]]:
            out = []
            for k in sorted(by_group.keys()):
                if k.startswith(prefix):
                    out.extend(by_group[k])
            return out

        applicability_rows = _safe_query(conn, "SELECT * FROM v3_facility_applicability_audit WHERE canonical_entity_id = ? LIMIT 1", (cid,))
        applicability = applicability_rows[0] if applicability_rows else {}
        geo_ctx_rows = _safe_query(conn, "SELECT * FROM v3_geographic_context_links WHERE canonical_entity_id = ? LIMIT 1", (cid,))
        geo_ctx = geo_ctx_rows[0] if geo_ctx_rows else {}

        f_rows = _safe_query(conn, "SELECT * FROM facilities WHERE facility_id = ? LIMIT 1", (hid,))
        fac_frozen = dict(f_rows[0]) if f_rows else {}
        fac_frozen.pop("latitude", None)
        fac_frozen.pop("longitude", None)

        fcm = _safe_query(conn, "SELECT * FROM facility_company_map WHERE facility_id = ? LIMIT 1", (hid,))
        comp_id = fcm[0]["canonical_company_id"] if fcm else None
        comp = (_safe_query(conn, "SELECT * FROM canonical_companies WHERE canonical_company_id = ? LIMIT 1", (comp_id,)) or [None])[0] if comp_id else None
        ownership = (_safe_query(conn, "SELECT * FROM corporate_ownership WHERE canonical_company_id = ? LIMIT 1", (comp_id,)) or [None])[0] if comp_id else None

        # Detail tables
        typed_cap = _safe_query(conn, "SELECT raw_text, unit_class, numeric_quantity FROM typed_capacity_observations WHERE canonical_entity_id = ? ORDER BY capacity_obs_id", (cid,))
        atomic_hw = _safe_query(conn, "SELECT system_or_model, accelerator_or_cpu, compute_capacity, rack_or_node_count FROM atomic_hardware_observations WHERE host_or_facility_id IN (?, ?) ORDER BY hw_obs_id", (cid, hid))
        gpu_racks = _safe_query(conn, "SELECT hardware_record_type, accelerator_model, disclosed_unit_count, max_rack_density_kw FROM hardware_gpu_tpu_racks WHERE facility_id = ? ORDER BY hw_obs_id", (hid,))
        cooling = _safe_query(conn, "SELECT cooling_technology_class, primary_water_source, recycled_or_zld_flag, groundwater_dependency_flag FROM facility_cooling_and_water_sources WHERE facility_id = ?", (hid,))
        academic = _safe_query(conn, "SELECT host_name, institution_operator FROM academic_hpc_hosts WHERE canonical_entity_id = ?", (cid,))

        elec_obs = _safe_query(conn, "SELECT reporting_year, disclosure_boundary, electricity_mwh, measurement_governance FROM electricity_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,))
        pue_carb = _safe_query(conn, "SELECT reporting_year, metric_class, measurement_basis, metric_value FROM pue_and_carbon_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,))
        renewables = _safe_query(conn, "SELECT reporting_year, disclosure_boundary, renewable_share_pct, procurement_mechanism FROM renewable_energy_disclosures WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,))
        tariffs = _safe_query(conn, "SELECT consumer_category, charge_type, tariff_value, billing_unit, effective_period FROM electricity_tariff_observations WHERE jurisdiction_id = ? ORDER BY tariff_obs_id ASC LIMIT 16", (jid,))

        water_obs = _safe_query(conn, "SELECT reporting_year, water_metric_class, water_flow_or_ratio_type, measurement_boundary, volume_m3, wue_l_per_kwh FROM water_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,))
        gw_dist = _safe_query(conn, "SELECT district_name, assessment_year, extractable_resource, total_extraction, unit, published_stage_pct, category FROM cgwb_district_year_observations WHERE jurisdiction_id = ? AND (LOWER(district_name) LIKE ? OR ? = '') ORDER BY assessment_year DESC LIMIT 18", (jid, f"%{dist_name.lower()}%", dist_name))
        gw_sw = _safe_query(conn, "SELECT assessment_year, metric_or_scope, extractable_resource, total_extraction, unit, published_stage_pct FROM cgwb_statewide_year_observations WHERE jurisdiction_id = ? ORDER BY assessment_year DESC LIMIT 10", (jid,))
        climate = _safe_query(conn, "SELECT station_or_scope, normal_period, month_or_metric, measured_value, unit, published_annual_value FROM imd_climate_station_observations WHERE jurisdiction_id = ? LIMIT 10", (jid,))
        env_regs = _safe_query(conn, "SELECT authority_or_regime, title_or_rule, effective_year, status_or_summary FROM environmental_regulatory_observations WHERE jurisdiction_id = ? LIMIT 10", (jid,))

        fin_perf = _safe_query(conn, "SELECT * FROM company_financial_performance WHERE canonical_company_id = ?", (comp_id,)) if comp_id else []
        capex_opex = _safe_query(conn, "SELECT * FROM company_capex_opex_utility WHERE canonical_company_id = ?", (comp_id,)) if comp_id else []
        debt_sum = _safe_query(conn, "SELECT * FROM company_debt_summary WHERE canonical_company_id = ?", (comp_id,)) if comp_id else []
        policies = _safe_query(conn, "SELECT policy_title, issuing_authority, effective_year, incentive_or_status FROM policy_regulatory_observations WHERE jurisdiction_id = ? LIMIT 12", (jid,))

        # Sources across V7, V6, V3, V2
        v7_new_obs = _safe_query(conn, "SELECT * FROM v7_new_verified_observations WHERE canonical_entity_id = ? ORDER BY granular_param_id ASC", (cid,))
        v7_urls = {r.get("source_url") for r in v7_new_obs if r.get("source_url")} | {p.get("source_url") for p in all_v7_params if p.get("source_url")}
        web_srcs_v7 = [s for s in _safe_query(conn, "SELECT * FROM v7_web_sources") if s.get("url") in v7_urls]
        web_srcs_v6 = [s for s in _safe_query(conn, "SELECT * FROM v6_web_sources") if s.get("url") in v7_urls]
        web_obs_v3 = _safe_query(conn, "SELECT w.*, s.publisher, s.document_title, s.publication_date FROM v3_web_verified_observations w LEFT JOIN v3_web_sources s ON s.web_source_id = w.web_source_id WHERE w.canonical_entity_id = ?", (cid,))
        v3_sids = sorted({r["web_source_id"] for r in web_obs_v3 if r.get("web_source_id")})
        web_srcs_v3 = []
        if v3_sids:
            ph = ",".join("?" for _ in v3_sids)
            web_srcs_v3 = _safe_query(conn, f"SELECT * FROM v3_web_sources WHERE web_source_id IN ({ph})", tuple(v3_sids))
        web_srcs_v2 = _safe_query(conn, "SELECT * FROM map_web_sources_v2 WHERE canonical_entity_id = ?", (cid,))

        nearby_summary = (_safe_query(conn, "SELECT * FROM v_v5_nearby_summary_by_origin WHERE origin_facility_id = ? LIMIT 1", (cid,)) or [None])[0]
        src_meta = (_safe_query(conn, "SELECT source_id, filename, drive_url FROM map_sources WHERE source_id = ? LIMIT 1", (ent.get("source_id"),)) or [None])[0]

        return {
            "actual_production_eligibility": None,
            "applicability_audit": applicability,
            "geographic_context": geo_ctx,
            "parameter_matrix": all_v7_params,
            "v7_new_observations": v7_new_obs,
            "nearby_summary": nearby_summary,
            "overview": {
                "entity_name": ent["entity_name"],
                "historical_facility_id": hid,
                "canonical_entity_id": cid,
                "operator": ent["operator_label"],
                "parent_company": comp["ultimate_parent_name"] if comp else None,
                "ownership_structure": ownership["ownership_structure_type"] if ownership else None,
                "facility_type": ent["state_segment"] or fac_frozen.get("master_segment"),
                "operational_status": ent["national_lifecycle"],
                "applicability_class": applicability.get("applicability_class"),
                "is_sensitive_withheld": applicability.get("is_sensitive_withheld"),
                "commissioning_year": fac_frozen.get("commissioning_year"),
                "evidence_grade": fac_frozen.get("evidence_grade"),
                "state_ut": ent["state_ut"],
                "jurisdiction_id": jid,
                "district": ent["district"],
                "city": fac_frozen.get("city") or ent["web_place"],
                "display_lat": ent["display_lat"],
                "display_lon": ent["display_lon"],
                "coordinate_precision": ent["precision_class"],
                "exact_distance_eligible": ent["exact_distance_eligible"],
                "verification_confidence": ent["verification_confidence"],
                "public_marker": ent["public_marker"],
                "pin_category": _classify_pin_category(ent),
                "v3_parameters": group_rows("1."),
            },
            "infrastructure": {
                "v3_parameters": group_rows("2."),
                "frozen_it_load_mw": fac_frozen.get("it_load_mw"),
                "typed_capacity_observations": typed_cap,
                "hardware_gpu_tpu_racks": gpu_racks,
                "atomic_hardware_observations": atomic_hw,
                "cooling_and_water_sources": cooling,
                "academic_hpc_links": academic,
            },
            "electricity_and_carbon": {
                "v3_parameters": group_rows("3."),
                "facility_electricity_observations": elec_obs,
                "facility_pue_and_carbon": pue_carb,
                "facility_renewable_disclosures": renewables,
                "state_electricity_tariffs": tariffs,
            },
            "water_and_environment": {
                "v3_parameters": group_rows("4."),
                "facility_water_observations": water_obs,
                "cgwb_district_year_observations": gw_dist,
                "cgwb_statewide_year_observations": gw_sw,
                "imd_climate_observations": climate,
                "environmental_regulations": env_regs,
            },
            "financial_and_corporate": {
                "v3_parameters": group_rows("5."),
                "canonical_company": comp,
                "corporate_ownership": ownership,
                "company_financial_performance": fin_perf,
                "company_capex_opex_utility": capex_opex,
                "company_debt_summary": debt_sum,
                "state_policies_and_incentives": policies,
            },
            "sources_and_verification": {
                "v3_parameters": group_rows("6."),
                "all_36_parameters": all_v7_params,
                "v7_web_sources": web_srcs_v7,
                "v6_web_sources": web_srcs_v6,
                "v3_web_sources": web_srcs_v3,
                "map_web_sources_v2": web_srcs_v2,
                "primary_web_url": ent["web_url"],
                "area_url": ent["area_url"],
                "source_url": ent["source_url"],
                "source_workbook_metadata": src_meta,
                "sheet": ent["sheet"],
                "source_row": ent["source_row"],
                "verification_confidence": ent["verification_confidence"],
                "location_evidence_summary": ent["location_evidence_summary"],
                "conflicting_evidence": ent["conflicting_evidence"],
                "coordinate_precision": ent["precision_class"],
            },
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3. Nearby Data Centers Contract
# ---------------------------------------------------------------------------

@router.get("/facilities/{canonical_entity_id}/nearby", dependencies=[Depends(_allow_params("radius_km", "include_cross_state", "status_group", "company"))])
def v7_nearby_facilities(
    canonical_entity_id: str,
    radius_km: int = Query(50),
    include_cross_state: bool = Query(True),
    status_group: Optional[str] = Query(None),
    company: Optional[str] = Query(None),
):
    if radius_km not in _VALID_RADII:
        raise HTTPException(status_code=400, detail="radius_km must be one of 5, 10, 25, 50, 100, 250.")
    cid = canonical_entity_id.strip()
    conn = _get_v7_conn()
    try:
        origin = conn.execute(
            "SELECT canonical_entity_id, entity_name, operator_label, state_ut, district, public_marker, display_lat, display_lon, precision_class, national_lifecycle FROM map_entities WHERE canonical_entity_id = ? LIMIT 1",
            (cid,),
        ).fetchone()
        if not origin:
            raise HTTPException(status_code=404, detail="Facility not found.")
        if int(origin["public_marker"] or 0) != 1:
            return {"origin": dict(origin), "eligible": False, "radius_km": radius_km, "count": 0, "results": [], "actual_production_eligibility": None}

        clauses = ["origin_facility_id = ?", f"within_{radius_km}km = 1"]
        params: List[Any] = [cid]
        if not include_cross_state:
            clauses.append("is_cross_state = 0")
        if status_group and status_group.strip() and status_group.upper() != "ALL":
            clauses.append("LOWER(nearby_status_group) LIKE ?")
            params.append(f"%{status_group.strip().lower()}%")
        if company and company.strip() and company.upper() != "ALL":
            clauses.append("LOWER(nearby_operator) = ?")
            params.append(company.strip().lower())

        results = _rows(
            conn.execute(
                f"""
                SELECT nearby_facility_id, nearby_facility_name, nearby_operator, nearby_state_ut,
                       nearby_district, nearby_operational_status, nearby_status_group,
                       nearby_available_it_capacity, distance_km, haversine_km, radius_band_km,
                       is_cross_district, is_cross_state, shared_generalized_coords_flag,
                       distance_status, distance_disclaimer, origin_precision_class, nearby_precision_class
                FROM v5_nearby_facilities_distance
                WHERE {' AND '.join(clauses)}
                ORDER BY distance_km ASC, nearby_facility_name ASC
                """,
                tuple(params),
            )
        )
        return {
            "origin": dict(origin),
            "eligible": True,
            "radius_km": radius_km,
            "include_cross_state": include_cross_state,
            "count": len(results),
            "distance_note": "Approximate straight-line distances only (not road travel distances). Shared area coordinates do not mean two facilities are in the same building.",
            "results": results,
            "actual_production_eligibility": None,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4. Nearby From Any Map Point (never stores user coords)
# ---------------------------------------------------------------------------

@router.get("/india-map/nearby-point", dependencies=[Depends(_allow_params("lat", "lon", "radius_km", "status_group", "company"))])
def v7_nearby_from_point(
    lat: float = Query(..., ge=5.0, le=38.0),
    lon: float = Query(..., ge=67.0, le=98.0),
    radius_km: int = Query(50),
    status_group: Optional[str] = Query(None),
    company: Optional[str] = Query(None),
):
    if radius_km not in _VALID_RADII:
        raise HTTPException(status_code=400, detail="radius_km must be one of 5, 10, 25, 50, 100, 250.")
    conn = _get_v7_conn()
    try:
        rows = _rows(
            conn.execute(
                """
                SELECT m.canonical_entity_id, m.entity_name, m.operator_label, m.state_ut, m.district,
                       m.national_lifecycle, m.display_lat, m.display_lon, m.precision_class,
                       g.final_v7_value AS available_it_capacity
                FROM map_entities m
                LEFT JOIN v7_granular_parameter_matrix g
                  ON g.canonical_entity_id = m.canonical_entity_id AND g.granular_param_id = 'G08_OPERATIONAL_IT_MW'
                WHERE m.public_marker = 1 AND m.display_lat IS NOT NULL AND m.display_lon IS NOT NULL
                """
            )
        )
        results = []
        for r in rows:
            if company and company.strip() and company.upper() != "ALL":
                if (r.get("operator_label") or "").strip().lower() != company.strip().lower():
                    continue
            if status_group and status_group.strip() and status_group.upper() != "ALL":
                if status_group.strip().lower() not in (r.get("national_lifecycle") or "").lower():
                    continue
            dist = _haversine_km(lat, lon, float(r["display_lat"]), float(r["display_lon"]))
            if dist <= radius_km:
                results.append({
                    "nearby_facility_id": r["canonical_entity_id"],
                    "nearby_facility_name": r["entity_name"],
                    "nearby_operator": r["operator_label"],
                    "nearby_state_ut": r["state_ut"],
                    "nearby_district": r["district"],
                    "nearby_operational_status": r["national_lifecycle"],
                    "nearby_available_it_capacity": r["available_it_capacity"],
                    "distance_km": round(dist, 2),
                    "distance_status": "APPROXIMATE_STRAIGHT_LINE_FROM_SELECTED_POINT",
                    "shared_generalized_coords_flag": False,
                    "precision_class": r["precision_class"],
                })
        results.sort(key=lambda x: (x["distance_km"], x["nearby_facility_name"] or ""))
        return {"radius_km": radius_km, "count": len(results), "stored_user_location": False, "results": results, "actual_production_eligibility": None}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5. Regional Stats & Multi-Website Audit
# ---------------------------------------------------------------------------

@router.get("/stats/regional", dependencies=[Depends(_allow_params("level", "state_ut"))])
def v7_regional_stats(level: str = Query("state"), state_ut: Optional[str] = Query(None)):
    lvl = level.strip().lower()
    if lvl not in ("state", "district", "city"):
        raise HTTPException(status_code=400, detail="level must be state, district, or city.")
    conn = _get_v7_conn()
    try:
        table_map = {
            "state": ("v5_regional_state_stats", "total_research_records DESC, state_ut ASC"),
            "district": ("v5_regional_district_stats", "total_research_records DESC, district ASC"),
            "city": ("v5_regional_city_stats", "available_public_locations DESC, city_or_locality ASC"),
        }
        table, order_by = table_map[lvl]
        if state_ut and state_ut.strip() and state_ut.upper() != "ALL":
            rows = _rows(conn.execute(f"SELECT * FROM {table} WHERE LOWER(state_ut) = ? ORDER BY {order_by}", (state_ut.strip().lower(),)))
        else:
            rows = _rows(conn.execute(f"SELECT * FROM {table} ORDER BY {order_by}"))
        return {"level": lvl, "count": len(rows), "items": rows, "actual_production_eligibility": None}
    finally:
        conn.close()


@router.get("/audit/multi-website-conflicts", dependencies=[Depends(_allow_params())])
def v7_multi_website_conflicts():
    conn = _get_v7_conn()
    try:
        return {
            "v7_site_audit": _rows(conn.execute("SELECT * FROM v7_multi_website_parameter_audit ORDER BY source_site_id ASC")),
            "v7_web_sources": _rows(conn.execute("SELECT * FROM v7_web_sources ORDER BY source_id ASC")),
            "v7_transition_summary": _rows(conn.execute("SELECT * FROM v7_transition_summary")),
            "directories": _rows(conn.execute("SELECT * FROM v6_multi_website_directory_summary ORDER BY directory_id ASC")),
            "conflicts": _rows(conn.execute("SELECT * FROM v6_source_conflict_register ORDER BY conflict_id ASC")),
            "actual_production_eligibility": None,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 6. Multi-Facility Side-by-Side Comparison (2 to 4 records, all 36 V7 params!)
# ---------------------------------------------------------------------------

@router.get("/india-map/compare", dependencies=[Depends(_allow_params("ids"))])
def v7_compare_facilities(ids: str = Query(...)):
    unique_ids: List[str] = []
    for x in (ids or "").split(","):
        s = x.strip()
        if s and s not in unique_ids:
            unique_ids.append(s)
    if len(unique_ids) < 2 or len(unique_ids) > 4:
        raise HTTPException(status_code=400, detail="Please select between 2 and 4 data centers to compare.")
    conn = _get_v7_conn()
    try:
        ph = ",".join("?" for _ in unique_ids)
        ents = _rows(
            conn.execute(
                f"SELECT canonical_entity_id, entity_name, operator_label, state_ut, district, national_lifecycle, precision_class, public_marker, display_lat, display_lon FROM map_entities WHERE canonical_entity_id IN ({ph})",
                tuple(unique_ids),
            )
        )
        ent_map = {e["canonical_entity_id"]: e for e in ents}
        raw_params = _rows(
            conn.execute(
                f"SELECT * FROM v7_granular_parameter_matrix WHERE canonical_entity_id IN ({ph}) ORDER BY granular_param_id ASC",
                tuple(unique_ids),
            )
        )
        by_cid: Dict[str, Dict[str, Any]] = {}
        for r in raw_params:
            norm = _normalize_v7_param(r)
            by_cid.setdefault(r["canonical_entity_id"], {})[norm["parameter_id"]] = norm

        # Preserve prior non-sensitive V3 water source in G22 when comparing too
        for r in _safe_query(
            conn,
            f"SELECT canonical_entity_id, value_text, unit, observation_level, availability_status FROM v3_facility_parameter_matrix WHERE canonical_entity_id IN ({ph}) AND parameter_id='P04_WATER_SOURCE'",
            tuple(unique_ids),
        ):
            cid = r["canonical_entity_id"]
            if (r.get("availability_status") or "").upper() != "WITHHELD_SENSITIVE" and (r.get("value_text") or "").strip():
                g22 = by_cid.get(cid, {}).get("G22_WATER_SOURCE")
                if g22 and not (g22.get("value_text") or "").strip() and g22["availability_status"] == "UNAVAILABLE_AFTER_RESEARCH":
                    g22["value_text"] = r["value_text"]
                    g22["unit"] = r.get("unit")
                    g22["observation_level"] = r.get("observation_level") or "FACILITY"
                    g22["availability_status"] = r["availability_status"]

        facilities = [{"info": ent_map[cid], "params": by_cid.get(cid, {})} for cid in unique_ids if cid in ent_map]
        return {"count": len(facilities), "facilities": facilities, "actual_production_eligibility": None}
    finally:
        conn.close()
