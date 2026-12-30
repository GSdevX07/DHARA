"""
Phase 23 — data.gov.in CPCB Real-Time Air Quality (NAQI) Client (DS-07)
======================================================================
Verified endpoint: https://api.data.gov.in/resource/3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69
License: Government Open Data License - India (GODL-India)
Protections:
  - Reads DATA_GOV_IN_API_KEY strictly on backend (never exposed to frontend or logs).
  - Server-side SQLite TTL cache (45 minutes) to preserve free API quota.
  - Coerces 'NA', '-', '', 'NULL' to None (never 0!).
  - NEVER equates raw pollutant concentration with AQI.
  - Validates coordinates within India bounds and deduplicates station+pollutant records.
"""

from __future__ import annotations

import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

import certifi

from . import satellite_db as sat_db
from . import satellite_license_registry as lic

CPCB_RESOURCE_ID = "3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69"
CPCB_ENDPOINT = f"https://api.data.gov.in/resource/{CPCB_RESOURCE_ID}"
CACHE_TTL_SECONDS = 45 * 60
GODL_ATTRIBUTION = "CPCB CAAQMS via Open Government Data (OGD) Platform India (data.gov.in) — Licensed under GODL-India"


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

    cache_key = f"cpcb:{(city or 'ALL').strip().lower()}:{int(limit)}"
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
        ctx = ssl.create_default_context(cafile=certifi.where())
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "DHARA-Research/2.3"})
        t0 = time.monotonic()
        with urllib.request.urlopen(req, timeout=timeout_s, context=ctx) as resp:
            raw = resp.read(4 * 1024 * 1024)
            dur = int((time.monotonic() - t0) * 1000)
        data = json.loads(raw.decode("utf-8", errors="replace"))
        records_raw = data.get("records") or []

        seen: set[tuple[str, str, str]] = set()
        cleaned: List[Dict[str, Any]] = []
        na_count = 0
        dup_count = 0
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
            cleaned.append({
                "state": r.get("state"),
                "city": r.get("city"),
                "station": station,
                "latitude": lat,
                "longitude": lon,
                "coord_valid": valid_coord,
                "last_update": ts,
                "pollutant_id": pollutant,
                "min_value": min_v,
                "max_value": max_v,
                "avg_value": avg_v,
                "unit": "µg/m³ (CO in mg/m³; verify official CPCB bulletin)",
                "official_aqi": None,  # Raw pollutant feed does NOT supply official composite AQI
                "aqi_note": "Raw pollutant concentration — NOT composite AQI (do not equate pollutant value with AQI).",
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
            "duplicates_removed": dup_count,
            "duration_ms": dur,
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
            (len(cleaned), dur, result["retrieved_at"]),
        )
        conn.execute(
            "INSERT OR REPLACE INTO dataset_freshness(dataset_id, last_successful_fetch_at, latest_observation_period, freshness_status) VALUES ('DS-07', ?, ?, 'fresh')",
            (result["retrieved_at"], cleaned[0]["last_update"] if cleaned else None),
        )
        sat_db.record_quota_hit(conn, "data_gov_in", "cpcb_naqi_3b01bcb8")
        conn.commit()
        return result
    except urllib.error.HTTPError as e:
        msg = f"HTTP {e.code}"
        conn.execute("INSERT INTO retrieval_errors(provider_id, dataset_id, http_status, error_type, message, created_at) VALUES ('data_gov_in','DS-07',?,'http_error',?,?)", (e.code, msg, sat_db.now_utc_iso()))
        conn.commit()
        return {"ok": False, "status": e.code, "error": msg}
    except Exception as exc:
        msg = f"{type(exc).__name__}: {str(exc)[:180]}"
        conn.execute("INSERT INTO retrieval_errors(provider_id, dataset_id, http_status, error_type, message, created_at) VALUES ('data_gov_in','DS-07',NULL,'network_error',?,?)", (msg, sat_db.now_utc_iso()))
        conn.commit()
        return {"ok": False, "error": msg}
    finally:
        conn.close()
