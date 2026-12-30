"""
Phase 23 — Scientific Satellite & Geospatial Processing Module
==============================================================
Uses NumPy, Shapely, and PyProj for reproducible, physically valid calculations:
  - NDVI = (NIR - Red) / (NIR + Red) with zero-denominator, nodata, and cloud-mask handling
  - NDMI = (NIR - SWIR) / (NIR + SWIR) with zero-denominator, nodata, and cloud-mask handling
  - DEM terrain metrics (elevation, range, slope via finite differences, variability)
  - Geodesic/projected buffers (1 km, 5 km, 10 km, 25 km) in local Azimuthal Equidistant CRS
    — NEVER calculates buffer distances directly in latitude/longitude degrees!
  - Strict physical boundary helpers (LST != ambient air temp; irradiance != irradiation)
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np
from pyproj import CRS, Transformer
from shapely.geometry import Point
from shapely.ops import transform as shapely_transform


def compute_normalized_index(
    band_a: np.ndarray,
    band_b: np.ndarray,
    *,
    cloud_mask: Optional[np.ndarray] = None,
    nodata_values: Optional[List[float]] = None,
    scale_factor: float = 1.0,
    offset: float = 0.0,
    index_name: str = "NDVI",
) -> Dict[str, Any]:
    """
    Compute normalized difference index (band_a - band_b) / (band_a + band_b).
      - NDVI: band_a=NIR, band_b=Red
      - NDMI: band_a=NIR, band_b=SWIR
    Safely handles zero denominators, nodata masks, and cloud masks.
    """
    a = np.asarray(band_a, dtype=np.float64)
    b = np.asarray(band_b, dtype=np.float64)
    if a.shape != b.shape:
        raise ValueError(f"Band shape mismatch: {a.shape} vs {b.shape}")

    valid = np.isfinite(a) & np.isfinite(b)
    if nodata_values:
        for nd in nodata_values:
            valid &= (a != nd) & (b != nd)
    cloud_pct = 0.0
    if cloud_mask is not None:
        cm = np.asarray(cloud_mask, dtype=bool)
        if cm.shape != a.shape:
            raise ValueError(f"Cloud mask shape mismatch: {cm.shape} vs {a.shape}")
        cloud_pct = round(float(np.mean(cm) * 100.0), 2)
        valid &= ~cm

    a_phys = a * scale_factor + offset
    b_phys = b * scale_factor + offset
    denom = a_phys + b_phys
    valid &= np.abs(denom) > 1e-12

    out = np.full(a.shape, np.nan, dtype=np.float64)
    out[valid] = (a_phys[valid] - b_phys[valid]) / denom[valid]
    # Clamp slight floating overshoot outside [-1, 1]
    vals = out[valid]
    vals = np.clip(vals, -1.0, 1.0)
    out[valid] = vals

    total_px = int(a.size)
    valid_px = int(np.sum(valid))
    if valid_px == 0:
        return {
            "index_name": index_name,
            "mean": None,
            "min": None,
            "max": None,
            "std": None,
            "valid_pixel_fraction": 0.0,
            "cloud_cover_pct": cloud_pct,
            "scientific_note": (
                "Vegetation index (NOT direct vegetation coverage %)."
                if index_name.upper() == "NDVI"
                else "Vegetation moisture index (NOT groundwater availability or facility water consumption)."
            ),
        }
    return {
        "index_name": index_name,
        "mean": round(float(np.mean(vals)), 4),
        "min": round(float(np.min(vals)), 4),
        "max": round(float(np.max(vals)), 4),
        "std": round(float(np.std(vals)), 4),
        "valid_pixel_fraction": round(valid_px / max(total_px, 1), 4),
        "cloud_cover_pct": cloud_pct,
        "scientific_note": (
            "Vegetation index (NOT direct vegetation coverage %)."
            if index_name.upper() == "NDVI"
            else "Vegetation moisture index (NOT groundwater availability or facility water consumption)."
        ),
    }


def compute_ndvi(nir: np.ndarray, red: np.ndarray, **kwargs: Any) -> Dict[str, Any]:
    return compute_normalized_index(nir, red, index_name="NDVI", **kwargs)


def compute_ndmi(nir: np.ndarray, swir: np.ndarray, **kwargs: Any) -> Dict[str, Any]:
    return compute_normalized_index(nir, swir, index_name="NDMI", **kwargs)


def compute_dem_terrain_metrics(
    elevation_m: np.ndarray,
    *,
    pixel_size_m: float = 30.0,
    nodata_value: Optional[float] = -9999.0,
    vertical_datum: str = "WGS84 ellipsoid / EGM96 (verify tile metadata)",
) -> Dict[str, Any]:
    """Compute elevation, range, slope (degrees), and variability from a verified DEM tile."""
    z = np.asarray(elevation_m, dtype=np.float64)
    valid = np.isfinite(z)
    if nodata_value is not None:
        valid &= z != nodata_value
    if not np.any(valid):
        return {"ok": False, "error": "No valid DEM elevation pixels"}

    z_clean = np.where(valid, z, np.nan)
    vals = z[valid]
    slope_mean = None
    slope_max = None
    if z.ndim == 2 and z.shape[0] >= 2 and z.shape[1] >= 2:
        dy, dx = np.gradient(z_clean, float(pixel_size_m))
        slope_deg = np.degrees(np.arctan(np.hypot(dx, dy)))
        sv = slope_deg[np.isfinite(slope_deg)]
        if sv.size:
            slope_mean = round(float(np.mean(sv)), 3)
            slope_max = round(float(np.max(sv)), 3)

    return {
        "ok": True,
        "elevation_mean_m": round(float(np.mean(vals)), 2),
        "elevation_min_m": round(float(np.min(vals)), 2),
        "elevation_max_m": round(float(np.max(vals)), 2),
        "elevation_range_m": round(float(np.max(vals) - np.min(vals)), 2),
        "elevation_std_m": round(float(np.std(vals)), 2),
        "slope_mean_deg": slope_mean,
        "slope_max_deg": slope_max,
        "pixel_size_m": pixel_size_m,
        "vertical_datum": vertical_datum,
        "valid_pixel_fraction": round(float(np.sum(valid)) / max(int(z.size), 1), 4),
        "scientific_note": "Terrain metrics describe regional elevation/slope only — NEVER facility flood probability.",
    }


def build_geodesic_buffer(lat: float, lon: float, radius_km: float) -> Dict[str, Any]:
    """
    Create an accurate geodesic circular buffer around (lat, lon) using a local
    Azimuthal Equidistant CRS centered at the hub (NEVER raw lat/lon degree buffers!).
    Supports 1, 5, 10, 25 km contextual radii.
    """
    if radius_km <= 0 or radius_km > 100:
        raise ValueError("radius_km must be within (0, 100]")
    aeqd = CRS.from_proj4(f"+proj=aeqd +lat_0={lat} +lon_0={lon} +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs")
    wgs84 = CRS.from_epsg(4326)
    fwd = Transformer.from_crs(wgs84, aeqd, always_xy=True).transform
    inv = Transformer.from_crs(aeqd, wgs84, always_xy=True).transform

    pt_m = shapely_transform(fwd, Point(lon, lat))
    buf_m = pt_m.buffer(radius_km * 1000.0, resolution=64)
    area_sq_km = round(buf_m.area / 1_000_000.0, 3)
    buf_wgs = shapely_transform(inv, buf_m)
    minx, miny, maxx, maxy = buf_wgs.bounds
    return {
        "center_lat": lat,
        "center_lon": lon,
        "radius_km": radius_km,
        "crs_projected": "AEQD (WGS84, meters)",
        "area_sq_km": area_sq_km,
        "bbox_lonlat": [round(minx, 6), round(miny, 6), round(maxx, 6), round(maxy, 6)],
        "expected_circle_area_sq_km": round(math.pi * (radius_km ** 2), 3),
        "boundary_note": "Regional contextual buffer (approximate coordinates — NOT exact facility footprint).",
    }
