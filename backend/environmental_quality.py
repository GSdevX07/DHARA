"""
Phase 23 — Environmental Data Quality, Comparison & Freshness Engine
====================================================================
Enforces scientific boundary compatibility before comparing environmental metrics
across regions, and prevents substituting forecasts/LST/regional signals for
actual facility measurements.
"""

from __future__ import annotations

from typing import Any, Dict


def check_comparison_compatibility(obs_a: Dict[str, Any], obs_b: Dict[str, Any]) -> Dict[str, Any]:
    """Compare only compatible parameters, units, periods, dataset versions, and geographic scales."""
    mismatches = []
    for key in ("parameter", "unit", "observation_period", "dataset_version", "measurement_boundary"):
        va = str(obs_a.get(key) or "").strip().lower()
        vb = str(obs_b.get(key) or "").strip().lower()
        if va != vb:
            mismatches.append(f"{key}: '{obs_a.get(key)}' vs '{obs_b.get(key)}'")
    return {
        "compatible": len(mismatches) == 0,
        "mismatches": mismatches,
    }


def classify_scientific_role(data_origin: str, parameter: str) -> str:
    p = (parameter or "").lower()
    o = (data_origin or "").lower()
    if "forecast" in o or "forecast" in p:
        return "regional_forecast_not_measurement"
    if "lst" in p or "surface temperature" in p:
        return "radiative_surface_temp_not_ambient_air"
    if "ndvi" in p or "ndmi" in p:
        return "satellite_vegetation_index_context"
    if "groundwater" in p:
        return "ground_station_depth_distinct_from_extraction_stage"
    if "pm2" in p or "pm10" in p or "no2" in p or "so2" in p or "aqi" in p:
        return "ambient_station_concentration_not_aqi"
    return "regional_environmental_context"
