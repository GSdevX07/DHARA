"""
Read-Only India Data Center Map V8 + Scientific Input Recovery V1 + AEC-PI Router (/api/v8/*)

Connects strictly read-only (`?mode=ro&immutable=1` + `PRAGMA query_only = ON`) to:
  - data/private_research/India_Data_Center_Map_v8.db (SHA-256 verified)
  - data/private_research/scientific_input_recovery_v1.db (overlay)
  - data/private_research/aecpi_v1_8_estimates.db (experimental validation)
  - data/private_research/actual_vs_calculated_primary.xlsx (purged holdout metrics)

Preserves calculation_engine_v4.py untouched, never modifies original research DBs,
never exposes sensitive coordinates, never stores user locations, and returns
explicit abstentions instead of zero/NaN/fabricated estimates.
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

import openpyxl
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from . import aec_pi_engine as aec
from . import aecpi_accounting_v22f as acc22f
from . import evidence_overlay

BASE_DIR = Path(__file__).resolve().parent.parent
PRIVATE_DIR = BASE_DIR / "data" / "private_research"
DEFAULT_V8_DB = PRIVATE_DIR / "India_Data_Center_Map_v8.db"
RECOVERY_DB = PRIVATE_DIR / "scientific_input_recovery_v1.db"
ESTIMATES_DB = PRIVATE_DIR / "aecpi_v1_8_estimates.db"
PRIMARY_XLSX = PRIVATE_DIR / "actual_vs_calculated_primary.xlsx"
EXPECTED_V8_DB_SHA256 = "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11"
STATE_BOUNDARIES_PATH = BASE_DIR / "data" / "geojson" / "india_states_36_geoboundaries_wgs84.geojson"

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
_ALLOWED_ORIGIN_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
_VALID_RADII = frozenset({5, 10, 25, 50, 100, 250})
_sha_cache: Dict[str, Tuple[int, int, str]] = {}


def _require_loopback(request: Request) -> None:
    if os.getenv("ENABLE_PRIVATE_INDIA_RESEARCH", "true").strip().lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=403, detail="India Map V8 routes are disabled.")
    client_host = (request.client.host if request.client else "") or ""
    if client_host not in _LOOPBACK_HOSTS and client_host != "testclient":
        raise HTTPException(status_code=403, detail="India Map V8 routes accept loopback connections only.")
    origin = request.headers.get("origin")
    if origin:
        parsed = urlparse(origin)
        if parsed.hostname not in _ALLOWED_ORIGIN_HOSTS and parsed.hostname != "testserver":
            raise HTTPException(status_code=403, detail="Untrusted Origin.")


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


def _open_ro(path: Path, verify_sha: Optional[str] = None) -> sqlite3.Connection:
    if not path.exists():
        raise HTTPException(status_code=503, detail=f"Required database unavailable: {path.name}")
    if verify_sha and _sha256_cached(path) != verify_sha:
        raise HTTPException(status_code=503, detail=f"SHA-256 verification failed for {path.name}")
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro&immutable=1", uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON;")
    return conn


def _rows(cur: sqlite3.Cursor) -> List[Dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def _safe_query(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    try:
        return _rows(conn.execute(sql, params))
    except sqlite3.Error:
        return []


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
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


def _normalize_v8_param(row: Dict[str, Any]) -> Dict[str, Any]:
    v7_st = (row.get("v7_status") or "").upper()
    vtype = (row.get("value_type") or "").upper()
    lvl = (row.get("observation_level") or "FACILITY").upper()

    if v7_st == "WITHHELD_SENSITIVE":
        status = "WITHHELD_SENSITIVE"
    elif v7_st == "NOT_APPLICABLE":
        status = "NOT_APPLICABLE"
    elif v7_st in ("COMPANY_CONTEXT_AVAILABLE", "REGIONAL_CONTEXT_ONLY"):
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
        "parent_domain_id": row.get("parent_domain_id"),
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


router = APIRouter(
    prefix="/api/v8",
    tags=["India Data Center Map V8 & AEC-PI (Read-Only)"],
    dependencies=[Depends(_require_loopback)],
)


# ---------------------------------------------------------------------------
# 1. Bootstrap (675 records, 378 pins, V8 corrected capacities + model counts)
# ---------------------------------------------------------------------------

@router.get("/india-map/bootstrap", dependencies=[Depends(_allow_params())])
def v8_bootstrap():
    conn = _open_ro(DEFAULT_V8_DB, EXPECTED_V8_DB_SHA256)
    rconn = _open_ro(RECOVERY_DB) if RECOVERY_DB.exists() else None
    try:
        recon = aec.reconcile_capacity_dataset(conn, rconn)
        recon_by_id = recon["by_entity"]
        recon_sum = recon["summary"]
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
                    a.applicability_class, a.is_sensitive_withheld,
                    cap.operational_it_mw, cap.planned_or_uc_mw, cap.rack_count,
                    cap.floor_area_sqft, cap.gross_electrical_mw, cap.m1_m2_eligibility
                FROM map_entities m
                LEFT JOIN map_location_verification_v2 v ON v.canonical_entity_id = m.canonical_entity_id
                LEFT JOIN v3_facility_applicability_audit a ON a.canonical_entity_id = m.canonical_entity_id
                LEFT JOIN v8_verified_capacity_inventory cap ON cap.canonical_entity_id = m.canonical_entity_id
                ORDER BY m.state_ut ASC, m.entity_name ASC
                """
            )
        )

        nearby_counts = {
            r["origin_facility_id"]: int(r["nearby_within_250km"] or 0)
            for r in _safe_query(conn, "SELECT origin_facility_id, nearby_within_250km FROM v_v5_nearby_summary_by_origin")
        }

        overlap_counts: Counter = Counter()
        for r in raw_entities:
            if r["display_lat"] is not None and r["display_lon"] is not None:
                overlap_counts[f"{round(float(r['display_lat']), 5)},{round(float(r['display_lon']), 5)}"] += 1

        overlay_by_id = evidence_overlay.get_published_by_entity()
        entities = []
        for r in raw_entities:
            lat, lon = r.get("display_lat"), r.get("display_lon")
            coord_key = f"{round(float(lat), 5)},{round(float(lon), 5)}" if lat is not None and lon is not None else None
            cid = r["canonical_entity_id"]
            ri = recon_by_id.get(cid, {})
            op_mw = ri.get("reconciled_operational_it_mw")
            ent_dict = {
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
                "approximate_location_flag": int(r.get("approximate_location_flag") or 0),
                "exact_distance_eligible": int(r.get("exact_distance_eligible") or 0),
                "verification_confidence": r.get("verification_confidence"),
                "applicability_class": r.get("applicability_class"),
                "is_sensitive_withheld": int(r.get("is_sensitive_withheld") or 0),
                "raw_v8_operational_it_mw": r.get("operational_it_mw"),
                "operational_it_mw": op_mw,
                "reconciliation_status": ri.get("reconciliation_status"),
                "planned_or_uc_mw": r.get("planned_or_uc_mw"),
                "rack_count": r.get("rack_count"),
                "floor_area_sqft": r.get("floor_area_sqft"),
                "gross_electrical_mw": r.get("gross_electrical_mw"),
                "m1_m2_eligibility": r.get("m1_m2_eligibility"),
                "model_eligibility": ri.get("model_eligibility", {}),
                "estimate_status": "ESTIMATABLE" if (op_mw and op_mw > 0 and int(r.get("is_sensitive_withheld") or 0) == 0) else "INSUFFICIENT",
                "nearby_within_250km": nearby_counts.get(cid, 0),
                "nearby_eligible": cid in nearby_counts,
                "pin_category": _classify_pin_category(r),
                "coord_group_key": coord_key,
                "overlap_count": overlap_counts[coord_key] if coord_key else 0,
                "actual_production_eligibility": None,
            }
            if cid in overlay_by_id:
                ent_dict = evidence_overlay.apply_overlay_to_entity_summary(ent_dict, overlay_by_id[cid])
                eff_mw = ent_dict.get("operational_it_mw")
                ent_dict["estimate_status"] = "ESTIMATABLE" if (eff_mw and eff_mw > 0 and int(r.get("is_sensitive_withheld") or 0) == 0) else "INSUFFICIENT"
            entities.append(ent_dict)

        # Append explicitly PUBLISHED new facilities from the separate research overlay
        pub_new_facs = evidence_overlay.get_published_new_facilities()
        states = _safe_query(conn, "SELECT * FROM map_states ORDER BY state_ut ASC")
        st_lookup = {s["state_ut"].strip().lower(): s for s in states if s.get("state_ut")}
        for nf in pub_new_facs:
            sm = st_lookup.get((nf.get("state_ut") or "").strip().lower())
            syn = evidence_overlay.build_synthetic_entity_dict(
                nf,
                jurisdiction_id=sm.get("jurisdiction_id") if sm else None,
                iso_code=sm.get("iso_code") if sm else None,
            )
            if syn.get("coord_group_key"):
                ck = syn["coord_group_key"]
                overlap_counts[ck] += 1
                syn["overlap_count"] = overlap_counts[ck]
            entities.append(syn)

        displayed = [e for e in entities if e["display_lat"] is not None and e["display_lon"] is not None]
        inv_only = [e for e in entities if e["display_lat"] is None or e["display_lon"] is None]
        cat_counts = Counter(e["pin_category"] for e in displayed)

        state_stats = [dict(s) for s in _safe_query(conn, "SELECT * FROM v5_regional_state_stats ORDER BY total_research_records DESC, state_ut ASC")]
        district_stats = [dict(d) for d in _safe_query(conn, "SELECT * FROM v5_regional_district_stats ORDER BY total_research_records DESC, district ASC")]
        city_stats = [dict(c) for c in _safe_query(conn, "SELECT * FROM v5_regional_city_stats ORDER BY available_public_locations DESC, city_or_locality ASC")]

        # Update regional stats dynamically for published new facilities (never touches V8 base DB!)
        if pub_new_facs:
            ss_by_state = {(s.get("state_ut") or "").strip().lower(): s for s in state_stats}
            for nf in pub_new_facs:
                sk = (nf.get("state_ut") or "").strip().lower()
                srow = ss_by_state.get(sk)
                if srow:
                    srow["total_research_records"] = int(srow.get("total_research_records") or 0) + 1
                    lc = nf.get("national_lifecycle")
                    if lc == "Commercial_Operating_Physical":
                        srow["operating_commercial_dcs"] = int(srow.get("operating_commercial_dcs") or 0) + 1
                    elif lc == "Verified_Construction_Pipeline":
                        srow["under_construction_projects"] = int(srow.get("under_construction_projects") or 0) + 1
                    else:
                        srow["proposed_or_planned_projects"] = int(srow.get("proposed_or_planned_projects") or 0) + 1
                    if int(nf.get("public_marker") or 0) == 1:
                        srow["available_public_locations"] = int(srow.get("available_public_locations") or 0) + 1
                if nf.get("district"):
                    dk = (sk, nf["district"].strip().lower())
                    dmatch = next((d for d in district_stats if (d.get("state_ut") or "").strip().lower() == dk[0] and (d.get("district") or "").strip().lower() == dk[1]), None)
                    if dmatch:
                        dmatch["total_research_records"] = int(dmatch.get("total_research_records") or 0) + 1
                        if int(nf.get("public_marker") or 0) == 1:
                            dmatch["available_public_locations"] = int(dmatch.get("available_public_locations") or 0) + 1
                    else:
                        district_stats.append({
                            "state_ut": nf.get("state_ut"),
                            "district": nf["district"],
                            "total_research_records": 1,
                            "operating_commercial_dcs": 1 if nf.get("national_lifecycle") == "Commercial_Operating_Physical" else 0,
                            "available_public_locations": 1 if int(nf.get("public_marker") or 0) == 1 else 0,
                        })
                if nf.get("city"):
                    ck_city = (sk, nf["city"].strip().lower())
                    cmatch = next((c for c in city_stats if (c.get("state_ut") or "").strip().lower() == ck_city[0] and (c.get("city_or_locality") or "").strip().lower() == ck_city[1]), None)
                    if cmatch:
                        cmatch["total_research_records"] = int(cmatch.get("total_research_records") or 0) + 1
                        if int(nf.get("public_marker") or 0) == 1:
                            cmatch["available_public_locations"] = int(cmatch.get("available_public_locations") or 0) + 1
            state_stats.sort(key=lambda s: (-int(s.get("total_research_records") or 0), s.get("state_ut") or ""))

        districts = _safe_query(conn, "SELECT * FROM map_districts ORDER BY state_ut ASC, district ASC")
        model_registers = _safe_query(conn, "SELECT * FROM v8_model_input_registers ORDER BY model_id ASC")
        audit_rows = _safe_query(conn, "SELECT * FROM v8_claude_audit_verification ORDER BY audit_id ASC")
        cgwb_2025 = _safe_query(conn, "SELECT * FROM v8_groundwater_coverage_corrections ORDER BY state_ut ASC, district_name ASC")

        pl_mw_vals = [float(e["planned_or_uc_mw"]) for e in entities if e["planned_or_uc_mw"] is not None and float(e["planned_or_uc_mw"]) > 0]
        wcat = aec.get_hub_weather_catalog()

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

        # Part D2: Start from reconciled capacity baseline and apply ONLY non-conflicting
        # published capacity deltas + published operating new_facility capacities.
        # Unrelated published corrections (cooling, name, operator, etc.) MUST NOT alter national totals!
        eff_op_mw_total = float(recon_sum["reconciled_operational_it_mw"])
        eff_op_mw_count = int(recon_sum["reconciled_operational_it_facilities"])
        for cid, ups in overlay_by_id.items():
            if cid not in recon_by_id:
                continue  # New facilities handled separately below
            base_mw = recon_by_id[cid].get("reconciled_operational_it_mw")
            seen_cap = False
            for u in ups:
                if seen_cap or u.get("conflict_flag"):
                    continue
                if u.get("parameter_key") in ("it_capacity_mw", "operational_it_mw"):
                    fval = evidence_overlay._safe_float(u.get("new_value"))
                    if fval is not None and fval >= 0:
                        seen_cap = True
                        old_pos = base_mw is not None and base_mw > 0
                        new_pos = fval > 0
                        eff_op_mw_total = eff_op_mw_total - (base_mw if old_pos else 0.0) + (fval if new_pos else 0.0)
                        if not old_pos and new_pos:
                            eff_op_mw_count += 1
                        elif old_pos and not new_pos:
                            eff_op_mw_count -= 1
        for nf in pub_new_facs:
            nmw = nf.get("operational_it_mw")
            if nf.get("national_proposed_operating") == 1 and nmw is not None and nmw > 0:
                eff_op_mw_total += float(nmw)
                eff_op_mw_count += 1
        eff_op_mw_total = round(max(0.0, eff_op_mw_total), 3)

        summary = {
            "total_records": len(entities),
            "published_community_updates_count": sum(len(v) for v in overlay_by_id.values()),
            "displayed_locations_total": len(displayed),
            "public_facility_markers": sum(1 for e in displayed if e["public_marker"] == 1),
            "research_context_markers": sum(1 for e in displayed if e["public_marker"] == 0),
            "inventory_only_records": len(inv_only),
            "distinct_coordinate_positions": len(overlap_counts),
            "overlapping_coordinate_groups": sum(1 for _, c in overlap_counts.items() if c > 1),
            "approximate_displayed_locations": sum(1 for e in displayed if e["approximate_location_flag"] == 1),
            "exact_distance_eligible_markers": sum(1 for e in displayed if e["exact_distance_eligible"] == 1),
            "raw_v8_operational_it_mw": recon_sum["raw_v8_operational_it_mw"],
            "raw_v8_operational_it_facilities": recon_sum["raw_v8_operational_it_facilities"],
            "v1_1_admissible_it_mw": recon_sum["v1_1_admissible_it_mw"],
            "v1_1_admissible_facilities": recon_sum["v1_1_admissible_facilities"],
            "v1_1_quarantined_mw": recon_sum["v1_1_quarantined_mw"],
            "recovery_v1_quarantined_mw": recon_sum["recovery_v1_quarantined_mw"],
            "total_quarantined_mw": recon_sum["total_quarantined_mw"],
            "verified_operational_it_mw": eff_op_mw_total,
            "verified_operational_it_facilities": eff_op_mw_count,
            "verified_planned_uc_mw": round(sum(pl_mw_vals), 2),
            "verified_planned_uc_projects": len(pl_mw_vals),
            "per_model_eligibility": recon_sum["per_model_eligibility"],
            "estimatable_electricity_facilities": recon_sum["per_model_eligibility"]["M2_electricity"],
            "refused_estimation_facilities": len(entities) - recon_sum["per_model_eligibility"]["M2_electricity"],
            "operating_commercial_dcs": sum(int(s.get("operating_commercial_dcs") or 0) for s in state_stats),
            "under_construction_projects": sum(int(s.get("under_construction_projects") or 0) for s in state_stats),
            "proposed_or_planned_projects": sum(int(s.get("proposed_or_planned_projects") or 0) for s in state_stats),
            "states_and_uts": len(states),
            "revenue_districts": len(districts),
            "nearby_unique_pairs": conn.execute("SELECT COUNT(*) FROM v5_nearby_facilities_distance").fetchone()[0] // 2,
            "cgwb_2025_recovered": len(cgwb_2025),
            "climate_hubs_count": len(wcat["all_hubs"]),
            "era5_hourly_hubs_count": len(wcat["era5_hourly_hubs"]),
            "synthetic_monthly_hubs_count": len(wcat["synthetic_monthly_only_hubs"]),
            "pin_category_counts": dict(cat_counts),
            "cea_v22_weighted_avg": aec.CEA_V22_FACTORS["weighted_avg"],
            "actual_production_eligibility": None,
        }

        return {
            "database_sha256": EXPECTED_V8_DB_SHA256,
            "restricted_archival_coordinates_exposed": False,
            "summary": summary,
            "capacity_reconciliation": {
                "quarantined_records": recon["quarantined_records"],
                "recovery_v1_deltas": recon["recovery_v1_deltas"],
            },
            "weather_catalog": wcat,
            "model_registers": model_registers,
            "audit_corrections": audit_rows,
            "cgwb_2025_corrections": cgwb_2025,
            "climate_hubs": wcat["all_hubs"],
            "states": states,
            "districts": districts,
            "state_stats": state_stats,
            "district_stats": district_stats,
            "city_stats": city_stats,
            "boundaries": boundaries,
            "entities": entities,
        }
    finally:
        conn.close()
        if rconn is not None:
            rconn.close()


# ---------------------------------------------------------------------------
# 2. Facility Detail (V8 + Recovery V1 Overlay + AEC-PI Abstention Evaluator)
# ---------------------------------------------------------------------------

@router.get("/india-map/facilities/{entity_id}", dependencies=[Depends(_allow_params())])
def v8_facility_detail(entity_id: str):
    eid = entity_id.strip()
    if not eid:
        raise HTTPException(status_code=400, detail="Facility ID must not be empty.")
    conn = _open_ro(DEFAULT_V8_DB, EXPECTED_V8_DB_SHA256)
    rconn = _open_ro(RECOVERY_DB) if RECOVERY_DB.exists() else None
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
                m.source_id, m.sheet, m.source_row, m.source_url,
                v.location_category, v.approximate_location_flag, v.exact_distance_eligible,
                v.verification_confidence, v.location_evidence_summary, v.conflicting_evidence
            FROM map_entities m
            LEFT JOIN map_location_verification_v2 v ON v.canonical_entity_id = m.canonical_entity_id
            WHERE m.canonical_entity_id = ? OR m.historical_facility_id = ?
            LIMIT 1
            """,
            (eid, eid),
        ).fetchone()
        if not m:
            pub_nf = evidence_overlay.get_published_new_facility_by_id(eid)
            if pub_nf:
                return evidence_overlay.build_synthetic_facility_detail(pub_nf)
            raise HTTPException(status_code=404, detail="Facility not found.")
        ent = dict(m)
        cid, hid, jid = ent["canonical_entity_id"], ent["historical_facility_id"], ent["jurisdiction_id"]
        dist_name = (ent.get("district") or "").strip()

        raw_params = _safe_query(conn, "SELECT * FROM v7_granular_parameter_matrix WHERE canonical_entity_id = ? ORDER BY granular_param_id ASC", (cid,))
        all_params = [_normalize_v8_param(r) for r in raw_params]

        # Preserve prior non-sensitive water source if G22 blank
        v3_ws = _safe_query(conn, "SELECT value_text, unit, observation_level, availability_status, reporting_period, source_url FROM v3_facility_parameter_matrix WHERE canonical_entity_id = ? AND parameter_id='P04_WATER_SOURCE' LIMIT 1", (cid,))
        if v3_ws and (v3_ws[0].get("availability_status") or "").upper() != "WITHHELD_SENSITIVE" and (v3_ws[0].get("value_text") or "").strip():
            for p in all_params:
                if p["parameter_id"] == "G22_WATER_SOURCE" and p["availability_status"] == "UNAVAILABLE_AFTER_RESEARCH" and not (p.get("value_text") or "").strip():
                    p.update({
                        "value_text": v3_ws[0]["value_text"],
                        "unit": v3_ws[0].get("unit"),
                        "observation_level": v3_ws[0].get("observation_level") or "FACILITY",
                        "availability_status": v3_ws[0]["availability_status"],
                        "reporting_period": v3_ws[0].get("reporting_period"),
                        "source_name": "Prior verified water source record",
                        "source_url": v3_ws[0].get("source_url"),
                    })

        # Recovery V1 overlay (separate read-only DB — never overwrites original V8!)
        recovery_overlay = {"cooling": [], "capacity": None, "electricity": [], "water": [], "pue_wue": []}
        if rconn is not None:
            recovery_overlay["cooling"] = _safe_query(rconn, "SELECT * FROM ir_v1_cooling_technology_evidence WHERE v8_id = ?", (cid,))
            caps_rec = _safe_query(rconn, "SELECT * FROM ir_v1_verified_operational_capacity WHERE v8_id = ? LIMIT 1", (cid,))
            recovery_overlay["capacity"] = caps_rec[0] if caps_rec else None
            recovery_overlay["electricity"] = _safe_query(rconn, "SELECT * FROM ir_v1_measured_electricity_register WHERE v8_id = ?", (cid,))
            recovery_overlay["water"] = _safe_query(rconn, "SELECT * FROM ir_v1_measured_water_register WHERE v8_id = ?", (cid,))

        cap_row = (_safe_query(conn, "SELECT * FROM v8_verified_capacity_inventory WHERE canonical_entity_id = ? LIMIT 1", (cid,)) or [None])[0]
        app_row = (_safe_query(conn, "SELECT * FROM v3_facility_applicability_audit WHERE canonical_entity_id = ? LIMIT 1", (cid,)) or [{}])[0]
        ent["is_sensitive_withheld"] = app_row.get("is_sensitive_withheld", 0)
        geo_ctx = (_safe_query(conn, "SELECT * FROM v3_geographic_context_links WHERE canonical_entity_id = ? LIMIT 1", (cid,)) or [{}])[0]

        has_cool = any(p["parameter_id"] == "G27_COOLING_TECHNOLOGY" and (p.get("value_text") or "").strip() and p["availability_status"] not in ("UNAVAILABLE_AFTER_RESEARCH", "WITHHELD_SENSITIVE") for p in all_params) or bool(recovery_overlay["cooling"])
        has_cool = any(p["parameter_id"] == "G21_COOLING_ARCHITECTURE" and p["availability_status"] in ("REPORTED_MEASURED", "REPORTED_DESIGN") for p in all_params)
        has_valid_pue = any(p["parameter_id"] == "G20_PUE_MEASURED_OR_DESIGN" and p["availability_status"] == "REPORTED_MEASURED" for p in all_params)
        has_met_e = any(p["parameter_id"] == "G16_ELECTRICITY_CONSUMPTION" and p["availability_status"] == "REPORTED_MEASURED" for p in all_params)
        has_met_w = any(p["parameter_id"] == "G23_WATER_CONSUMPTION_WITHDRAWAL" and p["availability_status"] == "REPORTED_MEASURED" for p in all_params)

        recon = aec.reconcile_capacity_dataset(conn, rconn)
        recon_info = dict(recon["by_entity"].get(cid, {}))
        # Phase 22G Req #6: Resolve effective published evidence BEFORE evaluating scientific eligibility!
        pub_updates_pre = evidence_overlay.get_published_for_facility(cid)
        for _u in pub_updates_pre:
            if _u.get("conflict_flag"):
                continue
            _pk = (_u.get("parameter_key") or "").lower()
            _nv = _u.get("new_value")
            if _pk in ("it_capacity_mw", "operational_it_mw"):
                _fv = evidence_overlay._safe_float(_nv)
                if _fv is not None and _fv > 0:
                    recon_info["reconciled_operational_it_mw"] = _fv
                    recon_info["reconciliation_status"] = "EFFECTIVE_OVERLAY_PUBLISHED"
                    recon_info["model_eligibility"] = {
                        **(recon_info.get("model_eligibility") or {}),
                        "M2_electricity": True,
                        "M5_indirect_water": True,
                        "M6_carbon": ent.get("state_ut") not in acc22f.ISLAND_JURISDICTIONS,
                    }
            elif _pk in ("cooling_technology", "cooling_type", "external_heat_rejection") and _nv:
                has_cool = True
                recon_info["has_verified_cooling"] = True
                recon_info["model_eligibility"] = {
                    **(recon_info.get("model_eligibility") or {}),
                    "M4_water": bool((recon_info.get("reconciled_operational_it_mw") or 0) > 0),
                }
            elif _pk == "pue" and _nv:
                has_valid_pue = True
            elif _pk in ("annual_facility_electricity_mwh", "electricity_mwh") and _nv:
                has_met_e = True
            elif _pk in ("water_consumption_ml", "water_withdrawal_ml", "water_ml") and _nv:
                has_met_w = True
        abstention = aec.evaluate_facility_abstention(ent, cap_row, recon_info, has_cool, has_met_e, has_met_w, has_valid_pue)
        # Part B2: Reconcile legacy 0.45-0.80 abstention text to accepted V1.6 blind load range 0.30-0.70
        # without altering the protected aec_pi_engine.py SHA-256 baseline.
        _op_mw_rec = recon_info.get("reconciled_operational_it_mw")
        _is_isl = ent.get("state_ut") in acc22f.ISLAND_JURISDICTIONS
        _is_rest = int(ent.get("is_sensitive_withheld") or 0) == 1
        if _op_mw_rec and _op_mw_rec > 0 and not _is_rest and not has_met_e:
            _lf_lo = acc22f.SCENARIO_CONFIG_V22F["blind_load_factor_low"]
            _lf_hi = acc22f.SCENARIO_CONFIG_V22F["blind_load_factor_high"]
            _p_lo = acc22f.SCENARIO_CONFIG_V22F["blind_pue_low"]
            _p_hi = acc22f.SCENARIO_CONFIG_V22F["blind_pue_high"]
            _e_lo = round(_op_mw_rec * _lf_lo * 8760 * _p_lo)
            _e_hi = round(_op_mw_rec * _lf_hi * 8760 * _p_hi)
            abstention["decisions"]["M2_electricity"]["message"] = (
                f"Conditional annual range (blind load {_lf_lo:.2f}–{_lf_hi:.2f}, PUE {_p_lo:.2f}–{_p_hi:.2f}): "
                f"{_e_lo:,}–{_e_hi:,} MWh/yr (scenario only — not actual usage)."
            )
            abstention["decisions"]["M2_electricity"]["scenario_config_version"] = acc22f.SCENARIO_CONFIG_V22F["version"]
            if not _is_isl:
                _ef = acc22f.CEA_V22_FACTORS["weighted_avg"]
                abstention["decisions"]["M6_carbon"]["message"] = (
                    f"Conditional mainland grid range (load {_lf_lo:.2f}–{_lf_hi:.2f}, PUE {_p_lo:.2f}–{_p_hi:.2f}, "
                    f"CEA v22.0 {_ef} tCO₂/MWh): {round(_e_lo * _ef):,}–{round(_e_hi * _ef):,} tCO₂/yr "
                    f"(location-based scenario only — PPAs/RECs not subtracted)."
                )

        by_group: Dict[str, List[Dict[str, Any]]] = {}
        for p in all_params:
            by_group.setdefault(p["facility_group"], []).append(p)

        def group_rows(prefix: str) -> List[Dict[str, Any]]:
            out = []
            for k in sorted(by_group.keys()):
                if k.startswith(prefix):
                    out.extend(by_group[k])
            return out

        f_rows = _safe_query(conn, "SELECT * FROM facilities WHERE facility_id = ? LIMIT 1", (hid,))
        fac_frozen = dict(f_rows[0]) if f_rows else {}
        fac_frozen.pop("latitude", None)
        fac_frozen.pop("longitude", None)

        fcm = _safe_query(conn, "SELECT * FROM facility_company_map WHERE facility_id = ? LIMIT 1", (hid,))
        comp_id = fcm[0]["canonical_company_id"] if fcm else None
        comp = (_safe_query(conn, "SELECT * FROM canonical_companies WHERE canonical_company_id = ? LIMIT 1", (comp_id,)) or [None])[0] if comp_id else None
        ownership = (_safe_query(conn, "SELECT * FROM corporate_ownership WHERE canonical_company_id = ? LIMIT 1", (comp_id,)) or [None])[0] if comp_id else None

        gw_dist = _safe_query(conn, "SELECT district_name, assessment_year, extractable_resource, total_extraction, unit, published_stage_pct, category FROM cgwb_district_year_observations WHERE jurisdiction_id = ? AND (LOWER(district_name) LIKE ? OR ? = '') ORDER BY assessment_year DESC LIMIT 18", (jid, f"%{dist_name.lower()}%", dist_name))
        cgwb_2025_dist = _safe_query(conn, "SELECT * FROM v8_groundwater_coverage_corrections WHERE jurisdiction_id = ? AND LOWER(district_name) LIKE ?", (jid, f"%{dist_name.lower()}%")) if dist_name else []
        nearby_summary = (_safe_query(conn, "SELECT * FROM v_v5_nearby_summary_by_origin WHERE origin_facility_id = ? LIMIT 1", (cid,)) or [None])[0]
        src_meta = (_safe_query(conn, "SELECT source_id, filename, drive_url FROM map_sources WHERE source_id = ? LIMIT 1", (ent.get("source_id"),)) or [None])[0]

        urls = {p.get("source_url") for p in all_params if p.get("source_url")}
        web_srcs_v7 = [s for s in _safe_query(conn, "SELECT * FROM v7_web_sources") if s.get("url") in urls]
        web_srcs_v6 = [s for s in _safe_query(conn, "SELECT * FROM v6_web_sources") if s.get("url") in urls]
        web_srcs_v2 = _safe_query(conn, "SELECT * FROM map_web_sources_v2 WHERE canonical_entity_id = ?", (cid,))

        pub_updates = evidence_overlay.get_published_for_facility(cid)
        overview_dict = {
                "entity_name": ent["entity_name"],
                "historical_facility_id": hid,
                "canonical_entity_id": cid,
                "operator": ent["operator_label"],
                "parent_company": comp["ultimate_parent_name"] if comp else None,
                "ownership_structure": ownership["ownership_structure_type"] if ownership else None,
                "facility_type": ent["state_segment"] or fac_frozen.get("master_segment"),
                "operational_status": ent["national_lifecycle"],
                "applicability_class": app_row.get("applicability_class"),
                "is_sensitive_withheld": app_row.get("is_sensitive_withheld"),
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
        }
        eff_infra_mw = cap_row.get("operational_it_mw") if cap_row else None
        for u in pub_updates:
            if u.get("conflict_flag"):
                continue
            pk, nv = u.get("parameter_key"), u.get("new_value")
            if pk == "it_capacity_mw" and nv is not None:
                try:
                    eff_infra_mw = float(str(nv).replace(",", "").strip())
                except ValueError:
                    pass
            elif pk == "operator" and nv:
                overview_dict.setdefault("original_operator", overview_dict["operator"])
                overview_dict["operator"] = nv
            elif pk == "facility_name" and nv:
                overview_dict.setdefault("original_entity_name", overview_dict["entity_name"])
                overview_dict["entity_name"] = nv
            elif pk == "operational_status" and nv:
                overview_dict.setdefault("original_operational_status", overview_dict["operational_status"])
                overview_dict["operational_status"] = nv

        return {
            "actual_production_eligibility": None,
            "published_community_updates": pub_updates,
            "applicability_audit": app_row,
            "capacity_reconciled_v8": cap_row,
            "reconciled_capacity_audit": recon_info,
            "recovery_v1_overlay": recovery_overlay,
            "aecpi_assessment": abstention,
            "geographic_context": geo_ctx,
            "cgwb_2025_district": cgwb_2025_dist,
            "parameter_matrix": all_params,
            "nearby_summary": nearby_summary,
            "overview": overview_dict,
            "infrastructure": {
                "v3_parameters": group_rows("2."),
                "frozen_it_load_mw": eff_infra_mw,
                "typed_capacity_observations": _safe_query(conn, "SELECT raw_text, unit_class, numeric_quantity FROM typed_capacity_observations WHERE canonical_entity_id = ?", (cid,)),
                "hardware_gpu_tpu_racks": _safe_query(conn, "SELECT hardware_record_type, accelerator_model, disclosed_unit_count, max_rack_density_kw FROM hardware_gpu_tpu_racks WHERE facility_id = ?", (hid,)),
                "atomic_hardware_observations": _safe_query(conn, "SELECT system_or_model, accelerator_or_cpu, compute_capacity, rack_or_node_count FROM atomic_hardware_observations WHERE host_or_facility_id IN (?, ?)", (cid, hid)),
                "cooling_and_water_sources": _safe_query(conn, "SELECT cooling_technology_class, primary_water_source, recycled_or_zld_flag, groundwater_dependency_flag FROM facility_cooling_and_water_sources WHERE facility_id = ?", (hid,)),
            },
            "electricity_and_carbon": {
                "v3_parameters": group_rows("3."),
                "facility_electricity_observations": _safe_query(conn, "SELECT reporting_year, disclosure_boundary, electricity_mwh, measurement_governance FROM electricity_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,)),
                "facility_pue_and_carbon": _safe_query(conn, "SELECT reporting_year, metric_class, measurement_basis, metric_value FROM pue_and_carbon_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,)),
                "facility_renewable_disclosures": _safe_query(conn, "SELECT reporting_year, disclosure_boundary, renewable_share_pct, procurement_mechanism FROM renewable_energy_disclosures WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,)),
                "state_electricity_tariffs": _safe_query(conn, "SELECT consumer_category, charge_type, tariff_value, billing_unit, effective_period FROM electricity_tariff_observations WHERE jurisdiction_id = ? LIMIT 14", (jid,)),
            },
            "water_and_environment": {
                "v3_parameters": group_rows("4."),
                "facility_water_observations": _safe_query(conn, "SELECT reporting_year, water_metric_class, water_flow_or_ratio_type, measurement_boundary, volume_m3, wue_l_per_kwh FROM water_observations WHERE facility_id = ? ORDER BY reporting_year DESC", (hid,)),
                "cgwb_district_year_observations": gw_dist,
                "cgwb_statewide_year_observations": _safe_query(conn, "SELECT assessment_year, metric_or_scope, extractable_resource, total_extraction, unit, published_stage_pct FROM cgwb_statewide_year_observations WHERE jurisdiction_id = ? ORDER BY assessment_year DESC LIMIT 10", (jid,)),
                "imd_climate_observations": _safe_query(conn, "SELECT station_or_scope, normal_period, month_or_metric, measured_value, unit, published_annual_value FROM imd_climate_station_observations WHERE jurisdiction_id = ? LIMIT 10", (jid,)),
                "environmental_regulations": _safe_query(conn, "SELECT authority_or_regime, title_or_rule, effective_year, status_or_summary FROM environmental_regulatory_observations WHERE jurisdiction_id = ? LIMIT 10", (jid,)),
            },
            "financial_and_corporate": {
                "v3_parameters": group_rows("5."),
                "canonical_company": comp,
                "corporate_ownership": ownership,
                "company_financial_performance": _safe_query(conn, "SELECT * FROM company_financial_performance WHERE canonical_company_id = ?", (comp_id,)) if comp_id else [],
                "company_capex_opex_utility": _safe_query(conn, "SELECT * FROM company_capex_opex_utility WHERE canonical_company_id = ?", (comp_id,)) if comp_id else [],
                "company_debt_summary": _safe_query(conn, "SELECT * FROM company_debt_summary WHERE canonical_company_id = ?", (comp_id,)) if comp_id else [],
                "state_policies_and_incentives": _safe_query(conn, "SELECT policy_title, issuing_authority, effective_year, incentive_or_status FROM policy_regulatory_observations WHERE jurisdiction_id = ? LIMIT 12", (jid,)),
            },
            "sources_and_verification": {
                "v3_parameters": group_rows("6."),
                "v7_web_sources": web_srcs_v7,
                "v6_web_sources": web_srcs_v6,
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
        if rconn is not None:
            rconn.close()


# ---------------------------------------------------------------------------
# 3. Nearby, Point Search & Multi-Facility Compare
# ---------------------------------------------------------------------------

@router.get("/facilities/{canonical_entity_id}/nearby", dependencies=[Depends(_allow_params("radius_km", "include_cross_state", "status_group", "company"))])
def v8_nearby_facilities(
    canonical_entity_id: str,
    radius_km: int = Query(50),
    include_cross_state: bool = Query(True),
    status_group: Optional[str] = Query(None),
    company: Optional[str] = Query(None),
):
    if radius_km not in _VALID_RADII:
        raise HTTPException(status_code=400, detail="radius_km must be one of 5, 10, 25, 50, 100, 250.")
    cid = canonical_entity_id.strip()
    conn = _open_ro(DEFAULT_V8_DB, EXPECTED_V8_DB_SHA256)
    try:
        origin = conn.execute("SELECT canonical_entity_id, entity_name, operator_label, state_ut, district, public_marker, display_lat, display_lon, precision_class, national_lifecycle FROM map_entities WHERE canonical_entity_id = ? LIMIT 1", (cid,)).fetchone()
        if not origin:
            pub_nf = evidence_overlay.get_published_new_facility_by_id(cid)
            if not pub_nf:
                raise HTTPException(status_code=404, detail="Facility not found.")
            if int(pub_nf.get("public_marker") or 0) != 1 or pub_nf.get("display_lat") is None or pub_nf.get("display_lon") is None:
                return {
                    "origin": evidence_overlay.build_synthetic_entity_dict(pub_nf),
                    "eligible": False,
                    "radius_km": radius_km,
                    "count": 0,
                    "results": [],
                    "actual_production_eligibility": None,
                }
            pt = v8_nearby_point(
                lat=float(pub_nf["display_lat"]),
                lon=float(pub_nf["display_lon"]),
                radius_km=radius_km,
                status_group=status_group,
                company=company,
            )
            filtered = [r for r in (pt.get("results") or []) if r.get("nearby_facility_id") != cid]
            if not include_cross_state:
                filtered = [r for r in filtered if (r.get("nearby_state_ut") or "").strip().lower() == (pub_nf.get("state_ut") or "").strip().lower()]
            return {
                "origin": evidence_overlay.build_synthetic_entity_dict(pub_nf),
                "eligible": True,
                "radius_km": radius_km,
                "count": len(filtered),
                "results": filtered,
                "actual_production_eligibility": None,
            }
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

        results = _rows(conn.execute(f"SELECT * FROM v5_nearby_facilities_distance WHERE {' AND '.join(clauses)} ORDER BY distance_km ASC, nearby_facility_name ASC", tuple(params)))
        # Part D4: Overlay published edits onto existing precomputed nearby rows too
        overlay_by_id = evidence_overlay.get_published_by_entity()
        if overlay_by_id:
            for r in results:
                ncid = r.get("nearby_facility_id")
                if ncid and ncid in overlay_by_id:
                    r["has_community_update"] = True
                    seen_pk = set()
                    for u in overlay_by_id[ncid]:
                        pk = u.get("parameter_key")
                        if not pk or pk in seen_pk or u.get("conflict_flag"):
                            continue
                        seen_pk.add(pk)
                        nv = u.get("new_value")
                        if pk == "facility_name" and nv:
                            r["nearby_facility_name"] = nv
                        elif pk == "operator" and nv:
                            r["nearby_operator"] = nv
                        elif pk == "operational_status" and nv:
                            r["nearby_operational_status"] = nv
                        elif pk in ("it_capacity_mw", "operational_it_mw") and nv:
                            unit = u.get("new_unit") or "MW"
                            r["nearby_available_it_capacity"] = f"{nv} {unit}".strip()
        # Include any eligible (public_marker=1) published new facilities within radius
        if origin["display_lat"] is not None and origin["display_lon"] is not None:
            for nf in evidence_overlay.get_published_new_facilities():
                if nf["canonical_entity_id"] == cid or int(nf.get("public_marker") or 0) != 1:
                    continue
                if nf.get("display_lat") is None or nf.get("display_lon") is None:
                    continue
                if not include_cross_state and (nf.get("state_ut") or "").strip().lower() != (origin["state_ut"] or "").strip().lower():
                    continue
                if company and company.strip() and company.upper() != "ALL" and (nf.get("operator_label") or "").strip().lower() != company.strip().lower():
                    continue
                if status_group and status_group.strip() and status_group.upper() != "ALL" and status_group.strip().lower() not in (nf.get("national_lifecycle") or "").lower():
                    continue
                dist = _haversine_km(float(origin["display_lat"]), float(origin["display_lon"]), float(nf["display_lat"]), float(nf["display_lon"]))
                if dist <= radius_km:
                    eff_cap = nf.get("operational_it_mw")
                    results.append({
                        "nearby_facility_id": nf["canonical_entity_id"],
                        "nearby_facility_name": nf.get("entity_name"),
                        "nearby_operator": nf.get("operator_label"),
                        "nearby_state_ut": nf.get("state_ut"),
                        "nearby_district": nf.get("district"),
                        "nearby_operational_status": nf.get("national_lifecycle"),
                        "nearby_available_it_capacity": f"{eff_cap} MW" if eff_cap else None,
                        "distance_km": round(dist, 2),
                        "shared_generalized_coords_flag": False,
                        "precision_class": nf.get("precision_class"),
                        "has_community_update": True,
                    })
            results.sort(key=lambda x: (float(x.get("distance_km") or 0), x.get("nearby_facility_name") or ""))
        return {"origin": dict(origin), "eligible": True, "radius_km": radius_km, "count": len(results), "results": results, "actual_production_eligibility": None}
    finally:
        conn.close()


@router.get("/india-map/nearby-point", dependencies=[Depends(_allow_params("lat", "lon", "radius_km", "status_group", "company"))])
def v8_nearby_point(
    lat: float = Query(..., ge=5.0, le=38.0),
    lon: float = Query(..., ge=67.0, le=98.0),
    radius_km: int = Query(50),
    status_group: Optional[str] = Query(None),
    company: Optional[str] = Query(None),
):
    if radius_km not in _VALID_RADII:
        raise HTTPException(status_code=400, detail="radius_km must be one of 5, 10, 25, 50, 100, 250.")
    conn = _open_ro(DEFAULT_V8_DB, EXPECTED_V8_DB_SHA256)
    try:
        rows = _rows(
            conn.execute(
                """
                SELECT m.canonical_entity_id, m.entity_name, m.operator_label, m.state_ut, m.district,
                       m.national_lifecycle, m.display_lat, m.display_lon, m.precision_class,
                       cap.operational_it_mw AS available_it_capacity
                FROM map_entities m
                LEFT JOIN v8_verified_capacity_inventory cap ON cap.canonical_entity_id = m.canonical_entity_id
                WHERE m.public_marker = 1 AND m.display_lat IS NOT NULL AND m.display_lon IS NOT NULL
                """
            )
        )
        overlay_by_id = evidence_overlay.get_published_by_entity()
        results = []
        for r in rows:
            eff_row = evidence_overlay.apply_overlay_to_entity_summary(r, overlay_by_id.get(r["canonical_entity_id"], [])) if r["canonical_entity_id"] in overlay_by_id else r
            op_label = eff_row.get("operator_label")
            lc_val = eff_row.get("national_lifecycle")
            if company and company.strip() and company.upper() != "ALL" and (op_label or "").strip().lower() != company.strip().lower():
                continue
            if status_group and status_group.strip() and status_group.upper() != "ALL" and status_group.strip().lower() not in (lc_val or "").lower():
                continue
            dist = _haversine_km(lat, lon, float(r["display_lat"]), float(r["display_lon"]))
            if dist <= radius_km:
                eff_cap = eff_row.get("operational_it_mw") if "operational_it_mw" in eff_row else r.get("available_it_capacity")
                results.append({
                    "nearby_facility_id": r["canonical_entity_id"],
                    "nearby_facility_name": eff_row.get("entity_name"),
                    "nearby_operator": op_label,
                    "nearby_state_ut": r["state_ut"],
                    "nearby_district": r["district"],
                    "nearby_operational_status": lc_val,
                    "nearby_available_it_capacity": f"{eff_cap} MW" if eff_cap else None,
                    "distance_km": round(dist, 2),
                    "shared_generalized_coords_flag": False,
                    "precision_class": r["precision_class"],
                    "has_community_update": bool(eff_row.get("has_community_update")),
                })
        # Include published new facilities ONLY when public_marker=1 and authorized public coords exist
        for nf in evidence_overlay.get_published_new_facilities():
            if int(nf.get("public_marker") or 0) != 1 or nf.get("display_lat") is None or nf.get("display_lon") is None:
                continue
            op_label = nf.get("operator_label")
            lc_val = nf.get("national_lifecycle")
            if company and company.strip() and company.upper() != "ALL" and (op_label or "").strip().lower() != company.strip().lower():
                continue
            if status_group and status_group.strip() and status_group.upper() != "ALL" and status_group.strip().lower() not in (lc_val or "").lower():
                continue
            dist = _haversine_km(lat, lon, float(nf["display_lat"]), float(nf["display_lon"]))
            if dist <= radius_km:
                eff_cap = nf.get("operational_it_mw")
                results.append({
                    "nearby_facility_id": nf["canonical_entity_id"],
                    "nearby_facility_name": nf.get("entity_name"),
                    "nearby_operator": op_label,
                    "nearby_state_ut": nf.get("state_ut"),
                    "nearby_district": nf.get("district"),
                    "nearby_operational_status": lc_val,
                    "nearby_available_it_capacity": f"{eff_cap} MW" if eff_cap else None,
                    "distance_km": round(dist, 2),
                    "shared_generalized_coords_flag": False,
                    "precision_class": nf.get("precision_class"),
                    "has_community_update": True,
                })
        results.sort(key=lambda x: (x["distance_km"], x["nearby_facility_name"] or ""))
        return {"radius_km": radius_km, "count": len(results), "stored_user_location": False, "actual_production_eligibility": None, "results": results}
    finally:
        conn.close()


@router.get("/india-map/compare", dependencies=[Depends(_allow_params("ids"))])
def v8_compare(ids: str = Query(...)):
    unique_ids = []
    for x in (ids or "").split(","):
        s = x.strip()
        if s and s not in unique_ids:
            unique_ids.append(s)
    if len(unique_ids) < 2 or len(unique_ids) > 4:
        raise HTTPException(status_code=400, detail="Please select between 2 and 4 data centers to compare.")
    conn = _open_ro(DEFAULT_V8_DB, EXPECTED_V8_DB_SHA256)
    try:
        ph = ",".join("?" for _ in unique_ids)
        ents = _rows(conn.execute(f"SELECT canonical_entity_id, entity_name, operator_label, state_ut, district, national_lifecycle, precision_class FROM map_entities WHERE canonical_entity_id IN ({ph})", tuple(unique_ids)))
        ent_map = {e["canonical_entity_id"]: e for e in ents}
        raw_params = _rows(conn.execute(f"SELECT * FROM v7_granular_parameter_matrix WHERE canonical_entity_id IN ({ph}) ORDER BY granular_param_id ASC", tuple(unique_ids)))
        by_cid: Dict[str, Dict[str, Any]] = {}
        for r in raw_params:
            norm = _normalize_v8_param(r)
            by_cid.setdefault(r["canonical_entity_id"], {})[norm["parameter_id"]] = norm
        # Preserve prior non-sensitive water source if G22 blank
        for r in _safe_query(conn, f"SELECT canonical_entity_id, value_text, unit, observation_level, availability_status FROM v3_facility_parameter_matrix WHERE canonical_entity_id IN ({ph}) AND parameter_id='P04_WATER_SOURCE'", tuple(unique_ids)):
            cid = r["canonical_entity_id"]
            if (r.get("availability_status") or "").upper() != "WITHHELD_SENSITIVE" and (r.get("value_text") or "").strip():
                g22 = by_cid.get(cid, {}).get("G22_WATER_SOURCE")
                if g22 and not (g22.get("value_text") or "").strip() and g22["availability_status"] == "UNAVAILABLE_AFTER_RESEARCH":
                    g22.update({"value_text": r["value_text"], "unit": r.get("unit"), "observation_level": r.get("observation_level") or "FACILITY", "availability_status": r["availability_status"]})
        overlay_by_id = evidence_overlay.get_published_by_entity()
        for nf in evidence_overlay.get_published_new_facilities():
            cid_nf = nf["canonical_entity_id"]
            if cid_nf in unique_ids and cid_nf not in ent_map:
                ent_map[cid_nf] = {
                    "canonical_entity_id": cid_nf,
                    "entity_name": nf.get("entity_name"),
                    "operator_label": nf.get("operator_label"),
                    "state_ut": nf.get("state_ut"),
                    "district": nf.get("district"),
                    "national_lifecycle": nf.get("national_lifecycle"),
                    "precision_class": nf.get("precision_class"),
                    "is_published_new_facility": True,
                }
                syn_d = evidence_overlay.build_synthetic_facility_detail(nf)
                by_cid[cid_nf] = {p["parameter_id"]: p for p in (syn_d.get("parameter_matrix") or [])}

        # Include eligible (public_marker=1) published new facilities? No, compare uses ids directly!
        facilities = []
        for cid in unique_ids:
            if cid not in ent_map:
                continue
            info = evidence_overlay.apply_overlay_to_entity_summary(ent_map[cid], overlay_by_id.get(cid, []))
            pdict = by_cid.get(cid, {})
            for u in overlay_by_id.get(cid, []):
                if u.get("conflict_flag"):
                    continue
                if u.get("parameter_key") in ("it_capacity_mw", "operational_it_mw"):
                    pdict = dict(pdict)
                    pdict["G07_OPERATIONAL_IT_MW"] = {
                        **(pdict.get("G07_OPERATIONAL_IT_MW") or {"parameter_id": "G07_OPERATIONAL_IT_MW"}),
                        "value_text": f"{u['new_value']} {u.get('new_unit') or 'MW'}".strip(),
                        "unit": u.get("new_unit") or "MW",
                        "availability_status": "COMMUNITY_PUBLISHED",
                        "source_url": u.get("new_source_url"),
                    }
            facilities.append({"info": info, "params": pdict, "published_community_updates": overlay_by_id.get(cid, [])})
        return {"count": len(facilities), "facilities": facilities}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4. AEC-PI Unified Model Registry, Calculator & Model Comparison Endpoints
# ---------------------------------------------------------------------------

class CalculateRequest(BaseModel):
    racks: Optional[float] = None
    gross_mw: Optional[float] = None
    hall_sqft: Optional[float] = None
    building_sqft: Optional[float] = None
    it_mw: Optional[float] = None
    load_factor: float = 0.65
    pue: float = 1.50
    hours: float = 8760.0
    months_active: float = 12.0
    elec_mode: str = "conventional"
    city_hub: str = "Mumbai"
    cooling_mode: str = "open_cooling_tower"
    coc: float = 4.5
    ro_rated_kld: float = 0.0
    ro_operating_factor: float = 0.0
    stp_reuse_ml_yr: float = 0.0
    zld_enabled: bool = False
    domestic_ml_yr: float = 3.65
    grid_wcf_cons_l_per_kwh: float = 1.25
    grid_wcf_withdraw_l_per_kwh: float = 2.40
    td_loss_pct: float = 15.0
    renewable_share_pct: float = 0.0
    ef_choice: str = "weighted_avg"
    state_ut: str = "Maharashtra"
    district_extractable_mcm: Optional[float] = None
    district_existing_mcm: Optional[float] = None
    gw_share_pct: float = 0.0
    planned_it_mw: float = 0.0
    electricity_supply_mode: str = "grid_only_assumed"
    purchased_grid_mwh: Optional[float] = None
    on_site_renewable_mwh: Optional[float] = None
    on_site_generator_mwh: Optional[float] = None


class ModelCompareRequest(BaseModel):
    city_hub: str = "Navi Mumbai"
    arch_key: str = "adiabatic_air_chiller"
    it_mw: float = 20.0
    load_frac: float = 0.65


@router.get("/aecpi/models", dependencies=[Depends(_allow_params())])
def get_aecpi_models():
    wcat = aec.get_hub_weather_catalog()
    return {
        "models": MODEL_REGISTRY_PUBLIC(),
        "research_only_modules": aec.RESEARCH_ONLY_MODULES,
        "cea_v22_factors": aec.CEA_V22_FACTORS,
        "scenario_config_v22f": acc22f.SCENARIO_CONFIG_V22F,
        "weather_catalog": wcat,
        "climate_hubs": wcat["all_hubs"],
        "cooling_architectures": [
            {"key": k, "name": v.name} for k, v in aec.FROZEN_ARCHITECTURES.items()
        ],
    }


@router.get("/literature-coefficients", dependencies=[Depends(_allow_params())])
def get_v8_literature_coefficients():
    """Part C4: Expose V8 scientific literature coefficients (LIT-01..LIT-09) read-only."""
    conn = _open_ro(DEFAULT_V8_DB, EXPECTED_V8_DB_SHA256)
    try:
        rows = _safe_query(conn, "SELECT * FROM v8_scientific_literature_coefficients ORDER BY lit_id ASC")
        return {"count": len(rows), "coefficients": rows, "source_table": "v8_scientific_literature_coefficients"}
    finally:
        conn.close()


@router.get("/aecpi/reconciliation", dependencies=[Depends(_allow_params())])
def get_capacity_reconciliation():
    conn = _open_ro(DEFAULT_V8_DB, EXPECTED_V8_DB_SHA256)
    rconn = _open_ro(RECOVERY_DB) if RECOVERY_DB.exists() else None
    try:
        rec = aec.reconcile_capacity_dataset(conn, rconn)
        return {
            "summary": rec["summary"],
            "quarantined_records": rec["quarantined_records"],
            "recovery_v1_deltas": rec["recovery_v1_deltas"],
            "actual_production_eligibility": None,
        }
    finally:
        conn.close()
        if rconn is not None:
            rconn.close()


@router.get("/aecpi/sensitivity", dependencies=[Depends(_allow_params("it_mw", "n_samples"))])
def get_sensitivity_analysis(it_mw: float = Query(20.0, ge=0.5, le=1000.0), n_samples: int = Query(1000, ge=200, le=3000)):
    try:
        return aec.run_sensitivity_and_voi(c_mw=it_mw, n_samples=n_samples)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def MODEL_REGISTRY_PUBLIC() -> List[Dict[str, Any]]:
    return aec.MODEL_REGISTRY


@router.post("/aecpi/calculate")
def calculate_all_models(req: CalculateRequest):
    try:
        if req.it_mw is not None and req.it_mw < 0:
            raise HTTPException(status_code=400, detail="IT capacity (MW) cannot be negative.")
        m1 = aec.run_m1_capacity(req.racks, req.gross_mw, req.hall_sqft, req.building_sqft)

        # Part B4: Propagate FULL M1 capacity interval (low, mid, high) — never collapse to low_mw silently!
        it_mw_eff = req.it_mw
        cap_interval_propagation = None
        if (it_mw_eff is None or it_mw_eff <= 0) and m1.get("result"):
            m1r = m1["result"]
            it_mw_eff = m1r["mid_mw"]
            is_island = req.state_ut in acc22f.ISLAND_JURISDICTIONS
            ef = None if is_island else acc22f.CEA_V22_FACTORS.get(req.ef_choice, acc22f.CEA_V22_FACTORS["weighted_avg"])
            cap_interval_propagation = acc22f.propagate_capacity_interval(
                m1r["low_mw"], m1r["mid_mw"], m1r["high_mw"],
                load_factor=req.load_factor, pue=req.pue, ef_tco2_per_mwh=ef, hours=req.hours,
            )

        # Phase 24: Safe guard when load_factor > 0.95 because protected V1.6 compare_m2_electricity_models
        # requires lam_hi <= 1.0 (while preserving exact conventional calculation at requested load_factor!).
        lf_for_engine = min(0.95, max(0.05, req.load_factor)) if req.load_factor > 0 else req.load_factor
        m2 = aec.run_m2_electricity(
            it_mw=it_mw_eff,
            load_factor=lf_for_engine,
            pue=req.pue,
            hours=req.hours,
            mode=req.elec_mode,
            months_active=req.months_active,
        )
        if req.load_factor > 0.95 and it_mw_eff and it_mw_eff > 0 and m2.get("result"):
            eff_h = float(m2["result"].get("effective_hours") or req.hours)
            exact_it = it_mw_eff * req.load_factor * eff_h
            exact_fac = exact_it * (float(m2["result"].get("effective_pue") or req.pue))
            if req.elec_mode == "conventional":
                exact_fac = exact_it * req.pue
            m2["result"]["it_energy_mwh"] = round(exact_it, 2)
            m2["result"]["facility_electricity_mwh"] = round(exact_fac, 2)
            m2["result"]["requested_load_factor"] = req.load_factor
            m2["result"]["envelope_load_clamped_to"] = lf_for_engine
            m2["envelope_note"] = (
                f"Point calculation uses exact requested load factor ({req.load_factor:.2f}); "
                f"V1.6 comparison envelope clamped center to {lf_for_engine:.2f} so upper bound stays <= 1.0."
            )
        m3 = aec.run_m3_pue_climate(city_hub=req.city_hub, load_factor=max(0.05, req.load_factor))

        # Part B3: Missing-input propagation — NEVER substitute 0.0 when M2 lacks inputs!
        m2_res = m2.get("result")
        annual_it_mwh: Optional[float] = m2_res["it_energy_mwh"] if (m2_res and m2_res.get("it_energy_mwh") is not None) else None
        facility_mwh: Optional[float] = m2_res["facility_electricity_mwh"] if (m2_res and m2_res.get("facility_electricity_mwh") is not None) else None
        is_hyp_zero_it = annual_it_mwh == 0.0 and req.load_factor == 0.0

        if annual_it_mwh is not None and annual_it_mwh > 0:
            m4 = aec.run_m4_water_scenario(
                annual_it_mwh=annual_it_mwh,
                pue=(m2_res.get("effective_pue") or req.pue) if m2_res else req.pue,
                cooling_mode=req.cooling_mode,
                coc=req.coc,
                ro_rated_kld=req.ro_rated_kld,
                ro_operating_factor=req.ro_operating_factor,
                stp_reuse_ml_yr=req.stp_reuse_ml_yr,
                zld_enabled=req.zld_enabled,
                domestic_ml_yr=req.domestic_ml_yr,
                city_hub=req.city_hub,
            )
            # Part B7: Separate withdrawal vs consumption + physical consistency checks
            m4r = m4.get("result") or {}
            m4_withdrawal_ml: Optional[float] = m4r.get("w_fresh_withdrawal_ml")
            m4_consumption_ml: Optional[float] = m4r.get("total_consumption_ml_yr")
            m4_warnings = acc22f.validate_water_boundaries(
                withdrawal_ml_yr=m4_withdrawal_ml,
                consumption_ml_yr=m4_consumption_ml,
                discharge_ml_yr=m4r.get("w_discharge_ml"),
                internal_recycled_ml_yr=m4r.get("w_internal_recycled_ml"),
            )
            if m4_warnings:
                m4["boundary_warnings"] = m4_warnings
        else:
            m4 = {
                "model_id": "M4",
                "classification": "INSUFFICIENT_DATA",
                "value_state": "HYPOTHETICAL_ZERO" if is_hyp_zero_it else "MISSING_VALUE",
                "message": "Insufficient input data: annual IT electricity (M2) is unavailable, so water cannot be calculated.",
                "result": None,
            }
            m4_withdrawal_ml = None

        # Part B1 + Phase 22G Req #5: Explicit electricity supply boundaries (grid vs on-site RE/DG vs PPA/REC)
        supply = acc22f.resolve_electricity_supply_boundaries(
            total_facility_electricity_mwh=facility_mwh,
            electricity_supply_mode=req.electricity_supply_mode,
            purchased_grid_mwh=req.purchased_grid_mwh,
            on_site_renewable_mwh=req.on_site_renewable_mwh,
            on_site_generator_mwh=req.on_site_generator_mwh,
            contractual_re_share_pct=req.renewable_share_pct,
        )
        grid_mwh_for_accounting: Optional[float] = supply["purchased_grid_electricity_mwh"]

        # Phase 22G Req #4: Propagate FULL M1 capacity bounds through electricity, water, indirect water, carbon & GW
        if m1.get("result") and (req.it_mw is None or req.it_mw <= 0):
            m1r = m1["result"]
            is_island_p = req.state_ut in acc22f.ISLAND_JURISDICTIONS
            ef_p = None if is_island_p else acc22f.CEA_V22_FACTORS.get(req.ef_choice, acc22f.CEA_V22_FACTORS["weighted_avg"])
            _d_wue_c = None
            _d_wue_w = None
            if m4.get("result") and annual_it_mwh and annual_it_mwh > 0:
                _mr = m4["result"]
                if _mr.get("total_consumption_ml_yr") is not None:
                    _d_wue_c = float(_mr["total_consumption_ml_yr"]) * 1000.0 / annual_it_mwh
                if _mr.get("w_fresh_withdrawal_ml") is not None:
                    _d_wue_w = float(_mr["w_fresh_withdrawal_ml"]) * 1000.0 / annual_it_mwh
            cap_interval_propagation = acc22f.propagate_capacity_interval(
                m1r["low_mw"], m1r["mid_mw"], m1r["high_mw"],
                load_factor=req.load_factor, pue=req.pue, ef_tco2_per_mwh=ef_p, hours=req.hours,
                direct_wue_cons_l_per_kwh=_d_wue_c, direct_wue_withdraw_l_per_kwh=_d_wue_w,
                grid_wcf_cons_l_per_kwh=req.grid_wcf_cons_l_per_kwh,
                grid_wcf_withdraw_l_per_kwh=req.grid_wcf_withdraw_l_per_kwh,
                td_loss_pct=req.td_loss_pct, gw_share_pct=req.gw_share_pct,
                district_extractable_mcm=req.district_extractable_mcm,
            )

        # Part B3 + B7 + 22G Req #5: M5 uses PURCHASED GRID electricity (same boundary as M6!); M7 uses WITHDRAWAL!
        if grid_mwh_for_accounting is not None and (grid_mwh_for_accounting > 0 or is_hyp_zero_it):
            rest_base = aec.run_m5_m6_m7_m8(
                facility_mwh=grid_mwh_for_accounting,
                grid_wcf_cons_l_per_kwh=req.grid_wcf_cons_l_per_kwh,
                grid_wcf_withdraw_l_per_kwh=req.grid_wcf_withdraw_l_per_kwh,
                td_loss_pct=req.td_loss_pct,
                renewable_share_pct=0.0,
                ef_choice=req.ef_choice,
                state_ut=req.state_ut,
                district_extractable_mcm=req.district_extractable_mcm,
                district_existing_mcm=req.district_existing_mcm,
                direct_water_ml_yr=m4_withdrawal_ml if m4_withdrawal_ml is not None else 0.0,
                gw_share_pct=req.gw_share_pct if m4_withdrawal_ml is not None else 0.0,
                planned_it_mw=0.0,
                planned_load=req.load_factor,
                planned_pue=req.pue,
            )
            m5 = rest_base["m5_indirect_water"]
            m5["electricity_boundary_used"] = supply["assumption_tag"]
            m5["purchased_grid_electricity_mwh"] = grid_mwh_for_accounting
            m7 = rest_base["m7_groundwater"]
            if m4_withdrawal_ml is None and m7.get("classification") == "REGIONAL_CONTEXT":
                m7["hypothetical_gw_demand_mcm_yr"] = None
                m7["additional_pct_of_extractable"] = None
                m7["note"] = "Regional groundwater context only — facility water withdrawal (M4) is unavailable."
            else:
                m7["boundary_used"] = "external_freshwater_withdrawal_ml_yr"
        else:
            m5 = {
                "model_id": "M5",
                "classification": "INSUFFICIENT_DATA",
                "value_state": "MISSING_VALUE",
                "message": "Insufficient input data: purchased grid electricity is unavailable, so indirect grid water cannot be calculated.",
            }
            m7 = aec.run_m5_m6_m7_m8(
                facility_mwh=0.0,
                state_ut=req.state_ut,
                district_extractable_mcm=req.district_extractable_mcm,
                district_existing_mcm=req.district_existing_mcm,
                direct_water_ml_yr=0.0,
                gw_share_pct=0.0,
                planned_it_mw=0.0,
            )["m7_groundwater"]
            m7["hypothetical_gw_demand_mcm_yr"] = None
            m7["additional_pct_of_extractable"] = None

        # Part B1 + 22G Req #5: M6 location-based Scope 2 uses PURCHASED GRID electricity only!
        m6 = acc22f.compute_m6_carbon_v22f(
            purchased_grid_electricity_mwh=grid_mwh_for_accounting,
            total_facility_electricity_mwh=supply["total_facility_electricity_mwh"],
            on_site_renewable_mwh=supply["on_site_renewable_mwh"],
            on_site_generator_mwh=supply["on_site_generator_mwh"],
            contractual_re_share_pct=req.renewable_share_pct,
            ef_choice=req.ef_choice,
            state_ut=req.state_ut,
            is_hypothetical_zero_grid=is_hyp_zero_it,
        )
        m6["supply_boundary_assumption"] = supply["assumption_tag"]

        # Part B6: Versioned M8 separating full-build vs 35%-85% realization scenarios
        m8 = acc22f.compute_m8_future_demand_v22f(
            planned_it_mw=req.planned_it_mw if (req.planned_it_mw and req.planned_it_mw > 0) else None,
            planned_load=req.load_factor if req.load_factor > 0 else acc22f.SCENARIO_CONFIG_V22F["blind_load_factor_default"],
            planned_pue=req.pue,
            state_ut=req.state_ut,
        )

        return {
            "classification": "USER_SCENARIO",
            "accounting_adapter_version": acc22f.SCENARIO_CONFIG_V22F["version"],
            "scenario_config": acc22f.SCENARIO_CONFIG_V22F,
            "electricity_supply_boundaries": supply,
            "capacity_uncertainty_propagation": cap_interval_propagation,
            "note": "Temporary user-selected scenario — NOT stored in the research database and NOT a reported facility measurement.",
            "m1_capacity": m1,
            "m2_electricity": m2,
            "m3_pue": m3,
            "m4_water": m4,
            "m5_indirect_water": m5,
            "m6_carbon": m6,
            "m7_groundwater": m7,
            "m8_future_demand": m8,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/aecpi/compare-models")
def compare_aecpi_models(req: ModelCompareRequest):
    try:
        return aec.run_v1_8_model_comparison(req.city_hub, req.arch_key, req.it_mw, req.load_frac)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------------------------------------------------------------------------
# 5. Actual vs. Calculated Validation Evidence Endpoint
# ---------------------------------------------------------------------------

@router.get("/validation/actual-vs-calculated", dependencies=[Depends(_allow_params())])
def get_actual_vs_calculated():
    purged_holdout: List[Dict[str, Any]] = []
    aws_india: List[Dict[str, Any]] = []
    ovh_pue: Dict[str, Any] = {}
    if PRIMARY_XLSX.exists():
        wb = openpyxl.load_workbook(PRIMARY_XLSX, data_only=True)
        if "NREL_Audit_and_Purged_Holdout" in wb.sheetnames:
            ws = wb["NREL_Audit_and_Purged_Holdout"]
            hdr = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
            for r in range(2, ws.max_row + 1):
                vals = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
                if vals[0]:
                    purged_holdout.append(dict(zip(hdr, vals)))
        if "AWS_India_Frozen_Validation" in wb.sheetnames:
            ws = wb["AWS_India_Frozen_Validation"]
            hdr = [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]
            for r in range(2, ws.max_row + 1):
                vals = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
                if vals[0]:
                    aws_india.append(dict(zip(hdr, vals)))
        if "OVH_Untouched_PUE" in wb.sheetnames:
            ws = wb["OVH_Untouched_PUE"]
            for r in range(2, ws.max_row + 1):
                k, v = ws.cell(r, 1).value, ws.cell(r, 2).value
                if k:
                    ovh_pue[str(k)] = v

    holdout_points: List[Dict[str, Any]] = []
    if ESTIMATES_DB.exists():
        econn = _open_ro(ESTIMATES_DB)
        try:
            # Exclude NREL ESIF from untouched V1.8 holdout metrics!
            holdout_points = [
                r for r in _safe_query(econn, "SELECT * FROM untouched_holdout_predictions")
                if "NREL" not in (r.get("site_id") or "").upper()
            ]
        finally:
            econn.close()

    conn = _open_ro(DEFAULT_V8_DB, EXPECTED_V8_DB_SHA256)
    try:
        intl_count = conn.execute("SELECT COUNT(*) FROM v8_international_validation_dataset").fetchone()[0]
        audit_corrections = _safe_query(conn, "SELECT * FROM v8_claude_audit_verification ORDER BY audit_id ASC")
        indian_measured = _safe_query(conn, "SELECT * FROM v8_indian_measured_resource_register ORDER BY record_id ASC")
    finally:
        conn.close()

    return {
        "purged_holdout_summary": purged_holdout,
        "purged_holdout_points": holdout_points,
        "aws_india_validation": aws_india,
        "ovh_pue_metrics": ovh_pue,
        "international_validation_count": intl_count,
        "audit_corrections": audit_corrections,
        "indian_measured_register": indian_measured,
        "forensic_evidence_resolution": aec.FORENSIC_EVIDENCE_RESOLUTION,
        "disclaimers": [
            "NREL ESIF was purged from untouched V1.8 holdout metrics because it appeared in earlier research.",
            "AWS zero cooling water agreement (0 vs 0 L/kWh) is classified as a boundary-consistency check, not percentage-error accuracy.",
            "Dynamic V1.8 cooling models did NOT beat the simple fixed 0.35 L/kWh baseline on the purged OVHcloud holdout.",
            "We do NOT claim 97.73% accuracy for Indian data centers. International validation is NOT proof of Indian accuracy.",
            "Yotta campus observations are approximate diagnostic evidence only; CtrlS fleet totals are not individual facility validation.",
        ],
    }
