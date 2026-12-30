"""
Phase 23 Final — NWDP National Water Data Portal CKAN Client & Scientific ETL (DS-04)
====================================================================================
Hardened corrections:
  1. NO blind abs(raw_val)! Requires explicit dataset-specific documented sign convention;
     unknown conventions preserve original value with normalized_value=None and
     normalization_status='unresolved_convention' (blocked from publication).
  2. NO automatic lat/lon swap using approximate state bounding boxes alone!
     Requires authoritative station coordinates or documented source-column error.
     Otherwise marks 'suspected_coordinate_error' with lat=None, lon=None,
     coord_corrected=False (blocked from publication).
  3. Clear separation between:
       - ingest_verified_phase23b_samples() -> historical_phase23b_local_samples
       - monitor_live_nwdp_resources() -> live_ckan_resource_monitoring
  4. DNS-pinned, certifi-verified satellite_http transport.
"""

from __future__ import annotations

import csv
import io
import json
import urllib.parse
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from . import satellite_db as sat_db
from . import satellite_http as shttp
from . import satellite_license_registry as lic

NWDP_API_BASE = "https://nwdp.nwic.gov.in/api/3/action"
NWDP_ALLOWED_HOSTS: FrozenSet[str] = frozenset({"nwdp.nwic.gov.in"})
MAX_LIVE_CSV_BYTES = 512 * 1024  # 512 KB cap per live resource download

# Documented dataset-specific groundwater depth sign conventions (Phase 23B forensic audit)
GWL_CONVENTION_REGISTRY: Dict[str, str] = {
    "telangana_gw_quarterly": "positive_mbgl",
    "telangana_gw_6hourly": "negative_mbgl",
    "cgwb_gwl_telemetry": "negative_mbgl",
    "haryana_sw_gw": "negative_mbgl",
}

# Bounded rotating monitoring schedule across all 5 water-resource categories
NWDP_ROTATION_CATEGORIES: List[Tuple[str, str]] = [
    ("Ground Water Level", "groundwater_level"),
    ("Reservoir Water Level", "reservoir_msl"),
    ("Reservoir Storage", "reservoir_storage"),
    ("Rainfall", "rainfall_daily"),
    ("River Discharge", "river_discharge"),
]


def match_documented_convention(package_name: str, title: str = "") -> Optional[str]:
    """Return a documented convention key ONLY when source identity explicitly matches."""
    blob = f"{package_name or ''} {title or ''}".lower()
    if "telangana" in blob and ("6hour" in blob or "6-hour" in blob or "telemetry" in blob):
        return "telangana_gw_6hourly"
    if "telangana" in blob and "quarter" in blob:
        return "telangana_gw_quarterly"
    if "cgwb" in blob and ("telemetry" in blob or "gwl" in blob):
        return "cgwb_gwl_telemetry"
    if "haryana" in blob and ("gw" in blob or "ground" in blob):
        return "haryana_sw_gw"
    return None

# Authoritative station coordinate registry (station_id.upper() -> (lat, lon, source_ref))
# Approximate state bounding boxes are SCREENING ONLY and never authorize auto-swapping!
AUTHORITATIVE_STATION_COORDS: Dict[str, Tuple[float, float, str]] = {}

# Approximate state bounding boxes for SCREENING suspected errors ONLY (NOT corroboration!)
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


def validate_india_coords(
    lat: float,
    lon: float,
    *,
    expected_state: Optional[str] = None,
    station_id: Optional[str] = None,
    documented_swap_source: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Validate station coordinates strictly:
      - Accepts coordinates inside India bounds as 'valid' (still flags bbox mismatch as screening warning).
      - REFUSES automatic lat/lon swaps solely from approximate state bounding boxes!
      - Accepts a swap ONLY with authoritative station metadata or documented source-column error.
      - Otherwise marks 'suspected_coordinate_error', lat=None, lon=None, coord_corrected=False.
    """
    if 6.0 <= lat <= 38.5 and 68.0 <= lon <= 98.0:
        return {"status": "valid", "lat": round(lat, 6), "lon": round(lon, 6), "coord_corrected": False}

    if 6.0 <= lon <= 38.5 and 68.0 <= lat <= 98.0:
        # 1. Check authoritative station coordinate reference
        sid_key = (station_id or "").strip().upper()
        auth = AUTHORITATIVE_STATION_COORDS.get(sid_key) if sid_key else None
        if auth and abs(auth[0] - lon) < 0.05 and abs(auth[1] - lat) < 0.05:
            return {
                "status": "swapped_corroborated_by_station_metadata",
                "lat": round(lon, 6),
                "lon": round(lat, 6),
                "coord_corrected": True,
                "corroboration": f"Matches authoritative station '{sid_key}' ({auth[2]}).",
            }
        # 2. Check explicit documented source-column error
        if documented_swap_source:
            return {
                "status": "swapped_corroborated_by_source_errata",
                "lat": round(lon, 6),
                "lon": round(lat, 6),
                "coord_corrected": True,
                "corroboration": f"Documented source column error: {documented_swap_source}",
            }
        # 3. Approximate state bbox is SCREENING ONLY — never auto-swaps!
        st_key = (expected_state or "").strip().lower()
        sb = STATE_BBOXES.get(st_key)
        bbox_hint = (
            f"Reversed point falls inside approximate '{expected_state}' screening bbox, but bbox alone does NOT corroborate station identity."
            if (sb and sb[0] <= lon <= sb[1] and sb[2] <= lat <= sb[3])
            else "Reversed point falls inside India bounds without authoritative station corroboration."
        )
        return {
            "status": "suspected_coordinate_error",
            "lat": None,
            "lon": None,
            "coord_corrected": False,
            "corroboration": f"{bbox_hint} Auto-swap REFUSED; blocked from publication.",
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
    suspected_coord_err = 0
    unresolved_conv = 0
    missing_vals = 0

    for idx, raw_row in enumerate(reader):
        if idx >= max_rows:
            break
        row = {re_clean_key(k): (v.strip() if isinstance(v, str) else v) for k, v in raw_row.items() if k is not None}
        state_val = row.get("State") or ""
        station_val = row.get("Station") or row.get("LocationName") or row.get("District") or ""
        lat_raw = _safe_float(row.get("Latitude") or row.get("latitude"))
        lon_raw = _safe_float(row.get("Longitude") or row.get("longitude"))
        if lat_raw is not None and lon_raw is not None:
            cres = validate_india_coords(lat_raw, lon_raw, expected_state=state_val, station_id=station_val)
            if cres["coord_corrected"]:
                swapped_corroborated += 1
            elif cres["status"] == "suspected_coordinate_error":
                suspected_coord_err += 1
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
        elif dataset_kind == "reservoir_storage":
            if "Storage (MCM)" in row:
                raw_val = _safe_float(row.get("Storage (MCM)"))
                unit = "MCM"
            elif "Storage (BCM)" in row:
                raw_val = _safe_float(row.get("Storage (BCM)"))
                unit = "BCM"
            elif "Current Storage" in row:
                raw_val = _safe_float(row.get("Current Storage"))
                unit = "unverified_storage_unit"
            else:
                raw_val = _safe_float(row.get("Storage"))
                unit = "unverified_storage_unit"
            norm_val = raw_val if unit in ("MCM", "BCM") else None
            norm_status = "resolved" if unit in ("MCM", "BCM") else "unresolved_convention"
            boundary = "reservoir_storage_volume"
            param_name = "Reservoir Storage"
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
            "station": station_val,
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
        "suspected_coordinate_errors": suspected_coord_err,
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
            {
                "id": x.get("id"),
                "name": x.get("name"),
                "url": x.get("url"),
                "last_modified": x.get("last_modified"),
            }
            for x in (p.get("resources") or [])
            if str(x.get("format") or "").upper() == "CSV" and x.get("url")
        ]
        pkgs.append({
            "package_id": p.get("id"),
            "name": p.get("name"),
            "title": p.get("title"),
            "organization": (p.get("organization") or {}).get("title") or (p.get("organization") or {}).get("name"),
            "license_id": p.get("license_id"),
            "csv_count": len(csv_res),
            "sample_csv_url": csv_res[0]["url"] if csv_res else None,
            "sample_resource_id": csv_res[0]["id"] if csv_res else None,
            "csv_resources": csv_res[:5],
        })
    return {"ok": True, "dataset_id": "DS-04", "total_open_count": r.get("count", 0), "packages": pkgs, "duration_ms": res.get("duration_ms", 0)}


def _classify_against_existing(
    conn,
    dataset_id: str,
    parameter: str,
    boundary_key: str,
    unit: str,
    obs_period: str,
    raw_val: float,
    *,
    station: str = "",
    resource_id: str = "",
) -> str:
    """Compare observation against existing staged + published records using station & resource identity."""
    rows = conn.execute(
        "SELECT proposed_value_text, observation_period, details_json FROM staged_observations WHERE dataset_id=? AND parameter=? AND geographic_boundary=?",
        (dataset_id, parameter, boundary_key),
    ).fetchall()
    st_low = (station or "").strip().lower()
    res_low = (resource_id or "").strip().lower()
    station_matches = []
    exact_period_matches = []
    for prop_val, per, djson in rows:
        try:
            d = json.loads(djson or "{}")
        except Exception:
            d = {}
        row_st = str(d.get("station") or "").strip().lower()
        row_res = str(d.get("resource_id") or "").strip().lower()
        if st_low and row_st != st_low:
            continue
        if res_low and row_res and row_res != res_low:
            continue
        station_matches.append((prop_val, per))
        if str(per or "").strip() == str(obs_period or "").strip():
            exact_period_matches.append(prop_val)

    if not exact_period_matches:
        return "new_reporting_period" if station_matches else "newly_discovered_observation"
    for pv in exact_period_matches:
        try:
            if abs(float(pv) - float(raw_val)) < 1e-6:
                return "existing_no_change"
        except (TypeError, ValueError):
            if str(pv).strip() == str(raw_val).strip():
                return "existing_no_change"
    return "revised_observation"


def _load_rotation_cursor(conn) -> int:
    try:
        row = conn.execute("SELECT last_result_note FROM provider_registry WHERE provider_id='nwdp'").fetchone()
        if row and row[0]:
            meta = json.loads(row[0])
            if isinstance(meta, dict) and isinstance(meta.get("rotation_cursor"), int):
                return int(meta["rotation_cursor"])
    except Exception:
        pass
    return 0


def _save_rotation_cursor(conn, cursor: int, summary: str) -> None:
    conn.execute(
        "UPDATE provider_registry SET last_checked_at=?, last_result_note=? WHERE provider_id='nwdp'",
        (sat_db.now_utc_iso(), json.dumps({"rotation_cursor": int(cursor), "summary": summary[:200]})),
    )


def monitor_live_nwdp_resources(*, query: Optional[str] = None, max_resources: int = 2, max_rows_per_csv: int = 15, rotation_override: Optional[int] = None) -> Dict[str, Any]:
    """
    Bounded ROTATING LIVE NWDP CKAN resource-level monitoring across all 5 water categories:
      groundwater_level, reservoir_msl, reservoir_storage, rainfall_daily, river_discharge.
    Strictly distinguishes:
      catalogue_retrieval_ok | numerical_resource_retrieval_ok | partial_retrieval |
      resource_size_restriction | invalid_numerical_data | no_new_observations |
      external_retrieval_failure.
    NEVER reports ok=True when all selected numerical resource downloads fail!
    """
    allowed, reason = lic.check_dataset_action_allowed("DS-04", "numerical_analysis")
    if not allowed:
        return {"ok": False, "source_mode": "live_ckan_resource_monitoring", "retrieval_classification": "license_blocked", "error": reason}

    conn = sat_db.get_sat_conn()
    try:
        cursor = _load_rotation_cursor(conn) if rotation_override is None else int(rotation_override)
        cat_idx = cursor % len(NWDP_ROTATION_CATEGORIES)
        cat_query, ds_kind = NWDP_ROTATION_CATEGORIES[cat_idx]
        if query:
            cat_query = query
        pkg_offset = (cursor // len(NWDP_ROTATION_CATEGORIES)) % 3

        pkg_res = search_open_packages(query=cat_query, rows=12)
        catalogue_ok = bool(pkg_res.get("ok"))
        if not catalogue_ok:
            _save_rotation_cursor(conn, cursor + 1, f"catalogue_fail:{cat_query}")
            conn.execute(
                "INSERT INTO retrieval_history(provider_id, dataset_id, operation, http_status, ok, items_count, error_message, retrieved_at) VALUES ('nwdp','DS-04','live_resource_monitor',NULL,0,0,?,?)",
                (f"external_retrieval_failure: {pkg_res.get('error')}", sat_db.now_utc_iso()),
            )
            conn.commit()
            return {
                "ok": False,
                "source_mode": "live_ckan_resource_monitoring",
                "catalogue_retrieval_ok": False,
                "numerical_resource_retrieval_ok": False,
                "retrieval_classification": "external_retrieval_failure",
                "category_polled": ds_kind,
                "rotation_cursor": cursor,
                "error": pkg_res.get("error") or "NWDP package_search failed",
                "resources_checked": 0,
                "resources_succeeded": 0,
                "inserted": 0,
                "deduped": 0,
            }

        pkgs = pkg_res.get("packages") or []
        if pkgs:
            start = (pkg_offset * max_resources) % len(pkgs)
            pkgs_slice = pkgs[start:] + pkgs[:start]
        else:
            pkgs_slice = []

        checked = 0
        succeeded = 0
        partial_count = 0
        size_restricted = 0
        invalid_num = 0
        inserted = 0
        deduped = 0
        unresolved = 0
        suspected_coords = 0
        classifications: Dict[str, int] = {}
        resource_logs: List[Dict[str, Any]] = []

        for pkg in pkgs_slice:
            if checked >= max_resources:
                break
            res_lic = pkg.get("license_id")
            for csv_r in (pkg.get("csv_resources") or [])[:1]:
                if checked >= max_resources:
                    break
                url = str(csv_r.get("url") or "")
                res_id = str(csv_r.get("id") or "")
                pkg_id = str(pkg.get("package_id") or "")
                ok_rl, rl_reason = lic.check_resource_permission(
                    "DS-04", "numerical_analysis",
                    resource_license_id=res_lic, package_id=pkg_id, resource_id=res_id, source_url=url,
                )
                if not ok_rl:
                    resource_logs.append({"resource_id": res_id, "package": pkg.get("name"), "ok": False, "outcome": "license_blocked", "reason": rl_reason})
                    continue
                parsed_u = urllib.parse.urlparse(url)
                if parsed_u.scheme != "https" or parsed_u.hostname not in NWDP_ALLOWED_HOSTS:
                    resource_logs.append({"resource_id": res_id, "ok": False, "outcome": "host_not_allowlisted"})
                    continue

                checked += 1
                dl = shttp.pinned_provider_request(
                    "GET", url, allowed_hosts=NWDP_ALLOWED_HOSTS,
                    timeout_s=15.0, max_bytes=MAX_LIVE_CSV_BYTES,
                    allow_partial_on_cap=True,
                )
                if not dl.get("ok"):
                    ek = dl.get("error_kind") or "external_retrieval_failure"
                    if ek == "resource_size_restriction":
                        size_restricted += 1
                    resource_logs.append({"resource_id": res_id, "package": pkg.get("name"), "ok": False, "outcome": ek, "error": dl.get("error")})
                    continue

                is_partial = bool(dl.get("partial"))
                if is_partial:
                    partial_count += 1
                conv_key = match_documented_convention(pkg.get("name", ""), pkg.get("title", "")) if ds_kind == "groundwater_level" else None
                parsed = parse_nwdp_csv_stream(
                    dl["data"], dataset_kind=ds_kind, convention_key=conv_key, max_rows=max_rows_per_csv
                )
                valid_raw = [r for r in parsed["records"] if r["raw_value"] is not None]
                if not valid_raw:
                    invalid_num += 1
                    resource_logs.append({"resource_id": res_id, "package": pkg.get("name"), "ok": False, "outcome": "invalid_numerical_data", "bytes": len(dl["data"]), "partial": is_partial})
                    continue

                succeeded += 1
                unresolved += parsed["unresolved_conventions"]
                suspected_coords += parsed["suspected_coordinate_errors"]
                res_ins = 0
                res_dup = 0
                for rec in valid_raw:
                    cls = _classify_against_existing(
                        conn, "DS-04", rec["parameter"], rec["measurement_boundary"], rec["unit"],
                        rec["acquisition_time"], rec["raw_value"],
                        station=rec["station"], resource_id=res_id,
                    )
                    classifications[cls] = classifications.get(cls, 0) + 1
                    is_valid = (rec["normalization_status"] == "resolved") and (rec["coord_flag"] == "valid")
                    q_status = "verified" if is_valid else "unresolved_needs_review"
                    dk = sat_db.build_scientific_identity_key(
                        "DS-04", rec["parameter"], f"{pkg_id}|{res_id}|{rec['station']}",
                        rec["unit"], rec["acquisition_time"], "live_ckan_v2", rec["raw_value"],
                    )
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO staged_observations(
                            dedup_key, dataset_id, provider_id, hub_name, parameter,
                            proposed_value_text, normalized_value, unit, observation_period,
                            dataset_version, geographic_boundary, scientific_classification,
                            quality_status, license_status, reason_proposed, source_url,
                            review_status, details_json, created_at
                        ) VALUES (?, 'DS-04', 'nwdp', ?, ?, ?, ?, ?, ?, 'live_ckan_v2', ?, ?, ?, 'APPROVED_FOR_PUBLIC_DISPLAY', ?, ?, 'pending', ?, ?)
                        """,
                        (
                            dk, rec["state"] or "Regional", rec["parameter"], str(rec["raw_value"]),
                            rec["normalized_value"], rec["unit"], rec["acquisition_time"],
                            rec["measurement_boundary"], cls, q_status,
                            f"Live NWDP CKAN resource ({pkg.get('name')} / {res_id})",
                            url,
                            json.dumps({
                                **rec,
                                "source_mode": "live_ckan_resource_monitoring",
                                "package_id": pkg_id,
                                "package_name": pkg.get("name"),
                                "resource_id": res_id,
                                "resource_license_id": res_lic,
                                "license_evidence": f"CKAN package_search license_id='{res_lic}' on {sat_db.now_utc_iso()}",
                                "resource_last_modified": csv_r.get("last_modified"),
                                "convention_key_used": conv_key,
                                "partial_stream": is_partial,
                                "data_origin": "Ground-station / Telemetry / Manual Gauge (NWIC CKAN live resource)",
                            }, ensure_ascii=False),
                            sat_db.now_utc_iso(),
                        ),
                    )
                    if cur.rowcount:
                        inserted += 1
                        res_ins += 1
                    else:
                        deduped += 1
                        res_dup += 1
                resource_logs.append({
                    "resource_id": res_id, "package_id": pkg_id, "package": pkg.get("name"),
                    "license_id": res_lic, "convention_key": conv_key, "ok": True,
                    "outcome": "partial_retrieval" if is_partial else "numerical_resource_retrieval_ok",
                    "inserted": res_ins, "deduped": res_dup, "bytes": len(dl["data"]), "partial": is_partial,
                })

        if checked == 0:
            r_class = "no_new_observations"
            overall_ok = True
        elif succeeded == 0:
            if size_restricted > 0 and invalid_num == 0:
                r_class = "resource_size_restriction"
            elif invalid_num > 0:
                r_class = "invalid_numerical_data"
            else:
                r_class = "external_retrieval_failure"
            overall_ok = False
        elif inserted == 0:
            r_class = "no_new_observations" if partial_count == 0 else "partial_retrieval"
            overall_ok = True
        else:
            r_class = "partial_retrieval" if partial_count > 0 else "numerical_resource_retrieval_ok"
            overall_ok = True

        _save_rotation_cursor(conn, cursor + 1, f"{ds_kind}:{r_class}:ins={inserted}")
        conn.execute(
            "INSERT INTO retrieval_history(provider_id, dataset_id, operation, http_status, ok, items_count, error_message, retrieved_at) VALUES ('nwdp','DS-04','live_resource_monitor',200,?,?,?,?)",
            (int(overall_ok), inserted + deduped, None if overall_ok else r_class, sat_db.now_utc_iso()),
        )
        conn.commit()
        return {
            "ok": overall_ok,
            "source_mode": "live_ckan_resource_monitoring",
            "catalogue_retrieval_ok": catalogue_ok,
            "numerical_resource_retrieval_ok": succeeded > 0,
            "retrieval_classification": r_class,
            "category_polled": ds_kind,
            "rotation_cursor": cursor,
            "next_rotation_cursor": cursor + 1,
            "total_open_packages_found": pkg_res.get("total_open_count", 0),
            "resources_checked": checked,
            "resources_succeeded": succeeded,
            "partial_resources": partial_count,
            "size_restricted_resources": size_restricted,
            "invalid_numerical_resources": invalid_num,
            "inserted": inserted,
            "deduped": deduped,
            "unresolved_conventions": unresolved,
            "suspected_coordinate_errors": suspected_coords,
            "classifications": classifications,
            "resource_logs": resource_logs,
        }
    finally:
        conn.close()


def ingest_verified_phase23b_samples(samples_dir: Path, *, max_per_file: int = 40) -> Dict[str, Any]:
    """
    HISTORICAL SAMPLE INGESTION ONLY — distinct from live CKAN monitoring!
    Never reported as live discovery of updated water observations.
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
    suspected_err = 0
    try:
        for fname, kind, conv_key, hub_hint in mapping:
            matches = list(samples_dir.rglob(fname))
            if not matches:
                continue
            parsed = parse_nwdp_csv_stream(matches[0].read_bytes(), dataset_kind=kind, convention_key=conv_key, max_rows=max_per_file)
            swapped_corr += parsed["swapped_coords_corroborated"]
            suspected_err += parsed["suspected_coordinate_errors"]
            unresolved_count += parsed["unresolved_conventions"]
            for rec in parsed["records"]:
                if rec["raw_value"] is None:
                    continue
                is_valid_stage = (rec["normalization_status"] == "resolved") and (rec["coord_flag"] in ("valid", "swapped_corroborated_by_station_metadata", "swapped_corroborated_by_source_errata"))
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
                    ) VALUES (?, 'DS-04', 'nwdp', ?, ?, ?, ?, ?, ?, 'phase23b_csv_v1', ?, 'historical_sample_ingested', ?, 'APPROVED_FOR_PUBLIC_DISPLAY', ?, 'https://nwdp.nwic.gov.in/', 'pending', ?, ?)
                    """,
                    (
                        dk, hub_hint, rec["parameter"], str(rec["raw_value"]), rec["normalized_value"],
                        rec["unit"], rec["acquisition_time"], rec["measurement_boundary"], q_status,
                        f"Historical Phase 23B numerical NWDP sample ({fname})",
                        json.dumps({**rec, "source_mode": "historical_phase23b_local_samples", "data_origin": "Ground-station / Telemetry / Manual Gauge (NWIC/CGWB/CWC/State GW)", "source_file": fname}, ensure_ascii=False),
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
            "source_mode": "historical_phase23b_local_samples",
            "inserted": inserted,
            "deduped": deduped,
            "unresolved_conventions": unresolved_count,
            "swapped_coords_corroborated": swapped_corr,
            "suspected_coordinate_errors": suspected_err,
        }
    finally:
        conn.close()
