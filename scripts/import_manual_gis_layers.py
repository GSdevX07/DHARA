#!/usr/bin/env python3
"""Local importer for manually downloaded India-WRIS / CGWB / IMD / ISRO Bhuvan / Singapore PUB CSVs.

Usage:
    python3 scripts/import_manual_gis_layers.py --csv path/to/cgwb_groundwater.csv --source "CGWB India" --category Groundwater --obs-type "Historical observation" --unit "m bgl"

This script validates coordinates, rejects null/missing measurements (never converting nulls to 0),
tags each row with observation_type, observation_period, retrieval_date, and spatial_resolution,
and inserts idempotently into environmental_observations_v4.
"""
import argparse
import csv
import math
import os
import sqlite3
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "data", "sustainability_platform.db")

VALID_OBS_TYPES = {
    "Real-time observation",
    "Historical observation",
    "Long-term climatology",
    "Modelled environmental indicator",
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Import manually downloaded environmental CSV into SQLite.")
    parser.add_argument("--csv", required=True, help="Path to CSV with columns: station_id,station_name,country,latitude,longitude,parameter,value,observed_at,source_url")
    parser.add_argument("--source", required=True, help="Official source system name (e.g. 'CGWB India', 'India-WRIS', 'IMD', 'Singapore PUB')")
    parser.add_argument("--category", required=True, help="Category (Groundwater, Surface Water, Rainfall, Water Stress)")
    parser.add_argument("--obs-type", required=True, choices=sorted(VALID_OBS_TYPES))
    parser.add_argument("--unit", required=True, help="Measurement unit (e.g. 'm bgl', 'mm', 'MLD')")
    parser.add_argument("--resolution", default="Point monitoring station", help="Spatial resolution description")
    args = parser.parse_args()

    now_utc = datetime.now(timezone.utc)
    now_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    ret_date = now_utc.strftime("%Y-%m-%d")

    inserted = duplicates = rejected = 0
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    with open(args.csv, "r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            try:
                lat = float(row["latitude"])
                lon = float(row["longitude"])
                raw_val = row.get("value", "").strip()
                if raw_val == "" or raw_val.lower() in {"na", "null", "none", "-"}:
                    rejected += 1
                    continue
                val = float(raw_val)
                if not (math.isfinite(val) and -90 <= lat <= 90 and -180 <= lon <= 180):
                    rejected += 1
                    continue
            except (ValueError, KeyError, TypeError):
                rejected += 1
                continue

            cur.execute(
                """
                INSERT OR IGNORE INTO environmental_observations_v4 (
                    source_system, category, station_id, station_name, country,
                    latitude, longitude, parameter, parameter_code, value, unit,
                    observed_at, source_url, ingested_at,
                    observation_type, observation_period, retrieval_date, spatial_resolution, measurement_basis
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    args.source, args.category, row["station_id"].strip(), row["station_name"].strip(),
                    row["country"].strip(), lat, lon, row["parameter"].strip(),
                    row.get("parameter_code", "").strip() or None, val, args.unit,
                    row["observed_at"].strip(), row["source_url"].strip(), now_iso,
                    args.obs_type, row["observed_at"].strip(), ret_date, args.resolution,
                    "Physical station" if "station" in args.resolution.lower() else "Manual regional dataset",
                ),
            )
            if cur.rowcount == 1:
                inserted += 1
            else:
                duplicates += 1

    conn.commit()
    conn.close()
    print(f"Manual import complete: inserted={inserted}, duplicates_ignored={duplicates}, rejected_invalid_or_null={rejected}")


if __name__ == "__main__":
    main()
