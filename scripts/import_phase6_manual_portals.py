"""
Phase 6 Manual Portal Importer (CGWB / India-WRIS / ISRO Bhuvan)
----------------------------------------------------------------
Use this CLI after downloading CSV or GeoJSON files from official Indian
portals that require interactive browser sessions or login/CAPTCHA:
  1. CGWB / India-WRIS Groundwater Level CSV  (--cgwb-csv)
  2. India-WRIS Reservoir / Surface Water CSV (--wris-reservoir-csv)
  3. ISRO Bhuvan / India-WRIS GeoJSON export  (--gis-geojson --layer-name)

Features:
  - Duplicate-safe (INSERT OR IGNORE)
  - Never overwrites or deletes existing SQLite rows
  - Automatically computes OLS groundwater depth trend (m/yr) with strict
    non-causal attribution warning
  - Automatically refreshes facility_environmental_matches
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from phase6_integrate_regional_gis import (
    DB_PATH,
    GEO_DIR,
    ensure_phase6_tables,
    refresh_spatial_matches,
)


def _pick(row: Dict[str, str], candidates: Tuple[str, ...]) -> Optional[str]:
    lower_map = {k.strip().lower(): v for k, v in row.items() if k}
    for c in candidates:
        if c.lower() in lower_map and str(lower_map[c.lower()]).strip() != "":
            return str(lower_map[c.lower()]).strip()
    return None


def compute_ols_slope_per_year(points: List[Tuple[str, float]]) -> Optional[float]:
    """Compute linear OLS slope (units/year) for >=3 dated observations."""
    parsed = []
    for d_str, val in points:
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d", "%d/%m/%Y"):
            try:
                dt = datetime.strptime(d_str[:10], fmt)
                parsed.append((dt.toordinal() / 365.25, float(val)))
                break
            except ValueError:
                continue
    if len(parsed) < 3:
        return None
    xs = [p[0] for p in parsed]
    ys = [p[1] for p in parsed]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    denom = sum((x - mx) ** 2 for x in xs)
    if denom == 0:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom
    return round(slope, 4)


def import_cgwb_csv(csv_path: Path, source_url: str) -> None:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    today = now_iso[:10]
    ts_inserted = 0
    obs_inserted = 0
    by_well: Dict[str, List[Tuple[str, float]]] = {}

    with sqlite3.connect(str(DB_PATH)) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        ensure_phase6_tables(conn)
        cur = conn.cursor()

        with open(csv_path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                wid = _pick(row, ("station_code", "station code", "well_id", "wlcode", "site_id"))
                wname = _pick(row, ("station_name", "station name", "well_name", "village", "location")) or wid
                lat_s = _pick(row, ("latitude", "lat"))
                lon_s = _pick(row, ("longitude", "lon", "long"))
                dt_s = _pick(row, ("date", "observed_date", "data time", "observation_date", "time"))
                val_s = _pick(row, ("data value", "water_level", "water_level_mbgl", "water level (m bgl)", "wl(mbgl)", "wl_mbgl", "depth to water level", "depth_mbgl", "value", "gw_level", "level"))
                state = _pick(row, ("state", "state_name"))
                dist = _pick(row, ("district", "district_name"))
                aq = _pick(row, ("aquifer", "aquifer_type", "well_type")) or "CGWB / India-WRIS observation well"

                if not (wid and lat_s and lon_s and dt_s and val_s):
                    continue
                try:
                    lat, lon, val = float(lat_s), float(lon_s), float(val_s)
                except ValueError:
                    continue

                cur.execute(
                    """
                    INSERT OR IGNORE INTO groundwater_timeseries (
                        source_system, well_id, well_name, country, state_region, district,
                        latitude, longitude, observed_date, depth_value, unit,
                        aquifer_context, source_url, retrieval_date
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        "CGWB / India-WRIS Groundwater Monitoring",
                        wid, wname, "India", state, dist, lat, lon,
                        dt_s[:10], val, "m bgl", aq, source_url, today,
                    ),
                )
                if cur.rowcount == 1:
                    ts_inserted += 1
                by_well.setdefault(wid, []).append((dt_s[:10], val))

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
                        "CGWB / India-WRIS Groundwater Monitoring",
                        "Groundwater",
                        "Historical observation",
                        wid, f"{wname} ({dist or state or 'India'})",
                        "India", lat, lon,
                        "cgwb_groundwater_depth_mbgl", "CGWB-GWL",
                        val, "m bgl", dt_s[:10], f"CGWB Well Reading ({dt_s[:10]})",
                        today, "Physical CGWB observation well point",
                        f"Depth to water level below ground level ({aq})",
                        source_url, now_iso,
                    ),
                )
                if cur.rowcount == 1:
                    obs_inserted += 1

        conn.commit()
        matches = refresh_spatial_matches(conn)

    print(f"[OK] Imported CGWB CSV '{csv_path.name}': timeseries_rows={ts_inserted}, env_obs_rows={obs_inserted}, spatial_matches={matches}")
    print("Groundwater Depth Trend Screening (positive m/yr = deepening water table; DOES NOT prove data-center causation):")
    for wid, pts in sorted(by_well.items())[:15]:
        slope = compute_ols_slope_per_year(pts)
        print(f"  Well {wid}: n={len(pts)}, slope={slope if slope is not None else 'Insufficient (<3 points)'} m/yr")


def import_wris_reservoir_csv(csv_path: Path, source_url: str) -> None:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    today = now_iso[:10]
    inserted = 0

    with sqlite3.connect(str(DB_PATH)) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        cur = conn.cursor()
        with open(csv_path, "r", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                sid = _pick(row, ("station_code", "reservoir_code", "station_id", "reservoir_name"))
                sname = _pick(row, ("reservoir_name", "station_name", "name")) or sid
                lat_s = _pick(row, ("latitude", "lat"))
                lon_s = _pick(row, ("longitude", "lon", "long"))
                dt_s = _pick(row, ("date", "data time", "observed_date"))
                val_s = _pick(row, ("current_live_storage", "live_storage_bcm", "storage", "data value", "value"))
                unit = _pick(row, ("unit",)) or "BCM"
                if not (sid and lat_s and lon_s and dt_s and val_s):
                    continue
                try:
                    lat, lon, val = float(lat_s), float(lon_s), float(val_s)
                except ValueError:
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
                        "India-WRIS / CWC Reservoir Monitoring",
                        "Reservoir",
                        "Historical observation",
                        sid, sname, "India", lat, lon,
                        "wris_reservoir_storage", "WRIS-RES",
                        val, unit, dt_s[:10], f"India-WRIS Reservoir ({dt_s[:10]})",
                        today, "Physical reservoir gauge point",
                        "Official India-WRIS / CWC reservoir storage reading",
                        source_url, now_iso,
                    ),
                )
                if cur.rowcount == 1:
                    inserted += 1
        conn.commit()
        matches = refresh_spatial_matches(conn)
    print(f"[OK] Imported India-WRIS Reservoir CSV '{csv_path.name}': inserted={inserted}, spatial_matches={matches}")


def import_gis_geojson(geojson_path: Path, layer_name: str) -> None:
    data = json.loads(geojson_path.read_text(encoding="utf-8"))
    if data.get("type") != "FeatureCollection" or not isinstance(data.get("features"), list):
        raise ValueError("File is not a valid GeoJSON FeatureCollection.")
    safe_name = "".join(c for c in layer_name if c.isalnum() or c in ("_", "-")).strip()
    if not safe_name:
        raise ValueError("Invalid --layer-name")
    dest = GEO_DIR / f"{safe_name}.geojson"
    dest.write_text(json.dumps(data), encoding="utf-8")
    print(f"[OK] Validated and copied {len(data['features'])} features to {dest}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Import manual CGWB / India-WRIS / ISRO Bhuvan downloads safely into SQLite & GeoJSON.")
    ap.add_argument("--cgwb-csv", type=Path, help="Path to downloaded CGWB / India-WRIS groundwater CSV")
    ap.add_argument("--wris-reservoir-csv", type=Path, help="Path to downloaded India-WRIS reservoir CSV")
    ap.add_argument("--gis-geojson", type=Path, help="Path to downloaded ISRO Bhuvan / India-WRIS GeoJSON file")
    ap.add_argument("--layer-name", type=str, default="bhuvan_india_water_bodies", help="Target GeoJSON layer name")
    ap.add_argument("--source-url", type=str, default="https://indiawris.gov.in/wris/", help="Official portal source URL")
    args = ap.parse_args()

    if args.cgwb_csv:
        import_cgwb_csv(args.cgwb_csv, args.source_url)
    if args.wris_reservoir_csv:
        import_wris_reservoir_csv(args.wris_reservoir_csv, args.source_url)
    if args.gis_geojson:
        import_gis_geojson(args.gis_geojson, args.layer_name)
    if not (args.cgwb_csv or args.wris_reservoir_csv or args.gis_geojson):
        ap.print_help()


if __name__ == "__main__":
    main()
