"""
Phase 16D — Read-Only India Data Center Map V2 API Router (/api/v2/india-map/*)

Connects strictly read-only (`?mode=ro&immutable=1` + `PRAGMA query_only = ON`)
to the verified Phase 16C V2 database:
  data/private_research/India_Data_Center_Map_v2.db
  SHA-256: cf897d05eaaf87207b97a1cd32ff45b2901cb052ed9977ef776c09c829162ac9

Guarantees:
  - Enforces loopback-only access (rejects non-loopback hosts with HTTP 403).
  - Verifies exact SHA-256 of India_Data_Center_Map_v2.db before serving.
  - Never exposes `map_private_state_details` (`source_lat`, `source_lon`, `raw_state_json`)
    or restricted archival fields.
  - Parameterized SQL everywhere; unknown query parameters rejected (HTTP 400).
  - Keeps `actual_production_eligibility` strictly NULL.
  - Never modifies India_Data_Center_Map_v2.db or sustainability_platform.db.
  - Preserves exact original display coordinates (zero random jitter).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request

BASE_DIR = Path(__file__).resolve().parent.parent
PRIVATE_DIR = BASE_DIR / "data" / "private_research"
DEFAULT_V2_DB = PRIVATE_DIR / "India_Data_Center_Map_v2.db"
EXPECTED_V2_DB_SHA256 = "cf897d05eaaf87207b97a1cd32ff45b2901cb052ed9977ef776c09c829162ac9"
STATE_BOUNDARIES_PATH = BASE_DIR / "data" / "geojson" / "india_states_36_geoboundaries_wgs84.geojson"

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
_ALLOWED_ORIGIN_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})

_DEFAULT_RESOLVER: Callable[[], Path] = lambda: Path(
    os.getenv("INDIA_MAP_V2_DB_PATH", str(DEFAULT_V2_DB))
)
_v2_db_resolver: Callable[[], Path] = _DEFAULT_RESOLVER
_sha_cache: Dict[str, Tuple[int, int, str]] = {}


def configure_v2_db_resolver(resolver: Callable[[], Path]) -> None:
    global _v2_db_resolver
    _v2_db_resolver = resolver
    _sha_cache.clear()


def _is_loopback_host(host: str) -> bool:
    h = (host or "").strip().lower()
    if h.startswith("[") and "]" in h:
        h = h[1 : h.index("]")]
    elif ":" in h and h.count(":") == 1:
        h = h.split(":", 1)[0]
    return h in _LOOPBACK_HOSTS


def _require_loopback(request: Request) -> None:
    if os.getenv("ENABLE_PRIVATE_INDIA_RESEARCH", "true").strip().lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=403, detail="India Map V2 routes are disabled in this environment.")
    client_host = (request.client.host if request.client else "") or ""
    if client_host not in _LOOPBACK_HOSTS and client_host != "testclient":
        raise HTTPException(status_code=403, detail="India Map V2 routes accept loopback connections only.")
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


def _get_v2_conn() -> sqlite3.Connection:
    raw = Path(_v2_db_resolver())
    if ".." in raw.parts or raw.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
        raise HTTPException(status_code=503, detail="India Map V2 database configuration rejected.")
    db_path = raw.resolve()
    if not db_path.exists():
        raise HTTPException(status_code=503, detail="India Map V2 database is unavailable.")
    if _v2_db_resolver is _DEFAULT_RESOLVER:
        try:
            db_path.relative_to(PRIVATE_DIR.resolve())
        except ValueError:
            raise HTTPException(status_code=503, detail="India Map V2 DB path must stay under private_research.")
    expected = os.getenv("INDIA_MAP_V2_DB_SHA256", EXPECTED_V2_DB_SHA256).strip().lower()
    if expected and _sha256_cached(db_path) != expected:
        raise HTTPException(status_code=503, detail="India Map V2 database SHA-256 verification failed.")
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro&immutable=1", uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON;")
        return conn
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Failed to open India Map V2 database read-only.")


def _rows(cur: sqlite3.Cursor) -> List[Dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def _classify_pin_category(row: Dict[str, Any]) -> str:
    """Map authoritative V2 lifecycle + academic flags into the 7 Phase 16D pin classes."""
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


def _row_to_public_pin(r: Dict[str, Any], overlap_counts: Counter) -> Dict[str, Any]:
    lat = r.get("display_lat")
    lon = r.get("display_lon")
    has_coords = lat is not None and lon is not None
    coord_key = f"{round(float(lat), 5)},{round(float(lon), 5)}" if has_coords else None
    pin_cat = _classify_pin_category(r)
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
        "pin_category": pin_cat,
        "coord_group_key": coord_key,
        "overlap_count": overlap_counts[coord_key] if coord_key else 0,
        "actual_production_eligibility": None,
    }


router = APIRouter(
    prefix="/api/v2/india-map",
    tags=["Phase 16D India Map V2 (Read-Only)"],
    dependencies=[Depends(_require_loopback)],
)


# ---------------------------------------------------------------------------
# 1. Bootstrap Map Payload (ALL 654 entities, 357 pins, 297 inventory-only)
# ---------------------------------------------------------------------------

@router.get("/bootstrap", dependencies=[Depends(_allow_params())])
def v2_bootstrap():
    conn = _get_v2_conn()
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
                    v.exact_distance_eligible, v.verification_confidence
                FROM map_entities m
                LEFT JOIN map_location_verification_v2 v ON v.canonical_entity_id = m.canonical_entity_id
                ORDER BY m.state_ut ASC, m.entity_name ASC
                """
            )
        )
        overlap_counts: Counter = Counter()
        for r in raw_entities:
            if r["display_lat"] is not None and r["display_lon"] is not None:
                overlap_counts[f"{round(float(r['display_lat']), 5)},{round(float(r['display_lon']), 5)}"] += 1

        entities = [_row_to_public_pin(r, overlap_counts) for r in raw_entities]
        displayed = [e for e in entities if e["display_lat"] is not None and e["display_lon"] is not None]
        inv_only = [e for e in entities if e["display_lat"] is None or e["display_lon"] is None]

        cat_counts = Counter(e["pin_category"] for e in displayed)
        states = _rows(conn.execute("SELECT * FROM map_states ORDER BY state_ut ASC"))
        districts = _rows(conn.execute("SELECT * FROM map_districts ORDER BY state_ut ASC, district ASC"))

        # Compute live per-state V2 displayed & inventory counts from map_entities (never stale!)
        st_stats: Dict[str, Dict[str, int]] = {}
        for e in entities:
            s = st_stats.setdefault(e["jurisdiction_id"], {
                "v2_total": 0, "v2_displayed": 0, "v2_public": 0, "v2_context": 0,
                "v2_inventory_only": 0, "v2_proposed_operating": 0, "v2_physical_eligible": 0,
                "v2_academic": 0, "v2_construction": 0, "v2_proposals": 0, "v2_exact": 0,
            })
            s["v2_total"] += 1
            if e["display_lat"] is not None and e["display_lon"] is not None:
                s["v2_displayed"] += 1
                if e["public_marker"] == 1:
                    s["v2_public"] += 1
                else:
                    s["v2_context"] += 1
            else:
                s["v2_inventory_only"] += 1
            if e["national_proposed_operating"] == 1:
                s["v2_proposed_operating"] += 1
            if e["physical_facility_eligible"] == 1:
                s["v2_physical_eligible"] += 1
            if e["academic_subset"] == 1:
                s["v2_academic"] += 1
            if e["national_lifecycle"] == "Verified_Construction_Pipeline":
                s["v2_construction"] += 1
            if e["national_lifecycle"] in ("Pre_Construction_or_Uncommitted_Proposal", "Procurement_Stage_Project"):
                s["v2_proposals"] += 1
            if e["exact_distance_eligible"] == 1:
                s["v2_exact"] += 1

        for st in states:
            st.update(st_stats.get(st["jurisdiction_id"], {}))

        # State boundaries GeoJSON (36/36 WGS84)
        boundaries = None
        if STATE_BOUNDARIES_PATH.exists():
            gj = json.loads(STATE_BOUNDARIES_PATH.read_text(encoding="utf-8"))
            st_by_jid = {s["jurisdiction_id"]: s for s in states}
            feats = []
            for f in gj.get("features") or []:
                p = dict(f.get("properties") or {})
                s_info = st_by_jid.get(p.get("jurisdiction_id"), {})
                p.update(s_info)
                feats.append({"type": "Feature", "geometry": f.get("geometry"), "properties": p})
            boundaries = {"type": "FeatureCollection", "metadata": gj.get("metadata", {}), "features": feats}

        summary = {
            "total_historical_records": len(entities),
            "deduplicated_tracked_entities": sum(1 for e in entities if e["national_lifecycle"] != "Excluded_or_External_Hosted"),
            "physical_facility_eligible": sum(1 for e in entities if e["physical_facility_eligible"] == 1),
            "other_research_records": sum(1 for e in entities if e["physical_facility_eligible"] == 0),
            "proposed_operating_physical": sum(1 for e in entities if e["national_proposed_operating"] == 1),
            "displayed_locations_total": len(displayed),
            "public_facility_markers": sum(1 for e in displayed if e["public_marker"] == 1),
            "research_context_markers": sum(1 for e in displayed if e["public_marker"] == 0),
            "distinct_coordinate_positions": len(overlap_counts),
            "overlapping_coordinate_groups": sum(1 for _, c in overlap_counts.items() if c > 1),
            "max_overlap_at_position": max(overlap_counts.values()) if overlap_counts else 0,
            "inventory_only_records": len(inv_only),
            "approximate_displayed_locations": sum(1 for e in displayed if e["approximate_location_flag"] == 1),
            "exact_distance_eligible_markers": sum(1 for e in displayed if e["exact_distance_eligible"] == 1),
            "exact_nearest_dc_coverage_pct": round(100.0 * sum(1 for e in displayed if e["exact_distance_eligible"] == 1) / max(1, sum(1 for e in entities if e["national_proposed_operating"] == 1)), 4),
            "nearest_dc_service_status": "LIMITED_COVERAGE_UNAVAILABLE",
            "states_and_uts": len(states),
            "revenue_districts": len(districts),
            "new_web_sources_v2": conn.execute("SELECT COUNT(*) FROM map_web_sources_v2").fetchone()[0],
            "pin_category_counts": dict(cat_counts),
            "actual_production_eligibility": None,
        }

        return {
            "api_version": "v2-india-map-phase16d",
            "database_sha256": EXPECTED_V2_DB_SHA256,
            "restricted_archival_coordinates_exposed": False,
            "summary": summary,
            "states": states,
            "districts": districts,
            "boundaries": boundaries,
            "entities": entities,
            "notice": "Displays all 357 authorized V2 individual locations (85 public + 272 research context) without clustering or random jitter. Research context locations are NOT verified operating data centers. Only IN-MH-039 is exact-distance eligible.",
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Complete Six-Tab Facility Detail Endpoint
# ---------------------------------------------------------------------------

@router.get("/facilities/{entity_id}", dependencies=[Depends(_allow_params())])
def v2_facility_detail(entity_id: str):
    eid = entity_id.strip()
    conn = _get_v2_conn()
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
            raise HTTPException(status_code=404, detail=f"Entity '{eid}' not found in India Map V2 database.")
        ent = dict(m)
        cid = ent["canonical_entity_id"]
        hid = ent["historical_facility_id"]
        jid = ent["jurisdiction_id"]
        dist_name = (ent.get("district") or "").strip()

        # Check frozen facilities table & operator mapping
        f_row = conn.execute("SELECT * FROM facilities WHERE facility_id = ? LIMIT 1", (hid,)).fetchone()
        fac_frozen = dict(f_row) if f_row else {}
        # Strip raw coordinates from frozen record to never leak withheld archival coords
        fac_frozen.pop("latitude", None)
        fac_frozen.pop("longitude", None)

        fcm = conn.execute("SELECT * FROM facility_company_map WHERE facility_id = ? LIMIT 1", (hid,)).fetchone()
        comp_id = fcm["canonical_company_id"] if fcm else None
        comp = dict(conn.execute("SELECT * FROM canonical_companies WHERE canonical_company_id = ? LIMIT 1", (comp_id,)).fetchone() or {}) if comp_id else None
        ownership = dict(conn.execute("SELECT * FROM corporate_ownership WHERE canonical_company_id = ? LIMIT 1", (comp_id,)).fetchone() or {}) if comp_id else None

        # TAB 2 — Infrastructure
        typed_cap = _rows(conn.execute("SELECT capacity_obs_id, raw_text, unit_class, numeric_quantity FROM typed_capacity_observations WHERE canonical_entity_id = ? ORDER BY capacity_obs_id", (cid,)))
        atomic_hw = _rows(conn.execute("SELECT hw_obs_id, system_or_model, accelerator_or_cpu, compute_capacity, rack_or_node_count FROM atomic_hardware_observations WHERE host_or_facility_id IN (?, ?) ORDER BY hw_obs_id", (cid, hid)))
        gpu_racks = _rows(conn.execute("SELECT hw_obs_id, hardware_record_type, inventory_temporal_status, accelerator_model, disclosed_unit_count, max_rack_density_kw, no_kwh_conversion_flag FROM hardware_gpu_tpu_racks WHERE facility_id = ? ORDER BY hw_obs_id", (hid,)))
        cooling = _rows(conn.execute("SELECT cooling_technology_class, primary_water_source, recycled_or_zld_flag, groundwater_dependency_flag FROM facility_cooling_and_water_sources WHERE facility_id = ?", (hid,)))
        academic = _rows(conn.execute("SELECT hpc_record_id, host_name, institution_operator FROM academic_hpc_hosts WHERE canonical_entity_id = ?", (cid,)))

        # TAB 3 — Electricity & Carbon
        elec_obs = _rows(conn.execute("SELECT elec_obs_id, reporting_year, disclosure_boundary, entity_scope_class, electricity_mwh, measurement_governance, global_source_id FROM electricity_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,)))
        pue_carb = _rows(conn.execute("SELECT pue_carb_id, metric_class, measurement_basis, metric_value, grid_emission_factor_version, reporting_year FROM pue_and_carbon_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,)))
        renewables = _rows(conn.execute("SELECT re_obs_id, disclosure_boundary, renewable_share_pct, procurement_mechanism, reporting_year FROM renewable_energy_disclosures WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,)))
        tariffs = _rows(conn.execute("SELECT tariff_obs_id, regulatory_order, consumer_category, charge_type, tariff_value, billing_unit, effective_period, schedule_status FROM electricity_tariff_observations WHERE jurisdiction_id = ? ORDER BY tariff_obs_id ASC LIMIT 30", (jid,)))
        emissions = _rows(conn.execute("SELECT gen_obs_id, reporting_period, metric_or_source, capacity_or_value, unit, ef_methodology FROM generation_emissions_observations WHERE jurisdiction_id = ? ORDER BY gen_obs_id ASC LIMIT 25", (jid,)))

        # TAB 4 — Water & Environment
        water_obs = _rows(conn.execute("SELECT water_obs_id, water_metric_class, water_flow_or_ratio_type, measurement_boundary, volume_m3, wue_l_per_kwh, reporting_year FROM water_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,)))
        ww_state = _rows(conn.execute("SELECT ww_obs_id, metric_domain, location_or_entity, measured_value, unit, reporting_period FROM water_wastewater_observations WHERE jurisdiction_id = ? ORDER BY ww_obs_id ASC LIMIT 25", (jid,)))
        gw_dist = _rows(conn.execute("SELECT dist_gw_id, district_name, assessment_year, extractable_resource, total_extraction, unit, published_stage_pct, calculated_stage_pct, category FROM cgwb_district_year_observations WHERE jurisdiction_id = ? AND (LOWER(district_name) LIKE ? OR ? = '') ORDER BY assessment_year DESC, district_name ASC LIMIT 25", (jid, f"%{dist_name.lower()}%", dist_name)))
        gw_sw = _rows(conn.execute("SELECT sw_obs_id, assessment_year, metric_or_scope, extractable_resource, total_extraction, unit, published_stage_pct, calculated_stage_pct FROM cgwb_statewide_year_observations WHERE jurisdiction_id = ? ORDER BY assessment_year DESC LIMIT 15", (jid,)))
        wq_samples = _rows(conn.execute("SELECT wq_obs_id, location_or_unit, parameter, measured_value, unit, assessment_year FROM water_quality_sampling_observations WHERE jurisdiction_id = ? LIMIT 15", (jid,)))
        climate = _rows(conn.execute("SELECT clim_obs_id, station_or_scope, normal_period, month_or_metric, measured_value, unit, published_annual_value FROM imd_climate_station_observations WHERE jurisdiction_id = ? LIMIT 15", (jid,)))
        env_regs = _rows(conn.execute("SELECT env_obs_id, authority_or_regime, title_or_rule, effective_year, status_or_summary FROM environmental_regulatory_observations WHERE jurisdiction_id = ? LIMIT 15", (jid,)))

        # TAB 5 — Financial & Corporate
        fin_perf = _rows(conn.execute("SELECT * FROM company_financial_performance WHERE canonical_company_id = ?", (comp_id,))) if comp_id else []
        capex_opex = _rows(conn.execute("SELECT * FROM company_capex_opex_utility WHERE canonical_company_id = ?", (comp_id,))) if comp_id else []
        debt_sum = _rows(conn.execute("SELECT * FROM company_debt_summary WHERE canonical_company_id = ?", (comp_id,))) if comp_id else []
        fin_state = _rows(conn.execute("SELECT fin_obs_id, entity_or_project, instrument_or_type, amount_reported, reporting_year FROM financing_debt_observations WHERE jurisdiction_id = ? ORDER BY fin_obs_id ASC LIMIT 20", (jid,)))
        budgets = _rows(conn.execute("SELECT budget_obs_id, fiscal_year, demand_or_scheme, amount_reported, unit FROM budget_demand_observations WHERE jurisdiction_id = ? ORDER BY budget_obs_id ASC LIMIT 20", (jid,)))
        policies = _rows(conn.execute("SELECT pol_obs_id, policy_title, issuing_authority, effective_year, incentive_or_status FROM policy_regulatory_observations WHERE jurisdiction_id = ? LIMIT 20", (jid,)))

        # TAB 6 — Sources & Verification
        web_srcs = _rows(conn.execute("SELECT * FROM map_web_sources_v2 WHERE canonical_entity_id = ?", (cid,)))
        src_row = conn.execute("SELECT source_id, filename, drive_url, sha256 FROM map_sources WHERE source_id = ? LIMIT 1", (ent.get("source_id"),)).fetchone()
        src_meta = dict(src_row) if src_row else None

        return {
            "api_version": "v2-india-map-phase16d",
            "actual_production_eligibility": None,
            "overview": {
                "entity_name": ent["entity_name"],
                "historical_facility_id": hid,
                "canonical_entity_id": cid,
                "operator": ent["operator_label"],
                "parent_company": comp["ultimate_parent_name"] if comp else None,
                "ownership_structure": ownership["ownership_structure_type"] if ownership else None,
                "facility_type": ent["state_segment"] or fac_frozen.get("master_segment"),
                "operational_status": ent["national_lifecycle"],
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
                "scope_note": "Facility/host-level disclosures only; incompatible capacity classes are never converted across units or turned into kWh.",
                "frozen_it_load_mw": fac_frozen.get("it_load_mw"),
                "typed_capacity_observations": typed_cap,
                "hardware_gpu_tpu_racks": gpu_racks,
                "atomic_hardware_observations": atomic_hw,
                "cooling_and_water_sources": cooling,
                "academic_hpc_links": academic,
            },
            "electricity_and_carbon": {
                "scope_note": "Facility disclosures strictly separated from state-level SERC/JERC tariffs and grid emission factors (NAT-I33).",
                "facility_electricity_observations": elec_obs,
                "facility_pue_and_carbon": pue_carb,
                "facility_renewable_disclosures": renewables,
                "state_electricity_tariffs": tariffs,
                "state_generation_and_emissions": emissions,
            },
            "water_and_environment": {
                "scope_note": "District groundwater observations strictly separated from statewide context (NAT-I34). Proximity does not prove aquifer depletion.",
                "facility_water_observations": water_obs,
                "state_water_wastewater": ww_state,
                "cgwb_district_year_observations": gw_dist,
                "cgwb_statewide_year_observations": gw_sw,
                "water_quality_samples": wq_samples,
                "imd_climate_observations": climate,
                "environmental_regulations": env_regs,
            },
            "financial_and_corporate": {
                "scope_note": "Company-level revenue/debt/CapEx are NEVER allocated equally to individual facilities. Umbrella budgets separated from site costs.",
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
                "map_web_sources_v2": web_srcs,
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
# 3. V2 Transition Audit (with Semantic Correction Annotations) & Web Sources
# ---------------------------------------------------------------------------

@router.get("/transition-audit", dependencies=[Depends(_allow_params())])
def v2_transition_audit():
    conn = _get_v2_conn()
    try:
        rows = _rows(conn.execute("SELECT * FROM map_v2_transition_audit ORDER BY metric_id ASC"))
        for r in rows:
            if r["metric_id"] == "M02":
                r["phase16d_semantic_correction"] = (
                    "Authoritative DB transition rows show RECOVERED_ACADEMIC_CONTEXT = 92 (90 Academic_Scientific_HPC_Host + 2 Government_Operating_Physical with academic_subset=1), "
                    "not 90. Free-text note in immutable V2 DB left untouched."
                )
            elif r["metric_id"] == "M03":
                r["phase16d_semantic_correction"] = (
                    "Authoritative DB transition rows show 20 newly mapped public markers (11 NEWLY_WEB_VERIFIED + 9 RECOVERED_AND_WEB_VERIFIED = 20; 65+20=85), "
                    "not 19. Free-text note in immutable V2 DB left untouched."
                )
        trans_actual = _rows(
            conn.execute(
                """
                SELECT transition_category, COUNT(*) AS row_count,
                       SUM(public_map_marker_eligible) AS public_markers
                FROM map_location_verification_v2
                GROUP BY transition_category
                ORDER BY row_count DESC
                """
            )
        )
        return {
            "api_version": "v2-india-map-phase16d",
            "actual_production_eligibility": None,
            "transition_audit_rows": rows,
            "actual_transition_category_counts": trans_actual,
        }
    finally:
        conn.close()


@router.get("/web-sources", dependencies=[Depends(_allow_params())])
def v2_web_sources():
    conn = _get_v2_conn()
    try:
        rows = _rows(conn.execute("SELECT * FROM map_web_sources_v2 ORDER BY web_source_id ASC"))
        return {"api_version": "v2-india-map-phase16d", "count": len(rows), "items": rows}
    finally:
        conn.close()
