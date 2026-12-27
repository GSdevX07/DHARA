"""
Read-Only India Data Center Map V6 API Router (/api/v6/*)

Connects strictly read-only (`?mode=ro&immutable=1` + `PRAGMA query_only = ON`)
to the verified V6 database:
  data/private_research/India_Data_Center_Map_v6.db
  SHA-256: 9f1ccf1d9e982ba9d0e3d404485405f13278caaf31628595072018780230be97

Preserves all governance and privacy rules:
  - Loopback-only access (rejects non-loopback hosts with HTTP 403).
  - Exact SHA-256 verification before opening the database.
  - Zero exposure of `map_private_state_details` (`source_lat`, `source_lon`, `raw_state_json`).
  - Zero sensitive/restricted facilities in public markers or nearby search.
  - Does not store user-selected map coordinates.
  - Keeps `actual_production_eligibility` strictly NULL.
  - Parameterized SQL everywhere; unknown query parameters rejected (HTTP 400).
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
DEFAULT_V6_DB = PRIVATE_DIR / "India_Data_Center_Map_v6.db"
EXPECTED_V6_DB_SHA256 = "9f1ccf1d9e982ba9d0e3d404485405f13278caaf31628595072018780230be97"
STATE_BOUNDARIES_PATH = BASE_DIR / "data" / "geojson" / "india_states_36_geoboundaries_wgs84.geojson"

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
_ALLOWED_ORIGIN_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
_VALID_RADII = frozenset({5, 10, 25, 50, 100, 250})

_DEFAULT_RESOLVER: Callable[[], Path] = lambda: Path(
    os.getenv("INDIA_MAP_V6_DB_PATH", str(DEFAULT_V6_DB))
)
_v6_db_resolver: Callable[[], Path] = _DEFAULT_RESOLVER
_sha_cache: Dict[str, Tuple[int, int, str]] = {}


def configure_v6_db_resolver(resolver: Callable[[], Path]) -> None:
    global _v6_db_resolver
    _v6_db_resolver = resolver
    _sha_cache.clear()


def _require_loopback(request: Request) -> None:
    if os.getenv("ENABLE_PRIVATE_INDIA_RESEARCH", "true").strip().lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=403, detail="India Map V6 routes are disabled in this environment.")
    client_host = (request.client.host if request.client else "") or ""
    if client_host not in _LOOPBACK_HOSTS and client_host != "testclient":
        raise HTTPException(status_code=403, detail="India Map V6 routes accept loopback connections only.")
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


def _get_v6_conn() -> sqlite3.Connection:
    raw = Path(_v6_db_resolver())
    if ".." in raw.parts or raw.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
        raise HTTPException(status_code=503, detail="India Map V6 database configuration rejected.")
    db_path = raw.resolve()
    if not db_path.exists():
        raise HTTPException(status_code=503, detail="India Map V6 database is unavailable.")
    if _v6_db_resolver is _DEFAULT_RESOLVER:
        try:
            db_path.relative_to(PRIVATE_DIR.resolve())
        except ValueError:
            raise HTTPException(status_code=503, detail="India Map V6 DB path must stay under private_research.")
    expected = os.getenv("INDIA_MAP_V6_DB_SHA256", EXPECTED_V6_DB_SHA256).strip().lower()
    if expected and _sha256_cached(db_path) != expected:
        raise HTTPException(status_code=503, detail="India Map V6 database SHA-256 verification failed.")
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro&immutable=1", uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON;")
        return conn
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Failed to open India Map V6 database read-only.")


def _rows(cur: sqlite3.Cursor) -> List[Dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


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
    param_stats: Dict[str, Dict[str, Any]],
    nearby_counts: Dict[str, int],
    v6_new_ids: set,
    v4_new_ids: set,
) -> Dict[str, Any]:
    lat = r.get("display_lat")
    lon = r.get("display_lon")
    has_coords = lat is not None and lon is not None
    coord_key = f"{round(float(lat), 5)},{round(float(lon), 5)}" if has_coords else None
    cid = r["canonical_entity_id"]
    ps = param_stats.get(cid, {})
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
        "added_in_v6": cid in v6_new_ids,
        "added_in_v4": cid in v4_new_ids,
        "reported_params": int(ps.get("reported", 0)),
        "capacity_text": ps.get("p02_value"),
        "water_source_status": ps.get("p04_status"),
        "water_consumption_status": ps.get("p05_status"),
        "pin_category": _classify_pin_category(r),
        "coord_group_key": coord_key,
        "overlap_count": overlap_counts[coord_key] if coord_key else 0,
        "actual_production_eligibility": None,
    }


router = APIRouter(
    prefix="/api/v6",
    tags=["India Data Center Map V6 (Read-Only)"],
    dependencies=[Depends(_require_loopback)],
)


# ---------------------------------------------------------------------------
# 1. Bootstrap Map Payload (ALL 675 entities, 378 pins, 297 index-only)
# ---------------------------------------------------------------------------

@router.get("/india-map/bootstrap", dependencies=[Depends(_allow_params())])
def v6_bootstrap():
    conn = _get_v6_conn()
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

        param_stats: Dict[str, Dict[str, Any]] = {}
        for r in conn.execute(
            "SELECT canonical_entity_id, parameter_id, availability_status, value_text FROM v3_facility_parameter_matrix"
        ):
            cid = r["canonical_entity_id"]
            st = r["availability_status"] or ""
            ps = param_stats.setdefault(cid, {"reported": 0, "p02_value": None, "p04_status": None, "p05_status": None})
            if st.startswith("REPORTED_"):
                ps["reported"] += 1
            if r["parameter_id"] == "P02_CAPACITY" and r["value_text"]:
                ps["p02_value"] = r["value_text"][:120]
            elif r["parameter_id"] == "P04_WATER_SOURCE":
                ps["p04_status"] = st
            elif r["parameter_id"] == "P05_WATER_CONSUMPTION":
                ps["p05_status"] = st

        nearby_counts = {
            r["origin_facility_id"]: int(r["nearby_within_250km"] or 0)
            for r in conn.execute("SELECT origin_facility_id, nearby_within_250km FROM v_v5_nearby_summary_by_origin")
        }
        v6_new_ids = {r[0] for r in conn.execute("SELECT canonical_entity_id FROM v6_new_verified_facilities")}
        v4_new_ids = {r[0] for r in conn.execute("SELECT canonical_entity_id FROM v4_new_verified_facilities")}

        overlap_counts: Counter = Counter()
        for r in raw_entities:
            if r["display_lat"] is not None and r["display_lon"] is not None:
                overlap_counts[f"{round(float(r['display_lat']), 5)},{round(float(r['display_lon']), 5)}"] += 1

        entities = [
            _row_to_public_pin(r, overlap_counts, param_stats, nearby_counts, v6_new_ids, v4_new_ids)
            for r in raw_entities
        ]
        displayed = [e for e in entities if e["display_lat"] is not None and e["display_lon"] is not None]
        inv_only = [e for e in entities if e["display_lat"] is None or e["display_lon"] is None]
        cat_counts = Counter(e["pin_category"] for e in displayed)

        states = _rows(conn.execute("SELECT * FROM map_states ORDER BY state_ut ASC"))
        state_stats_v6 = {
            r["state_ut"]: dict(r)
            for r in conn.execute("SELECT * FROM v5_regional_state_stats ORDER BY state_ut ASC")
        }
        districts = _rows(conn.execute("SELECT * FROM map_districts ORDER BY state_ut ASC, district ASC"))
        district_stats_v6 = _rows(conn.execute("SELECT * FROM v5_regional_district_stats ORDER BY total_research_records DESC, district ASC"))
        city_stats_v6 = _rows(conn.execute("SELECT * FROM v5_regional_city_stats ORDER BY available_public_locations DESC, city_or_locality ASC"))
        domain_completeness = _rows(conn.execute("SELECT * FROM v3_domain_completeness_summary ORDER BY parameter_id ASC"))
        transition_rows = _rows(conn.execute("SELECT * FROM v6_transition_summary"))

        for st in states:
            v6s = state_stats_v6.get(st["state_ut"], {})
            st["v6_total"] = v6s.get("total_research_records", st.get("records", 0))
            st["v6_operating_commercial"] = v6s.get("operating_commercial_dcs", 0)
            st["v6_under_construction"] = v6s.get("under_construction_projects", 0)
            st["v6_proposed"] = v6s.get("proposed_or_planned_projects", 0)
            st["v6_public_markers"] = v6s.get("available_public_locations", 0)
            st["v6_operational_mw"] = v6s.get("reported_operational_it_mw")
            st["v6_planned_mw"] = v6s.get("reported_planned_or_uc_mw")
            st["v6_water_disclosures"] = v6s.get("water_disclosures_available", 0)
            st["v6_electricity_disclosures"] = v6s.get("electricity_disclosures_available", 0)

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
            "operating_commercial_dcs": sum(int(s.get("operating_commercial_dcs") or 0) for s in state_stats_v6.values()),
            "under_construction_projects": sum(int(s.get("under_construction_projects") or 0) for s in state_stats_v6.values()),
            "proposed_or_planned_projects": sum(int(s.get("proposed_or_planned_projects") or 0) for s in state_stats_v6.values()),
            "states_and_uts": len(states),
            "revenue_districts": len(districts),
            "parameter_matrix_rows": conn.execute("SELECT COUNT(*) FROM v3_facility_parameter_matrix").fetchone()[0],
            "nearby_directed_pairs": conn.execute("SELECT COUNT(*) FROM v5_nearby_facilities_distance").fetchone()[0],
            "nearby_unique_pairs": conn.execute("SELECT COUNT(*) FROM v5_nearby_facilities_distance").fetchone()[0] // 2,
            "nearby_eligible_origins": len(nearby_counts),
            "new_facilities_v6": len(v6_new_ids),
            "existing_enrichments_v6": conn.execute("SELECT COUNT(*) FROM v6_existing_facility_enrichments").fetchone()[0],
            "web_sources_v6": conn.execute("SELECT COUNT(*) FROM v6_web_sources").fetchone()[0],
            "web_sources_v4": conn.execute("SELECT COUNT(*) FROM v4_web_sources").fetchone()[0],
            "web_sources_v3": conn.execute("SELECT COUNT(*) FROM v3_web_sources").fetchone()[0],
            "web_sources_v2": conn.execute("SELECT COUNT(*) FROM map_web_sources_v2").fetchone()[0],
            "directories_audited": conn.execute("SELECT COUNT(*) FROM v6_multi_website_directory_summary").fetchone()[0],
            "source_conflicts_logged": conn.execute("SELECT COUNT(*) FROM v6_source_conflict_register").fetchone()[0],
            "pin_category_counts": dict(cat_counts),
            "actual_production_eligibility": None,
        }

        return {
            "database_sha256": EXPECTED_V6_DB_SHA256,
            "restricted_archival_coordinates_exposed": False,
            "summary": summary,
            "domain_completeness_summary": domain_completeness,
            "transition_summary": transition_rows,
            "states": states,
            "districts": districts,
            "state_stats": list(state_stats_v6.values()),
            "district_stats": district_stats_v6,
            "city_stats": city_stats_v6,
            "boundaries": boundaries,
            "entities": entities,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Complete Six-Tab Facility Detail Endpoint
# ---------------------------------------------------------------------------

def _safe_query(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    try:
        return _rows(conn.execute(sql, params))
    except sqlite3.Error:
        return []


@router.get("/india-map/facilities/{entity_id}", dependencies=[Depends(_allow_params())])
def v6_facility_detail(entity_id: str):
    eid = entity_id.strip()
    if not eid:
        raise HTTPException(status_code=400, detail="Facility ID must not be empty.")
    conn = _get_v6_conn()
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

        matrix_rows = _safe_query(conn, "SELECT * FROM v3_facility_parameter_matrix WHERE canonical_entity_id = ? ORDER BY parameter_id ASC", (cid,))
        applicability_rows = _safe_query(conn, "SELECT * FROM v3_facility_applicability_audit WHERE canonical_entity_id = ? LIMIT 1", (cid,))
        applicability = applicability_rows[0] if applicability_rows else {}
        geo_ctx_rows = _safe_query(conn, "SELECT * FROM v3_geographic_context_links WHERE canonical_entity_id = ? LIMIT 1", (cid,))
        geo_ctx = geo_ctx_rows[0] if geo_ctx_rows else {}

        # V6 / V4 enrichments & conflicts
        v6_new = _safe_query(conn, "SELECT * FROM v6_new_verified_facilities WHERE canonical_entity_id = ? LIMIT 1", (cid,))
        v4_new = _safe_query(conn, "SELECT * FROM v4_new_verified_facilities WHERE canonical_entity_id = ? LIMIT 1", (cid,))
        v6_enrich = _safe_query(conn, "SELECT * FROM v6_existing_facility_enrichments WHERE canonical_entity_id = ? ORDER BY enrichment_id ASC", (cid,))
        v6_conflicts = _safe_query(conn, "SELECT * FROM v6_source_conflict_register WHERE canonical_entity_id = ? ORDER BY conflict_id ASC", (cid,))
        aliases = _safe_query(conn, "SELECT * FROM v4_operator_rebranding_aliases WHERE affected_v4_entity_ids LIKE ?", (f"%{cid}%",))

        # Parameter subsets grouped for clean 6-tab panel
        by_param: Dict[str, List[Dict[str, Any]]] = {}
        for pr in matrix_rows:
            by_param.setdefault(pr["parameter_id"], []).append(pr)

        def pick_params(pids: List[str]) -> List[Dict[str, Any]]:
            out = []
            for pid in pids:
                out.extend(by_param.get(pid, []))
            return out

        # Frozen facility & corporate info (raw coords stripped!)
        f_rows = _safe_query(conn, "SELECT * FROM facilities WHERE facility_id = ? LIMIT 1", (hid,))
        fac_frozen = dict(f_rows[0]) if f_rows else {}
        fac_frozen.pop("latitude", None)
        fac_frozen.pop("longitude", None)

        fcm = _safe_query(conn, "SELECT * FROM facility_company_map WHERE facility_id = ? LIMIT 1", (hid,))
        comp_id = fcm[0]["canonical_company_id"] if fcm else None
        comp_rows = _safe_query(conn, "SELECT * FROM canonical_companies WHERE canonical_company_id = ? LIMIT 1", (comp_id,)) if comp_id else []
        comp = comp_rows[0] if comp_rows else None
        own_rows = _safe_query(conn, "SELECT * FROM corporate_ownership WHERE canonical_company_id = ? LIMIT 1", (comp_id,)) if comp_id else []
        ownership = own_rows[0] if own_rows else None

        # Detail tables
        typed_cap = _safe_query(conn, "SELECT capacity_obs_id, raw_text, unit_class, numeric_quantity FROM typed_capacity_observations WHERE canonical_entity_id = ? ORDER BY capacity_obs_id", (cid,))
        atomic_hw = _safe_query(conn, "SELECT hw_obs_id, system_or_model, accelerator_or_cpu, compute_capacity, rack_or_node_count FROM atomic_hardware_observations WHERE host_or_facility_id IN (?, ?) ORDER BY hw_obs_id", (cid, hid))
        gpu_racks = _safe_query(conn, "SELECT hw_obs_id, hardware_record_type, inventory_temporal_status, accelerator_model, disclosed_unit_count, max_rack_density_kw FROM hardware_gpu_tpu_racks WHERE facility_id = ? ORDER BY hw_obs_id", (hid,))
        cooling = _safe_query(conn, "SELECT cooling_technology_class, primary_water_source, recycled_or_zld_flag, groundwater_dependency_flag FROM facility_cooling_and_water_sources WHERE facility_id = ?", (hid,))
        academic = _safe_query(conn, "SELECT hpc_record_id, host_name, institution_operator FROM academic_hpc_hosts WHERE canonical_entity_id = ?", (cid,))

        elec_obs = _safe_query(conn, "SELECT elec_obs_id, reporting_year, disclosure_boundary, entity_scope_class, electricity_mwh, measurement_governance FROM electricity_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,))
        pue_carb = _safe_query(conn, "SELECT pue_carb_id, metric_class, measurement_basis, metric_value, grid_emission_factor_version, reporting_year FROM pue_and_carbon_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,))
        renewables = _safe_query(conn, "SELECT re_obs_id, disclosure_boundary, renewable_share_pct, procurement_mechanism, reporting_year FROM renewable_energy_disclosures WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,))
        tariffs = _safe_query(conn, "SELECT consumer_category, charge_type, tariff_value, billing_unit, effective_period FROM electricity_tariff_observations WHERE jurisdiction_id = ? ORDER BY tariff_obs_id ASC LIMIT 20", (jid,))

        water_obs = _safe_query(conn, "SELECT reporting_year, water_metric_class, water_flow_or_ratio_type, measurement_boundary, volume_m3, wue_l_per_kwh FROM water_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,))
        gw_dist = _safe_query(conn, "SELECT district_name, assessment_year, extractable_resource, total_extraction, unit, published_stage_pct, category FROM cgwb_district_year_observations WHERE jurisdiction_id = ? AND (LOWER(district_name) LIKE ? OR ? = '') ORDER BY assessment_year DESC LIMIT 20", (jid, f"%{dist_name.lower()}%", dist_name))
        gw_sw = _safe_query(conn, "SELECT assessment_year, metric_or_scope, extractable_resource, total_extraction, unit, published_stage_pct FROM cgwb_statewide_year_observations WHERE jurisdiction_id = ? ORDER BY assessment_year DESC LIMIT 12", (jid,))
        climate = _safe_query(conn, "SELECT station_or_scope, normal_period, month_or_metric, measured_value, unit, published_annual_value FROM imd_climate_station_observations WHERE jurisdiction_id = ? LIMIT 12", (jid,))
        env_regs = _safe_query(conn, "SELECT authority_or_regime, title_or_rule, effective_year, status_or_summary FROM environmental_regulatory_observations WHERE jurisdiction_id = ? LIMIT 12", (jid,))

        fin_perf = _safe_query(conn, "SELECT * FROM company_financial_performance WHERE canonical_company_id = ?", (comp_id,)) if comp_id else []
        capex_opex = _safe_query(conn, "SELECT * FROM company_capex_opex_utility WHERE canonical_company_id = ?", (comp_id,)) if comp_id else []
        debt_sum = _safe_query(conn, "SELECT * FROM company_debt_summary WHERE canonical_company_id = ?", (comp_id,)) if comp_id else []
        policies = _safe_query(conn, "SELECT policy_title, issuing_authority, effective_year, incentive_or_status FROM policy_regulatory_observations WHERE jurisdiction_id = ? LIMIT 15", (jid,))

        # Sources across V2, V3, V4, V6
        web_obs_v3 = _safe_query(
            conn,
            """
            SELECT w.*, s.publisher, s.document_title, s.publication_date
            FROM v3_web_verified_observations w
            LEFT JOIN v3_web_sources s ON s.web_source_id = w.web_source_id
            WHERE w.canonical_entity_id = ?
            ORDER BY w.parameter_id ASC
            """,
            (cid,),
        )
        v3_sids = sorted({r["web_source_id"] for r in web_obs_v3 if r.get("web_source_id")})
        web_srcs_v3 = []
        if v3_sids:
            ph = ",".join("?" for _ in v3_sids)
            web_srcs_v3 = _safe_query(conn, f"SELECT * FROM v3_web_sources WHERE web_source_id IN ({ph}) ORDER BY web_source_id ASC", tuple(v3_sids))
        web_srcs_v2 = _safe_query(conn, "SELECT * FROM map_web_sources_v2 WHERE canonical_entity_id = ?", (cid,))
        v6_urls = {r.get("source_url") for r in v6_enrich if r.get("source_url")}
        if v6_new and v6_new[0].get("independent_source_url"):
            v6_urls.add(v6_new[0]["independent_source_url"])
        web_srcs_v6 = []
        if v6_urls:
            all_v6_s = _safe_query(conn, "SELECT * FROM v6_web_sources")
            web_srcs_v6 = [s for s in all_v6_s if s.get("url") in v6_urls]

        # Nearby summary for this facility
        ns_rows = _safe_query(conn, "SELECT * FROM v_v5_nearby_summary_by_origin WHERE origin_facility_id = ? LIMIT 1", (cid,))
        nearby_summary = ns_rows[0] if ns_rows else None
        nearby_preview = _safe_query(
            conn,
            """
            SELECT nearby_facility_id, nearby_facility_name, nearby_operator, nearby_state_ut, nearby_district,
                   nearby_operational_status, nearby_available_it_capacity, distance_km,
                   distance_status, shared_generalized_coords_flag, is_cross_district, is_cross_state, distance_disclaimer
            FROM v5_nearby_facilities_distance
            WHERE origin_facility_id = ? AND within_25km = 1
            ORDER BY distance_km ASC, nearby_facility_name ASC
            LIMIT 12
            """,
            (cid,),
        )

        src_rows = _safe_query(conn, "SELECT source_id, filename, drive_url FROM map_sources WHERE source_id = ? LIMIT 1", (ent.get("source_id"),))
        src_meta = src_rows[0] if src_rows else None

        return {
            "actual_production_eligibility": None,
            "applicability_audit": applicability,
            "geographic_context": geo_ctx,
            "parameter_matrix": matrix_rows,
            "v6_new_facility": v6_new[0] if v6_new else None,
            "v4_new_facility": v4_new[0] if v4_new else None,
            "v6_enrichments": v6_enrich,
            "v6_conflicts": v6_conflicts,
            "operator_aliases": aliases,
            "nearby_summary": nearby_summary,
            "nearby_preview": nearby_preview,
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
            },
            "infrastructure": {
                "v3_parameters": pick_params(["P02_CAPACITY", "P06_COOLING_TECHNOLOGY", "P11_HARDWARE_HPC", "P14_CERTIFICATIONS"]),
                "frozen_it_load_mw": fac_frozen.get("it_load_mw"),
                "typed_capacity_observations": typed_cap,
                "hardware_gpu_tpu_racks": gpu_racks,
                "atomic_hardware_observations": atomic_hw,
                "cooling_and_water_sources": cooling,
                "academic_hpc_links": academic,
            },
            "electricity_and_carbon": {
                "v3_parameters": pick_params(["P03_ELECTRICITY_CONSUMPTION", "P07_PUE", "P09_CARBON_EMISSIONS", "P10_RENEWABLE_ENERGY"]),
                "facility_electricity_observations": elec_obs,
                "facility_pue_and_carbon": pue_carb,
                "facility_renewable_disclosures": renewables,
                "state_electricity_tariffs": tariffs,
            },
            "water_and_environment": {
                "v3_parameters": pick_params(["P04_WATER_SOURCE", "P05_WATER_CONSUMPTION", "P08_WUE"]),
                "facility_water_observations": water_obs,
                "cgwb_district_year_observations": gw_dist,
                "cgwb_statewide_year_observations": gw_sw,
                "imd_climate_observations": climate,
                "environmental_regulations": env_regs,
            },
            "financial_and_corporate": {
                "v3_parameters": pick_params(["P12_CORPORATE_IDENTITY", "P13_FINANCIAL_INVESTMENT"]),
                "canonical_company": comp,
                "corporate_ownership": ownership,
                "company_financial_performance": fin_perf,
                "company_capex_opex_utility": capex_opex,
                "company_debt_summary": debt_sum,
                "state_policies_and_incentives": policies,
            },
            "sources_and_verification": {
                "v6_web_sources": web_srcs_v6,
                "v3_web_sources": web_srcs_v3,
                "v3_web_verified_observations": web_obs_v3,
                "map_web_sources_v2": web_srcs_v2,
                "primary_web_url": ent["web_url"] or (v6_new[0]["independent_source_url"] if v6_new else None),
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
# 3. Nearby Data Centers Contract (V6 precomputed geodesic pairs)
# ---------------------------------------------------------------------------

@router.get("/facilities/{canonical_entity_id}/nearby", dependencies=[Depends(_allow_params("radius_km", "include_cross_state", "status_group", "company"))])
def v6_nearby_facilities(
    canonical_entity_id: str,
    radius_km: int = Query(50),
    include_cross_state: bool = Query(True),
    status_group: Optional[str] = Query(None),
    company: Optional[str] = Query(None),
):
    if radius_km not in _VALID_RADII:
        raise HTTPException(status_code=400, detail="radius_km must be one of 5, 10, 25, 50, 100, 250.")
    cid = canonical_entity_id.strip()
    conn = _get_v6_conn()
    try:
        origin = conn.execute(
            "SELECT canonical_entity_id, entity_name, operator_label, state_ut, district, public_marker, display_lat, display_lon, precision_class, national_lifecycle FROM map_entities WHERE canonical_entity_id = ? LIMIT 1",
            (cid,),
        ).fetchone()
        if not origin:
            raise HTTPException(status_code=404, detail="Facility not found.")
        if int(origin["public_marker"] or 0) != 1:
            return {
                "origin": dict(origin),
                "eligible": False,
                "radius_km": radius_km,
                "count": 0,
                "notice": "Nearby search is available for verified public commercial locations only.",
                "results": [],
                "actual_production_eligibility": None,
            }
        band_col = f"within_{radius_km}km"
        clauses = ["origin_facility_id = ?", f"{band_col} = 1"]
        params: List[Any] = [cid]
        if not include_cross_state:
            clauses.append("is_cross_state = 0")
        if status_group and status_group.strip() and status_group.upper() != "ALL":
            clauses.append("LOWER(nearby_status_group) LIKE ?")
            params.append(f"%{status_group.strip().lower()}%")
        if company and company.strip() and company.upper() != "ALL":
            clauses.append("LOWER(nearby_operator) = ?")
            params.append(company.strip().lower())

        sql = f"""
            SELECT nearby_facility_id, nearby_facility_name, nearby_operator, nearby_state_ut,
                   nearby_district, nearby_operational_status, nearby_status_group,
                   nearby_available_it_capacity, distance_km, haversine_km, radius_band_km,
                   is_cross_district, is_cross_state, shared_generalized_coords_flag,
                   distance_status, distance_disclaimer, origin_precision_class, nearby_precision_class
            FROM v5_nearby_facilities_distance
            WHERE {' AND '.join(clauses)}
            ORDER BY distance_km ASC, nearby_facility_name ASC
        """
        results = _rows(conn.execute(sql, tuple(params)))
        return {
            "origin": dict(origin),
            "eligible": True,
            "radius_km": radius_km,
            "include_cross_state": include_cross_state,
            "count": len(results),
            "distance_note": "Distances are approximate straight-line distances, not road travel distances. Shared area coordinates do not mean two facilities are in the same building.",
            "results": results,
            "actual_production_eligibility": None,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4. Nearby Facilities From Any Map Point (does NOT store user coordinates!)
# ---------------------------------------------------------------------------

@router.get("/india-map/nearby-point", dependencies=[Depends(_allow_params("lat", "lon", "radius_km", "status_group", "company"))])
def v6_nearby_from_point(
    lat: float = Query(..., ge=5.0, le=38.0),
    lon: float = Query(..., ge=67.0, le=98.0),
    radius_km: int = Query(50),
    status_group: Optional[str] = Query(None),
    company: Optional[str] = Query(None),
):
    if radius_km not in _VALID_RADII:
        raise HTTPException(status_code=400, detail="radius_km must be one of 5, 10, 25, 50, 100, 250.")
    conn = _get_v6_conn()
    try:
        rows = _rows(
            conn.execute(
                """
                SELECT m.canonical_entity_id, m.entity_name, m.operator_label, m.state_ut, m.district,
                       m.national_lifecycle, m.display_lat, m.display_lon, m.precision_class,
                       p.value_text AS available_it_capacity
                FROM map_entities m
                LEFT JOIN v3_facility_parameter_matrix p
                  ON p.canonical_entity_id = m.canonical_entity_id AND p.parameter_id = 'P02_CAPACITY'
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
        return {
            "radius_km": radius_km,
            "count": len(results),
            "stored_user_location": False,
            "distance_note": "Approximate straight-line distance from the point you clicked on the map (not road travel distance). Your selected location is not saved.",
            "results": results,
            "actual_production_eligibility": None,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5. Regional Statistics Contract (state | district | city)
# ---------------------------------------------------------------------------

@router.get("/stats/regional", dependencies=[Depends(_allow_params("level", "state_ut"))])
def v6_regional_stats(
    level: str = Query("state"),
    state_ut: Optional[str] = Query(None),
):
    lvl = level.strip().lower()
    if lvl not in ("state", "district", "city"):
        raise HTTPException(status_code=400, detail="level must be state, district, or city.")
    conn = _get_v6_conn()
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


# ---------------------------------------------------------------------------
# 6. Multi-Website Audit & Source Conflicts Contract
# ---------------------------------------------------------------------------

@router.get("/audit/multi-website-conflicts", dependencies=[Depends(_allow_params())])
def v6_multi_website_conflicts():
    conn = _get_v6_conn()
    try:
        return {
            "directories": _rows(conn.execute("SELECT * FROM v6_multi_website_directory_summary ORDER BY directory_id ASC")),
            "conflicts": _rows(conn.execute("SELECT * FROM v6_source_conflict_register ORDER BY conflict_id ASC")),
            "exclusions": _rows(conn.execute("SELECT * FROM v6_noise_and_duplicate_exclusions ORDER BY exclusion_id ASC")),
            "new_facilities": _rows(conn.execute("SELECT * FROM v6_new_verified_facilities ORDER BY canonical_entity_id ASC")),
            "v6_web_sources": _rows(conn.execute("SELECT * FROM v6_web_sources ORDER BY source_id ASC")),
            "v4_web_sources": _rows(conn.execute("SELECT * FROM v4_web_sources ORDER BY source_id ASC")),
            "transition_summary": _rows(conn.execute("SELECT * FROM v6_transition_summary")),
            "actual_production_eligibility": None,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 7. Side-by-Side Multi-Facility Comparison (2 to 4 India V6 records)
# ---------------------------------------------------------------------------

@router.get("/india-map/compare", dependencies=[Depends(_allow_params("ids"))])
def v6_compare_facilities(ids: str = Query(...)):
    raw_ids = [x.strip() for x in ids.split(",") if x.strip()]
    unique_ids: List[str] = []
    for x in raw_ids:
        if x not in unique_ids:
            unique_ids.append(x)
    if len(unique_ids) < 2 or len(unique_ids) > 4:
        raise HTTPException(status_code=400, detail="Please select between 2 and 4 data centers to compare.")
    conn = _get_v6_conn()
    try:
        ph = ",".join("?" for _ in unique_ids)
        ents = _rows(
            conn.execute(
                f"""
                SELECT canonical_entity_id, entity_name, operator_label, state_ut, district,
                       national_lifecycle, precision_class, public_marker, display_lat, display_lon
                FROM map_entities
                WHERE canonical_entity_id IN ({ph})
                """,
                tuple(unique_ids),
            )
        )
        ent_map = {e["canonical_entity_id"]: e for e in ents}
        matrix_rows = _rows(
            conn.execute(
                f"SELECT canonical_entity_id, parameter_id, parameter_name, value_text, unit, availability_status, observation_level, reporting_period, measurement_basis FROM v3_facility_parameter_matrix WHERE canonical_entity_id IN ({ph}) ORDER BY parameter_id ASC",
                tuple(unique_ids),
            )
        )
        by_cid: Dict[str, Dict[str, Any]] = {}
        for r in matrix_rows:
            by_cid.setdefault(r["canonical_entity_id"], {})[r["parameter_id"]] = r

        facilities = []
        for cid in unique_ids:
            if cid not in ent_map:
                continue
            facilities.append({
                "info": ent_map[cid],
                "params": by_cid.get(cid, {}),
            })
        return {
            "count": len(facilities),
            "facilities": facilities,
            "note": "We only display comparable facts and never rank facilities when data is missing or measured differently.",
            "actual_production_eligibility": None,
        }
    finally:
        conn.close()
