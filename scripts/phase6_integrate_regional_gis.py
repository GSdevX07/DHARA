"""
Phase 6 Non-Destructive In-Place Regional GIS & Water-Resource Integration Script
--------------------------------------------------------------------------------
SAFE TO RUN ON YOUR LIVE LOCAL SQLITE DATABASE (128+ environmental records):
  - NEVER drops or overwrites entities (29), measurement_provenance (110),
    community_concerns (5), or existing environmental_observations_v4 (128+).
  - Backfills NULL observation_type/metadata on previously n8n-ingested rows.
  - Creates regional_water_context (Singapore PUB national water supply & demand —
    strictly isolated from facility-level metrics) and groundwater_timeseries.
  - Imports verified IMD Pune 0.25° x 0.25° historical rainfall (2021–2025) for
    all 5 Indian study locations (kept strictly separate from NASA POWER).
  - Refreshes facility_environmental_matches with strict spatial screening rules.
  - 100% idempotent (safe to re-run without creating duplicates).
"""

from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "sustainability_platform.db"
P6_DIR = BASE_DIR / "data" / "phase6_datasets"
GEO_DIR = BASE_DIR / "data" / "geojson"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(math.sqrt(a))


def ensure_phase6_tables(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS regional_water_context (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            country TEXT NOT NULL,
            region_scope TEXT NOT NULL,
            category TEXT NOT NULL,
            series_name TEXT NOT NULL,
            reporting_year TEXT NOT NULL,
            value REAL,
            value_text TEXT,
            unit TEXT NOT NULL,
            source_agency TEXT NOT NULL,
            source_url TEXT NOT NULL,
            retrieval_date TEXT NOT NULL,
            non_attribution_note TEXT NOT NULL,
            UNIQUE(country, series_name, reporting_year)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS groundwater_timeseries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_system TEXT NOT NULL,
            well_id TEXT NOT NULL,
            well_name TEXT,
            country TEXT NOT NULL,
            state_region TEXT,
            district TEXT,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            observed_date TEXT NOT NULL,
            depth_value REAL NOT NULL,
            unit TEXT NOT NULL,
            aquifer_context TEXT,
            source_url TEXT NOT NULL,
            retrieval_date TEXT NOT NULL,
            UNIQUE(source_system, well_id, observed_date)
        )
        """
    )
    conn.commit()


def backfill_n8n_null_classifications(conn: sqlite3.Connection) -> int:
    """Backfill observation_type and metadata on rows inserted by n8n before Phase 6."""
    now_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    cur = conn.cursor()
    updated = 0

    cur.execute(
        """
        UPDATE environmental_observations_v4
        SET observation_type = 'Real-time observation',
            observation_period = COALESCE(observation_period, observed_at),
            retrieval_date = COALESCE(retrieval_date, substr(ingested_at, 1, 10), ?),
            spatial_resolution = COALESCE(spatial_resolution, 'Physical station point (Singapore NEA)'),
            measurement_basis = COALESCE(measurement_basis, '5-minute automated station reading')
        WHERE observation_type IS NULL AND source_system LIKE '%Singapore NEA%'
        """,
        (now_date,),
    )
    updated += cur.rowcount

    cur.execute(
        """
        UPDATE environmental_observations_v4
        SET observation_type = 'Historical observation',
            observation_period = COALESCE(observation_period, observed_at),
            retrieval_date = COALESCE(retrieval_date, substr(ingested_at, 1, 10), ?),
            spatial_resolution = COALESCE(spatial_resolution, 'Physical USGS monitoring station point'),
            measurement_basis = COALESCE(measurement_basis, 'USGS OGC API v1 daily/field measurement')
        WHERE observation_type IS NULL AND source_system LIKE '%USGS%'
        """,
        (now_date,),
    )
    updated += cur.rowcount

    cur.execute(
        """
        UPDATE environmental_observations_v4
        SET observation_type = 'Automated test fixture',
            observation_period = COALESCE(observation_period, observed_at),
            retrieval_date = COALESCE(retrieval_date, substr(ingested_at, 1, 10), ?),
            spatial_resolution = COALESCE(spatial_resolution, 'Test fixture (excluded from spatial matches)')
        WHERE observation_type IS NULL AND source_system LIKE '%E2E Auth Test%'
        """,
        (now_date,),
    )
    updated += cur.rowcount

    cur.execute(
        """
        UPDATE environmental_observations_v4
        SET observation_type = 'Historical observation',
            observation_period = COALESCE(observation_period, observed_at),
            retrieval_date = COALESCE(retrieval_date, substr(ingested_at, 1, 10), ?)
        WHERE observation_type IS NULL
        """,
        (now_date,),
    )
    updated += cur.rowcount
    conn.commit()
    return updated


def import_imd_rainfall(conn: sqlite3.Connection) -> Tuple[int, int]:
    imd_path = P6_DIR / "imd_rf25_india_study_locations_2021_2025.json"
    if not imd_path.exists():
        return (0, 0)
    payload = json.loads(imd_path.read_text(encoding="utf-8"))
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    inserted = 0
    ignored = 0
    cur = conn.cursor()

    for r in payload.get("annual_summary", []):
        if r.get("annual_rainfall_mm") is None:
            continue
        cur.execute(
            """
            INSERT OR IGNORE INTO environmental_observations_v4 (
                source_system, category, observation_type, station_id, station_name,
                country, latitude, longitude, parameter, parameter_code, value, unit,
                observed_at, observation_period, retrieval_date, spatial_resolution,
                measurement_basis, source_url, ingested_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                r["source_system"],
                "Rainfall",
                "Historical observation",
                r["station_id"],
                f"IMD 0.25° Grid — {r['location_name']} ({r['grid_lat']}N, {r['grid_lon']}E)",
                "India",
                r["grid_lat"],
                r["grid_lon"],
                "imd_annual_rainfall_025deg",
                "IMD-RF25-ANNUAL",
                r["annual_rainfall_mm"],
                "mm/year",
                f"{r['year']}-12-31",
                f"CY {r['year']} (Daily 0.25° gridded sum; SW Monsoon JJAS={r['sw_monsoon_jj_as_mm']} mm; rainy days={r['rainy_days_ge_2_5mm']})",
                r["retrieval_date"],
                r["spatial_resolution"],
                "Official IMD Pune 0.25° x 0.25° daily gridded rainfall (Pai et al. 2014) — kept strictly separate from NASA POWER 2001–2020 climatology",
                r["source_url"],
                now_iso,
            ),
        )
        if cur.rowcount == 1:
            inserted += 1
        else:
            ignored += 1

    conn.commit()
    return (inserted, ignored)


def import_singapore_pub_context(conn: sqlite3.Connection) -> Tuple[int, int]:
    sales_path = P6_DIR / "singapore_pub_water_sales_2015_2025.json"
    taps_path = P6_DIR / "singapore_pub_four_national_taps_official.json"
    inserted = 0
    ignored = 0
    cur = conn.cursor()
    note = "National-level Singapore water supply/demand context only — DO NOT assign to individual data centers."

    if sales_path.exists():
        sales = json.loads(sales_path.read_text(encoding="utf-8"))
        url = "https://data.gov.sg/datasets/d_9db4902c7a47357441dac7d2806032a5/view"
        for rec in sales.get("result", {}).get("records", []):
            series = (rec.get("DataSeries") or "").strip()
            if not series:
                continue
            for yr in [str(y) for y in range(2015, 2026)]:
                raw = rec.get(yr)
                val_num = None
                if raw is not None and str(raw).strip().lower() not in ("", "na", "null", "-"):
                    try:
                        val_num = float(raw)
                    except ValueError:
                        val_num = None
                cur.execute(
                    """
                    INSERT OR IGNORE INTO regional_water_context (
                        country, region_scope, category, series_name, reporting_year,
                        value, value_text, unit, source_agency, source_url,
                        retrieval_date, non_attribution_note
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        "Singapore",
                        "National-Level Context (NOT Facility-Specific)",
                        "Water Sales & Demand (Annual)",
                        series,
                        yr,
                        val_num,
                        str(raw),
                        "Million m³/year",
                        "PUB / SingStat (data.gov.sg)",
                        url,
                        "2026-12-16",
                        note,
                    ),
                )
                if cur.rowcount == 1:
                    inserted += 1
                else:
                    ignored += 1

    if taps_path.exists():
        taps = json.loads(taps_path.read_text(encoding="utf-8"))
        url = "https://www.mse.gov.sg/policies/water/"
        for item in taps.get("four_national_taps", []):
            cur.execute(
                """
                INSERT OR IGNORE INTO regional_water_context (
                    country, region_scope, category, series_name, reporting_year,
                    value, value_text, unit, source_agency, source_url,
                    retrieval_date, non_attribution_note
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    "Singapore",
                    "National-Level Context (NOT Facility-Specific)",
                    "Four National Taps Supply Architecture",
                    item["tap"],
                    item["reporting_period"],
                    None,
                    item["official_details"],
                    "Official Policy Specification",
                    "MSE / PUB Singapore",
                    url,
                    "2026-12-16",
                    note,
                ),
            )
            if cur.rowcount == 1:
                inserted += 1
            else:
                ignored += 1

    conn.commit()
    return (inserted, ignored)


def seed_groundwater_timeseries_from_existing_usgs(conn: sqlite3.Connection) -> int:
    """Populate groundwater_timeseries from existing verified USGS groundwater rows."""
    cur = conn.cursor()
    rows = conn.execute(
        """
        SELECT source_system, station_id, station_name, country, latitude, longitude,
               observed_at, value, unit, source_url, COALESCE(retrieval_date, '2026-12-16') AS rdate
        FROM environmental_observations_v4
        WHERE category = 'Groundwater' AND value IS NOT NULL
        """
    ).fetchall()
    inserted = 0
    for r in rows:
        cur.execute(
            """
            INSERT OR IGNORE INTO groundwater_timeseries (
                source_system, well_id, well_name, country, state_region, district,
                latitude, longitude, observed_date, depth_value, unit,
                aquifer_context, source_url, retrieval_date
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                r[0], r[1], r[2], r[3], None, None, r[4], r[5],
                str(r[6])[:10], float(r[7]), r[8],
                "USGS monitoring well (aquifer compatibility not established without hydrogeological mapping)",
                r[9], r[10],
            ),
        )
        if cur.rowcount == 1:
            inserted += 1
    conn.commit()
    return inserted


def refresh_spatial_matches(conn: sqlite3.Connection) -> int:
    """
    Recompute facility_environmental_matches for all verified physical facilities
    (nearest_dc_eligible = 1), keeping observation types & IMD vs NASA POWER separate.
    """
    entities = conn.execute(
        """
        SELECT record_id, country, latitude, longitude
        FROM entities
        WHERE latitude IS NOT NULL AND longitude IS NOT NULL
        """
    ).fetchall()

    obs_rows = conn.execute(
        """
        SELECT id, source_system, category, observation_type, station_id, country,
               latitude, longitude, parameter, value, observed_at, observation_period
        FROM environmental_observations_v4
        WHERE value IS NOT NULL
          AND observation_type IS NOT NULL
          AND observation_type != 'Automated test fixture'
        """
    ).fetchall()

    # Keep the latest observation per (source_system, station_id, parameter)
    latest_obs: Dict[Tuple[str, str, str], Any] = {}
    for o in obs_rows:
        key = (o[1], o[4], o[8])
        prev = latest_obs.get(key)
        if prev is None or str(o[10]) > str(prev[10]):
            latest_obs[key] = o

    dedup_obs = list(latest_obs.values())

    conn.execute("DELETE FROM facility_environmental_matches")
    inserted = 0

    for rec_id, e_country, e_lat, e_lon in entities:
        # Group best (nearest) match per (category, observation_type, parameter_group)
        best_by_bucket: Dict[Tuple[str, str, str], Tuple[float, Any]] = {}
        for o in dedup_obs:
            oid, src, cat, otype, sid, o_country, o_lat, o_lon, param, val, obs_at, obs_per = o
            if o_lat is None or o_lon is None:
                continue
            if o_country and e_country and o_country.lower() != e_country.lower():
                continue

            dist = round(haversine_km(e_lat, e_lon, o_lat, o_lon), 2)

            # Spatial screening threshold by category/type
            if otype == "Modelled environmental indicator":
                max_km = 250.0
            elif otype == "Long-term climatology":
                max_km = 65.0
            elif param == "imd_annual_rainfall_025deg":
                max_km = 50.0
            elif cat in ("Groundwater", "Surface Water"):
                max_km = 50.0
            else:
                max_km = 25.0

            if dist > max_km:
                continue

            # Keep IMD gridded rainfall strictly separate from NASA POWER & NEA real-time
            if param == "imd_annual_rainfall_025deg":
                bucket_key = (cat, otype, "imd_025deg")
            else:
                bucket_key = (cat, otype, param)

            prev = best_by_bucket.get(bucket_key)
            if prev is None or dist < prev[0]:
                best_by_bucket[bucket_key] = (dist, o)

        for (cat, otype, pgroup), (dist, o) in best_by_bucket.items():
            oid, src, _, _, sid, _, _, _, param, _, obs_at, _ = o
            warn = None
            status = "Eligible (Screening <=25 km)"
            if otype == "Modelled environmental indicator":
                status = "Basin Polygon Containment (WRI HydroBASINS)"
            elif otype == "Long-term climatology":
                status = "Gridded Cell Context (~55 km, NOT on-site gauge)"
            elif param == "imd_annual_rainfall_025deg":
                status = f"IMD 0.25° Gridded Land Cell ({dist} km offset; separate from NASA POWER)"
            elif cat == "Groundwater" and dist > 15.0:
                status = "Eligible with Distance Warning (>15 km groundwater screening)"
                warn = f"DISTANT STATION WARNING ({dist} km > 15 km local groundwater screening threshold): NOT representative of local facility aquifer drawdown."
            elif cat == "Surface Water" and dist > 25.0:
                status = "Eligible with Distance Warning (>25 km watershed screening)"
                warn = f"DISTANT STREAMGAGE WARNING ({dist} km > 25 km watershed screening threshold): NOT representative of local intake/discharge reach."
            elif dist > 25.0:
                status = "Eligible with Distance Warning (25–50 km screening)"
                warn = f"DISTANT STATION WARNING: {dist} km away (>25 km); screening proximity only — aquifer/watershed continuity not established."

            recency = "Current / Recent"
            if otype == "Long-term climatology":
                recency = "20-yr Climatology (2001–2020)"
            elif otype == "Modelled environmental indicator":
                recency = "Model Baseline (1979–2019)"
            elif str(obs_at)[:4] < "2024":
                recency = f"Historical ({str(obs_at)[:10]})"

            cur_m = conn.execute(
                """
                INSERT OR IGNORE INTO facility_environmental_matches (
                    record_id, observation_id, category, observation_type, distance_km,
                    spatial_eligibility_status, distance_warning, recency_status, aquifer_or_basin_note, matched_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    rec_id, oid, cat, otype, dist, status, warn, recency,
                    "Regional environmental context only — does NOT prove data-center-caused resource depletion.",
                    datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                ),
            )
            if cur_m.rowcount > 0:
                inserted += 1

    conn.commit()
    return inserted


def main() -> None:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Database not found at {DB_PATH}")
    with sqlite3.connect(str(DB_PATH)) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        before_cnt = conn.execute("SELECT COUNT(*) FROM environmental_observations_v4").fetchone()[0]
        ensure_phase6_tables(conn)
        backfilled = backfill_n8n_null_classifications(conn)
        imd_ins, imd_ign = import_imd_rainfall(conn)
        pub_ins, pub_ign = import_singapore_pub_context(conn)
        gw_ts = seed_groundwater_timeseries_from_existing_usgs(conn)
        matches = refresh_spatial_matches(conn)
        after_cnt = conn.execute("SELECT COUNT(*) FROM environmental_observations_v4").fetchone()[0]
        ic = conn.execute("PRAGMA integrity_check;").fetchone()[0]
        fk = len(conn.execute("PRAGMA foreign_key_check;").fetchall())

    print("=== PHASE 6 IN-PLACE INTEGRATION SUMMARY ===")
    print(f"Existing environmental records preserved: {before_cnt} -> {after_cnt} (+{after_cnt - before_cnt} new IMD rows)")
    print(f"n8n NULL observation_type rows backfilled: {backfilled}")
    print(f"IMD Pune 0.25° rainfall (2021–2025): inserted={imd_ins}, duplicates_ignored={imd_ign}")
    print(f"Singapore PUB national context rows: inserted={pub_ins}, duplicates_ignored={pub_ign}")
    print(f"Groundwater timeseries seeded (USGS): {gw_ts}")
    print(f"Spatial matches refreshed: {matches}")
    print(f"SQLite integrity_check={ic}, foreign_key_errors={fk}")


if __name__ == "__main__":
    main()
