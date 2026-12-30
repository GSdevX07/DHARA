"""
Phase 23B — NWDP National Water Data Portal CKAN Client & Scientific ETL (DS-04)
================================================================================
Hardened corrections:
  1. NO blind abs(raw_val)! Requires explicit dataset-specific documented sign convention;
     unknown conventions preserve original value with normalized_value=None and
     normalization_status='unresolved_convention' (blocked from publication).
  2. NO automatic lat/lon swap solely because reversed coords land inside India!
     Marks as 'suspected_coord_swap_uncorroborated' unless corroborating state bbox confirms.
  3. Uses DNS-pinned, certifi-verified satellite_http transport.
  4. Ingests actual numerical CSV datasets (groundwater, reservoir MSL, discharge, rainfall).
"""

from __future__ import annotations

import csv
import io
import json
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from . import satellite_db as sat_db
from . import satellite_http as shttp
from . import satellite_license_registry as lic

NWDP_API_BASE = "https://nwdp.nwic.gov.in/api/3/action"
NWDP_ALLOWED_HOSTS: FrozenSet[str] = frozenset({"nwdp.nwic.gov.in"})

# Documented dataset-specific groundwater depth sign conventions (Phase 23B forensic audit)
GWL_CONVENTION_REGISTRY: Dict[str, str] = {
    "telangana_gw_quarterly": "positive_mbgl",   # Verified positive depth below ground level (e.g. +12.27 m)
    "telangana_gw_6hourly": "negative_mbgl",     # Verified negative depth below ground level (e.g. -10.58 m)
    "cgwb_gwl_telemetry": "negative_mbgl",       # Verified negative depth below ground level
    "haryana_sw_gw": "negative_mbgl",            # Verified negative depth below ground level
}

# Approximate state bounding boxes for corroborating suspected swapped lat/lon ONLY
STATE_BBOXES: Dict[str, Tuple[float, float, float, float]] = {
    "delhi": (28.35, 28.95, 76.75, 77.45),
    "telangana": (15.8, 19.95, 77.2, 81.4),
    "maharashtra": (15.6, 22.1, 72.5, 80.9),
    "tamil nadu": (8.0, 13.6, 76.2, 80.4),
    "karnataka": (11.5, 18.5, 74.0, 78.6),
    "gujarat": (20.1, 24.8, 68.1, 74.5),
    "haryana": (27.6, 31.0, 74.4, 77.6),
    "kerala": (8.2, 12.8, 74.8, 77.5),
    "uttar pradesh": (23.8, 30.5, 77.0, 84.7),
    "west bengal": (21.5, 27.3, 85.8, 89.9),
    "bihar": (24.2, 27.6, 83.2, 88.4),
    "assam": (24.1, 28.0, 89.7, 96.0),
}


def validate_india_coords(lat: float, lon: float, *, expected_state: Optional[str] = None) -> Dict[str, Any]:
    """
    Validate coordinates without blindly auto-swapping!
    Only marks 'swapped_corroborated' when reversed coordinates fall inside the declared state's bbox.
    """
    if 6.0 <= lat <= 38.5 and 68.0 <= lon <= 98.0:
        return {"status": "valid", "lat": round(lat, 6), "lon": round(lon, 6), "coord_corrected": False}
    if 6.0 <= lon <= 38.5 and 68.0 <= lat <= 98.0:
        st_key = (expected_state or "").strip().lower()
        sb = STATE_BBOXES.get(st_key)
        if sb and sb[0] <= lon <= sb[1] and sb[2] <= lat <= sb[3]:
            return {
                "status": "swapped_corroborated_by_state_bbox",
                "lat": round(lon, 6),
                "lon": round(lat, 6),
                "coord_corrected": True,
                "corroboration": f"Reversed point ({lon:.4f}, {lat:.4f}) matches declared state '{expected_state}' bbox.",
            }
        return {
            "status": "suspected_coord_swap_uncorroborated",
            "lat": None,
            "lon": None,
            "coord_corrected": False,
            "corroboration": "Reversed point falls in India but lacks corroborating station metadata — auto-swap REFUSED.",
        }
    return {"status": "out_of_india_bounds", "lat": None, "lon": None, "coord_corrected": False}


def normalize_gwl_with_convention(raw_val: float, convention_key: Optional[str] = None) -> Dict[str, Any]:
    """
    Scientifically valid groundwater sign normalization driven ONLY by documented source convention.
    NEVER infers sign convention solely from whether raw_val is positive or negative!
    """
    conv = GWL_CONVENTION_REGISTRY.get(str(convention_key or "").strip().lower())
    f = float(raw_val)
    if conv == "positive_mbgl":
        return {
            "normalized_value": round(f, 4),
            "raw_sign_preserved": "documented_positive_mbgl",
            "normalization_status": "resolved",
            "unit": "m bgl",
        }
    if conv == "negative_mbgl":
        return {
            "normalized_value": round(-f, 4),
            "raw_sign_preserved": "documented_negative_mbgl",
            "normalization_status": "resolved",
            "unit": "m bgl",
        }
    return {
        "normalized_value": None,
        "raw_sign_preserved": f"raw_unconverted ({f})",
        "normalization_status": "unresolved_convention",
        "unit": "unknown_sign_convention",
    }


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip().replace("%", "")
    if s.lower() in ("", "-", "na", "null", "no", "n/a", "none"):
        return None
    try:
        f = float(s.replace(",", ""))
        return f if (f == f and abs(f) < 1e9) else None
    except ValueError:
        return None


def re_clean_key(k: str) -> str:
    return " ".join(str(k or "").replace("\r", " ").replace("\n", " ").split())


def parse_nwdp_csv_stream(
    csv_bytes: bytes,
    *,
    dataset_kind: str = "groundwater_level",
    convention_key: Optional[str] = None,
    max_rows: int = 100,
) -> Dict[str, Any]:
    text = csv_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    records: List[Dict[str, Any]] = []
    swapped_corroborated = 0
    swapped_uncorroborated = 0
    unresolved_conv = 0
    missing_vals = 0

    for idx, raw_row in enumerate(reader):
        if idx >= max_rows:
            break
        row = {re_clean_key(k): (v.strip() if isinstance(v, str) else v) for k, v in raw_row.items() if k is not None}
        state_val = row.get("State") or ""
        lat_raw = _safe_float(row.get("Latitude") or row.get("latitude"))
        lon_raw = _safe_float(row.get("Longitude") or row.get("longitude"))
        if lat_raw is not None and lon_raw is not None:
            cres = validate_india_coords(lat_raw, lon_raw, expected_state=state_val)
            if cres["status"] == "swapped_corroborated_by_state_bbox":
                swapped_corroborated += 1
            elif cres["status"] == "suspected_coord_swap_uncorroborated":
                swapped_uncorroborated += 1
        else:
            cres = {"status": "missing", "lat": None, "lon": None, "coord_corrected": False}

        raw_val = None
        norm_val = None
        raw_sign = None
        norm_status = "resolved"
        unit = ""
        boundary = ""
        param_name = dataset_kind

        if dataset_kind == "reservoir_msl":
            raw_val = _safe_float(row.get("Water Level (M)") or row.get("Water Level (m)"))
            norm_val = raw_val
            unit = "m MSL"
            boundary = "reservoir_surface_elevation_msl"
            param_name = "Reservoir Water Level"
        elif dataset_kind == "rainfall_daily":
            raw_val = _safe_float(row.get("Daily Actual") or row.get("Rainfall (mm)"))
            norm_val = raw_val
            unit = "mm/day"
            boundary = "district_daily_rainfall_gauge"
            param_name = "Daily Rainfall"
        elif dataset_kind == "river_discharge":
            raw_val = _safe_float(row.get("Discharge (m3/s)") or (list(row.values())[-1] if row else None))
            norm_val = raw_val
            unit = "m³/s"
            boundary = "river_gauge_discharge"
            param_name = "River Discharge"
        else:
            for k in ("Groundwater Level (m)", "Ground Water Level (m)", "WL(mbgl)", "Water Level (m)"):
                if k in row:
                    raw_val = _safe_float(row[k])
                    break
            if raw_val is None and row:
                last_k = list(row.keys())[-1]
                if "level" in last_k.lower() or "wl" in last_k.lower():
                    raw_val = _safe_float(row[last_k])
            if raw_val is not None:
                nres = normalize_gwl_with_convention(raw_val, convention_key=convention_key)
                norm_val = nres["normalized_value"]
                raw_sign = nres["raw_sign_preserved"]
                norm_status = nres["normalization_status"]
                unit = nres["unit"]
                if norm_status == "unresolved_convention":
                    unresolved_conv += 1
            else:
                unit = "m bgl"
            boundary = "groundwater_depth_below_ground_level"
            param_name = "Groundwater Depth"

        if raw_val is None:
            missing_vals += 1

        records.append({
            "station": row.get("Station") or row.get("LocationName") or row.get("District") or "",
            "agency": row.get("Agency") or "",
            "state": state_val,
            "district": row.get("District") or row.get("DistrictName") or "",
            "raw_lat": lat_raw,
            "raw_lon": lon_raw,
            "lat": cres["lat"],
            "lon": cres["lon"],
            "coord_corrected": cres["coord_corrected"],
            "coord_flag": cres["status"],
            "acquisition_time": row.get("Data Acquisition Time") or row.get("Date") or "",
            "parameter": param_name,
            "raw_value": raw_val,
            "normalized_value": norm_val,
            "raw_sign_preserved": raw_sign,
            "normalization_status": norm_status,
            "unit": unit,
            "measurement_boundary": boundary,
        })

    return {
        "records_parsed": len(records),
        "swapped_coords_corroborated": swapped_corroborated,
        "swapped_coords_uncorroborated": swapped_uncorroborated,
        "unresolved_conventions": unresolved_conv,
        "missing_values": missing_vals,
        "records": records,
    }


def search_open_packages(query: str = "Ground Water Level", *, org_filter: Optional[str] = None, rows: int = 10) -> Dict[str, Any]:
    allowed, reason = lic.check_dataset_action_allowed("DS-04", "numerical_analysis")
    if not allowed:
        return {"ok": False, "error": reason}
    fq = "license_id:other-open"
    if org_filter:
        fq += f" organization:{org_filter.strip()}"
    url = f"{NWDP_API_BASE}/package_search?" + urllib.parse.urlencode({"q": query, "fq": fq, "rows": max(1, min(int(rows), 50))})
    res = shttp.pinned_provider_request("GET", url, allowed_hosts=NWDP_ALLOWED_HOSTS, headers={"Accept": "application/json"}, timeout_s=20.0)
    if not res["ok"]:
        return {"ok": False, "error": res.get("error")}
    data = json.loads(res["data"].decode("utf-8", errors="replace"))
    r = data.get("result") or {}
    pkgs = []
    for p in (r.get("results") or []):
        if str(p.get("license_id") or "") != "other-open":
            continue
        csv_res = [
            {"name": x.get("name"), "url": x.get("url"), "last_modified": x.get("last_modified")}
            for x in (p.get("resources") or [])
            if str(x.get("format") or "").upper() == "CSV"
        ]
        pkgs.append({
            "name": p.get("name"),
            "title": p.get("title"),
            "organization": (p.get("organization") or {}).get("title") or (p.get("organization") or {}).get("name"),
            "license_id": p.get("license_id"),
            "csv_count": len(csv_res),
            "sample_csv_url": csv_res[0]["url"] if csv_res else None,
        })
    return {"ok": True, "dataset_id": "DS-04", "total_open_count": r.get("count", 0), "packages": pkgs, "duration_ms": res.get("duration_ms", 0)}


def ingest_verified_phase23b_samples(samples_dir: Path, *, max_per_file: int = 40) -> Dict[str, Any]:
    """
    Ingest verified Phase 23B NWDP numerical CSV samples ('other-open') into staged &
    regional observations — preserving scientific identity keys, exact raw values,
    documented sign conventions, and human-approval gating!
    """
    mapping = [
        ("nwdp_ts_telangana_gwl_quarterly_sample.csv", "groundwater_level", "telangana_gw_quarterly", "Hyderabad"),
        ("nwdp_ts_telangana_gwl_6hourly_2021_2025_sample.csv", "groundwater_level", "telangana_gw_6hourly", "Hyderabad"),
        ("nwdp_ts_reservoir_sample.csv", "reservoir_msl", None, "Regional"),
        ("nwdp_ts_rainfall_daily_sample.csv", "rainfall_daily", None, "Regional"),
        ("nwdp_ts_surface_water_discharge_sample.csv", "river_discharge", None, "Regional"),
        ("nwdp_delhi_sample.csv", "groundwater_level", None, "Delhi NCR"),
    ]
    conn = sat_db.get_sat_conn()
    inserted = 0
    deduped = 0
    unresolved_count = 0
    swapped_corr = 0
    swapped_uncorr = 0
    try:
        for fname, kind, conv_key, hub_hint in mapping:
            matches = list(samples_dir.rglob(fname))
            if not matches:
                continue
            parsed = parse_nwdp_csv_stream(matches[0].read_bytes(), dataset_kind=kind, convention_key=conv_key, max_rows=max_per_file)
            swapped_corr += parsed["swapped_coords_corroborated"]
            swapped_uncorr += parsed["swapped_coords_uncorroborated"]
            unresolved_count += parsed["unresolved_conventions"]
            for rec in parsed["records"]:
                if rec["raw_value"] is None:
                    continue
                is_valid_stage = (rec["normalization_status"] == "resolved") and (rec["coord_flag"] in ("valid", "swapped_corroborated_by_state_bbox"))
                q_status = "verified" if is_valid_stage else "unresolved_needs_review"
                dk = sat_db.build_scientific_identity_key("DS-04", rec["parameter"], f"{rec['state']}|{rec['district']}|{rec['station']}", rec["unit"], rec["acquisition_time"], "phase23b_csv_v1", rec["raw_value"])
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO staged_observations(
                        dedup_key, dataset_id, provider_id, hub_name, parameter,
                        proposed_value_text, normalized_value, unit, observation_period,
                        dataset_version, geographic_boundary, scientific_classification,
                        quality_status, license_status, reason_proposed, source_url,
                        review_status, details_json, created_at
                    ) VALUES (?, 'DS-04', 'nwdp', ?, ?, ?, ?, ?, ?, 'phase23b_csv_v1', ?, 'newly_discovered_observation', ?, 'APPROVED_FOR_PUBLIC_DISPLAY', ?, 'https://nwdp.nwic.gov.in/', 'pending', ?, ?)
                    """,
                    (
                        dk, hub_hint, rec["parameter"], str(rec["raw_value"]), rec["normalized_value"],
                        rec["unit"], rec["acquisition_time"], rec["measurement_boundary"], q_status,
                        f"Actual numerical NWDP sample ({fname})",
                        json.dumps({**rec, "data_origin": "Ground-station / Telemetry / Manual Gauge (NWIC/CGWB/CWC/State GW)", "source_file": fname}, ensure_ascii=False),
                        sat_db.now_utc_iso(),
                    ),
                )
                if cur.rowcount:
                    inserted += 1
                else:
                    deduped += 1
        conn.commit()
        return {
            "ok": True,
            "inserted": inserted,
            "deduped": deduped,
            "unresolved_conventions": unresolved_count,
            "swapped_coords_corroborated": swapped_corr,
            "swapped_coords_uncorroborated": swapped_uncorr,
        }
    finally:
        conn.close()
