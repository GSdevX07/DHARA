"""
Phase 4 Audited Live GIS & Environmental Data Collector (fetch_live_gis_and_env.py)

Retrieves legally accessible, live environmental datasets across USA, Singapore, and India:
  1. USGS Water Data OGC API v1 (api.waterdata.usgs.gov/ogcapi/v1/collections/field-measurements/items
     & /daily/items) — Verified parameter codes ONLY:
       - 72019: Groundwater depth below land surface (ft)
       - 62610 / 62611: Groundwater elevation NAVD88 (ft)
       - 00060: Surface water stream discharge (ft^3/s)
       - 00065: Surface water gage height (ft)
  2. Singapore NEA Real-Time APIs v2 (api-open.data.gov.sg/v2/real-time/api/):
       - rainfall (mm, 5-min reading)
       - air-temperature (deg C)
       - relative-humidity (%)
  3. NASA POWER Climatology API (power.larc.nasa.gov/api/temporal/climatology/point):
       - PRECTOTCORR (annual mean precipitation, mm/day)
       - T2M (annual mean 2m air temperature, deg C)
       - RH2M (annual mean 2m relative humidity, %)
     Queried strictly at verified facility/campus coordinates in India, Singapore, and USA.

Task 3 Guardrails Enforced:
  - NEVER converts missing/null rainfall or sensor values into 0 (skips & logs).
  - Validates response schemas, coordinate bounds, finite numeric values, and timestamps.
  - Preserves original units and full source provenance URLs.
  - Idempotent ingestion via UNIQUE(source_system, station_id, parameter, observed_at).
  - Logs per-source success, partial failures, skipped/duplicate counts to SQLite `ingestion_runs`
    and `data/ingestion_audit_log.json`.
  - Computes real Haversine spatial matching between verified sites (`nearest_dc_eligible=1`)
    and retrieved environmental stations, populating `facility_environmental_matches` and
    exporting `data/geojson/environmental_observations.geojson`.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
DB_PATH = BASE_DIR / "data" / "sustainability_platform.db"
GEOJSON_PATH = BASE_DIR / "data" / "geojson" / "environmental_observations.geojson"
LOG_PATH = BASE_DIR / "data" / "ingestion_audit_log.json"

USER_AGENT = (
    "Mozilla/5.0 (compatible; Google-Agent; "
    "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
)
BASE_HEADERS = {"User-Agent": USER_AGENT}

USGS_FIELD_URL = "https://api.waterdata.usgs.gov/ogcapi/v1/collections/field-measurements/items"
USGS_DAILY_URL = "https://api.waterdata.usgs.gov/ogcapi/v1/collections/daily/items"
NEA_ENDPOINTS = {
    "rainfall": ("https://api-open.data.gov.sg/v2/real-time/api/rainfall", "rainfall_5min", "mm", "Rainfall"),
    "air-temperature": ("https://api-open.data.gov.sg/v2/real-time/api/air-temperature", "air_temperature", "deg C", "Temperature"),
    "relative-humidity": ("https://api-open.data.gov.sg/v2/real-time/api/relative-humidity", "relative_humidity", "%", "Humidity"),
}
NASA_POWER_URL = "https://power.larc.nasa.gov/api/temporal/climatology/point"

# Verified USGS parameter codes -> (canonical parameter, category, expected default unit)
VERIFIED_USGS_PARAMS: Dict[str, Tuple[str, str, str]] = {
    "72019": ("groundwater_depth_below_lsd", "Groundwater", "ft"),
    "62610": ("groundwater_elevation_ngvd29", "Groundwater", "ft"),
    "62611": ("groundwater_elevation_navd88", "Groundwater", "ft"),
    "00060": ("stream_discharge", "Surface Water", "ft^3/s"),
    "00065": ("stream_gage_height", "Surface Water", "ft"),
}

# Verified US hub bounding boxes (west, south, east, north) around verified campuses
US_HUB_BBOXES = [
    ("Council Bluffs, IA", "-96.4,40.9,-95.2,41.6"),
    ("The Dalles, OR", "-121.6,45.3,-120.7,45.9"),
    ("Douglas County, GA", "-85.0,33.4,-84.2,34.1"),
    ("Pryor, OK", "-95.7,35.9,-94.9,36.6"),
    ("Mesa, AZ", "-112.1,33.0,-111.2,33.7"),
]


def _validate_observation(obs: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """Validate finite value, non-null value, coordinate bounds, and non-empty timestamp."""
    val = obs.get("value")
    if val is None or isinstance(val, bool):
        return False, "missing_or_null_value"
    try:
        fval = float(val)
    except (TypeError, ValueError):
        return False, "non_numeric_value"
    if not math.isfinite(fval):
        return False, "non_finite_value"
    obs["value"] = fval

    lat, lon = obs.get("latitude"), obs.get("longitude")
    if lat is None or lon is None:
        return False, "missing_coordinates"
    try:
        flat, flon = float(lat), float(lon)
    except (TypeError, ValueError):
        return False, "non_numeric_coordinates"
    if not (math.isfinite(flat) and math.isfinite(flon)):
        return False, "non_finite_coordinates"
    if not (-90.0 <= flat <= 90.0 and -180.0 <= flon <= 180.0):
        return False, "coordinates_out_of_bounds"
    obs["latitude"], obs["longitude"] = flat, flon

    ts = str(obs.get("observed_at") or "").strip()
    if not ts or len(ts) < 8:
        return False, "invalid_timestamp"
    obs["observed_at"] = ts

    if not str(obs.get("unit") or "").strip():
        return False, "missing_unit"
    return True, None


def ensure_phase4_tables(conn: sqlite3.Connection) -> None:
    """Create Phase 4 separately-versioned environmental tables without modifying frozen v4 tables."""
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS environmental_observations_v4 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_system TEXT NOT NULL,
        category TEXT NOT NULL,
        station_id TEXT NOT NULL,
        station_name TEXT,
        country TEXT NOT NULL,
        latitude REAL NOT NULL,
        longitude REAL NOT NULL,
        parameter TEXT NOT NULL,
        parameter_code TEXT,
        value REAL NOT NULL,
        unit TEXT NOT NULL,
        observed_at TEXT NOT NULL,
        source_url TEXT NOT NULL,
        ingested_at TEXT NOT NULL,
        UNIQUE(source_system, station_id, parameter, observed_at)
    );

    CREATE TABLE IF NOT EXISTS facility_environmental_matches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        record_id TEXT NOT NULL REFERENCES entities(record_id),
        observation_id INTEGER NOT NULL REFERENCES environmental_observations_v4(id),
        category TEXT NOT NULL,
        distance_km REAL NOT NULL,
        matched_at TEXT NOT NULL,
        UNIQUE(record_id, observation_id)
    );

    CREATE TABLE IF NOT EXISTS ingestion_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_timestamp TEXT NOT NULL,
        source_system TEXT NOT NULL,
        status TEXT NOT NULL,
        fetched_count INTEGER NOT NULL,
        inserted_count INTEGER NOT NULL,
        duplicate_count INTEGER NOT NULL,
        skipped_invalid_count INTEGER NOT NULL,
        details TEXT
    );
    """)
    # Keep legacy environmental_observations synced cleanly with a unique index for backward compatibility
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_env_obs_unique
        ON environmental_observations(source_system, station_id, parameter, observed_at)
    """)
    conn.commit()


def fetch_usgs_observations() -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    headers = {**BASE_HEADERS, "Accept": "application/geo+json"}
    api_key = os.getenv("USGS_API_KEY", "").strip()
    if api_key:
        headers["X-Api-Key"] = api_key

    records: List[Dict[str, Any]] = []
    errors: List[str] = []
    skipped = 0

    for hub_name, bbox in US_HUB_BBOXES:
        # 1. Groundwater discrete field measurements (verified code 72019)
        for endpoint, pcode in [(USGS_FIELD_URL, "72019"), (USGS_DAILY_URL, "00060")]:
            try:
                params = {
                    "bbox": bbox,
                    "parameter_code": pcode,
                    "time": "2020-01-01/..",
                    "limit": 4,
                    "f": "json",
                }
                r = requests.get(endpoint, params=params, headers=headers, timeout=20)
                r.raise_for_status()
                body = r.json()
                if body.get("type") != "FeatureCollection" or not isinstance(body.get("features"), list):
                    errors.append(f"{hub_name} ({pcode}): unexpected schema")
                    continue
                for feat in body["features"]:
                    props = feat.get("properties") or {}
                    geom = feat.get("geometry") or {}
                    coords = geom.get("coordinates") or [None, None]
                    actual_code = str(props.get("parameter_code") or "").strip()
                    if actual_code not in VERIFIED_USGS_PARAMS:
                        skipped += 1
                        continue
                    canon_param, cat, fallback_unit = VERIFIED_USGS_PARAMS[actual_code]
                    raw_val = props.get("value")
                    if raw_val is None or str(raw_val).strip() == "":
                        skipped += 1
                        continue
                    obs = {
                        "source_system": "USGS Water Data OGC API v1",
                        "category": cat,
                        "station_id": str(props.get("monitoring_location_id") or "").strip(),
                        "station_name": f"{hub_name} ({props.get('observing_procedure') or canon_param})",
                        "country": "USA",
                        "latitude": coords[1],
                        "longitude": coords[0],
                        "parameter": canon_param,
                        "parameter_code": actual_code,
                        "value": raw_val,
                        "unit": str(props.get("unit_of_measure") or fallback_unit).strip(),
                        "observed_at": str(props.get("time") or "").strip(),
                        "source_url": endpoint,
                    }
                    ok, _ = _validate_observation(obs)
                    if ok and obs["station_id"]:
                        records.append(obs)
                    else:
                        skipped += 1
            except Exception as exc:
                errors.append(f"{hub_name} ({pcode}): {exc}")

    status = "success" if records and not errors else ("partial_failure" if records else "failed")
    return records, {"status": status, "fetched": len(records), "skipped": skipped, "errors": errors}


def fetch_nea_singapore() -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    errors: List[str] = []
    skipped = 0

    for ep_key, (url, param_name, default_unit, category) in NEA_ENDPOINTS.items():
        try:
            r = requests.get(url, headers=BASE_HEADERS, timeout=20)
            r.raise_for_status()
            body = r.json()
            data = body.get("data")
            if not isinstance(data, dict) or not isinstance(data.get("stations"), list) or not isinstance(data.get("readings"), list):
                errors.append(f"NEA {ep_key}: unexpected response schema")
                continue
            unit = str(data.get("readingUnit") or default_unit).strip()
            stations = {s["id"]: s for s in data["stations"] if isinstance(s, dict) and s.get("id")}
            for block in data["readings"][:1]:
                ts = str(block.get("timestamp") or "").strip()
                for item in (block.get("data") or [])[:12]:
                    # CRITICAL Task 3 rule: NEVER convert missing/None rainfall into 0!
                    raw_val = item.get("value")
                    if raw_val is None:
                        skipped += 1
                        continue
                    sid = str(item.get("stationId") or "").strip()
                    st = stations.get(sid, {})
                    loc = st.get("location") or {}
                    obs = {
                        "source_system": "Singapore NEA Real-Time API v2",
                        "category": category,
                        "station_id": sid,
                        "station_name": str(st.get("name") or sid),
                        "country": "Singapore",
                        "latitude": loc.get("latitude"),
                        "longitude": loc.get("longitude"),
                        "parameter": param_name,
                        "parameter_code": ep_key,
                        "value": raw_val,
                        "unit": unit,
                        "observed_at": ts,
                        "source_url": url,
                    }
                    ok, _ = _validate_observation(obs)
                    if ok and sid:
                        records.append(obs)
                    else:
                        skipped += 1
        except Exception as exc:
            errors.append(f"NEA {ep_key}: {exc}")

    status = "success" if records and not errors else ("partial_failure" if records else "failed")
    return records, {"status": status, "fetched": len(records), "skipped": skipped, "errors": errors}


def fetch_nasa_power_climatology(conn: sqlite3.Connection) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Fetch NASA POWER verified 20-year climatology (Rainfall, Temp, Humidity) at verified facility hubs."""
    sites = conn.execute(
        "SELECT record_id, facility_name, country, city, latitude, longitude "
        "FROM entities WHERE nearest_dc_eligible = 1 AND parent_entity_id IS NULL "
        "ORDER BY record_id"
    ).fetchall()
    # Select representative verified sites covering India, Singapore, and USA
    target_ids = {"IN-MH-01", "IN-MH-02", "IN-TG-01", "SG-01", "US-IA-01C", "US-OR-01D", "US-GA-01", "US-OK-01", "US-AZ-01"}
    selected = [s for s in sites if s[0] in target_ids]

    records: List[Dict[str, Any]] = []
    errors: List[str] = []
    skipped = 0

    param_map = {
        "PRECTOTCORR": ("annual_mean_rainfall_climatology", "Rainfall", "mm/day"),
        "T2M": ("annual_mean_temperature_climatology", "Temperature", "deg C"),
        "RH2M": ("annual_mean_humidity_climatology", "Humidity", "%"),
    }

    for rec_id, name, country, city, lat, lon in selected:
        try:
            params = {
                "parameters": "PRECTOTCORR,T2M,RH2M",
                "community": "RE",
                "longitude": lon,
                "latitude": lat,
                "format": "JSON",
            }
            r = requests.get(NASA_POWER_URL, params=params, headers=BASE_HEADERS, timeout=20)
            r.raise_for_status()
            body = r.json()
            p_dict = (body.get("properties") or {}).get("parameter")
            if not isinstance(p_dict, dict):
                errors.append(f"NASA POWER {rec_id}: unexpected schema")
                continue
            for p_code, (canon_param, cat, unit) in param_map.items():
                ann = (p_dict.get(p_code) or {}).get("ANN")
                if ann is None or ann == -999 or ann == -999.0:
                    skipped += 1
                    continue
                obs = {
                    "source_system": "NASA POWER Climatology API (v2)",
                    "category": cat,
                    "station_id": f"NASA-POWER-{rec_id}",
                    "station_name": f"{city}, {country} (NASA POWER Grid Cell)",
                    "country": country,
                    "latitude": lat,
                    "longitude": lon,
                    "parameter": canon_param,
                    "parameter_code": p_code,
                    "value": ann,
                    "unit": unit,
                    "observed_at": "Climatology-2001-2020",
                    "source_url": NASA_POWER_URL,
                }
                ok, _ = _validate_observation(obs)
                if ok:
                    records.append(obs)
                else:
                    skipped += 1
        except Exception as exc:
            errors.append(f"NASA POWER {rec_id}: {exc}")

    status = "success" if records and not errors else ("partial_failure" if records else "failed")
    return records, {"status": status, "fetched": len(records), "skipped": skipped, "errors": errors}


def ingest_idempotent(conn: sqlite3.Connection, source_name: str, rows: List[Dict[str, Any]], meta: Dict[str, Any]) -> Dict[str, Any]:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    inserted = 0
    duplicates = 0
    cur = conn.cursor()

    for r in rows:
        cur.execute(
            """
            INSERT OR IGNORE INTO environmental_observations_v4 (
                source_system, category, station_id, station_name, country,
                latitude, longitude, parameter, parameter_code, value, unit,
                observed_at, source_url, ingested_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                r["source_system"], r["category"], r["station_id"], r["station_name"],
                r["country"], r["latitude"], r["longitude"], r["parameter"],
                r.get("parameter_code"), r["value"], r["unit"], r["observed_at"],
                r["source_url"], now_iso,
            ),
        )
        if cur.rowcount == 1:
            inserted += 1
            cur.execute(
                """
                INSERT OR IGNORE INTO environmental_observations (
                    source_system, station_id, station_name, country, latitude, longitude,
                    parameter, value, unit, observed_at, source_url
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    r["source_system"], r["station_id"], r["station_name"], r["country"],
                    r["latitude"], r["longitude"], r["parameter"], r["value"], r["unit"],
                    r["observed_at"], r["source_url"],
                ),
            )
        else:
            duplicates += 1

    cur.execute(
        """
        INSERT INTO ingestion_runs (
            run_timestamp, source_system, status, fetched_count, inserted_count,
            duplicate_count, skipped_invalid_count, details
        ) VALUES (?,?,?,?,?,?,?,?)
        """,
        (
            now_iso, source_name, meta["status"], meta["fetched"], inserted,
            duplicates, meta["skipped"], json.dumps(meta["errors"]),
        ),
    )
    conn.commit()
    return {
        "source_system": source_name,
        "status": meta["status"],
        "fetched": meta["fetched"],
        "inserted": inserted,
        "duplicates": duplicates,
        "skipped_invalid": meta["skipped"],
        "errors": meta["errors"],
    }


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_km = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r_km * 2 * math.asin(min(1.0, math.sqrt(max(0.0, a))))


def run_spatial_matching_and_geojson(conn: sqlite3.Connection) -> Dict[str, int]:
    """Spatially match every verified entity to nearest environmental observation per category (max 150 km)."""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("DELETE FROM facility_environmental_matches")

    sites = conn.execute(
        "SELECT record_id, country, latitude, longitude FROM entities WHERE nearest_dc_eligible = 1"
    ).fetchall()
    obs_rows = conn.execute(
        "SELECT id, source_system, category, station_id, station_name, country, latitude, longitude, "
        "parameter, parameter_code, value, unit, observed_at, source_url FROM environmental_observations_v4"
    ).fetchall()

    categories = sorted({o[2] for o in obs_rows})
    matches_created = 0
    for rec_id, s_country, slat, slon in sites:
        for cat in categories:
            best = None
            for o in obs_rows:
                if o[2] != cat or o[5] != s_country:
                    continue
                d = _haversine_km(slat, slon, o[6], o[7])
                if d <= 150.0 and (best is None or d < best[0]):
                    best = (d, o[0])
            if best is not None:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO facility_environmental_matches
                    (record_id, observation_id, category, distance_km, matched_at)
                    VALUES (?,?,?,?,?)
                    """,
                    (rec_id, best[1], cat, round(best[0], 2), now_iso),
                )
                matches_created += 1
    conn.commit()

    # Export environmental_observations.geojson
    features = []
    for o in obs_rows:
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [o[7], o[6]]},
            "properties": {
                "observation_id": o[0],
                "source_system": o[1],
                "category": o[2],
                "station_id": o[3],
                "station_name": o[4],
                "country": o[5],
                "parameter": o[8],
                "parameter_code": o[9],
                "value": o[10],
                "unit": o[11],
                "observed_at": o[12],
                "source_url": o[13],
            },
        })
    with open(GEOJSON_PATH, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "name": "environmental_observations", "features": features}, f, indent=2)

    return {"total_observations": len(obs_rows), "spatial_matches": matches_created}


def main() -> int:
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA foreign_keys = ON;")
    ensure_phase4_tables(conn)

    summaries = []
    usgs_rows, usgs_meta = fetch_usgs_observations()
    summaries.append(ingest_idempotent(conn, "USGS Water Data OGC API v1", usgs_rows, usgs_meta))

    nea_rows, nea_meta = fetch_nea_singapore()
    summaries.append(ingest_idempotent(conn, "Singapore NEA Real-Time API v2", nea_rows, nea_meta))

    nasa_rows, nasa_meta = fetch_nasa_power_climatology(conn)
    summaries.append(ingest_idempotent(conn, "NASA POWER Climatology API (v2)", nasa_rows, nasa_meta))

    spatial = run_spatial_matching_and_geojson(conn)
    conn.close()

    report = {
        "run_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sources": summaries,
        "spatial_summary": spatial,
    }
    with open(LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
