"""
Phase 23B-Impl — DHARA Satellite & Environmental Intelligence FastAPI Router
============================================================================
Key Phase 23B-Impl hardening:
  - 10-point observation-level scientific approval & publication gate
  - Rejecting an already-approved observation revokes approval (cannot publish stale item)
  - Preserves true data_origin, coordinates, dataset_id, source_url on publish
  - Private admin endpoint for actual processed CartoDEM raster statistics (never public under DS-08)
  - Public endpoint for actual ingested numerical NWDP observations (groundwater, reservoir MSL, rainfall, discharge)
  - Persistent WF-M, WF-N, WF-O, WF-P workflows recording history, audit findings & ₹0 compliance
"""

from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from . import automation_router as auto_r
from . import bhoonidhi_client as bh
from . import contributions_router as cr
from . import data_gov_client as dg
from . import environmental_quality as eq
from . import mosdac_client as mos
from . import nwdp_client as nwdp
from . import satellite_db as sat_db
from . import satellite_license_registry as lic
from . import satellite_processing as sp
from . import vedas_client as ved

router = APIRouter(prefix="/api/v1/satellite", tags=["Phase 23 Satellite & Environmental Intelligence"])


def _rows(cur: sqlite3.Cursor) -> List[Dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def _validate_observation_scientific_gate(st_row: Dict[str, Any]) -> tuple[bool, List[str]]:
    """
    Mandatory 10-point observation-level scientific gate enforced BEFORE approval AND publication.
    """
    failures: List[str] = []
    details = {}
    if st_row.get("details_json"):
        try:
            details = json.loads(st_row["details_json"])
        except Exception:
            details = {}

    if not (st_row.get("source_url") or "").strip().startswith("https://"):
        failures.append("Missing verified HTTPS source_url")
    unit = (st_row.get("unit") or "").strip()
    if not unit or "unknown" in unit.lower():
        failures.append("Missing or unresolved measurement unit")
    if not (st_row.get("observation_period") or "").strip():
        failures.append("Missing valid reporting period")
    if not (st_row.get("geographic_boundary") or "").strip():
        failures.append("Missing geographic boundary")
    if details.get("normalization_status") == "unresolved_convention":
        failures.append("Unresolved measurement sign/datum convention")
    if details.get("coord_flag") in ("suspected_coord_swap_uncorroborated", "suspected_coordinate_error"):
        failures.append("Uncorroborated suspected coordinate error (authoritative station metadata required)")
    if (st_row.get("quality_status") or "").lower() not in ("verified", "ok", "accepted"):
        failures.append(f"Quality status '{st_row.get('quality_status')}' not verified")
    if (st_row.get("scientific_classification") or "").lower() in ("conflicting_observation", "unsupported", "rejected", "incomplete_metadata"):
        failures.append(f"Classification '{st_row.get('scientific_classification')}' not publishable")
    nval = st_row.get("normalized_value")
    if nval is None or not isinstance(nval, (int, float)) or not math.isfinite(float(nval)):
        failures.append("Missing or non-finite normalized numerical value")
    data_origin = (details.get("data_origin") or "").strip()
    if not data_origin:
        failures.append("Missing scientific data_origin (cannot substitute provider_id)")
    if str(st_row.get("dataset_id") or "").upper() == "DS-04":
        ok_rl, rl_msg = lic.check_resource_permission(
            "DS-04",
            "public_display",
            resource_license_id=details.get("resource_license_id"),
            resource_license_evidence=(details.get("resource_license_evidence") or details.get("license_evidence")),
            package_id=details.get("package_id"),
            resource_id=details.get("resource_id"),
            source_url=st_row.get("source_url"),
        )
        if not ok_rl:
            failures.append(f"Resource-level licensing gate failed: {rl_msg}")
    return (len(failures) == 0, failures)


def _pub_row_resource_permitted(r: Dict[str, Any], action: str = "public_display") -> bool:
    qf = {}
    if r.get("quality_flags_json"):
        try:
            qf = json.loads(r["quality_flags_json"])
        except Exception:
            qf = {}
    ok, _ = lic.check_resource_permission(
        r.get("dataset_id", ""),
        action,
        resource_license_id=qf.get("resource_license_id"),
        resource_license_evidence=(qf.get("resource_license_evidence") or qf.get("license_evidence")),
        package_id=qf.get("package_id"),
        resource_id=qf.get("resource_id"),
        source_url=r.get("source_url"),
    )
    return ok


class ReviewActionIn(BaseModel):
    action: str = Field(..., pattern="^(approve|reject)$")
    reason: Optional[str] = Field(None, max_length=500)


class PublishActionIn(BaseModel):
    reason: Optional[str] = Field(None, max_length=500)


class SatelliteTriggerIn(BaseModel):
    hub: str = Field("Hyderabad", max_length=80)
    collection_id: str = Field("CartoSat-1_PAN_CartoDEM_30m", max_length=120)
    radius_km: float = Field(10.0, gt=0.0, le=50.0)


# -------------------- PUBLIC READ-ONLY ENDPOINTS --------------------

@router.get("/overview")
def public_satellite_overview():
    conn = sat_db.get_sat_conn()
    try:
        approved_public = [
            {
                "dataset_id": d["dataset_id"],
                "dataset_name": d["dataset_name"],
                "provider": d["provider"],
                "data_origin": d["data_origin"],
                "license": d["license"],
                "states": d["states"],
                "public_display": d["public_visualization_permission"],
                "export_permitted": d["export_permission"],
                "official_source": d["official_source"],
            }
            for d in lic.DATASET_PERMISSION_REGISTER
        ]
        cat_cnt = conn.execute("SELECT COUNT(*) FROM satellite_catalogue_items").fetchone()[0]
        raster_cnt = conn.execute("SELECT COUNT(*) FROM raster_processing_results").fetchone()[0]
        obs_pub_cnt = conn.execute("SELECT COUNT(*) FROM regional_environmental_observations WHERE publication_status='published'").fetchone()[0]
        staged_cnt = conn.execute("SELECT COUNT(*) FROM staged_observations").fetchone()[0]
        aqi_cnt = conn.execute("SELECT COUNT(*) FROM cpcb_aqi_cache").fetchone()[0]
        return {
            "project": "DHARA — Data-center Hub for Analytics, Research and Assessment",
            "free_only_policy": lic.is_free_only_enforced(),
            "permitted_additional_cost_inr": 0.0,
            "hubs_count": len(lic.PRIORITY_HUBS_12),
            "priority_hubs": [h["hub"] for h in lic.PRIORITY_HUBS_12],
            "datasets": approved_public,
            "catalogue_items_indexed": cat_cnt,
            "private_raster_metrics_computed": raster_cnt,
            "staged_observations_count": staged_cnt,
            "published_observations_count": obs_pub_cnt,
            "cpcb_cached_queries": aqi_cnt,
            "scientific_boundary_note": (
                "Catalogue counts are NOT terrain measurements. Satellite and station data provide "
                "REGIONAL ENVIRONMENTAL CONTEXT only — never facility-level metered IT load, electricity, water, PUE, or WUE."
            ),
        }
    finally:
        conn.close()


@router.get("/hubs")
def list_priority_hubs():
    hubs_out = []
    for h in lic.PRIORITY_HUBS_12:
        buf10 = sp.build_geodesic_buffer(h["lat"], h["lon"], 10.0)
        hubs_out.append({
            **h,
            "buffer_10km_area_sq_km": buf10["area_sq_km"],
            "imd_2024_license_note": "LOCAL_RESEARCH_ONLY (Pai et al., 2014, Mausam — raw NetCDF not publicly exported)",
            "imd_2024_mm": None,
        })
    return {"count": len(hubs_out), "hubs": hubs_out}


@router.get("/datasets/{dataset_id}/export")
def export_dataset_gated(dataset_id: str):
    ok, reason = lic.check_dataset_action_allowed(dataset_id, "export")
    if not ok:
        raise HTTPException(status_code=403, detail=reason)
    conn = sat_db.get_sat_conn()
    try:
        rows = _rows(conn.execute(
            "SELECT dataset_id, hub_name, parameter, normalized_value, unit, observation_period, data_origin, measurement_boundary, source_url, quality_flags_json FROM regional_environmental_observations WHERE dataset_id=? AND publication_status='published'",
            (dataset_id,),
        ))
        permitted = []
        for r in rows:
            if _pub_row_resource_permitted(r, "export"):
                r.pop("quality_flags_json", None)
                permitted.append(r)
        ds = lic.get_dataset_permission(dataset_id)
        return {
            "dataset_id": dataset_id,
            "license": ds["license"] if ds else "",
            "attribution": ds["supporting_evidence"] if ds else "",
            "count": len(permitted),
            "records": permitted,
        }
    finally:
        conn.close()


@router.get("/air-quality")
def public_cpcb_air_quality(
    city: Optional[str] = Query(None, max_length=60),
    limit: int = Query(30, ge=1, le=100),
):
    ok, reason = lic.check_dataset_action_allowed("DS-07", "public_display")
    if not ok:
        raise HTTPException(status_code=403, detail=reason)
    res = dg.fetch_cpcb_air_quality(city=city, limit=limit, use_cache=True)
    if not res.get("ok"):
        raise HTTPException(status_code=503, detail=res.get("error") or "CPCB feed temporarily unavailable")
    return res


@router.get("/water-portal/packages")
def public_nwdp_open_packages(
    q: str = Query("Ground Water Level", max_length=80),
    org: Optional[str] = Query(None, max_length=60),
    rows: int = Query(10, ge=1, le=30),
):
    ok, reason = lic.check_dataset_action_allowed("DS-04", "public_display")
    if not ok:
        raise HTTPException(status_code=403, detail=reason)
    res = nwdp.search_open_packages(q, org_filter=org, rows=rows)
    if not res.get("ok"):
        raise HTTPException(status_code=503, detail=res.get("error") or "NWDP portal temporarily unavailable")
    return res


@router.get("/water-portal/samples")
def public_nwdp_numerical_samples(
    parameter: Optional[str] = Query(None, max_length=60),
    limit: int = Query(60, ge=1, le=200),
):
    """
    Strictly public route: returns ONLY explicitly approved, PUBLISHED, and currently
    licensed DS-04 observations from `regional_environmental_observations`.
    NEVER queries `staged_observations` or `approved_observations`!
    """
    ok, reason = lic.check_dataset_action_allowed("DS-04", "public_display")
    if not ok:
        raise HTTPException(status_code=403, detail=reason)
    conn = sat_db.get_sat_conn()
    try:
        sql = """
            SELECT id, dataset_id, hub_name, state_ut AS state, district,
                   station_or_cell AS station, parameter, original_value_text AS proposed_value_text,
                   normalized_value, unit, observation_period, dataset_version,
                   measurement_boundary AS geographic_boundary, data_origin,
                   lat, lon, source_url, publication_status, quality_flags_json, retrieved_at
            FROM regional_environmental_observations
            WHERE dataset_id='DS-04' AND publication_status='published'
        """
        args: List[Any] = []
        if parameter:
            sql += " AND lower(parameter) LIKE lower(?)"
            args.append(f"%{parameter.strip()}%")
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        out = []
        for r in _rows(conn.execute(sql, args)):
            if _pub_row_resource_permitted(r, "public_display"):
                r.pop("quality_flags_json", None)
                out.append(r)
        return {
            "dataset_id": "DS-04",
            "license": "other-open (NWIC FAIR Open & Shared)",
            "data_tier": "published_public_observation",
            "count": len(out),
            "records": out,
            "note": (
                "Only explicitly approved and published observations appear here. "
                "Unpublished staged research records remain administrator-only."
                if not out else None
            ),
        }
    finally:
        conn.close()


@router.get("/admin/staged/samples")
def admin_staged_nwdp_samples(
    parameter: Optional[str] = Query(None, max_length=60),
    limit: int = Query(60, ge=1, le=200),
    _admin: str = Depends(cr._require_admin),
):
    """Administrator-only endpoint to inspect staged (unpublished) DS-04 numerical records."""
    conn = sat_db.get_sat_conn()
    try:
        sql = "SELECT id, hub_name, parameter, proposed_value_text, normalized_value, unit, observation_period, geographic_boundary, quality_status, review_status, scientific_classification, details_json FROM staged_observations WHERE dataset_id='DS-04'"
        args: List[Any] = []
        if parameter:
            sql += " AND lower(parameter) LIKE lower(?)"
            args.append(f"%{parameter.strip()}%")
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        return {"dataset_id": "DS-04", "scope": "admin_only_staged", "records": _rows(conn.execute(sql, args))}
    finally:
        conn.close()


@router.get("/vedas/availability")
def public_vedas_availability():
    """Public VAPI metadata summary (never exposes API keys or restricted numerical values)."""
    vs = ved.get_vedas_status()
    return {
        "sdk_version": vs["sdk_version"],
        "sdk_sha256": vs["sdk_sha256"],
        "service_status": vs["service_status"],
        "free_access_status": vs["free_access_status"],
        "credential_format_valid": vs["credential_format_valid"],
        "catalog_services_count": vs["catalog_services_count"],
        "note": vs["connectivity_note"],
    }


@router.get("/observations")
def public_published_observations(
    hub: Optional[str] = Query(None, max_length=60),
    parameter: Optional[str] = Query(None, max_length=80),
):
    conn = sat_db.get_sat_conn()
    try:
        sql = "SELECT dataset_id, hub_name, state_ut, district, station_or_cell, parameter, normalized_value, unit, observation_period, dataset_version, data_origin, measurement_boundary, lat, lon, source_url, quality_flags_json, retrieved_at FROM regional_environmental_observations WHERE publication_status='published'"
        args: List[Any] = []
        if hub:
            sql += " AND lower(hub_name)=lower(?)"
            args.append(hub.strip())
        if parameter:
            sql += " AND lower(parameter) LIKE lower(?)"
            args.append(f"%{parameter.strip()}%")
        sql += " ORDER BY id DESC LIMIT 100"
        rows = _rows(conn.execute(sql, args))
        permitted = []
        for r in rows:
            if _pub_row_resource_permitted(r, "public_display"):
                r.pop("quality_flags_json", None)
                permitted.append(r)
        return {"count": len(permitted), "observations": permitted}
    finally:
        conn.close()


@router.get("/facility-context")
def public_facility_environmental_context(
    hub: str = Query("Hyderabad", max_length=60),
    radius_km: float = Query(10.0, gt=0.0, le=25.0),
):
    match = next((h for h in lic.PRIORITY_HUBS_12 if h["hub"].lower() == hub.strip().lower()), None)
    if not match:
        raise HTTPException(status_code=404, detail=f"Hub '{hub}' not in the 12 Phase 23 regional hubs.")
    buf = sp.build_geodesic_buffer(match["lat"], match["lon"], radius_km)
    conn = sat_db.get_sat_conn()
    try:
        pub_obs = _rows(conn.execute(
            "SELECT dataset_id, parameter, normalized_value, unit, observation_period, data_origin, measurement_boundary, source_url FROM regional_environmental_observations WHERE lower(hub_name)=lower(?) AND publication_status='published'",
            (match["hub"],),
        ))
        cat_cnt = conn.execute("SELECT COUNT(*) FROM satellite_catalogue_items WHERE lower(metadata_json) LIKE lower(?)", (f"%{match['hub']}%",)).fetchone()[0]
        return {
            "hub": match["hub"],
            "state_ut": match["state_ut"],
            "buffer": buf,
            "regional_context_label": "REGIONAL_CONTEXT_NOT_FACILITY_MEASUREMENT",
            "published_regional_observations": [r for r in pub_obs if lic.check_dataset_action_allowed(r["dataset_id"], "public_display")[0]],
            "satellite_catalogue_items_indexed": cat_cnt,
            "unavailable_services": {
                "surface_heat_lst": "Awaiting MOSDAC account approval (not displayed publicly)",
                "vedas_ndvi_ndmi": ved.get_vedas_status()["connectivity_note"],
                "imd_2024_raw_grid": "LOCAL_RESEARCH_ONLY (Pai et al., 2014)",
                "cartodem_terrain_public": "LOCAL_RESEARCH_ONLY (retained in private admin interface)",
            },
        }
    finally:
        conn.close()


@router.get("/compare")
def compare_regional_environment(hub_a: str = Query(...), hub_b: str = Query(...)):
    conn = sat_db.get_sat_conn()
    try:
        oa = _rows(conn.execute("SELECT * FROM regional_environmental_observations WHERE lower(hub_name)=lower(?) AND publication_status='published'", (hub_a.strip(),)))
        ob = _rows(conn.execute("SELECT * FROM regional_environmental_observations WHERE lower(hub_name)=lower(?) AND publication_status='published'", (hub_b.strip(),)))
        oa = [x for x in oa if _pub_row_resource_permitted(x, "public_display")]
        ob = [x for x in ob if _pub_row_resource_permitted(x, "public_display")]
        compatible_pairs = []
        incompatible_pairs = []
        for a in oa:
            for b in ob:
                compat = eq.check_comparison_compatibility(a, b)
                if compat["compatible"]:
                    compatible_pairs.append({
                        "parameter": a["parameter"],
                        "compatible": True,
                        "hub_a_value": a["normalized_value"],
                        "hub_b_value": b["normalized_value"],
                        "unit": a["unit"],
                        "observation_period": a["observation_period"],
                        "measurement_boundary": a["measurement_boundary"],
                        "dataset_version": a["dataset_version"],
                        "data_origin": a["data_origin"],
                    })
                else:
                    incompatible_pairs.append({
                        "parameter_a": a["parameter"],
                        "parameter_b": b["parameter"],
                        "compatible": False,
                        "mismatches": compat["mismatches"],
                        "note": "Numerical values withheld — incompatible observations cannot be directly compared.",
                    })
        return {
            "hub_a": hub_a,
            "hub_b": hub_b,
            "compatible_comparisons": compatible_pairs,
            "incompatible_observations": incompatible_pairs,
            "comparisons": compatible_pairs,
        }
    finally:
        conn.close()


# -------------------- ADMIN-ONLY ENDPOINTS --------------------

@router.get("/admin/status")
def admin_satellite_status(response: Response, _admin: str = Depends(cr._require_admin)):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    conn = sat_db.get_sat_conn()
    try:
        providers = _rows(conn.execute("SELECT * FROM provider_registry ORDER BY provider_id"))
        freshness = _rows(conn.execute("SELECT * FROM dataset_freshness ORDER BY dataset_id"))
        quotas = _rows(conn.execute("SELECT * FROM quota_usage ORDER BY updated_at DESC"))
        errors = _rows(conn.execute("SELECT * FROM retrieval_errors ORDER BY id DESC LIMIT 20"))
        staged = _rows(conn.execute("SELECT * FROM staged_observations ORDER BY id DESC LIMIT 50"))
        approved = _rows(conn.execute("SELECT * FROM approved_observations ORDER BY id DESC LIMIT 50"))
        pub_hist = _rows(conn.execute("SELECT * FROM publication_history ORDER BY id DESC LIMIT 50"))
        cat_items = _rows(conn.execute("SELECT id, provider_id, collection_id, item_id, acquisition_date, online_flag, is_free, resolution_m, crs, discovered_at FROM satellite_catalogue_items ORDER BY id DESC LIMIT 30"))
        raster_results = _rows(conn.execute("SELECT * FROM raster_processing_results ORDER BY id DESC LIMIT 30"))
        quality_findings = _rows(conn.execute("SELECT * FROM quality_findings ORDER BY id DESC LIMIT 30"))
        dl_bytes = conn.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM downloaded_products").fetchone()[0]
        return {
            "cost_policy": lic.get_cost_policy_summary(),
            "providers": providers,
            "bhoonidhi_auth_health": bh.get_auth_health(),
            "vedas_status": ved.get_vedas_status(),
            "mosdac_status": mos.get_mosdac_status(),
            "freshness": freshness,
            "quotas": quotas,
            "storage_used_bytes": dl_bytes,
            "catalogue_items": cat_items,
            "private_raster_results": raster_results,
            "quality_findings": quality_findings,
            "staged_observations": staged,
            "approved_observations": approved,
            "publication_history": pub_hist,
            "retrieval_errors": errors,
        }
    finally:
        conn.close()


def _run_bhoonidhi_monitor_impl(hub: str, collection_id: str, radius_km: float) -> Dict[str, Any]:
    hub_info = next((h for h in lic.PRIORITY_HUBS_12 if h["hub"].lower() == hub.strip().lower()), None)
    if not hub_info:
        return {"ok": False, "error": f"Unknown hub '{hub}'"}
    buf = sp.build_geodesic_buffer(hub_info["lat"], hub_info["lon"], radius_km)
    res = bh.search_catalogue(collection_id, buf["bbox_lonlat"], limit=5, online_only=True)
    conn = sat_db.get_sat_conn()
    try:
        inserted = 0
        deduped = 0
        if res.get("ok"):
            for it in res.get("items") or []:
                dk = sat_db.build_scientific_identity_key("DS-08", collection_id, hub_info["hub"], "scene", str(it.get("acquisition_date") or ""), "stac_v1", it["item_id"])
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO satellite_catalogue_items(
                        dedup_key, provider_id, collection_id, item_id, acquisition_date,
                        bbox_json, online_flag, is_free, resolution_m, crs, metadata_json, discovered_at
                    ) VALUES (?, 'bhoonidhi', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (dk, collection_id, it["item_id"], it.get("acquisition_date"), json.dumps(it.get("bbox")), it.get("online_flag"), int(bool(it.get("is_free"))), str(it.get("resolution_m") or ""), str(it.get("crs") or ""), json.dumps({**it.get("properties", {}), "hub": hub_info["hub"]}), sat_db.now_utc_iso()),
                )
                if cur.rowcount:
                    inserted += 1
                else:
                    deduped += 1
            conn.execute("INSERT INTO retrieval_history(provider_id, dataset_id, operation, http_status, ok, items_count, retrieved_at) VALUES ('bhoonidhi','DS-08','catalogue_search',200,1,?,?)", (res.get("count", 0), sat_db.now_utc_iso()))
            conn.execute("INSERT OR REPLACE INTO dataset_freshness(dataset_id, last_successful_fetch_at, latest_observation_period, freshness_status) VALUES ('DS-08', ?, ?, 'fresh')", (sat_db.now_utc_iso(), collection_id))
            sat_db.record_quota_hit(conn, "bhoonidhi", "search")
        else:
            conn.execute("INSERT INTO retrieval_errors(provider_id, dataset_id, http_status, error_type, message, created_at) VALUES ('bhoonidhi','DS-08',?,'search_error',?,?)", (res.get("status"), str(res.get("error")), sat_db.now_utc_iso()))
        conn.commit()
        return {"ok": res.get("ok"), "hub": hub_info["hub"], "collection_id": collection_id, "inserted": inserted, "deduped": deduped, "error": res.get("error"), "auto_downloaded": False}
    finally:
        conn.close()


@router.post("/admin/bhoonidhi/monitor")
def admin_bhoonidhi_catalogue_monitor(req: SatelliteTriggerIn, _admin: str = Depends(cr._require_admin)):
    return _run_bhoonidhi_monitor_impl(req.hub, req.collection_id, req.radius_km)


@router.post("/admin/staged/{staged_id}/review")
def admin_review_staged_observation(staged_id: int, req: ReviewActionIn, _admin: str = Depends(cr._require_admin)):
    """Enforces 10-point scientific gate on approve; revokes stale approval on reject!"""
    conn = sat_db.get_sat_conn()
    try:
        row = conn.execute("SELECT * FROM staged_observations WHERE id=?", (staged_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Staged observation not found")
        if req.action == "reject":
            conn.execute("UPDATE staged_observations SET review_status='rejected' WHERE id=?", (staged_id,))
            # CRITICAL: Revoke any prior approval so a rejected observation can NEVER be published!
            conn.execute("UPDATE approved_observations SET publication_state='rejected_revoked' WHERE staged_id=?", (staged_id,))
            conn.execute("UPDATE regional_environmental_observations SET publication_status='rolled_back' WHERE dedup_key=?", (row["dedup_key"],))
            conn.commit()
            return {"ok": True, "staged_id": staged_id, "review_status": "rejected"}

        ok_sci, failures = _validate_observation_scientific_gate(dict(row))
        if not ok_sci:
            raise HTTPException(status_code=422, detail=f"Observation failed scientific approval gate: {'; '.join(failures)}")
        conn.execute("UPDATE staged_observations SET review_status='approved' WHERE id=?", (staged_id,))
        conn.execute(
            """
            INSERT INTO approved_observations(
                staged_id, dedup_key, dataset_id, hub_name, parameter, value_text,
                normalized_value, unit, observation_period, approved_by, approved_at, publication_state
            ) VALUES (?,?,?,?,?,?,?,?,?, 'admin', ?, 'approved_not_published')
            ON CONFLICT(dedup_key) DO UPDATE SET publication_state='approved_not_published', approved_at=excluded.approved_at
            """,
            (staged_id, row["dedup_key"], row["dataset_id"], row["hub_name"], row["parameter"], row["proposed_value_text"], row["normalized_value"], row["unit"], row["observation_period"], sat_db.now_utc_iso()),
        )
        conn.commit()
        return {"ok": True, "staged_id": staged_id, "review_status": "approved", "publication_state": "approved_not_published"}
    finally:
        conn.close()


@router.post("/admin/approved/{approved_id}/publish")
def admin_publish_approved_observation(approved_id: int, req: PublishActionIn, _admin: str = Depends(cr._require_admin)):
    """Re-checks BOTH observation-level 10-point scientific gate AND dataset licensing gate!"""
    conn = sat_db.get_sat_conn()
    try:
        row = conn.execute("SELECT * FROM approved_observations WHERE id=?", (approved_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Approved observation not found")
        if row["publication_state"] == "rejected_revoked":
            raise HTTPException(status_code=409, detail="Cannot publish a rejected/revoked observation.")
        st = conn.execute("SELECT * FROM staged_observations WHERE id=?", (row["staged_id"],)).fetchone()
        if not st or st["review_status"] != "approved":
            raise HTTPException(status_code=409, detail="Staged observation is not in approved state.")
        ok_sci, failures = _validate_observation_scientific_gate(dict(st))
        if not ok_sci:
            raise HTTPException(status_code=422, detail=f"Publication blocked by scientific gate: {'; '.join(failures)}")
        allowed, reason = lic.check_dataset_action_allowed(row["dataset_id"], "public_display")
        if not allowed:
            raise HTTPException(status_code=403, detail=f"Publication blocked by licensing gate: {reason}")

        details = json.loads(st["details_json"] or "{}") if st["details_json"] else {}
        conn.execute("UPDATE approved_observations SET publication_state='published' WHERE id=?", (approved_id,))
        conn.execute(
            """
            INSERT OR REPLACE INTO regional_environmental_observations(
                dedup_key, dataset_id, hub_name, state_ut, district, station_or_cell,
                parameter, original_value_text, normalized_value, unit, observation_period,
                dataset_version, data_origin, measurement_boundary, lat, lon,
                coord_corrected, raw_sign_preserved, license_state, publication_status,
                source_url, quality_flags_json, retrieved_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'APPROVED_FOR_PUBLIC_DISPLAY', 'published', ?,?,?)
            """,
            (
                row["dedup_key"], row["dataset_id"], row["hub_name"],
                details.get("state"), details.get("district"), details.get("station"),
                row["parameter"], row["value_text"], row["normalized_value"], row["unit"] or "",
                row["observation_period"] or "", st["dataset_version"] or "",
                details["data_origin"], st["geographic_boundary"] or "regional_context",
                details.get("lat"), details.get("lon"), int(bool(details.get("coord_corrected"))),
                details.get("raw_sign_preserved"), st["source_url"] or "",
                json.dumps({
                    "coord_flag": details.get("coord_flag"),
                    "normalization_status": details.get("normalization_status"),
                    "package_id": details.get("package_id"),
                    "resource_id": details.get("resource_id"),
                    "resource_license_id": details.get("resource_license_id"),
                    "license_evidence": details.get("license_evidence"),
                }),
                sat_db.now_utc_iso(),
            ),
        )
        conn.execute("INSERT INTO publication_history(approved_id, action, actor, reason, acted_at) VALUES (?, 'published', 'admin', ?, ?)", (approved_id, req.reason or "Explicit admin publication", sat_db.now_utc_iso()))
        conn.commit()
        return {"ok": True, "approved_id": approved_id, "publication_state": "published"}
    finally:
        conn.close()


@router.post("/admin/approved/{approved_id}/rollback")
def admin_rollback_published_observation(approved_id: int, req: PublishActionIn, _admin: str = Depends(cr._require_admin)):
    conn = sat_db.get_sat_conn()
    try:
        row = conn.execute("SELECT * FROM approved_observations WHERE id=?", (approved_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Approved observation not found")
        conn.execute("UPDATE approved_observations SET publication_state='rolled_back' WHERE id=?", (approved_id,))
        conn.execute("UPDATE regional_environmental_observations SET publication_status='rolled_back' WHERE dedup_key=?", (row["dedup_key"],))
        conn.execute("INSERT INTO publication_history(approved_id, action, actor, reason, acted_at) VALUES (?, 'rolled_back', 'admin', ?, ?)", (approved_id, req.reason or "Admin rollback", sat_db.now_utc_iso()))
        conn.commit()
        return {"ok": True, "approved_id": approved_id, "publication_state": "rolled_back"}
    finally:
        conn.close()


# -------------------- INTERNAL n8n WORKFLOW ENDPOINTS (WF-M .. WF-P) --------------------

@router.post("/internal/workflows/{wf_code}/run")
def internal_run_satellite_workflow(
    wf_code: str,
    _auth: str = Depends(auto_r._require_automation_key),
):
    code = wf_code.upper()
    if code not in ("M", "N", "O", "P"):
        raise HTTPException(status_code=400, detail="wf_code must be M, N, O, or P")

    if code == "M":
        # Persists discovered items, dedup, retrieval history (reuses admin helper!)
        res = _run_bhoonidhi_monitor_impl("Hyderabad", "CartoSat-1_PAN_CartoDEM_30m", 10.0)
        return {"workflow": "M", **res, "auto_published": False}

    if code == "N":
        # Strictly enforces DS-10 ₹0 pricing gate! NO bypasses!
        # While PRICING_UNCONFIRMED, runs unauthenticated public dataset_timestamp metadata ONLY.
        vs = ved.get_vedas_status()
        ok_pricing, p_reason = lic.check_dataset_action_allowed("DS-10", "numerical_analysis")
        date_checks = {}
        ok_dates = 0
        for svc in ("NDVI", "NDMI", "modis_ndvi", "WRF", "TEMPERATURE_FORECAST"):
            tr = ved.get_timestamps(svc)
            date_checks[svc] = {
                "ok": bool(tr.get("ok")),
                "dataset_id": tr.get("dataset_id"),
                "count": tr.get("count", 0),
                "earliest_date": tr.get("earliest_date"),
                "latest_date": tr.get("latest_date"),
            }
            if tr.get("ok"):
                ok_dates += 1
        if not ok_pricing:
            conn = sat_db.get_sat_conn()
            try:
                conn.execute(
                    "INSERT INTO retrieval_history(provider_id, dataset_id, operation, http_status, ok, items_count, error_message, retrieved_at) VALUES ('vedas','DS-10','wfn_pricing_blocked',NULL,0,0,?,?)",
                    (p_reason, sat_db.now_utc_iso()),
                )
                conn.commit()
            finally:
                conn.close()
            return {
                "workflow": "N",
                "ok": False,
                "sdk_version": ved.VAPI_SDK_VERSION,
                "sdk_sha256": ved.VAPI_SDK_SHA256,
                "timestamps_services_ok": ok_dates,
                "timestamps": date_checks,
                "authenticated_numerical_retrieval": False,
                "authenticated_requests_made": 0,
                "staged_inserted": 0,
                "staged_deduped": 0,
                "classification": "pricing_restriction",
                "message": p_reason,
                "auto_published": False,
            }
        pilot = ved.run_vedas_regional_monitor()
        return {
            "workflow": "N",
            "ok": bool(pilot.get("ok")),
            "sdk_version": ved.VAPI_SDK_VERSION,
            "sdk_sha256": ved.VAPI_SDK_SHA256,
            "timestamps_services_ok": ok_dates,
            "timestamps": date_checks,
            "authenticated_numerical_retrieval": bool(pilot.get("authenticated_numerical_retrieval")),
            "staged_inserted": pilot.get("staged_inserted", 0),
            "staged_deduped": pilot.get("staged_deduped", 0),
            "classification": pilot.get("classification"),
            "per_service": pilot.get("per_service", {}),
            "auto_published": False,
        }

    if code == "O":
        # Bounded ROTATING LIVE CKAN resource monitoring across all 5 water categories
        live_nwdp = nwdp.monitor_live_nwdp_resources(max_resources=2, max_rows_per_csv=15)
        cpcb_res = dg.fetch_cpcb_air_quality(city="Hyderabad", limit=10, use_cache=True)
        return {
            "workflow": "O",
            "ok": bool(live_nwdp.get("ok") and cpcb_res.get("ok")) if live_nwdp.get("resources_checked", 0) > 0 else bool(cpcb_res.get("ok") and live_nwdp.get("catalogue_retrieval_ok")),
            "source_mode": "live_ckan_resource_monitoring",
            "catalogue_retrieval_ok": bool(live_nwdp.get("catalogue_retrieval_ok")),
            "numerical_resource_retrieval_ok": bool(live_nwdp.get("numerical_resource_retrieval_ok")),
            "retrieval_classification": live_nwdp.get("retrieval_classification"),
            "category_polled": live_nwdp.get("category_polled"),
            "rotation_cursor": live_nwdp.get("rotation_cursor"),
            "next_rotation_cursor": live_nwdp.get("next_rotation_cursor"),
            "live_nwdp_ok": bool(live_nwdp.get("ok")),
            "live_nwdp_error": live_nwdp.get("error"),
            "nwdp_resources_checked": live_nwdp.get("resources_checked", 0),
            "nwdp_resources_succeeded": live_nwdp.get("resources_succeeded", 0),
            "nwdp_partial_resources": live_nwdp.get("partial_resources", 0),
            "nwdp_size_restricted": live_nwdp.get("size_restricted_resources", 0),
            "nwdp_invalid_numerical": live_nwdp.get("invalid_numerical_resources", 0),
            "nwdp_inserted": live_nwdp.get("inserted", 0),
            "nwdp_deduped": live_nwdp.get("deduped", 0),
            "nwdp_unresolved_conventions": live_nwdp.get("unresolved_conventions", 0),
            "nwdp_suspected_coord_errors": live_nwdp.get("suspected_coordinate_errors", 0),
            "nwdp_classifications": live_nwdp.get("classifications", {}),
            "nwdp_resource_logs": live_nwdp.get("resource_logs", []),
            "cpcb_ok": bool(cpcb_res.get("ok")),
            "cpcb_records": cpcb_res.get("records_returned", 0),
            "cpcb_unit_status": cpcb_res.get("unit_status", "unverified"),
            "cpcb_future_rejected": cpcb_res.get("future_timestamp_rejected_count", 0),
            "auto_published": False,
        }

    # WF-P: Observation-level scientific quality, licensing, freshness & ₹0 compliance audit
    conn = sat_db.get_sat_conn()
    try:
        pol = lic.get_cost_policy_summary()
        total_staged = conn.execute("SELECT COUNT(*) FROM staged_observations").fetchone()[0]
        unresolved = conn.execute("SELECT COUNT(*) FROM staged_observations WHERE quality_status != 'verified'").fetchone()[0]
        total_pub = conn.execute("SELECT COUNT(*) FROM regional_environmental_observations WHERE publication_status='published'").fetchone()[0]
        gate_failures = 0
        coord_errors = 0
        conv_unresolved = 0
        missing_unit_staged = 0
        for r in conn.execute("SELECT * FROM staged_observations").fetchall():
            rd = dict(r)
            ok_g, fails = _validate_observation_scientific_gate(rd)
            if not ok_g:
                gate_failures += 1
            if any("coordinate" in f.lower() for f in fails):
                coord_errors += 1
            if any("sign/datum" in f.lower() for f in fails):
                conv_unresolved += 1
            if any("unit" in f.lower() for f in fails):
                missing_unit_staged += 1
        lic_violations = 0
        for r in conn.execute("SELECT dataset_id FROM regional_environmental_observations WHERE publication_status='published'").fetchall():
            if not lic.check_dataset_action_allowed(r[0], "public_display")[0]:
                lic_violations += 1
        dl_bytes = conn.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM downloaded_products").fetchone()[0]
        severity = "warning" if (lic_violations > 0 or not pol["free_only_mode_enabled"]) else "info"
        summary = {
            "free_only_enforced": pol["free_only_mode_enabled"],
            "permitted_cost_inr": 0.0,
            "total_staged": total_staged,
            "unresolved_staged": unresolved,
            "total_published": total_pub,
            "gate_failures_in_staged": gate_failures,
            "suspected_coordinate_errors": coord_errors,
            "unresolved_conventions": conv_unresolved,
            "missing_unit_staged": missing_unit_staged,
            "published_licensing_violations": lic_violations,
            "storage_used_bytes": dl_bytes,
            "vedas_status": ved.get_vedas_status()["service_status"],
            "cpcb_unit_status": "unverified",
            "pricing_unconfirmed_datasets": pol["pricing_unconfirmed_datasets"],
        }
        conn.execute(
            "INSERT INTO quality_findings(dataset_id, severity, finding_type, message, details_json, created_at) VALUES ('ALL', ?, 'phase23_final_audit', ?, ?, ?)",
            (
                severity,
                f"WF-P Audit: free_only={pol['free_only_mode_enabled']}, staged={total_staged} (unresolved={unresolved}, gate_fails={gate_failures}), published={total_pub}, lic_violations={lic_violations}, storage={dl_bytes}B",
                json.dumps(summary),
                sat_db.now_utc_iso(),
            ),
        )
        conn.commit()
        return {"workflow": "P", "ok": True, **summary, "audit_finding_persisted": True, "auto_published": False}
    finally:
        conn.close()
