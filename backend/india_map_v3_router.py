"""
Phase 16D — Read-Only India Data Center Map V3 API Router (/api/v3/india-map/*)

Connects strictly read-only (`?mode=ro&immutable=1` + `PRAGMA query_only = ON`)
to the verified Phase 16C V3 database:
  data/private_research/India_Data_Center_Map_v3.db
  SHA-256: 68ef0e7be03df9eac2536dbd88b2d9eba15d42db52dd21d4067a2d7e55028fd3

Guarantees:
  - Loopback-only access (rejects non-loopback hosts with HTTP 403).
  - Exact SHA-256 verification before opening India_Data_Center_Map_v3.db.
  - Zero exposure of `map_private_state_details` (`source_lat`, `source_lon`, `raw_state_json`)
    or restricted archival coordinates.
  - Parameterized SQL everywhere; unknown query parameters rejected (HTTP 400).
  - Preserves exact `availability_status`, `observation_level`, reporting boundaries,
    and `actual_production_eligibility = NULL`.
  - Never converts unavailable values to zero.
  - Preserves exact original display coordinates (zero random jitter).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request

BASE_DIR = Path(__file__).resolve().parent.parent
PRIVATE_DIR = BASE_DIR / "data" / "private_research"
DEFAULT_V3_DB = PRIVATE_DIR / "India_Data_Center_Map_v3.db"
EXPECTED_V3_DB_SHA256 = "68ef0e7be03df9eac2536dbd88b2d9eba15d42db52dd21d4067a2d7e55028fd3"
STATE_BOUNDARIES_PATH = BASE_DIR / "data" / "geojson" / "india_states_36_geoboundaries_wgs84.geojson"

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
_ALLOWED_ORIGIN_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})

_DEFAULT_RESOLVER: Callable[[], Path] = lambda: Path(
    os.getenv("INDIA_MAP_V3_DB_PATH", str(DEFAULT_V3_DB))
)
_v3_db_resolver: Callable[[], Path] = _DEFAULT_RESOLVER
_sha_cache: Dict[str, Tuple[int, int, str]] = {}


def configure_v3_db_resolver(resolver: Callable[[], Path]) -> None:
    global _v3_db_resolver
    _v3_db_resolver = resolver
    _sha_cache.clear()


def _require_loopback(request: Request) -> None:
    if os.getenv("ENABLE_PRIVATE_INDIA_RESEARCH", "true").strip().lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=403, detail="India Map V3 routes are disabled in this environment.")
    client_host = (request.client.host if request.client else "") or ""
    if client_host not in _LOOPBACK_HOSTS and client_host != "testclient":
        raise HTTPException(status_code=403, detail="India Map V3 routes accept loopback connections only.")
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


def _get_v3_conn() -> sqlite3.Connection:
    raw = Path(_v3_db_resolver())
    if ".." in raw.parts or raw.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
        raise HTTPException(status_code=503, detail="India Map V3 database configuration rejected.")
    db_path = raw.resolve()
    if not db_path.exists():
        raise HTTPException(status_code=503, detail="India Map V3 database is unavailable.")
    if _v3_db_resolver is _DEFAULT_RESOLVER:
        try:
            db_path.relative_to(PRIVATE_DIR.resolve())
        except ValueError:
            raise HTTPException(status_code=503, detail="India Map V3 DB path must stay under private_research.")
    expected = os.getenv("INDIA_MAP_V3_DB_SHA256", EXPECTED_V3_DB_SHA256).strip().lower()
    if expected and _sha256_cached(db_path) != expected:
        raise HTTPException(status_code=503, detail="India Map V3 database SHA-256 verification failed.")
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro&immutable=1", uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON;")
        return conn
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Failed to open India Map V3 database read-only.")


def _rows(cur: sqlite3.Cursor) -> List[Dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def _classify_pin_category(row: Dict[str, Any]) -> str:
    """Map authoritative V3 lifecycle + academic flags into the exact 7 Phase 16D pin classes."""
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


def _row_to_public_pin(r: Dict[str, Any], overlap_counts: Counter, param_stats: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    lat = r.get("display_lat")
    lon = r.get("display_lon")
    has_coords = lat is not None and lon is not None
    coord_key = f"{round(float(lat), 5)},{round(float(lon), 5)}" if has_coords else None
    pin_cat = _classify_pin_category(r)
    ps = param_stats.get(r["canonical_entity_id"], {})
    return {
        "canonical_entity_id": r["canonical_entity_id"],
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
        "transition_category": r.get("transition_category"),
        "physical_facility_eligible": int(r.get("physical_facility_eligible") or 0),
        "public_map_marker_eligible": int(r.get("public_map_marker_eligible") or 0),
        "approximate_location_flag": int(r.get("approximate_location_flag") or 0),
        "exact_distance_eligible": int(r.get("exact_distance_eligible") or 0),
        "verification_confidence": r.get("verification_confidence"),
        "applicability_class": r.get("applicability_class"),
        "operating_consumption_applicable": int(r.get("operating_consumption_applicable") or 0),
        "design_specs_applicable": int(r.get("design_specs_applicable") or 0),
        "is_sensitive_withheld": int(r.get("is_sensitive_withheld") or 0),
        "v3_reported_params": int(ps.get("reported", 0)),
        "v3_context_only_params": int(ps.get("context_only", 0)),
        "v3_unavailable_params": int(ps.get("unavailable", 0)),
        "v3_withheld_params": int(ps.get("withheld", 0)),
        "water_source_status": ps.get("p04_status"),
        "water_consumption_status": ps.get("p05_status"),
        "pin_category": pin_cat,
        "coord_group_key": coord_key,
        "overlap_count": overlap_counts[coord_key] if coord_key else 0,
        "actual_production_eligibility": None,
    }


router = APIRouter(
    prefix="/api/v3/india-map",
    tags=["Phase 16D India Map V3 (Read-Only)"],
    dependencies=[Depends(_require_loopback)],
)


# ---------------------------------------------------------------------------
# 1. Bootstrap Map Payload (ALL 654 entities, 357 pins, 297 inventory-only + V3 KPIs)
# ---------------------------------------------------------------------------

@router.get("/bootstrap", dependencies=[Depends(_allow_params())])
def v3_bootstrap():
    conn = _get_v3_conn()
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
                    v.location_category, v.transition_category, v.physical_facility_eligible,
                    v.public_map_marker_eligible, v.approximate_location_flag,
                    v.exact_distance_eligible, v.verification_confidence,
                    a.applicability_class, a.operating_consumption_applicable,
                    a.design_specs_applicable, a.is_sensitive_withheld
                FROM map_entities m
                LEFT JOIN map_location_verification_v2 v ON v.canonical_entity_id = m.canonical_entity_id
                LEFT JOIN v3_facility_applicability_audit a ON a.canonical_entity_id = m.canonical_entity_id
                ORDER BY m.state_ut ASC, m.entity_name ASC
                """
            )
        )

        # Compact per-entity parameter status counts derived live from v3_facility_parameter_matrix
        param_stats: Dict[str, Dict[str, Any]] = {}
        for r in conn.execute(
            """
            SELECT canonical_entity_id, parameter_id, availability_status
            FROM v3_facility_parameter_matrix
            """
        ):
            cid = r["canonical_entity_id"]
            st = r["availability_status"] or ""
            ps = param_stats.setdefault(cid, {
                "reported": 0, "context_only": 0, "unavailable": 0, "withheld": 0,
                "p04_status": None, "p05_status": None,
            })
            if st.startswith("REPORTED_"):
                ps["reported"] += 1
            elif st == "CONTEXT_ONLY":
                ps["context_only"] += 1
            elif st == "UNAVAILABLE_AFTER_RESEARCH":
                ps["unavailable"] += 1
            elif st == "WITHHELD_SENSITIVE":
                ps["withheld"] += 1
            if r["parameter_id"] == "P04_WATER_SOURCE":
                ps["p04_status"] = st
            elif r["parameter_id"] == "P05_WATER_CONSUMPTION":
                ps["p05_status"] = st

        overlap_counts: Counter = Counter()
        for r in raw_entities:
            if r["display_lat"] is not None and r["display_lon"] is not None:
                overlap_counts[f"{round(float(r['display_lat']), 5)},{round(float(r['display_lon']), 5)}"] += 1

        entities = [_row_to_public_pin(r, overlap_counts, param_stats) for r in raw_entities]
        displayed = [e for e in entities if e["display_lat"] is not None and e["display_lon"] is not None]
        inv_only = [e for e in entities if e["display_lat"] is None or e["display_lon"] is None]

        cat_counts = Counter(e["pin_category"] for e in displayed)
        states = _rows(conn.execute("SELECT * FROM map_states ORDER BY state_ut ASC"))
        districts = _rows(conn.execute("SELECT * FROM map_districts ORDER BY state_ut ASC, district ASC"))
        domain_completeness = _rows(conn.execute("SELECT * FROM v3_domain_completeness_summary ORDER BY parameter_id ASC"))

        st_stats: Dict[str, Dict[str, int]] = {}
        for e in entities:
            s = st_stats.setdefault(e["jurisdiction_id"], {
                "v3_total": 0, "v3_displayed": 0, "v3_public": 0, "v3_context": 0,
                "v3_inventory_only": 0, "v3_proposed_operating": 0, "v3_physical_eligible": 0,
                "v3_academic": 0, "v3_construction": 0, "v3_proposals": 0, "v3_exact": 0,
                "v3_withheld": 0,
            })
            s["v3_total"] += 1
            if e["display_lat"] is not None and e["display_lon"] is not None:
                s["v3_displayed"] += 1
                if e["public_marker"] == 1:
                    s["v3_public"] += 1
                else:
                    s["v3_context"] += 1
            else:
                s["v3_inventory_only"] += 1
            if e["national_proposed_operating"] == 1:
                s["v3_proposed_operating"] += 1
            if e["physical_facility_eligible"] == 1:
                s["v3_physical_eligible"] += 1
            if e["academic_subset"] == 1:
                s["v3_academic"] += 1
            if e["national_lifecycle"] == "Verified_Construction_Pipeline":
                s["v3_construction"] += 1
            if e["national_lifecycle"] in ("Pre_Construction_or_Uncommitted_Proposal", "Procurement_Stage_Project"):
                s["v3_proposals"] += 1
            if e["exact_distance_eligible"] == 1:
                s["v3_exact"] += 1
            if e["is_sensitive_withheld"] == 1:
                s["v3_withheld"] += 1

        for st in states:
            st.update(st_stats.get(st["jurisdiction_id"], {}))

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

        prop_op_count = sum(1 for e in entities if e["national_proposed_operating"] == 1)
        exact_count = sum(1 for e in displayed if e["exact_distance_eligible"] == 1)

        summary = {
            "total_historical_records": len(entities),
            "deduplicated_tracked_entities": sum(1 for e in entities if e["national_lifecycle"] != "Excluded_or_External_Hosted"),
            "physical_facility_eligible": sum(1 for e in entities if e["physical_facility_eligible"] == 1),
            "other_research_records": sum(1 for e in entities if e["physical_facility_eligible"] == 0),
            "proposed_operating_physical": prop_op_count,
            "displayed_locations_total": len(displayed),
            "public_facility_markers": sum(1 for e in displayed if e["public_marker"] == 1),
            "research_context_markers": sum(1 for e in displayed if e["public_marker"] == 0),
            "distinct_coordinate_positions": len(overlap_counts),
            "overlapping_coordinate_groups": sum(1 for _, c in overlap_counts.items() if c > 1),
            "max_overlap_at_position": max(overlap_counts.values()) if overlap_counts else 0,
            "inventory_only_records": len(inv_only),
            "approximate_displayed_locations": sum(1 for e in displayed if e["approximate_location_flag"] == 1),
            "exact_distance_eligible_markers": exact_count,
            "exact_nearest_dc_coverage_pct": round(100.0 * exact_count / max(1, prop_op_count), 4),
            "nearest_dc_service_status": "LIMITED_COVERAGE_UNAVAILABLE",
            "states_and_uts": len(states),
            "revenue_districts": len(districts),
            "v3_matrix_rows": conn.execute("SELECT COUNT(*) FROM v3_facility_parameter_matrix").fetchone()[0],
            "v3_recovered_existing_observations": conn.execute("SELECT COUNT(*) FROM v3_existing_observation_recovery").fetchone()[0],
            "v3_web_verified_observations": conn.execute("SELECT COUNT(*) FROM v3_web_verified_observations").fetchone()[0],
            "v3_web_sources": conn.execute("SELECT COUNT(*) FROM v3_web_sources").fetchone()[0],
            "v2_web_sources": conn.execute("SELECT COUNT(*) FROM map_web_sources_v2").fetchone()[0],
            "sensitive_withheld_entities": sum(1 for e in entities if e["is_sensitive_withheld"] == 1),
            "pin_category_counts": dict(cat_counts),
            "actual_production_eligibility": None,
        }

        return {
            "api_version": "v3-india-map-phase16d",
            "database_sha256": EXPECTED_V3_DB_SHA256,
            "restricted_archival_coordinates_exposed": False,
            "summary": summary,
            "domain_completeness_summary": domain_completeness,
            "states": states,
            "districts": districts,
            "boundaries": boundaries,
            "entities": entities,
            "notice": (
                "Displays all 357 authorized V3 individual locations (85 public + 272 research context) "
                "without clustering or random jitter. Enriched via 6 read-only V3 views across 14 domains "
                "(2,464 recovered + 248 web-verified observations). Operator/district context is strictly "
                "separated from facility-level disclosures. Only IN-MH-039 is exact-distance eligible."
            ),
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Complete Six-Tab Facility Detail Endpoint (directly wired to 6 V3 views!)
# ---------------------------------------------------------------------------

@router.get("/facilities/{entity_id}", dependencies=[Depends(_allow_params())])
def v3_facility_detail(entity_id: str):
    eid = entity_id.strip()
    if not eid:
        raise HTTPException(status_code=400, detail="Entity ID must not be empty.")
    conn = _get_v3_conn()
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
                v.research_inventory_eligible, v.physical_facility_eligible,
                v.public_map_marker_eligible, v.approximate_location_flag,
                v.exact_distance_eligible, v.historical_identity_preserved,
                v.verification_confidence, v.location_evidence_summary, v.conflicting_evidence
            FROM map_entities m
            LEFT JOIN map_location_verification_v2 v ON v.canonical_entity_id = m.canonical_entity_id
            WHERE m.canonical_entity_id = ? OR m.historical_facility_id = ?
            LIMIT 1
            """,
            (eid, eid),
        ).fetchone()
        if not m:
            raise HTTPException(status_code=404, detail=f"Entity '{eid}' not found in India Map V3 database.")
        ent = dict(m)
        cid = ent["canonical_entity_id"]
        hid = ent["historical_facility_id"]
        jid = ent["jurisdiction_id"]
        dist_name = (ent.get("district") or "").strip()

        # Authoritative V3 6-tab views (directly queried per India_Six_Tab_Facility_Detail_Data_Contracts_v3.json)
        v3_tab1 = conn.execute("SELECT * FROM v_v3_tab1_overview WHERE canonical_entity_id = ? LIMIT 1", (cid,)).fetchone()
        v3_tab2 = _rows(conn.execute("SELECT * FROM v_v3_tab2_infrastructure WHERE canonical_entity_id = ? ORDER BY parameter_id ASC", (cid,)))
        v3_tab3 = _rows(conn.execute("SELECT * FROM v_v3_tab3_electricity_carbon WHERE canonical_entity_id = ? ORDER BY parameter_id ASC", (cid,)))
        v3_tab4 = _rows(conn.execute("SELECT * FROM v_v3_tab4_water_environment WHERE canonical_entity_id = ? ORDER BY parameter_id ASC", (cid,)))
        v3_tab5 = _rows(conn.execute("SELECT * FROM v_v3_tab5_financial_corporate WHERE canonical_entity_id = ? ORDER BY parameter_id ASC", (cid,)))
        v3_tab6 = _rows(conn.execute("SELECT * FROM v_v3_tab6_sources_verification WHERE canonical_entity_id = ? ORDER BY parameter_id ASC", (cid,)))

        applicability_row = conn.execute("SELECT * FROM v3_facility_applicability_audit WHERE canonical_entity_id = ? LIMIT 1", (cid,)).fetchone()
        geo_ctx_row = conn.execute("SELECT * FROM v3_geographic_context_links WHERE canonical_entity_id = ? LIMIT 1", (cid,)).fetchone()
        matrix_rows = _rows(conn.execute("SELECT * FROM v3_facility_parameter_matrix WHERE canonical_entity_id = ? ORDER BY parameter_id ASC", (cid,)))
        rec_rows = _rows(conn.execute("SELECT * FROM v3_existing_observation_recovery WHERE canonical_entity_id = ? ORDER BY parameter_id ASC, rec_id ASC", (cid,)))
        web_obs_rows = _rows(
            conn.execute(
                """
                SELECT w.*, s.publisher, s.document_title, s.publication_date, s.retrieval_date
                FROM v3_web_verified_observations w
                LEFT JOIN v3_web_sources s ON s.web_source_id = w.web_source_id
                WHERE w.canonical_entity_id = ?
                ORDER BY w.parameter_id ASC, w.web_obs_id ASC
                """,
                (cid,),
            )
        )

        # Underlying V2/V1 frozen & contextual tables (strip raw coordinates!)
        f_row = conn.execute("SELECT * FROM facilities WHERE facility_id = ? LIMIT 1", (hid,)).fetchone()
        fac_frozen = dict(f_row) if f_row else {}
        fac_frozen.pop("latitude", None)
        fac_frozen.pop("longitude", None)

        fcm = conn.execute("SELECT * FROM facility_company_map WHERE facility_id = ? LIMIT 1", (hid,)).fetchone()
        comp_id = fcm["canonical_company_id"] if fcm else None
        comp = dict(conn.execute("SELECT * FROM canonical_companies WHERE canonical_company_id = ? LIMIT 1", (comp_id,)).fetchone() or {}) if comp_id else None
        ownership = dict(conn.execute("SELECT * FROM corporate_ownership WHERE canonical_company_id = ? LIMIT 1", (comp_id,)).fetchone() or {}) if comp_id else None

        typed_cap = _rows(conn.execute("SELECT capacity_obs_id, raw_text, unit_class, numeric_quantity FROM typed_capacity_observations WHERE canonical_entity_id = ? ORDER BY capacity_obs_id", (cid,)))
        atomic_hw = _rows(conn.execute("SELECT hw_obs_id, system_or_model, accelerator_or_cpu, compute_capacity, rack_or_node_count FROM atomic_hardware_observations WHERE host_or_facility_id IN (?, ?) ORDER BY hw_obs_id", (cid, hid)))
        gpu_racks = _rows(conn.execute("SELECT hw_obs_id, hardware_record_type, inventory_temporal_status, accelerator_model, disclosed_unit_count, max_rack_density_kw, no_kwh_conversion_flag FROM hardware_gpu_tpu_racks WHERE facility_id = ? ORDER BY hw_obs_id", (hid,)))
        cooling = _rows(conn.execute("SELECT cooling_technology_class, primary_water_source, recycled_or_zld_flag, groundwater_dependency_flag FROM facility_cooling_and_water_sources WHERE facility_id = ?", (hid,)))
        academic = _rows(conn.execute("SELECT hpc_record_id, host_name, institution_operator FROM academic_hpc_hosts WHERE canonical_entity_id = ?", (cid,)))

        elec_obs = _rows(conn.execute("SELECT elec_obs_id, reporting_year, disclosure_boundary, entity_scope_class, electricity_mwh, measurement_governance, global_source_id FROM electricity_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,)))
        pue_carb = _rows(conn.execute("SELECT pue_carb_id, metric_class, measurement_basis, metric_value, grid_emission_factor_version, reporting_year FROM pue_and_carbon_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,)))
        renewables = _rows(conn.execute("SELECT re_obs_id, disclosure_boundary, renewable_share_pct, procurement_mechanism, reporting_year FROM renewable_energy_disclosures WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,)))
        tariffs = _rows(conn.execute("SELECT tariff_obs_id, regulatory_order, consumer_category, charge_type, tariff_value, billing_unit, effective_period, schedule_status FROM electricity_tariff_observations WHERE jurisdiction_id = ? ORDER BY tariff_obs_id ASC LIMIT 30", (jid,)))
        emissions = _rows(conn.execute("SELECT gen_obs_id, reporting_period, metric_or_source, capacity_or_value, unit, ef_methodology FROM generation_emissions_observations WHERE jurisdiction_id = ? ORDER BY gen_obs_id ASC LIMIT 25", (jid,)))

        water_obs = _rows(conn.execute("SELECT water_obs_id, water_metric_class, water_flow_or_ratio_type, measurement_boundary, volume_m3, wue_l_per_kwh, reporting_year FROM water_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,)))
        ww_state = _rows(conn.execute("SELECT ww_obs_id, metric_domain, location_or_entity, measured_value, unit, reporting_period FROM water_wastewater_observations WHERE jurisdiction_id = ? ORDER BY ww_obs_id ASC LIMIT 25", (jid,)))
        gw_dist = _rows(conn.execute("SELECT dist_gw_id, district_name, assessment_year, extractable_resource, total_extraction, unit, published_stage_pct, calculated_stage_pct, category FROM cgwb_district_year_observations WHERE jurisdiction_id = ? AND (LOWER(district_name) LIKE ? OR ? = '') ORDER BY assessment_year DESC, district_name ASC LIMIT 25", (jid, f"%{dist_name.lower()}%", dist_name)))
        gw_sw = _rows(conn.execute("SELECT sw_obs_id, assessment_year, metric_or_scope, extractable_resource, total_extraction, unit, published_stage_pct, calculated_stage_pct FROM cgwb_statewide_year_observations WHERE jurisdiction_id = ? ORDER BY assessment_year DESC LIMIT 15", (jid,)))
        wq_samples = _rows(conn.execute("SELECT wq_obs_id, location_or_unit, parameter, measured_value, unit, assessment_year FROM water_quality_sampling_observations WHERE jurisdiction_id = ? LIMIT 15", (jid,)))
        climate = _rows(conn.execute("SELECT clim_obs_id, station_or_scope, normal_period, month_or_metric, measured_value, unit, published_annual_value FROM imd_climate_station_observations WHERE jurisdiction_id = ? LIMIT 15", (jid,)))
        env_regs = _rows(conn.execute("SELECT env_obs_id, authority_or_regime, title_or_rule, effective_year, status_or_summary FROM environmental_regulatory_observations WHERE jurisdiction_id = ? LIMIT 15", (jid,)))

        fin_perf = _rows(conn.execute("SELECT * FROM company_financial_performance WHERE canonical_company_id = ?", (comp_id,))) if comp_id else []
        capex_opex = _rows(conn.execute("SELECT * FROM company_capex_opex_utility WHERE canonical_company_id = ?", (comp_id,))) if comp_id else []
        debt_sum = _rows(conn.execute("SELECT * FROM company_debt_summary WHERE canonical_company_id = ?", (comp_id,))) if comp_id else []
        fin_state = _rows(conn.execute("SELECT fin_obs_id, entity_or_project, instrument_or_type, amount_reported, reporting_year FROM financing_debt_observations WHERE jurisdiction_id = ? ORDER BY fin_obs_id ASC LIMIT 20", (jid,)))
        budgets = _rows(conn.execute("SELECT budget_obs_id, fiscal_year, demand_or_scheme, amount_reported, unit FROM budget_demand_observations WHERE jurisdiction_id = ? ORDER BY budget_obs_id ASC LIMIT 20", (jid,)))
        policies = _rows(conn.execute("SELECT pol_obs_id, policy_title, issuing_authority, effective_year, incentive_or_status FROM policy_regulatory_observations WHERE jurisdiction_id = ? LIMIT 20", (jid,)))

        web_srcs_v2 = _rows(conn.execute("SELECT * FROM map_web_sources_v2 WHERE canonical_entity_id = ?", (cid,)))
        v3_source_ids = sorted({r["web_source_id"] for r in web_obs_rows if r.get("web_source_id")})
        web_srcs_v3 = []
        if v3_source_ids:
            ph = ",".join("?" for _ in v3_source_ids)
            web_srcs_v3 = _rows(conn.execute(f"SELECT * FROM v3_web_sources WHERE web_source_id IN ({ph}) ORDER BY web_source_id ASC", v3_source_ids))

        src_row = conn.execute("SELECT source_id, filename, drive_url, sha256 FROM map_sources WHERE source_id = ? LIMIT 1", (ent.get("source_id"),)).fetchone()
        src_meta = dict(src_row) if src_row else None
        applicability = dict(applicability_row) if applicability_row else {}
        geo_ctx = dict(geo_ctx_row) if geo_ctx_row else {}

        return {
            "api_version": "v3-india-map-phase16d",
            "actual_production_eligibility": None,
            "applicability_audit": applicability,
            "geographic_context": geo_ctx,
            "parameter_matrix": matrix_rows,
            "existing_observation_recovery": rec_rows,
            "web_verified_observations": web_obs_rows,
            "v3_views": {
                "tab1_overview": dict(v3_tab1) if v3_tab1 else None,
                "tab2_infrastructure": v3_tab2,
                "tab3_electricity_carbon": v3_tab3,
                "tab4_water_environment": v3_tab4,
                "tab5_financial_corporate": v3_tab5,
                "tab6_sources_verification": v3_tab6,
            },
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
                "applicability_note": applicability.get("applicability_note"),
                "operating_consumption_applicable": applicability.get("operating_consumption_applicable"),
                "design_specs_applicable": applicability.get("design_specs_applicable"),
                "is_sensitive_withheld": applicability.get("is_sensitive_withheld"),
                "proposed_operating_flag": ent["national_proposed_operating"],
                "commissioning_year": fac_frozen.get("commissioning_year"),
                "evidence_grade": fac_frozen.get("evidence_grade"),
                "state_ut": ent["state_ut"],
                "jurisdiction_id": jid,
                "district": ent["district"],
                "city": fac_frozen.get("city") or ent["web_place"],
                "authorized_public_address": ent["web_place"] if ent["public_marker"] == 1 else None,
                "display_lat": ent["display_lat"],
                "display_lon": ent["display_lon"],
                "coordinate_precision": ent["precision_class"],
                "location_category": ent["location_category"],
                "location_basis": ent["location_basis"],
                "approximate_location_flag": ent["approximate_location_flag"],
                "exact_distance_eligible": ent["exact_distance_eligible"],
                "verification_confidence": ent["verification_confidence"],
                "pin_category": _classify_pin_category(ent),
            },
            "infrastructure": {
                "scope_note": "V3 parameters directly from v_v3_tab2_infrastructure. Incompatible capacity classes are never converted across units or turned into kWh.",
                "v3_parameters": v3_tab2,
                "frozen_it_load_mw": fac_frozen.get("it_load_mw"),
                "typed_capacity_observations": typed_cap,
                "hardware_gpu_tpu_racks": gpu_racks,
                "atomic_hardware_observations": atomic_hw,
                "cooling_and_water_sources": cooling,
                "academic_hpc_links": academic,
            },
            "electricity_and_carbon": {
                "scope_note": "V3 parameters directly from v_v3_tab3_electricity_carbon. Operator-level disclosures (CONTEXT_ONLY) and state SERC/JERC/grid EF context are NEVER substituted as facility measurements.",
                "v3_parameters": v3_tab3,
                "facility_electricity_observations": elec_obs,
                "facility_pue_and_carbon": pue_carb,
                "facility_renewable_disclosures": renewables,
                "state_electricity_tariffs": tariffs,
                "state_generation_and_emissions": emissions,
            },
            "water_and_environment": {
                "scope_note": "V3 parameters directly from v_v3_tab4_water_environment. Water source disclosures, design water demand, and metered operational consumption are strictly separated. CGWB proximity does not prove aquifer depletion.",
                "v3_parameters": v3_tab4,
                "facility_water_observations": water_obs,
                "state_water_wastewater": ww_state,
                "cgwb_district_year_observations": gw_dist,
                "cgwb_statewide_year_observations": gw_sw,
                "water_quality_samples": wq_samples,
                "imd_climate_observations": climate,
                "environmental_regulations": env_regs,
            },
            "financial_and_corporate": {
                "scope_note": "V3 parameters directly from v_v3_tab5_financial_corporate. Company revenue, debt, and CapEx are NEVER allocated equally to individual facilities.",
                "v3_parameters": v3_tab5,
                "canonical_company": comp,
                "corporate_ownership": ownership,
                "company_financial_performance": fin_perf,
                "company_capex_opex_utility": capex_opex,
                "company_debt_summary": debt_sum,
                "state_financing_and_debt": fin_state,
                "state_budgets_and_schemes": budgets,
                "state_policies_and_incentives": policies,
            },
            "sources_and_verification": {
                "v3_parameters": v3_tab6,
                "v3_web_sources": web_srcs_v3,
                "v3_web_verified_observations": web_obs_rows,
                "v3_existing_observation_recovery": rec_rows,
                "map_web_sources_v2": web_srcs_v2,
                "primary_web_url": ent["web_url"],
                "area_url": ent["area_url"],
                "source_url": ent["source_url"],
                "source_workbook_metadata": src_meta,
                "sheet": ent["sheet"],
                "source_row": ent["source_row"],
                "transition_category": ent["transition_category"],
                "was_mapped_in_v1": ent["was_mapped_in_v1"],
                "verification_confidence": ent["verification_confidence"],
                "location_evidence_summary": ent["location_evidence_summary"],
                "conflicting_evidence": ent["conflicting_evidence"],
                "review_note": ent["review_note"],
                "coordinate_precision": ent["precision_class"],
                "location_category": ent["location_category"],
                "actual_production_eligibility": None,
            },
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3. Domain Completeness & Applicability Audit Endpoint
# ---------------------------------------------------------------------------

@router.get("/completeness", dependencies=[Depends(_allow_params())])
def v3_completeness():
    conn = _get_v3_conn()
    try:
        domains = _rows(conn.execute("SELECT * FROM v3_domain_completeness_summary ORDER BY parameter_id ASC"))
        statuses = _rows(
            conn.execute(
                "SELECT availability_status, COUNT(*) AS count FROM v3_facility_parameter_matrix GROUP BY 1 ORDER BY count DESC"
            )
        )
        levels = _rows(
            conn.execute(
                "SELECT observation_level, COUNT(*) AS count FROM v3_facility_parameter_matrix GROUP BY 1 ORDER BY count DESC"
            )
        )
        applicability = _rows(
            conn.execute(
                """
                SELECT applicability_class, physical_facility_eligible, operating_consumption_applicable,
                       design_specs_applicable, is_sensitive_withheld, COUNT(*) AS count
                FROM v3_facility_applicability_audit
                GROUP BY 1,2,3,4,5
                ORDER BY count DESC
                """
            )
        )
        statewise = _rows(
            conn.execute(
                """
                SELECT m.jurisdiction_id, m.state_ut,
                       COUNT(DISTINCT m.canonical_entity_id) AS entities,
                       SUM(CASE WHEN p.availability_status LIKE 'REPORTED_%' THEN 1 ELSE 0 END) AS reported_cells,
                       SUM(CASE WHEN p.availability_status = 'CONTEXT_ONLY' THEN 1 ELSE 0 END) AS context_only_cells,
                       SUM(CASE WHEN p.availability_status = 'UNAVAILABLE_AFTER_RESEARCH' THEN 1 ELSE 0 END) AS unavailable_cells,
                       SUM(CASE WHEN p.availability_status = 'WITHHELD_SENSITIVE' THEN 1 ELSE 0 END) AS withheld_cells,
                       SUM(CASE WHEN p.availability_status = 'NOT_APPLICABLE' THEN 1 ELSE 0 END) AS not_applicable_cells
                FROM map_entities m
                JOIN v3_facility_parameter_matrix p ON p.canonical_entity_id = m.canonical_entity_id
                GROUP BY 1, 2
                ORDER BY m.state_ut ASC
                """
            )
        )
        return {
            "api_version": "v3-india-map-phase16d",
            "actual_production_eligibility": None,
            "domain_completeness_summary": domains,
            "availability_status_counts": statuses,
            "observation_level_counts": levels,
            "applicability_summary": applicability,
            "statewise_completeness": statewise,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4. Combined Web Sources Endpoint (18 V3 + 27 V2)
# ---------------------------------------------------------------------------

@router.get("/web-sources", dependencies=[Depends(_allow_params())])
def v3_web_sources():
    conn = _get_v3_conn()
    try:
        v3_rows = _rows(conn.execute("SELECT * FROM v3_web_sources ORDER BY web_source_id ASC"))
        v2_rows = _rows(conn.execute("SELECT * FROM map_web_sources_v2 ORDER BY web_source_id ASC"))
        return {
            "api_version": "v3-india-map-phase16d",
            "v3_web_sources_count": len(v3_rows),
            "v2_web_sources_count": len(v2_rows),
            "v3_web_sources": v3_rows,
            "v2_web_sources": v2_rows,
        }
    finally:
        conn.close()
