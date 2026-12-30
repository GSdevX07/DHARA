"""
Phase 23 Final — Hardened data.gov.in CPCB Real-Time Air Quality Client (DS-07)
==============================================================================
Scientific corrections applied:
  1. Resource 3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69 does NOT supply inline unit
     metadata, and observed CO values (e.g., 14-40) conflict with typical ambient
     mg/m3 levels. Therefore raw numerical values are preserved verbatim with:
       - unit = None
       - measurement_type = "unverified"
       - unit_display = "Unit unverified"
       - official_aqi = None
     Values are labelled NEITHER confirmed concentrations NOR confirmed AQI sub-indices.
  2. Rejects future-dated station observation timestamps (timestamp_valid = False).
  3. Recalculates observation age & staleness (> 6h) whenever serving cached payloads!
  4. Preserves DNS-pinned certifi-verified satellite_http transport.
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
FUTURE_TOLERANCE_HOURS = 0.05  # 3 minutes clock-skew tolerance
GODL_ATTRIBUTION = "CPCB CAAQMS via Open Government Data (OGD) Platform India (data.gov.in) — Licensed under GODL-India"

UNVERIFIED_UNIT_NOTE = (
    "Unit unverified: OGD resource 3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69 omits inline unit metadata. "
    "Raw API values are preserved verbatim — neither confirmed physical concentrations nor confirmed AQI "
    "sub-indices. Composite AQI is not computed."
)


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
    """
    Parse CPCB IST observation timestamp ('DD-MM-YYYY HH:MM:SS').
    Rejects future-dated timestamps (beyond small clock-skew tolerance).
    """
    if not station_ts:
        return {
            "station_obs_utc": None,
            "age_hours": None,
            "is_stale": True,
            "is_future_dated": False,
            "timestamp_valid": False,
            "freshness_label": "Invalid/Missing Timestamp",
        }
    now = now_utc or datetime.now(timezone.utc)
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    for fmt in ("%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            dt_ist = datetime.strptime(station_ts.strip(), fmt).replace(tzinfo=ist_tz)
            dt_utc = dt_ist.astimezone(timezone.utc)
            raw_age_h = (now - dt_utc).total_seconds() / 3600.0
            if raw_age_h < -FUTURE_TOLERANCE_HOURS:
                return {
                    "station_obs_utc": dt_utc.isoformat(),
                    "age_hours": round(raw_age_h, 2),
                    "is_stale": True,
                    "is_future_dated": True,
                    "timestamp_valid": False,
                    "freshness_label": "Rejected (Future Timestamp)",
                }
            age_h = round(max(0.0, raw_age_h), 2)
            stale = age_h > STALE_AFTER_HOURS
            return {
                "station_obs_utc": dt_utc.isoformat(),
                "age_hours": age_h,
                "is_stale": stale,
                "is_future_dated": False,
                "timestamp_valid": True,
                "freshness_label": "Stale" if stale else "Recent",
            }
        except ValueError:
            continue
    return {
        "station_obs_utc": None,
        "age_hours": None,
        "is_stale": True,
        "is_future_dated": False,
        "timestamp_valid": False,
        "freshness_label": "Invalid/Missing Timestamp",
    }


def recompute_cached_freshness(payload: Dict[str, Any], *, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """Always recompute age, staleness, future-date rejection & unverified-unit contract on cached payloads."""
    now = now_utc or datetime.now(timezone.utc)
    stale_count = 0
    future_count = 0
    out_records = []
    for rec in (payload.get("records") or []):
        ts = str(rec.get("station_observation_time") or rec.get("last_update") or "").strip()
        fresh = assess_station_freshness(ts, now_utc=now)
        if fresh["is_stale"]:
            stale_count += 1
        if fresh["is_future_dated"]:
            future_count += 1
        out_records.append({
            **rec,
            "station_obs_utc": fresh["station_obs_utc"],
            "age_hours": fresh["age_hours"],
            "is_stale": fresh["is_stale"],
            "is_future_dated": fresh["is_future_dated"],
            "timestamp_valid": fresh["timestamp_valid"],
            "freshness_label": fresh["freshness_label"],
            "unit": None,
            "measurement_type": "unverified",
            "unit_display": "Unit unverified",
            "official_aqi": None,
            "aqi_note": UNVERIFIED_UNIT_NOTE,
        })
    return {
        **payload,
        "records": out_records,
        "stale_count": stale_count,
        "future_timestamp_rejected_count": future_count,
        "measurement_type": "unverified",
        "unit_status": "unverified",
        "unit_note": UNVERIFIED_UNIT_NOTE,
        "freshness_recomputed_at": now.replace(microsecond=0).isoformat(),
    }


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

    cache_key = f"cpcb_v3:{(city or 'ALL').strip().lower()}:{int(limit)}"
    legacy_cache_key = f"cpcb_v2:{(city or 'ALL').strip().lower()}:{int(limit)}"
    conn = sat_db.get_sat_conn()
    try:
        if use_cache:
            row = conn.execute(
                "SELECT payload_json, fetched_at_epoch FROM cpcb_aqi_cache WHERE cache_key IN (?, ?) ORDER BY fetched_at_epoch DESC LIMIT 1",
                (cache_key, legacy_cache_key),
            ).fetchone()
            if row and (time.time() - float(row["fetched_at_epoch"])) < CACHE_TTL_SECONDS:
                cached = json.loads(row["payload_json"])
                cached = recompute_cached_freshness(cached)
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
        field_meta = data.get("field") or []
        has_unit_field = any(
            isinstance(f, dict) and "unit" in str(f.get("id") or f.get("name") or "").lower()
            for f in field_meta
        )

        seen: set[tuple[str, str, str]] = set()
        cleaned: List[Dict[str, Any]] = []
        na_count = 0
        dup_count = 0
        stale_count = 0
        future_count = 0
        now_dt = datetime.now(timezone.utc)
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
            fresh = assess_station_freshness(ts, now_utc=now_dt)
            if fresh["is_stale"]:
                stale_count += 1
            if fresh["is_future_dated"]:
                future_count += 1
            # Strictly keep unit=None & measurement_type="unverified" unless inline schema confirms unit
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
                "is_future_dated": fresh["is_future_dated"],
                "timestamp_valid": fresh["timestamp_valid"],
                "freshness_label": fresh["freshness_label"],
                "pollutant_id": pollutant,
                "min_value": min_v,
                "max_value": max_v,
                "avg_value": avg_v,
                "unit": None,
                "measurement_type": "unverified",
                "unit_display": "Unit unverified",
                "official_aqi": None,
                "data_origin": "Ground-station CAAQMS feed (CPCB via data.gov.in; live authorized public feed)",
                "aqi_note": UNVERIFIED_UNIT_NOTE,
            })

        result = {
            "ok": True,
            "dataset_id": "DS-07",
            "feed_type": "live_authorized_public_feed",
            "resource_id": CPCB_RESOURCE_ID,
            "resource_has_inline_unit_field": has_unit_field,
            "measurement_type": "unverified",
            "unit_status": "unverified",
            "unit_note": UNVERIFIED_UNIT_NOTE,
            "source": "CPCB Real-Time Air Quality (data.gov.in)",
            "attribution": GODL_ATTRIBUTION,
            "license": "GODL-India",
            "city_filter": city,
            "total_available": data.get("total"),
            "records_returned": len(cleaned),
            "na_avg_count": na_count,
            "stale_count": stale_count,
            "future_timestamp_rejected_count": future_count,
            "duplicates_removed": dup_count,
            "duration_ms": res.get("duration_ms", 0),
            "retrieved_at": sat_db.now_utc_iso(),
            "freshness_recomputed_at": now_dt.replace(microsecond=0).isoformat(),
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
