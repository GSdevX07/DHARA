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
    if details.get("coord_flag") == "suspected_coord_swap_uncorroborated":
        failures.append("Uncorroborated suspected coordinate swap")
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
    return (len(failures) == 0, failures)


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
    """Return actual verified numerical DS-04 ('other-open') station observations for charts."""
    ok, reason = lic.check_dataset_action_allowed("DS-04", "public_display")
    if not ok:
        raise HTTPException(status_code=403, detail=reason)
    conn = sat_db.get_sat_conn()
    try:
        sql = "SELECT id, hub_name, parameter, proposed_value_text, normalized_value, unit, observation_period, geographic_boundary, quality_status, details_json FROM staged_observations WHERE dataset_id='DS-04' AND quality_status='verified'"
        args: List[Any] = []
        if parameter:
            sql += " AND lower(parameter) LIKE lower(?)"
            args.append(f"%{parameter.strip()}%")
        sql += " ORDER BY id ASC LIMIT ?"
        args.append(limit)
        out = []
        for r in _rows(conn.execute(sql, args)):
            d = json.loads(r.pop("details_json") or "{}")
            out.append({
                **r,
                "station": d.get("station"),
                "state": d.get("state"),
                "district": d.get("district"),
                "lat": d.get("lat"),
                "lon": d.get("lon"),
                "coord_flag": d.get("coord_flag"),
                "raw_sign_preserved": d.get("raw_sign_preserved"),
                "data_origin": d.get("data_origin"),
                "publication_status": "verified_open_sample_pending_formal_publish",
            })
        return {"dataset_id": "DS-04", "license": "other-open (NWIC FAIR Open & Shared)", "count": len(out), "records": out}
    finally:
        conn.close()


@router.get("/observations")
def public_published_observations(
    hub: Optional[str] = Query(None, max_length=60),
    parameter: Optional[str] = Query(None, max_length=80),
):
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
        permitted = [r for r in rows if lic.check_dataset_action_allowed(r["dataset_id"], "public_display")[0]]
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
                json.dumps({"coord_flag": details.get("coord_flag"), "normalization_status": details.get("normalization_status")}),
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
        # Honest timestamped VEDAS probe (no fake NDVI/NDMI!)
        probe = ved.probe_vedas_portal()
        conn = sat_db.get_sat_conn()
        try:
            conn.execute("INSERT INTO retrieval_history(provider_id, dataset_id, operation, http_status, ok, items_count, error_message, retrieved_at) VALUES ('vedas','DS-10','portal_probe',?,?,?,?,?)", (probe.get("http_status"), int(bool(probe["ok"])), 0, probe.get("error"), sat_db.now_utc_iso()))
            conn.commit()
        finally:
            conn.close()
        return {"workflow": "N", "ok": False, "classification": probe["classification"], "checked_at_utc": probe["checked_at_utc"], "error": probe.get("error"), "auto_published": False}

    if code == "O":
        # Actual NWDP numerical ingestion + CPCB live reading ingestion
        samples_dir = Path(__file__).resolve().parent.parent.parent / "phase23_packages" / "23B" / "samples_extracted"
        nwdp_ing = nwdp.ingest_verified_phase23b_samples(samples_dir, max_per_file=20) if samples_dir.exists() else {"ok": False, "inserted": 0, "deduped": 0}
        cpcb_res = dg.fetch_cpcb_air_quality(city="Hyderabad", limit=10, use_cache=True)
        return {
            "workflow": "O",
            "ok": bool(nwdp_ing.get("ok") or cpcb_res.get("ok")),
            "nwdp_numerical_inserted": nwdp_ing.get("inserted", 0),
            "nwdp_numerical_deduped": nwdp_ing.get("deduped", 0),
            "nwdp_unresolved_conventions": nwdp_ing.get("unresolved_conventions", 0),
            "nwdp_swapped_corroborated": nwdp_ing.get("swapped_coords_corroborated", 0),
            "nwdp_swapped_uncorroborated": nwdp_ing.get("swapped_coords_uncorroborated", 0),
            "cpcb_records": cpcb_res.get("records_returned", 0),
            "auto_published": False,
        }

    # WF-P: Actual persisted scientific quality, licensing & ₹0 compliance audit
    conn = sat_db.get_sat_conn()
    try:
        pol = lic.get_cost_policy_summary()
        unresolved = conn.execute("SELECT COUNT(*) FROM staged_observations WHERE quality_status != 'verified'").fetchone()[0]
        dl_bytes = conn.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM downloaded_products").fetchone()[0]
        conn.execute(
            "INSERT INTO quality_findings(dataset_id, severity, finding_type, message, details_json, created_at) VALUES ('ALL','info','phase23_audit',?,?,?)",
            (
                f"WF-P Audit: free_only={pol['free_only_mode_enabled']}, unresolved_staged={unresolved}, storage_bytes={dl_bytes}",
                json.dumps({"free_only": pol["free_only_mode_enabled"], "unresolved_staged": unresolved, "storage_bytes": dl_bytes, "pricing_unconfirmed": pol["pricing_unconfirmed_datasets"]}),
                sat_db.now_utc_iso(),
            ),
        )
        conn.commit()
        return {"workflow": "P", "ok": True, "free_only_enforced": pol["free_only_mode_enabled"], "unresolved_staged_observations": unresolved, "storage_used_bytes": dl_bytes, "audit_finding_persisted": True, "auto_published": False}
    finally:
        conn.close()
