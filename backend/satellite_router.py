"""
Phase 23 — DHARA Satellite & Environmental Intelligence FastAPI Router
======================================================================
Prefix: /api/v1/satellite
Strictly enforces:
  - ₹0.00 zero-cost policy (SATELLITE_FREE_ONLY=true; public requests cannot override)
  - Dataset licensing permissions on EVERY public route & export
  - Approval != Publication separation (human admin review mandatory)
  - Zero credential leakage, zero arbitrary URL proxying, no-store on admin endpoints
"""

from __future__ import annotations

import json
import sqlite3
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
    """Public summary showing only approved/permitted metadata and live DB counts."""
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
        obs_pub_cnt = conn.execute("SELECT COUNT(*) FROM regional_environmental_observations WHERE publication_status='published'").fetchone()[0]
        aqi_cnt = conn.execute("SELECT COUNT(*) FROM cpcb_aqi_cache").fetchone()[0]
        return {
            "project": "DHARA — Data-center Hub for Analytics, Research and Assessment",
            "free_only_policy": True,
            "permitted_additional_cost_inr": 0.0,
            "hubs_count": len(lic.PRIORITY_HUBS_12),
            "priority_hubs": [h["hub"] for h in lic.PRIORITY_HUBS_12],
            "datasets": approved_public,
            "catalogue_items_indexed": cat_cnt,
            "published_observations_count": obs_pub_cnt,
            "cpcb_cached_queries": aqi_cnt,
            "scientific_boundary_note": (
                "Satellite and ground-station data provide REGIONAL ENVIRONMENTAL CONTEXT only. "
                "They never replace facility-level metered IT load, electricity, water consumption, PUE, or WUE."
            ),
        }
    finally:
        conn.close()


@router.get("/hubs")
def list_priority_hubs():
    """Return the 12 DHARA priority regional hubs with geodesic contextual buffers."""
    hubs_out = []
    for h in lic.PRIORITY_HUBS_12:
        buf10 = sp.build_geodesic_buffer(h["lat"], h["lon"], 10.0)
        hubs_out.append({
            **h,
            "buffer_10km_area_sq_km": buf10["area_sq_km"],
            "imd_2024_license_note": "LOCAL_RESEARCH_ONLY (Pai et al., 2014, Mausam — raw NetCDF not publicly exported)",
            "imd_2024_mm": None,  # Keep raw IMD grid/hub values behind licensing gate until redistribution confirmed
        })
    return {"count": len(hubs_out), "hubs": hubs_out}


@router.get("/datasets/{dataset_id}/export")
def export_dataset_gated(dataset_id: str):
    """Backend license enforcement — blocks exports for unlicensed / local-research-only datasets."""
    ok, reason = lic.check_dataset_action_allowed(dataset_id, "export")
    if not ok:
        raise HTTPException(status_code=403, detail=reason)
    conn = sat_db.get_sat_conn()
    try:
        rows = _rows(conn.execute(
            "SELECT dataset_id, hub_name, parameter, normalized_value, unit, observation_period, data_origin, measurement_boundary, source_url FROM regional_environmental_observations WHERE dataset_id=? AND publication_status='published'",
            (dataset_id,),
        ))
        ds = lic.get_dataset_permission(dataset_id)
        return {
            "dataset_id": dataset_id,
            "license": ds["license"] if ds else "",
            "attribution": ds["supporting_evidence"] if ds else "",
            "count": len(rows),
            "records": rows,
        }
    finally:
        conn.close()


@router.get("/air-quality")
def public_cpcb_air_quality(
    city: Optional[str] = Query(None, max_length=60),
    limit: int = Query(30, ge=1, le=100),
):
    """GODL-India licensed CPCB real-time station pollutant concentrations (cached 45 min)."""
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
    """NWDP CKAN open-license packages (enforces license_id:other-open)."""
    ok, reason = lic.check_dataset_action_allowed("DS-04", "public_display")
    if not ok:
        raise HTTPException(status_code=403, detail=reason)
    res = nwdp.search_open_packages(q, org_filter=org, rows=rows)
    if not res.get("ok"):
        raise HTTPException(status_code=503, detail=res.get("error") or "NWDP portal temporarily unavailable")
    return res


@router.get("/observations")
def public_published_observations(
    hub: Optional[str] = Query(None, max_length=60),
    parameter: Optional[str] = Query(None, max_length=80),
):
    """Publicly approved & published environmental observations (enforces public_display permission)."""
    conn = sat_db.get_sat_conn()
    try:
        sql = "SELECT dataset_id, hub_name, state_ut, district, station_or_cell, parameter, normalized_value, unit, observation_period, dataset_version, data_origin, measurement_boundary, lat, lon, source_url, retrieved_at FROM regional_environmental_observations WHERE publication_status='published'"
        args: List[Any] = []
        if hub:
            sql += " AND lower(hub_name)=lower(?)"
            args.append(hub.strip())
        if parameter:
            sql += " AND lower(parameter) LIKE lower(?)"
            args.append(f"%{parameter.strip()}%")
        sql += " ORDER BY id DESC LIMIT 100"
        rows = _rows(conn.execute(sql, args))
        # Double-check licensing gate per row
        permitted = [r for r in rows if lic.check_dataset_action_allowed(r["dataset_id"], "public_display")[0]]
        return {"count": len(permitted), "observations": permitted}
    finally:
        conn.close()


@router.get("/facility-context")
def public_facility_environmental_context(
    hub: str = Query("Hyderabad", max_length=60),
    radius_km: float = Query(10.0, gt=0.0, le=25.0),
):
    """Contextual regional profile labeled strictly as regional context (NOT facility measurement)."""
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
                "vedas_ndvi_ndmi": "External host connection reset / pricing unconfirmed",
                "imd_2024_raw_grid": "LOCAL_RESEARCH_ONLY (Pai et al., 2014)",
            },
        }
    finally:
        conn.close()


@router.get("/compare")
def compare_regional_environment(hub_a: str = Query(...), hub_b: str = Query(...)):
    """Compare only compatible published regional environmental parameters."""
    conn = sat_db.get_sat_conn()
    try:
        oa = _rows(conn.execute("SELECT * FROM regional_environmental_observations WHERE lower(hub_name)=lower(?) AND publication_status='published'", (hub_a.strip(),)))
        ob = _rows(conn.execute("SELECT * FROM regional_environmental_observations WHERE lower(hub_name)=lower(?) AND publication_status='published'", (hub_b.strip(),)))
        oa = [x for x in oa if lic.check_dataset_action_allowed(x["dataset_id"], "public_display")[0]]
        ob = [x for x in ob if lic.check_dataset_action_allowed(x["dataset_id"], "public_display")[0]]
        pairs = []
        for a in oa:
            for b in ob:
                if a["parameter"] == b["parameter"]:
                    compat = eq.check_comparison_compatibility(a, b)
                    pairs.append({
                        "parameter": a["parameter"],
                        "compatible": compat["compatible"],
                        "mismatches": compat["mismatches"],
                        "hub_a_value": a["normalized_value"] if compat["compatible"] else None,
                        "hub_b_value": b["normalized_value"] if compat["compatible"] else None,
                        "unit": a["unit"],
                        "observation_period": a["observation_period"],
                    })
        return {"hub_a": hub_a, "hub_b": hub_b, "comparisons": pairs}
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
            "staged_observations": staged,
            "approved_observations": approved,
            "publication_history": pub_hist,
            "retrieval_errors": errors,
        }
    finally:
        conn.close()


@router.post("/admin/bhoonidhi/monitor")
def admin_bhoonidhi_catalogue_monitor(req: SatelliteTriggerIn, _admin: str = Depends(cr._require_admin)):
    """WF-M bounded Bhoonidhi catalogue discovery (metadata only — never auto-downloads large rasters!)."""
    hub_info = next((h for h in lic.PRIORITY_HUBS_12 if h["hub"].lower() == req.hub.strip().lower()), None)
    if not hub_info:
        raise HTTPException(status_code=404, detail="Unknown hub")
    buf = sp.build_geodesic_buffer(hub_info["lat"], hub_info["lon"], req.radius_km)
    res = bh.search_catalogue(req.collection_id, buf["bbox_lonlat"], limit=5, online_only=True)
    conn = sat_db.get_sat_conn()
    try:
        inserted = 0
        deduped = 0
        if res.get("ok"):
            for it in res.get("items") or []:
                dk = sat_db.build_scientific_identity_key("DS-08", req.collection_id, req.hub, "scene", str(it.get("acquisition_date") or ""), "stac_v1", it["item_id"])
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO satellite_catalogue_items(
                        dedup_key, provider_id, collection_id, item_id, acquisition_date,
                        bbox_json, online_flag, is_free, resolution_m, crs, metadata_json, discovered_at
                    ) VALUES (?, 'bhoonidhi', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (dk, req.collection_id, it["item_id"], it.get("acquisition_date"), json.dumps(it.get("bbox")), it.get("online_flag"), int(bool(it.get("is_free"))), str(it.get("resolution_m") or ""), str(it.get("crs") or ""), json.dumps({**it.get("properties", {}), "hub": hub_info["hub"]}), sat_db.now_utc_iso()),
                )
                if cur.rowcount:
                    inserted += 1
                else:
                    deduped += 1
            conn.execute("INSERT INTO retrieval_history(provider_id, dataset_id, operation, http_status, ok, items_count, retrieved_at) VALUES ('bhoonidhi','DS-08','catalogue_search',200,1,?,?)", (res.get("count", 0), sat_db.now_utc_iso()))
            conn.execute("INSERT OR REPLACE INTO dataset_freshness(dataset_id, last_successful_fetch_at, latest_observation_period, freshness_status) VALUES ('DS-08', ?, ?, 'fresh')", (sat_db.now_utc_iso(), req.collection_id))
            sat_db.record_quota_hit(conn, "bhoonidhi", "search")
        else:
            conn.execute("INSERT INTO retrieval_errors(provider_id, dataset_id, http_status, error_type, message, created_at) VALUES ('bhoonidhi','DS-08',?,'search_error',?,?)", (res.get("status"), str(res.get("error")), sat_db.now_utc_iso()))
        conn.commit()
        return {"ok": res.get("ok"), "hub": req.hub, "collection_id": req.collection_id, "inserted": inserted, "deduped": deduped, "error": res.get("error"), "auto_downloaded": False}
    finally:
        conn.close()


@router.post("/admin/staged/{staged_id}/review")
def admin_review_staged_observation(staged_id: int, req: ReviewActionIn, _admin: str = Depends(cr._require_admin)):
    """Approve or reject a staged observation. Approval NEVER auto-publishes!"""
    conn = sat_db.get_sat_conn()
    try:
        row = conn.execute("SELECT * FROM staged_observations WHERE id=?", (staged_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Staged observation not found")
        if req.action == "reject":
            conn.execute("UPDATE staged_observations SET review_status='rejected' WHERE id=?", (staged_id,))
            conn.commit()
            return {"ok": True, "staged_id": staged_id, "review_status": "rejected"}
        conn.execute("UPDATE staged_observations SET review_status='approved' WHERE id=?", (staged_id,))
        conn.execute(
            """
            INSERT OR IGNORE INTO approved_observations(
                staged_id, dedup_key, dataset_id, hub_name, parameter, value_text,
                normalized_value, unit, observation_period, approved_by, approved_at, publication_state
            ) VALUES (?,?,?,?,?,?,?,?,?, 'admin', ?, 'approved_not_published')
            """,
            (staged_id, row["dedup_key"], row["dataset_id"], row["hub_name"], row["parameter"], row["proposed_value_text"], row["normalized_value"], row["unit"], row["observation_period"], sat_db.now_utc_iso()),
        )
        conn.commit()
        return {"ok": True, "staged_id": staged_id, "review_status": "approved", "publication_state": "approved_not_published"}
    finally:
        conn.close()


@router.post("/admin/approved/{approved_id}/publish")
def admin_publish_approved_observation(approved_id: int, req: PublishActionIn, _admin: str = Depends(cr._require_admin)):
    """Explicit human publication step — re-checks licensing before publishing!"""
    conn = sat_db.get_sat_conn()
    try:
        row = conn.execute("SELECT * FROM approved_observations WHERE id=?", (approved_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Approved observation not found")
        allowed, reason = lic.check_dataset_action_allowed(row["dataset_id"], "public_display")
        if not allowed:
            raise HTTPException(status_code=403, detail=f"Publication blocked by licensing gate: {reason}")
        conn.execute("UPDATE approved_observations SET publication_state='published' WHERE id=?", (approved_id,))
        st = conn.execute("SELECT * FROM staged_observations WHERE id=?", (row["staged_id"],)).fetchone()
        conn.execute(
            """
            INSERT OR REPLACE INTO regional_environmental_observations(
                dedup_key, dataset_id, hub_name, parameter, original_value_text, normalized_value,
                unit, observation_period, dataset_version, data_origin, measurement_boundary,
                license_state, publication_status, source_url, retrieved_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?, 'APPROVED_FOR_PUBLIC_DISPLAY', 'published', ?, ?)
            """,
            (
                row["dedup_key"], row["dataset_id"], row["hub_name"], row["parameter"],
                row["value_text"], row["normalized_value"], row["unit"] or "", row["observation_period"] or "",
                st["dataset_version"] if st else "", st["provider_id"] if st else "",
                st["geographic_boundary"] if st else "regional_context", st["source_url"] if st else "",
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
    """Rollback published observation cleanly while keeping full audit history."""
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
        # Safe metadata-only monitoring across 1 pilot hub (Hyderabad CartoDEM 30m) — zero downloads
        h = lic.PRIORITY_HUBS_12[0]
        buf = sp.build_geodesic_buffer(h["lat"], h["lon"], 10.0)
        res = bh.search_catalogue("CartoSat-1_PAN_CartoDEM_30m", buf["bbox_lonlat"], limit=3, online_only=True)
        return {"workflow": "M", "ok": res.get("ok"), "hub": h["hub"], "catalogue_count": res.get("count", 0), "auto_downloaded": False, "auto_published": False}
    if code == "N":
        vs = ved.get_vedas_status()
        return {"workflow": "N", "ok": False, "classification": vs["service_status"], "note": vs["connectivity_note"], "auto_published": False}
    if code == "O":
        nwdp_res = nwdp.search_open_packages("Ground Water Level", rows=3)
        cpcb_res = dg.fetch_cpcb_air_quality(city="Hyderabad", limit=5, use_cache=True)
        return {"workflow": "O", "ok": bool(nwdp_res.get("ok") or cpcb_res.get("ok")), "nwdp_open_packages": nwdp_res.get("total_open_count", 0), "cpcb_records": cpcb_res.get("records_returned", 0), "auto_published": False}
    # WF-P: Licensing & free-only compliance audit
    pol = lic.get_cost_policy_summary()
    return {"workflow": "P", "ok": True, "free_only_enforced": pol["free_only_mode_enabled"], "confirmed_free_count": len(pol["confirmed_free_datasets"]), "pricing_unconfirmed_count": len(pol["pricing_unconfirmed_datasets"]), "paid_blocked_count": len(pol["paid_services_blocked"]), "auto_published": False}
