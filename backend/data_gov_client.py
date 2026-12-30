"""
Phase 23B — Hardened data.gov.in CPCB Real-Time Air Quality Client (DS-07)
=========================================================================
Corrections applied:
  - Pollutant-specific verified units (CO in mg/m³; PM2.5/PM10/NO2/SO2/NH3/OZONE in µg/m³; unknown -> None)
  - Preserves actual station_observation_time separately from retrieved_at
  - Flags stale readings (> 6 hours old)
  - Uses DNS-pinned certifi-verified satellite_http transport
  - NEVER equates pollutant concentrations with composite AQI
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, FrozenSet, List, Optional

from . import satellite_db as sat_db
from . import satellite_http as shttp
from . import satellite_license_registry as lic

CPCB_RESOURCE_ID = "3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69"
CPCB_ENDPOINT = f"https://api.data.gov.in/resource/{CPCB_RESOURCE_ID}"
DATAGOV_ALLOWED_HOSTS: FrozenSet[str] = frozenset({"api.data.gov.in"})
CACHE_TTL_SECONDS = 45 * 60
STALE_AFTER_HOURS = 6.0
GODL_ATTRIBUTION = "CPCB CAAQMS via Open Government Data (OGD) Platform India (data.gov.in) — Licensed under GODL-India"

# Official CPCB CAAQMS pollutant reporting units
POLLUTANT_UNITS: Dict[str, str] = {
    "PM2.5": "µg/m³",
    "PM10": "µg/m³",
    "NO2": "µg/m³",
    "SO2": "µg/m³",
    "NH3": "µg/m³",
    "OZONE": "µg/m³",
    "O3": "µg/m³",
    "CO": "mg/m³",
}


def get_pollutant_unit(pollutant_id: str) -> Optional[str]:
    return POLLUTANT_UNITS.get((pollutant_id or "").strip().upper())


def parse_cpcb_value(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip().upper()
    if s in ("", "NA", "NULL", "-", "N/A", "NONE"):
        return None
    try:
        f = float(s.replace(",", ""))
        return f if (f == f and abs(f) < 1e9) else None
    except ValueError:
        return None


def assess_station_freshness(station_ts: str, *, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """Parse CPCB IST observation timestamp ('DD-MM-YYYY HH:MM:SS') and flag stale readings."""
    if not station_ts:
        return {"station_obs_utc": None, "age_hours": None, "is_stale": True}
    now = now_utc or datetime.now(timezone.utc)
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    for fmt in ("%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            dt_ist = datetime.strptime(station_ts.strip(), fmt).replace(tzinfo=ist_tz)
            dt_utc = dt_ist.astimezone(timezone.utc)
            age_h = round((now - dt_utc).total_seconds() / 3600.0, 2)
            return {"station_obs_utc": dt_utc.isoformat(), "age_hours": age_h, "is_stale": age_h > STALE_AFTER_HOURS}
        except ValueError:
            continue
    return {"station_obs_utc": None, "age_hours": None, "is_stale": True}


def _validate_india_lat_lon(raw_lat: Any, raw_lon: Any) -> tuple[Optional[float], Optional[float], bool]:
    lat = parse_cpcb_value(raw_lat)
    lon = parse_cpcb_value(raw_lon)
    if lat is None or lon is None:
        return None, None, False
    if 6.0 <= lat <= 38.5 and 68.0 <= lon <= 98.0:
        return round(lat, 6), round(lon, 6), True
    return None, None, False


def fetch_cpcb_air_quality(
    *,
    city: Optional[str] = None,
    limit: int = 50,
    use_cache: bool = True,
    timeout_s: float = 25.0,
) -> Dict[str, Any]:
    allowed, reason = lic.check_dataset_action_allowed("DS-07", "numerical_analysis")
    if not allowed:
        return {"ok": False, "error": reason}

    key = os.getenv("DATA_GOV_IN_API_KEY", "").strip()
    if not key:
        return {"ok": False, "classification": "awaiting_credentials", "error": "DATA_GOV_IN_API_KEY not configured"}

    cache_key = f"cpcb_v2:{(city or 'ALL').strip().lower()}:{int(limit)}"
    conn = sat_db.get_sat_conn()
    try:
        if use_cache:
            row = conn.execute("SELECT payload_json, fetched_at_epoch FROM cpcb_aqi_cache WHERE cache_key=?", (cache_key,)).fetchone()
            if row and (time.time() - float(row["fetched_at_epoch"])) < CACHE_TTL_SECONDS:
                cached = json.loads(row["payload_json"])
                cached["from_cache"] = True
                return cached

        params: Dict[str, str] = {
            "api-key": key,
            "format": "json",
            "limit": str(max(1, min(int(limit), 100))),
        }
        if city:
            params["filters[city]"] = city.strip()

        url = f"{CPCB_ENDPOINT}?{urllib.parse.urlencode(params)}"
        res = shttp.pinned_provider_request(
            "GET", url, allowed_hosts=DATAGOV_ALLOWED_HOSTS,
            headers={"Accept": "application/json"},
            timeout_s=timeout_s,
            secret_values=(key,),
        )
        if not res["ok"]:
            conn.execute(
                "INSERT INTO retrieval_errors(provider_id, dataset_id, http_status, error_type, message, created_at) VALUES ('data_gov_in','DS-07',?,'network_error',?,?)",
                (res.get("status"), str(res.get("error")), sat_db.now_utc_iso()),
            )
            conn.commit()
            return {"ok": False, "status": res.get("status"), "error": res.get("error")}

        data = json.loads(res["data"].decode("utf-8", errors="replace"))
        records_raw = data.get("records") or []

        seen: set[tuple[str, str, str]] = set()
        cleaned: List[Dict[str, Any]] = []
        na_count = 0
        dup_count = 0
        stale_count = 0
        for r in records_raw:
            station = str(r.get("station") or "").strip()
            pollutant = str(r.get("pollutant_id") or "").strip().upper()
            ts = str(r.get("last_update") or "").strip()
            dk = (station.lower(), pollutant, ts)
            if dk in seen:
                dup_count += 1
                continue
            seen.add(dk)
            avg_v = parse_cpcb_value(r.get("avg_value"))
            min_v = parse_cpcb_value(r.get("min_value"))
            max_v = parse_cpcb_value(r.get("max_value"))
            if avg_v is None:
                na_count += 1
            lat, lon, valid_coord = _validate_india_lat_lon(r.get("latitude"), r.get("longitude"))
            fresh = assess_station_freshness(ts)
            if fresh["is_stale"]:
                stale_count += 1
            unit = get_pollutant_unit(pollutant)
            cleaned.append({
                "state": r.get("state"),
                "city": r.get("city"),
                "station": station,
                "latitude": lat,
                "longitude": lon,
                "coord_valid": valid_coord,
                "station_observation_time": ts,
                "station_obs_utc": fresh["station_obs_utc"],
                "age_hours": fresh["age_hours"],
                "is_stale": fresh["is_stale"],
                "pollutant_id": pollutant,
                "min_value": min_v,
                "max_value": max_v,
                "avg_value": avg_v,
                "unit": unit,
                "official_aqi": None,
                "data_origin": "Ground-station CAAQMS continuous air quality monitor (CPCB)",
                "aqi_note": "Raw pollutant concentration — NOT composite AQI.",
            })

        result = {
            "ok": True,
            "dataset_id": "DS-07",
            "source": "CPCB Real-Time Air Quality (data.gov.in)",
            "attribution": GODL_ATTRIBUTION,
            "license": "GODL-India",
            "city_filter": city,
            "total_available": data.get("total"),
            "records_returned": len(cleaned),
            "na_avg_count": na_count,
            "stale_count": stale_count,
            "duplicates_removed": dup_count,
            "duration_ms": res.get("duration_ms", 0),
            "retrieved_at": sat_db.now_utc_iso(),
            "from_cache": False,
            "records": cleaned,
        }
        conn.execute(
            "INSERT OR REPLACE INTO cpcb_aqi_cache(cache_key, payload_json, fetched_at_epoch, fetched_at_iso) VALUES (?,?,?,?)",
            (cache_key, json.dumps(result, ensure_ascii=False), time.time(), result["retrieved_at"]),
        )
        conn.execute(
            "INSERT INTO retrieval_history(provider_id, dataset_id, operation, http_status, ok, items_count, duration_ms, retrieved_at) VALUES ('data_gov_in','DS-07','fetch_cpcb_aqi',200,1,?,?,?)",
            (len(cleaned), res.get("duration_ms", 0), result["retrieved_at"]),
        )
        conn.execute(
            "INSERT OR REPLACE INTO dataset_freshness(dataset_id, last_successful_fetch_at, latest_observation_period, freshness_status) VALUES ('DS-07', ?, ?, 'fresh')",
            (result["retrieved_at"], cleaned[0]["station_observation_time"] if cleaned else None),
        )
        sat_db.record_quota_hit(conn, "data_gov_in", "cpcb_naqi_3b01bcb8")
        conn.commit()
        return result
    finally:
        conn.close()
