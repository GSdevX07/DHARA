"""
Phase 23 — NWDP National Water Data Portal CKAN Client (DS-04)
==============================================================
Verified endpoint: https://nwdp.nwic.gov.in/api/3/action/package_search
Enforces ALL Phase 23B mandatory ETL safeguards:
  - Always filters fq=license_id:other-open (rejects non-open packages).
  - Handles UTF-8 BOM (utf-8-sig) and embedded CSV header newlines (newline='').
  - Validates India coordinate bounds (6.0<=lat<=38.5, 68.0<=lon<=98.0); detects & flags
    swapped lat/lon (e.g., Delhi SW GW CSV) preserving raw values and correction history.
  - Normalizes mixed groundwater depth sign conventions (+mbgl manual vs -mbgl telemetry)
    to positive mbgl while preserving raw_sign_preserved.
  - Keeps reservoir water level (m MSL) strictly distinct from GW depth (mbgl) and
    CGWB extraction-stage classifications.
  - Streaming bounded CSV reads (never downloads 409 MB files unconditionally).
"""

from __future__ import annotations

import csv
import io
import json
import ssl
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

import certifi

from . import satellite_db as sat_db
from . import satellite_license_registry as lic

NWDP_API_BASE = "https://nwdp.nwic.gov.in/api/3/action"


def validate_india_coords(lat: float, lon: float) -> Tuple[bool, bool]:
    """Return (is_valid_india, is_swapped_lat_lon)."""
    if 6.0 <= lat <= 38.5 and 68.0 <= lon <= 98.0:
        return True, False
    if 6.0 <= lon <= 38.5 and 68.0 <= lat <= 98.0:
        return False, True
    return False, False


def normalize_gwl_mbgl(raw_val: float) -> Tuple[float, str]:
    """Normalize +mbgl / -mbgl depth below ground level to positive mbgl preserving original sign convention."""
    f = float(raw_val)
    sign_tag = "positive_mbgl_manual" if f >= 0 else "negative_mbgl_telemetry"
    return round(abs(f), 4), sign_tag


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip()
    if s.lower() in ("", "-", "na", "null", "no", "n/a", "none"):
        return None
    try:
        f = float(s.replace(",", ""))
        return f if (f == f and abs(f) < 1e9) else None
    except ValueError:
        return None


def parse_nwdp_csv_stream(csv_bytes: bytes, *, dataset_kind: str = "groundwater_level", max_rows: int = 100) -> Dict[str, Any]:
    """
    Robust Phase 23B NWDP CSV parser:
      - Strips UTF-8 BOM (utf-8-sig)
      - Handles embedded newlines in quoted headers
      - Detects & corrects swapped lat/lon ONLY when swapped coordinates land inside India
      - Normalizes groundwater depth signs while keeping reservoir MSL separate
    """
    text = csv_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    records: List[Dict[str, Any]] = []
    swapped_count = 0
    missing_val_count = 0
    invalid_coord_count = 0

    for idx, raw_row in enumerate(reader):
        if idx >= max_rows:
            break
        row = {re_clean_key(k): (v.strip() if isinstance(v, str) else v) for k, v in raw_row.items() if k is not None}
        lat_raw = _safe_float(row.get("Latitude") or row.get("latitude"))
        lon_raw = _safe_float(row.get("Longitude") or row.get("longitude"))
        lat_out, lon_out, coord_corrected, coord_flag = None, None, False, "missing"
        if lat_raw is not None and lon_raw is not None:
            ok, swapped = validate_india_coords(lat_raw, lon_raw)
            if ok:
                lat_out, lon_out, coord_flag = lat_raw, lon_raw, "valid"
            elif swapped:
                lat_out, lon_out, coord_corrected, coord_flag = lon_raw, lat_raw, True, "swapped_lat_lon_corrected"
                swapped_count += 1
            else:
                coord_flag = "out_of_india_bounds"
                invalid_coord_count += 1

        # Identify measurement column strictly by dataset_kind
        raw_val = None
        norm_val = None
        raw_sign = None
        unit = ""
        boundary = ""
        if dataset_kind == "reservoir_msl":
            raw_val = _safe_float(row.get("Water Level (M)") or row.get("Water Level (m)"))
            norm_val = raw_val
            unit = "m MSL"
            boundary = "reservoir_surface_elevation_msl"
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
                norm_val, raw_sign = normalize_gwl_mbgl(raw_val)
            unit = "m bgl"
            boundary = "groundwater_depth_below_ground_level"

        if raw_val is None:
            missing_val_count += 1

        records.append({
            "station": row.get("Station") or row.get("LocationName") or "",
            "agency": row.get("Agency") or "",
            "state": row.get("State") or "",
            "district": row.get("District") or row.get("DistrictName") or "",
            "raw_lat": lat_raw,
            "raw_lon": lon_raw,
            "lat": lat_out,
            "lon": lon_out,
            "coord_corrected": coord_corrected,
            "coord_flag": coord_flag,
            "acquisition_time": row.get("Data Acquisition Time") or row.get("Date") or "",
            "raw_value": raw_val,
            "normalized_value": norm_val,
            "raw_sign_preserved": raw_sign,
            "unit": unit,
            "measurement_boundary": boundary,
        })

    return {
        "records_parsed": len(records),
        "swapped_coords_corrected": swapped_count,
        "invalid_coords": invalid_coord_count,
        "missing_values": missing_val_count,
        "records": records,
    }


def re_clean_key(k: str) -> str:
    return " ".join(str(k or "").replace("\r", " ").replace("\n", " ").split())


def search_open_packages(query: str = "Ground Water Level", *, org_filter: Optional[str] = None, rows: int = 10) -> Dict[str, Any]:
    """Always enforces fq=license_id:other-open per Phase 23B contract DS-04."""
    allowed, reason = lic.check_dataset_action_allowed("DS-04", "numerical_analysis")
    if not allowed:
        return {"ok": False, "error": reason}

    fq = "license_id:other-open"
    if org_filter:
        fq += f" organization:{org_filter.strip()}"
    url = f"{NWDP_API_BASE}/package_search?" + urllib.parse.urlencode({"q": query, "fq": fq, "rows": max(1, min(int(rows), 50))})
    ctx = ssl.create_default_context(cafile=certifi.where())
    req = urllib.request.Request(url, headers={"User-Agent": "DHARA-Research/2.3", "Accept": "application/json"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=20.0, context=ctx) as resp:
            data = json.loads(resp.read(4 * 1024 * 1024).decode("utf-8", errors="replace"))
        dur = int((time.monotonic() - t0) * 1000)
        res = data.get("result") or {}
        pkgs = []
        for p in (res.get("results") or []):
            if str(p.get("license_id") or "") != "other-open":
                continue  # Double gate: never allow non-open packages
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
        return {"ok": True, "dataset_id": "DS-04", "total_open_count": res.get("count", 0), "packages": pkgs, "duration_ms": dur}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:180]}"}
