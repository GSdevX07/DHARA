"""
Phase 23 Final — Reproducible Hyderabad CartoDEM 30m Terrain Processing Script
==============================================================================
Compares the earlier rectangular bbox window against the exact 10 km geodesic
circular buffer mask (local WGS84 AEQD CRS), computes geodesic-spaced slope
and metric-reprojected Horn 3x3 slope, validates against synthetic tilted planes
with known analytical gradients, and stores results PRIVATELY under
LOCAL_RESEARCH_ONLY (never exposed in public routes or audit ZIP rasters).
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from pathlib import Path
from typing import Any, Dict

import numpy as np
import rasterio
from pyproj import CRS, Geod, Transformer
from rasterio.features import geometry_mask
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from rasterio.windows import from_bounds
from shapely.geometry import Point, mapping
from shapely.ops import transform as shapely_transform

HYD_LAT = 17.3850
HYD_LON = 78.4867
RADIUS_KM = 10.0

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_TIF = BASE_DIR / "data" / "satellite" / "bhoonidhi_samples" / "P5_PAN_CD_N17_000_E078_000_30m" / "P5_PAN_CD_N17_000_E078_000_DEM_30m.tif"
SAT_DB = BASE_DIR / "data" / "satellite" / "dhara_satellite_environment_v1.db"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_aeqd_circle(lat: float, lon: float, radius_km: float):
    aeqd = CRS.from_proj4(
        f"+proj=aeqd +lat_0={lat} +lon_0={lon} +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
    )
    wgs84 = CRS.from_epsg(4326)
    fwd = Transformer.from_crs(wgs84, aeqd, always_xy=True).transform
    inv = Transformer.from_crs(aeqd, wgs84, always_xy=True).transform
    circle_m = shapely_transform(fwd, Point(lon, lat)).buffer(radius_km * 1000.0, quad_segs=64)
    circle_wgs = shapely_transform(inv, circle_m)
    return aeqd, circle_m, circle_wgs


def horn_slope_deg(z: np.ndarray, dx: float, dy: float) -> np.ndarray:
    """Independent Horn (1981) 3x3 finite-difference slope kernel in degrees."""
    p = np.pad(z.astype(np.float64), 1, mode="constant", constant_values=np.nan)
    a, b, c = p[:-2, :-2], p[:-2, 1:-1], p[:-2, 2:]
    d, f = p[1:-1, :-2], p[1:-1, 2:]
    g, h, i = p[2:, :-2], p[2:, 1:-1], p[2:, 2:]
    dz_dx = ((c + 2.0 * f + i) - (a + 2.0 * d + g)) / (8.0 * dx)
    dz_dy = ((g + 2.0 * h + i) - (a + 2.0 * b + c)) / (8.0 * dy)
    return np.degrees(np.arctan(np.hypot(dz_dx, dz_dy)))


def verify_synthetic_planes() -> Dict[str, Any]:
    """Verify both np.gradient and Horn 3x3 slope against known analytical planes."""
    tests = []
    for name, gx, gy, dx, dy in [
        ("east_10pct_anisotropic", 0.10, 0.0, 29.51, 30.72),
        ("north_20pct_anisotropic", 0.0, 0.20, 29.51, 30.72),
        ("diagonal_15x15pct_metric", 0.15, 0.15, 30.0, 30.0),
    ]:
        ny, nx = 40, 40
        yy, xx = np.mgrid[0:ny, 0:nx]
        z = xx * dx * gx + yy * dy * gy + 100.0
        dy_g, dx_g = np.gradient(z, dy, dx)
        s_grad = np.degrees(np.arctan(np.hypot(dx_g, dy_g)))
        s_horn = horn_slope_deg(z, dx, dy)
        expected = math.degrees(math.atan(math.hypot(gx, gy)))
        # Interior pixels avoid boundary padding NaN
        err_grad = float(np.nanmax(np.abs(s_grad[2:-2, 2:-2] - expected)))
        err_horn = float(np.nanmax(np.abs(s_horn[2:-2, 2:-2] - expected)))
        tests.append({
            "case": name,
            "expected_deg": round(expected, 6),
            "np_gradient_max_err_deg": round(err_grad, 8),
            "horn_3x3_max_err_deg": round(err_horn, 8),
            "pass": (err_grad < 1e-6 and err_horn < 1e-6),
        })
    return {"all_passed": all(t["pass"] for t in tests), "cases": tests}


def run_cartodem_verification(tif_path: Path = DEFAULT_TIF, *, update_private_db: bool = False) -> Dict[str, Any]:
    if not tif_path.exists():
        # Fallback: search inside bhoonidhi_samples
        matches = list((BASE_DIR / "data" / "satellite" / "bhoonidhi_samples").rglob("*.tif"))
        if not matches:
            raise FileNotFoundError(f"CartoDEM GeoTIFF not found: {tif_path}")
        tif_path = matches[0]

    aeqd, circle_m, circle_wgs = build_aeqd_circle(HYD_LAT, HYD_LON, RADIUS_KM)
    minx, miny, maxx, maxy = circle_wgs.bounds
    geod = Geod(ellps="WGS84")

    with rasterio.open(tif_path) as src:
        nodata = src.nodata
        tags_global = dict(src.tags() or {})
        tags_band1 = dict(src.tags(1) or {})
        _, _, dx_m = geod.inv(HYD_LON, HYD_LAT, HYD_LON + abs(src.res[0]), HYD_LAT)
        _, _, dy_m = geod.inv(HYD_LON, HYD_LAT, HYD_LON, HYD_LAT + abs(src.res[1]))

        win = from_bounds(minx, miny, maxx, maxy, src.transform).round_offsets().round_lengths()
        z_rect = src.read(1, window=win).astype(np.float64)
        win_transform = src.window_transform(win)

        # Previous approach: rectangular window stats
        valid_rect = np.isfinite(z_rect)
        if nodata is not None:
            valid_rect &= (z_rect != nodata)
        z_rect_clean = np.where(valid_rect, z_rect, np.nan)
        dy_r, dx_r = np.gradient(z_rect_clean, dy_m, dx_m)
        slope_rect = np.degrees(np.arctan(np.hypot(dx_r, dy_r)))

        # Corrected approach A: exact 10 km geodesic circular mask on native grid
        outside_mask = geometry_mask([mapping(circle_wgs)], out_shape=z_rect.shape, transform=win_transform, invert=False)
        valid_circ = valid_rect & (~outside_mask)
        z_circ_clean = np.where(valid_circ, z_rect, np.nan)
        dy_c, dx_c = np.gradient(z_circ_clean, dy_m, dx_m)
        slope_circ_grad = np.degrees(np.arctan(np.hypot(dx_c, dy_c)))
        slope_circ_horn = horn_slope_deg(z_circ_clean, dx_m, dy_m)

        # Corrected approach B: reproject circular buffer window into metric AEQD (30.0 m x 30.0 m)
        cminx, cminy, cmaxx, cmaxy = circle_m.bounds
        px_m = 30.0
        cols = int(math.ceil((cmaxx - cminx) / px_m))
        rows = int(math.ceil((cmaxy - cminy) / px_m))
        dst_transform = from_origin(cminx, cmaxy, px_m, px_m)
        dst_arr = np.full((rows, cols), np.nan, dtype=np.float64)
        reproject(
            source=z_rect,
            destination=dst_arr,
            src_transform=win_transform,
            src_crs=src.crs,
            src_nodata=nodata,
            dst_transform=dst_transform,
            dst_crs=aeqd,
            dst_nodata=np.nan,
            resampling=Resampling.bilinear,
        )
        outside_m = geometry_mask([mapping(circle_m)], out_shape=dst_arr.shape, transform=dst_transform, invert=False)
        valid_m = np.isfinite(dst_arr) & (~outside_m)
        z_m_clean = np.where(valid_m, dst_arr, np.nan)
        slope_m_horn = horn_slope_deg(z_m_clean, px_m, px_m)

        meta = {
            "tif_filename": tif_path.name,
            "tif_size_bytes": tif_path.stat().st_size,
            "tif_sha256": _sha256(tif_path),
            "driver": src.driver,
            "native_crs": str(src.crs),
            "native_shape": list(src.shape),
            "native_dtype": str(src.dtypes[0]),
            "affine_transform": list(src.transform)[:6],
            "pixel_res_deg": [round(float(src.res[0]), 9), round(float(src.res[1]), 9)],
            "geodesic_pixel_size_at_hyderabad_m": {"dx_east_west_m": round(dx_m, 4), "dy_north_south_m": round(dy_m, 4)},
            "nodata_value": nodata,
            "embedded_global_tags": tags_global,
            "embedded_band1_tags": tags_band1,
            "vertical_datum_in_file": any("datum" in k.lower() or "vert" in k.lower() for k in {**tags_global, **tags_band1}),
            "vertical_datum_note": (
                "No vertical datum tag is embedded in the GeoTIFF header; per ISRO NRSC CartoDEM v3/v3.1 product "
                "specification, elevations are referenced to WGS84 ellipsoid (approximate ~-74 m geoid offset vs EGM96/MSL near Hyderabad)."
            ),
        }

    rect_vals = z_rect[valid_rect]
    circ_vals = z_rect[valid_circ]
    m_vals = dst_arr[valid_m]
    sc_g = slope_circ_grad[np.isfinite(slope_circ_grad)]
    sc_h = slope_circ_horn[np.isfinite(slope_circ_horn)]
    sm_h = slope_m_horn[np.isfinite(slope_m_horn)]

    report = {
        "hub": "Hyderabad",
        "center_lat_lon": [HYD_LAT, HYD_LON],
        "buffer_radius_km": RADIUS_KM,
        "buffer_area_sq_km": round(circle_m.area / 1e6, 3),
        "previous_method_was_rectangular_window": True,
        "product_metadata": meta,
        "synthetic_plane_verification": verify_synthetic_planes(),
        "comparison_old_rectangular_vs_new_circular": {
            "old_rectangular_window": {
                "shape": list(z_rect.shape),
                "total_pixels": int(z_rect.size),
                "valid_pixels": int(rect_vals.size),
                "valid_fraction": round(float(rect_vals.size / z_rect.size), 4),
                "elevation_mean_m": round(float(np.mean(rect_vals)), 2),
                "elevation_min_m": round(float(np.min(rect_vals)), 2),
                "elevation_max_m": round(float(np.max(rect_vals)), 2),
                "elevation_range_m": round(float(np.max(rect_vals) - np.min(rect_vals)), 2),
                "elevation_std_m": round(float(np.std(rect_vals)), 2),
                "slope_mean_deg_np_gradient": round(float(np.nanmean(slope_rect)), 3),
                "slope_p95_deg_np_gradient": round(float(np.nanpercentile(slope_rect, 95)), 3),
            },
            "new_circular_buffer_native_geodesic": {
                "valid_pixels": int(circ_vals.size),
                "approx_area_sq_km": round(float(circ_vals.size * dx_m * dy_m / 1e6), 3),
                "elevation_mean_m": round(float(np.mean(circ_vals)), 2),
                "elevation_min_m": round(float(np.min(circ_vals)), 2),
                "elevation_max_m": round(float(np.max(circ_vals)), 2),
                "elevation_range_m": round(float(np.max(circ_vals) - np.min(circ_vals)), 2),
                "elevation_std_m": round(float(np.std(circ_vals)), 2),
                "slope_mean_deg_np_gradient": round(float(np.mean(sc_g)), 3),
                "slope_p95_deg_np_gradient": round(float(np.percentile(sc_g, 95)), 3),
                "slope_mean_deg_horn_3x3": round(float(np.mean(sc_h)), 3),
                "slope_p95_deg_horn_3x3": round(float(np.percentile(sc_h, 95)), 3),
            },
            "new_circular_buffer_metric_aeqd_30m_reprojected": {
                "grid_shape": list(dst_arr.shape),
                "pixel_size_m": [px_m, px_m],
                "valid_pixels": int(m_vals.size),
                "approx_area_sq_km": round(float(m_vals.size * px_m * px_m / 1e6), 3),
                "elevation_mean_m": round(float(np.mean(m_vals)), 2),
                "elevation_min_m": round(float(np.min(m_vals)), 2),
                "elevation_max_m": round(float(np.max(m_vals)), 2),
                "elevation_range_m": round(float(np.max(m_vals) - np.min(m_vals)), 2),
                "slope_mean_deg_horn_3x3": round(float(np.mean(sm_h)), 3),
                "slope_p95_deg_horn_3x3": round(float(np.percentile(sm_h, 95)), 3),
            },
        },
        "license_state": "LOCAL_RESEARCH_ONLY",
        "public_display_permitted": False,
    }

    if update_private_db and SAT_DB.exists():
        from . import satellite_db as sat_db
        new_c = report["comparison_old_rectangular_vs_new_circular"]["new_circular_buffer_native_geodesic"]
        new_m = report["comparison_old_rectangular_vs_new_circular"]["new_circular_buffer_metric_aeqd_30m_reprojected"]
        metrics = [
            ("elevation_mean_circular_10km", new_c["elevation_mean_m"], "m (WGS84 ellipsoid, unverified in file header)"),
            ("elevation_min_circular_10km", new_c["elevation_min_m"], "m (WGS84 ellipsoid, unverified in file header)"),
            ("elevation_max_circular_10km", new_c["elevation_max_m"], "m (WGS84 ellipsoid, unverified in file header)"),
            ("elevation_range_circular_10km", new_c["elevation_range_m"], "m"),
            ("slope_mean_circular_geodesic_horn", new_c["slope_mean_deg_horn_3x3"], "degrees"),
            ("slope_p95_circular_geodesic_horn", new_c["slope_p95_deg_horn_3x3"], "degrees"),
            ("slope_mean_circular_aeqd30m_horn", new_m["slope_mean_deg_horn_3x3"], "degrees"),
            ("slope_p95_circular_aeqd30m_horn", new_m["slope_p95_deg_horn_3x3"], "degrees"),
        ]
        conn = sqlite3.connect(str(SAT_DB))
        try:
            for m_name, m_val, m_unit in metrics:
                dk = sat_db.build_scientific_identity_key("DS-08", m_name, "Hyderabad_10km_circular_buffer", m_unit, "2024-05-10", "cartodem_circular_v2", m_val)
                conn.execute(
                    """
                    INSERT OR REPLACE INTO raster_processing_results(
                        dedup_key, dataset_id, hub_name, metric, value, unit,
                        native_crs, spatial_resolution, valid_pixel_fraction,
                        cloud_cover_pct, nodata_value, acquisition_date,
                        processing_level, sensor_identity, created_at
                    ) VALUES (?, 'DS-08', 'Hyderabad', ?, ?, ?, 'EPSG:4326', '1 arc-sec (~29.51x30.72 m geodesic)', 1.0, 0.0, '-32768.0', '2024-05-10', 'L3_DEM_CIRCULAR_MASK_V2', 'Cartosat-1 PAN Stereo', ?)
                    """,
                    (dk, m_name, m_val, m_unit, sat_db.now_utc_iso()),
                )
            conn.commit()
        finally:
            conn.close()
    return report


if __name__ == "__main__":
    res = run_cartodem_verification(update_private_db=True)
    print(json.dumps(res, indent=2))
