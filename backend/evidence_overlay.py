"""
Phase 21 Final — Centralized Published Community Evidence Overlay Resolver

Single read-only source of truth for applying explicitly PUBLISHED community
corrections/additions from community_contributions_v1.db on top of the untouched
authoritative India_Data_Center_Map_v8.db.

Rules:
- Only rows with approval_status = 'published' are active.
- 'approved' (unpublished), 'superseded', and 'rolled_back' rows are NEVER applied.
- Original V8 DB values are ALWAYS preserved alongside overlay metadata.
- Rolling back a published row automatically restores original V8 values everywhere.
- New facility suggestions NEVER expose sensitive coordinates or auto-create public pins.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONTRIB_DB = BASE_DIR / "data" / "contributions" / "community_contributions_v1.db"


def _contrib_db_path() -> Path:
    custom = os.getenv("CONTRIBUTIONS_DB_PATH", "").strip()
    return Path(custom) if custom else DEFAULT_CONTRIB_DB


def _safe_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        f = float(str(val).replace(",", "").strip())
        return f if f == f else None
    except (ValueError, TypeError):
        return None


def _valid_india_coords(lat: Any, lon: Any) -> bool:
    fla = _safe_float(lat)
    flo = _safe_float(lon)
    if fla is None or flo is None:
        return False
    return 5.0 <= fla <= 38.0 and 67.0 <= flo <= 98.0


def _parse_metadata(raw: Any) -> Dict[str, Any]:
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        d = json.loads(str(raw))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def get_all_published_overlays() -> List[Dict[str, Any]]:
    p = _contrib_db_path()
    if not p.exists():
        return []
    conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='approved_research_overlay'"
        ).fetchone()
        if not tbl:
            return []
        cols = {r[1] for r in conn.execute("PRAGMA table_info(approved_research_overlay)").fetchall()}
        meta_sel = "metadata_json" if "metadata_json" in cols else "NULL AS metadata_json"
        rows = conn.execute(
            f"""
            SELECT id, reference_code, canonical_entity_id, facility_name, parameter_key,
                   original_value, original_source, new_value, new_unit,
                   new_source_url, new_source_label, reporting_period, measurement_boundary,
                   change_type, conflict_flag, published_at, {meta_sel}
            FROM approved_research_overlay
            WHERE approval_status = 'published'
            ORDER BY published_at DESC, id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def get_overlay_status_map(overlay_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """Lookup current approval_status/published_at/rolled_back_at for a list of overlay IDs."""
    ids = [int(i) for i in overlay_ids if i]
    if not ids:
        return {}
    p = _contrib_db_path()
    if not p.exists():
        return {}
    conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='approved_research_overlay'"
        ).fetchone()
        if not tbl:
            return {}
        ph = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"SELECT id, reference_code, canonical_entity_id, approval_status, approved_at, published_at, rolled_back_at, rollback_reason FROM approved_research_overlay WHERE id IN ({ph})",
            tuple(ids),
        ).fetchall()
        return {int(r["id"]): dict(r) for r in rows}
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def get_published_by_entity() -> Dict[str, List[Dict[str, Any]]]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for row in get_all_published_overlays():
        cid = row.get("canonical_entity_id")
        if cid:
            grouped.setdefault(cid, []).append(row)
    return grouped


def get_published_for_facility(canonical_entity_id: str) -> List[Dict[str, Any]]:
    if not canonical_entity_id:
        return []
    return get_published_by_entity().get(canonical_entity_id.strip(), [])


def _map_status_to_lifecycle(status_raw: str) -> str:
    s = (status_raw or "").strip().lower()
    if any(k in s for k in ("operat", "live", "commission", "active")):
        return "Commercial_Operating_Physical"
    if any(k in s for k in ("under_construction", "under construction", "construction", "broke ground", "building")):
        return "Verified_Construction_Pipeline"
    return "Pre_Construction_or_Uncommitted_Proposal"


def get_published_new_facilities() -> List[Dict[str, Any]]:
    """Return normalized dicts for all explicitly PUBLISHED new-facility overlay rows
    from BOTH n8n automation ('new_facility') and community submissions
    ('facility_suggested_approved')."""
    out: List[Dict[str, Any]] = []
    seen_ids = set()
    for row in get_all_published_overlays():
        if row.get("change_type") not in ("new_facility", "facility_suggested_approved") or row.get("conflict_flag"):
            continue
        cid = (row.get("canonical_entity_id") or "").strip()
        if not cid or cid in seen_ids:
            continue
        seen_ids.add(cid)
        meta = _parse_metadata(row.get("metadata_json"))
        # Strict public location authorization (Part D6): require explicit flag + provenance + valid India bounds
        has_provenance = bool((meta.get("location_basis") or row.get("new_source_url") or "").strip())
        pub_loc_ok = bool(meta.get("public_location_eligible")) and has_provenance and _valid_india_coords(meta.get("display_lat"), meta.get("display_lon"))
        lat = _safe_float(meta.get("display_lat")) if pub_loc_ok else None
        lon = _safe_float(meta.get("display_lon")) if pub_loc_ok else None
        op_status = meta.get("operational_status") or row.get("new_value") or "announced"
        lifecycle = meta.get("national_lifecycle") or _map_status_to_lifecycle(op_status)
        out.append({
            "overlay_id": row["id"],
            "reference_code": row.get("reference_code"),
            "canonical_entity_id": cid,
            "entity_name": meta.get("facility_name") or row.get("facility_name") or cid,
            "operator_label": meta.get("operator") or "Unknown operator",
            "parent_company": meta.get("parent_company"),
            "state_ut": meta.get("state_ut") or "India",
            "district": meta.get("district") or meta.get("city") or None,
            "city": meta.get("city") or meta.get("district") or None,
            "operational_status_label": op_status,
            "national_lifecycle": lifecycle,
            "national_proposed_operating": 1 if lifecycle == "Commercial_Operating_Physical" else 0,
            "operational_it_mw": _safe_float(meta.get("operational_capacity_mw")),
            "planned_or_uc_mw": _safe_float(meta.get("planned_capacity_mw")),
            "public_marker": 1 if pub_loc_ok else 0,
            "display_lat": lat,
            "display_lon": lon,
            "precision_class": meta.get("precision_class") or ("Public_Authorized_Pin" if pub_loc_ok else "None"),
            "location_basis": meta.get("location_basis") or ("Verified authorized public location" if pub_loc_ok else "Inventory-only (no authorized public pin)"),
            "source_url": meta.get("source_url") or row.get("new_source_url"),
            "source_title": meta.get("source_title") or row.get("new_source_label") or "Published research source",
            "supporting_passage": meta.get("supporting_passage"),
            "reporting_period": row.get("reporting_period"),
            "measurement_boundary": row.get("measurement_boundary") or "published_overlay",
            "published_at": row.get("published_at"),
            "raw_overlay": row,
        })
    return out


def get_published_new_facility_by_id(entity_id: str) -> Optional[Dict[str, Any]]:
    eid = (entity_id or "").strip().lower()
    if not eid:
        return None
    for nf in get_published_new_facilities():
        if nf["canonical_entity_id"].lower() == eid or (nf.get("reference_code") or "").lower() == eid:
            return nf
    return None


def build_synthetic_entity_dict(nf: Dict[str, Any], jurisdiction_id: Optional[str] = None, iso_code: Optional[str] = None) -> Dict[str, Any]:
    cid = nf["canonical_entity_id"]
    op_mw = nf.get("operational_it_mw")
    pub_m = int(nf.get("public_marker") or 0)
    lat = nf.get("display_lat") if pub_m == 1 else None
    lon = nf.get("display_lon") if pub_m == 1 else None
    coord_key = f"{round(float(lat), 5)},{round(float(lon), 5)}" if (lat is not None and lon is not None) else None
    is_op = int(nf.get("national_proposed_operating") or 0)
    return {
        "canonical_entity_id": cid,
        "historical_facility_id": nf.get("reference_code") or cid,
        "jurisdiction_id": jurisdiction_id,
        "state_ut": nf.get("state_ut"),
        "iso_code": iso_code,
        "district_key": None,
        "district": nf.get("district"),
        "entity_name": nf.get("entity_name"),
        "operator_label": nf.get("operator_label"),
        "national_lifecycle": nf.get("national_lifecycle"),
        "national_proposed_operating": is_op,
        "academic_subset": 0,
        "public_marker": pub_m,
        "map_layer": "public_research_verified" if pub_m == 1 else "inventory_only",
        "precision_class": nf.get("precision_class") or ("Public_Authorized_Pin" if pub_m == 1 else "None"),
        "display_lat": lat,
        "display_lon": lon,
        "location_basis": nf.get("location_basis"),
        "web_place": nf.get("city") or nf.get("district"),
        "web_url": nf.get("source_url"),
        "approximate_location_flag": 1 if pub_m == 1 else 0,
        "exact_distance_eligible": 0,
        "verification_confidence": "ADMIN_PUBLISHED_OVERLAY",
        "applicability_class": "OPERATING_COMMERCIAL_PHYSICAL_DC" if is_op == 1 else "PIPELINE_OR_ANNOUNCED_DC",
        "is_sensitive_withheld": 0,
        "raw_v8_operational_it_mw": None,
        "operational_it_mw": op_mw,
        "reconciliation_status": "PUBLISHED_OVERLAY_NEW_FACILITY",
        "planned_or_uc_mw": nf.get("planned_or_uc_mw"),
        "rack_count": None,
        "floor_area_sqft": None,
        "gross_electrical_mw": None,
        "m1_m2_eligibility": "ELIGIBLE_FROM_PUBLISHED_IT_MW" if (op_mw and op_mw > 0) else "INSUFFICIENT",
        "model_eligibility": {
            "M1_capacity": bool(op_mw and op_mw > 0),
            "M2_electricity": bool(op_mw and op_mw > 0),
        },
        "estimate_status": "ESTIMATABLE" if (op_mw and op_mw > 0) else "INSUFFICIENT",
        "nearby_within_250km": 0,
        "nearby_eligible": pub_m == 1,
        "pin_category": "operating_commercial" if (pub_m == 1 and is_op == 1) else ("pipeline_project" if pub_m == 1 else "inventory_only"),
        "coord_group_key": coord_key,
        "overlap_count": 1 if coord_key else 0,
        "actual_production_eligibility": None,
        "has_community_update": True,
        "is_published_new_facility": True,
        "published_community_updates": [nf["raw_overlay"]],
    }


def build_synthetic_facility_detail(nf: Dict[str, Any]) -> Dict[str, Any]:
    cid = nf["canonical_entity_id"]
    pub_m = int(nf.get("public_marker") or 0)
    op_mw = nf.get("operational_it_mw")
    pl_mw = nf.get("planned_or_uc_mw")
    src_url = nf.get("source_url")
    src_lbl = nf.get("source_title") or "Published research source"
    period = nf.get("reporting_period") or "Current"
    params = [
        {
            "parameter_id": "G01_DC_NAME",
            "parameter_name": "Data Center Name",
            "facility_group": "1. About",
            "parent_domain_id": "P01_FACILITY_IDENTITY",
            "value_text": nf.get("entity_name"),
            "unit": "identity_record",
            "value_type": "PUBLISHED_OVERLAY",
            "observation_level": "FACILITY",
            "availability_status": "COMMUNITY_PUBLISHED",
            "reporting_period": period,
            "source_name": src_lbl,
            "source_url": src_url,
            "verification_status": "ADMIN_PUBLISHED_OVERLAY",
            "missing_reason": None,
        },
        {
            "parameter_id": "G02_OPERATOR",
            "parameter_name": "Operator",
            "facility_group": "1. About",
            "parent_domain_id": "P01_FACILITY_IDENTITY",
            "value_text": nf.get("operator_label"),
            "unit": "identity_record",
            "value_type": "PUBLISHED_OVERLAY",
            "observation_level": "FACILITY",
            "availability_status": "COMMUNITY_PUBLISHED",
            "reporting_period": period,
            "source_name": src_lbl,
            "source_url": src_url,
            "verification_status": "ADMIN_PUBLISHED_OVERLAY",
            "missing_reason": None,
        },
    ]
    if op_mw and op_mw > 0:
        params.append({
            "parameter_id": "G07_OPERATIONAL_IT_MW",
            "parameter_name": "Operational IT Capacity (MW)",
            "facility_group": "2. Infrastructure",
            "parent_domain_id": "P02_CAPACITY",
            "value_text": f"{op_mw} MW",
            "unit": "MW",
            "value_type": "PUBLISHED_OVERLAY",
            "observation_level": "FACILITY",
            "availability_status": "COMMUNITY_PUBLISHED",
            "reporting_period": period,
            "source_name": src_lbl,
            "source_url": src_url,
            "verification_status": "ADMIN_PUBLISHED_OVERLAY",
            "missing_reason": None,
        })
    if pl_mw and pl_mw > 0:
        params.append({
            "parameter_id": "G09_PLANNED_IT_MW",
            "parameter_name": "Planned / Under-Construction Capacity (MW)",
            "facility_group": "2. Infrastructure",
            "parent_domain_id": "P02_CAPACITY",
            "value_text": f"{pl_mw} MW",
            "unit": "MW",
            "value_type": "PUBLISHED_OVERLAY",
            "observation_level": "FACILITY",
            "availability_status": "COMMUNITY_PUBLISHED",
            "reporting_period": period,
            "source_name": src_lbl,
            "source_url": src_url,
            "verification_status": "ADMIN_PUBLISHED_OVERLAY",
            "missing_reason": None,
        })
    overview = {
        "entity_name": nf.get("entity_name"),
        "historical_facility_id": nf.get("reference_code") or cid,
        "canonical_entity_id": cid,
        "operator": nf.get("operator_label"),
        "parent_company": nf.get("parent_company"),
        "ownership_structure": None,
        "facility_type": "Commercial_DC",
        "operational_status": nf.get("national_lifecycle"),
        "applicability_class": "OPERATING_COMMERCIAL_PHYSICAL_DC" if nf.get("national_proposed_operating") == 1 else "PIPELINE_OR_ANNOUNCED_DC",
        "is_sensitive_withheld": 0,
        "commissioning_year": None,
        "evidence_grade": "ADMIN_PUBLISHED_OVERLAY",
        "state_ut": nf.get("state_ut"),
        "jurisdiction_id": None,
        "district": nf.get("district"),
        "city": nf.get("city"),
        "display_lat": nf.get("display_lat") if pub_m == 1 else None,
        "display_lon": nf.get("display_lon") if pub_m == 1 else None,
        "coordinate_precision": nf.get("precision_class"),
        "exact_distance_eligible": 0,
        "verification_confidence": "ADMIN_PUBLISHED_OVERLAY",
        "public_marker": pub_m,
        "pin_category": "operating_commercial" if (pub_m == 1 and nf.get("national_proposed_operating") == 1) else ("pipeline_project" if pub_m == 1 else "inventory_only"),
        "is_published_new_facility": True,
    }
    return {
        "actual_production_eligibility": None,
        "is_published_new_facility": True,
        "published_community_updates": [nf["raw_overlay"]],
        "identity": overview,
        "applicability_audit": {"applicability_class": overview["applicability_class"], "is_sensitive_withheld": 0},
        "capacity_reconciled_v8": {"canonical_entity_id": cid, "operational_it_mw": op_mw, "planned_or_uc_mw": pl_mw},
        "reconciled_capacity_audit": {"reconciled_operational_it_mw": op_mw, "reconcilation_status": "PUBLISHED_OVERLAY_NEW_FACILITY"},
        "recovery_v1_overlay": {"cooling": [], "capacity": None, "electricity": [], "water": [], "pue_wue": []},
        "aecpi_assessment": {
            "eligible": bool(op_mw and op_mw > 0),
            "note": "Published new facility from administrator-approved research overlay (stored separately from the immutable V8 base database).",
        },
        "geographic_context": {},
        "cgwb_2025_district": [],
        "parameter_matrix": params,
        "nearby_summary": None,
        "overview": overview,
        "infrastructure": {
            "v3_parameters": [p for p in params if p["facility_group"].startswith("2.")],
            "frozen_it_load_mw": op_mw,
            "typed_capacity_observations": [],
            "hardware_gpu_tpu_racks": [],
            "atomic_hardware_observations": [],
            "cooling_and_water_sources": [],
        },
        "electricity_and_carbon": {"v3_parameters": [], "facility_electricity_observations": [], "facility_pue_and_carbon": [], "facility_renewable_disclosures": [], "state_electricity_tariffs": []},
        "water_and_environment": {"v3_parameters": [], "facility_water_observations": [], "cgwb_district_year_observations": [], "cgwb_statewide_year_observations": [], "imd_climate_observations": [], "environmental_regulations": []},
        "financial_and_corporate": {"v3_parameters": [], "canonical_company": None, "corporate_ownership": None, "company_financial_performance": [], "company_capex_opex_utility": [], "company_debt_summary": [], "state_policies_and_incentives": []},
        "sources_and_verification": {
            "v3_parameters": [],
            "v7_web_sources": [],
            "v6_web_sources": [],
            "map_web_sources_v2": [],
            "primary_web_url": src_url,
            "area_url": None,
            "source_url": src_url,
            "source_workbook_metadata": None,
            "sheet": "approved_research_overlay",
            "source_row": nf.get("overlay_id"),
            "verification_confidence": "ADMIN_PUBLISHED_OVERLAY",
            "location_evidence_summary": nf.get("location_basis"),
            "conflicting_evidence": None,
            "coordinate_precision": nf.get("precision_class"),
        },
    }


def apply_overlay_to_entity_summary(entity: Dict[str, Any], updates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Non-destructively overlay published community updates onto a facility summary dict
    (used by bootstrap, inventory, nearby, and compare). Preserves original fields
    under `original_*` when overridden, and flags `has_community_update = True`.
    """
    if not updates:
        return entity
    out = dict(entity)
    out["has_community_update"] = True
    out["published_community_updates"] = updates
    seen_params = set()
    for u in updates:
        pk = u.get("parameter_key")
        if not pk or pk in seen_params or u.get("conflict_flag"):
            continue
        seen_params.add(pk)
        nv = u.get("new_value")
        if pk in ("it_capacity_mw", "operational_it_mw"):
            fval = _safe_float(nv)
            if fval is not None:
                out.setdefault("original_operational_it_mw", out.get("operational_it_mw"))
                out["operational_it_mw"] = fval
        elif pk == "planned_capacity_mw":
            fval = _safe_float(nv)
            if fval is not None:
                out.setdefault("original_planned_or_uc_mw", out.get("planned_or_uc_mw"))
                out["planned_or_uc_mw"] = fval
        elif pk == "operator" and nv:
            out.setdefault("original_operator_label", out.get("operator_label"))
            out["operator_label"] = nv
        elif pk == "facility_name" and nv:
            out.setdefault("original_entity_name", out.get("entity_name"))
            out["entity_name"] = nv
        elif pk == "operational_status" and nv:
            out.setdefault("original_national_lifecycle", out.get("national_lifecycle"))
            out["national_lifecycle"] = nv
        elif pk in ("cooling_technology", "cooling_type") and nv:
            out.setdefault("original_cooling_technology", out.get("cooling_technology"))
            out["cooling_technology"] = nv
        elif pk in ("pue", "wue", "water_source", "renewable_energy", "external_heat_rejection", "water_recycling") and nv:
            out[pk] = nv
            out.setdefault("overlay_parameters", {})[pk] = {
                "value": nv,
                "unit": u.get("new_unit"),
                "reporting_period": u.get("reporting_period"),
                "measurement_boundary": u.get("measurement_boundary"),
                "source_url": u.get("new_source_url"),
            }
    return out
