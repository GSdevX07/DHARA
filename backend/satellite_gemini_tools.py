"""
Phase 23B-Impl — Grounded Gemini Satellite & Environmental AI Tools
====================================================================
Connects tools to ACTUAL numerical observations in dhara_satellite_environment_v1.db
while strictly enforcing licensing isolation (NEVER exposes LOCAL_RESEARCH_ONLY
CartoDEM raster numbers or IMD raw NetCDF values through public AI responses!).
"""

from __future__ import annotations

from typing import Any, Dict

from . import data_gov_client as dg
from . import environmental_quality as eq
from . import mosdac_client as mos
from . import satellite_db as sat_db
from . import satellite_license_registry as lic
from . import satellite_processing as sp
from . import vedas_client as ved


def tool_get_satellite_dataset_metadata(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    ds_id = str(args.get("dataset_id") or "").strip().upper()
    if ds_id:
        d = lic.get_dataset_permission(ds_id)
        if not d:
            return {"found": False, "error": f"Unknown dataset_id '{ds_id}'."}
        return {"found": True, "dataset": d, "data_tier": "catalogue_metadata"}
    return {
        "data_tier": "catalogue_metadata",
        "free_only_policy": True,
        "permitted_cost_inr": 0.0,
        "datasets": [
            {
                "dataset_id": d["dataset_id"],
                "dataset_name": d["dataset_name"],
                "provider": d["provider"],
                "data_origin": d["data_origin"],
                "states": d["states"],
                "public_display": d["public_visualization_permission"],
                "official_source": d["official_source"],
            }
            for d in lic.DATASET_PERMISSION_REGISTER
        ],
    }


def tool_get_regional_vegetation_profile(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    hub = str(args.get("hub") or "Hyderabad").strip()
    vs = ved.get_vedas_status()
    return {
        "hub": hub,
        "available": False,
        "data_tier": "unavailable",
        "source": "ISRO SAC VEDAS (DS-10)",
        "reason": vs["connectivity_note"],
        "scientific_boundary": "NDVI is a vegetation index (NOT coverage %). NDMI is a vegetation moisture index (NOT groundwater or facility water consumption).",
    }


def tool_get_regional_terrain_context(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    hub = str(args.get("hub") or "Hyderabad").strip()
    match = next((h for h in lic.PRIORITY_HUBS_12 if h["hub"].lower() == hub.lower()), None)
    if not match:
        return {"available": False, "data_tier": "unavailable", "error": f"Hub '{hub}' is not in the 12 Phase 23 regional hubs."}
    buf = sp.build_geodesic_buffer(match["lat"], match["lon"], 10.0)
    conn = sat_db.get_sat_conn()
    try:
        cnt = conn.execute("SELECT COUNT(*) FROM satellite_catalogue_items WHERE lower(metadata_json) LIKE lower(?)", (f"%{match['hub']}%",)).fetchone()[0]
        raster_done = conn.execute("SELECT COUNT(*) FROM raster_processing_results WHERE lower(hub_name)=lower(?)", (match["hub"],)).fetchone()[0]
    finally:
        conn.close()
    # STRICT LICENSING ISOLATION: Do NOT expose LOCAL_RESEARCH_ONLY CartoDEM elevation numbers publicly!
    return {
        "hub": match["hub"],
        "data_tier": "local_research_only",
        "source": "ISRO NRSC Bhoonidhi CartoSat-1 CartoDEM 30m (DS-08, LOCAL_RESEARCH_ONLY)",
        "catalogue_scenes_indexed": cnt,
        "private_raster_metrics_computed": raster_done > 0,
        "public_numerical_values_exposed": False,
        "geodesic_buffer_10km": buf,
        "note": "Actual CartoDEM 30m raster processing is completed and stored privately for research; public redistribution of derived statistics awaits NRSC EULA confirmation. Terrain never implies facility flood probability.",
    }


def tool_get_groundwater_monitoring_profile(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    hub = str(args.get("hub") or args.get("query") or "Hyderabad").strip()
    conn = sat_db.get_sat_conn()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT hub_name, parameter, normalized_value, unit, observation_period, geographic_boundary, quality_status FROM staged_observations WHERE dataset_id='DS-04' AND quality_status='verified' AND lower(hub_name) LIKE lower(?) LIMIT 8",
            (f"%{hub}%",),
        )]
        total_verified = conn.execute("SELECT COUNT(*) FROM staged_observations WHERE dataset_id='DS-04' AND quality_status='verified'").fetchone()[0]
    finally:
        conn.close()
    return {
        "source": "NWIC National Water Data Portal (DS-04, license_id='other-open')",
        "data_tier": "numerical_measurement" if rows else "catalogue_metadata",
        "total_verified_numerical_samples": total_verified,
        "hub_samples": rows,
        "scientific_boundary": "Ground-station groundwater depth (m bgl) is strictly distinct from CGWB extraction-stage classifications and reservoir surface elevation (m MSL). Never implies facility pumping.",
    }


def tool_get_regional_air_quality(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    city = str(args.get("city") or "Hyderabad").strip()
    res = dg.fetch_cpcb_air_quality(city=city, limit=15, use_cache=True)
    if not res.get("ok"):
        return {"ok": False, "data_tier": "unavailable", "city": city, "error": res.get("error")}
    return {
        "ok": True,
        "data_tier": "approved_public_observation",
        "city": city,
        "source": res["source"],
        "license": res["license"],
        "attribution": res["attribution"],
        "records_returned": res["records_returned"],
        "na_avg_count": res["na_avg_count"],
        "stale_count": res.get("stale_count", 0),
        "sample_readings": res["records"][:8],
        "scientific_boundary": "Raw ground-station pollutant concentrations (pollutant-specific units: CO in mg/m³, others in µg/m³) — NOT composite AQI.",
    }


def tool_get_regional_rainfall_history(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    hub = str(args.get("hub") or "Hyderabad").strip()
    return {
        "hub": hub,
        "data_tier": "local_research_only",
        "source": "IMD Pune 0.25° Daily Gridded Rainfall NetCDF (DS-05, Pai et al., 2014)",
        "public_raw_export_permitted": False,
        "classification": "LOCAL_RESEARCH_ONLY; LICENSE_UNCONFIRMED",
        "note": "Raw IMD gridded rainfall series are held for local academic research only until redistribution is confirmed by IMD Pune.",
    }


def tool_get_solar_forecast(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    return {
        "available": False,
        "data_tier": "forecast_unavailable",
        "vedas_status": ved.get_vedas_status()["connectivity_note"],
        "mosdac_status": mos.get_mosdac_status()["display_message"],
        "scientific_boundary": "Forecast irradiance (W/m²) is distinct from accumulated irradiation (kWh/m²) and never implies actual installed solar generation.",
    }


def tool_compare_environmental_context(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    hub_a = str(args.get("hub_a") or "Hyderabad").strip()
    hub_b = str(args.get("hub_b") or "Mumbai").strip()
    conn = sat_db.get_sat_conn()
    try:
        oa = [dict(r) for r in conn.execute("SELECT * FROM regional_environmental_observations WHERE lower(hub_name)=lower(?) AND publication_status='published'", (hub_a,))]
        ob = [dict(r) for r in conn.execute("SELECT * FROM regional_environmental_observations WHERE lower(hub_name)=lower(?) AND publication_status='published'", (hub_b,))]
    finally:
        conn.close()
    oa = [x for x in oa if lic.check_dataset_action_allowed(x["dataset_id"], "public_display")[0]]
    ob = [x for x in ob if lic.check_dataset_action_allowed(x["dataset_id"], "public_display")[0]]
    if not oa or not ob:
        return {
            "hub_a": hub_a, "hub_b": hub_b, "data_tier": "approved_public_observation",
            "compatible_pairs": [],
            "note": "No published public regional observations currently available for both hubs. LOCAL_RESEARCH_ONLY datasets are excluded.",
        }
    pairs = []
    for a in oa:
        for b in ob:
            if a["parameter"] == b["parameter"]:
                comp = eq.check_comparison_compatibility(a, b)
                pairs.append({"parameter": a["parameter"], "compatible": comp["compatible"], "mismatches": comp["mismatches"], "a": a["normalized_value"], "b": b["normalized_value"], "unit": a["unit"]})
    return {"hub_a": hub_a, "hub_b": hub_b, "data_tier": "approved_public_observation", "compatible_pairs": pairs}


def tool_get_environmental_data_limitations(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    return {
        "zero_cost_policy": "₹0.00 additional expenditure strictly enforced.",
        "limitations": [
            "Bhuvan LULC WMS (DS-01/DS-02): LICENSE_UNCONFIRMED (view-only; no proxy, caching, or RGB land-cover %).",
            "Bhuvan Flood Hazard Zonation WMS (DS-03): SCIENTIFICALLY_UNSUITABLE (Assam only; 0/12 DHARA hubs).",
            "IMD Pune 0.25° Rainfall (DS-05): LOCAL_RESEARCH_ONLY (Pai et al., 2014 citation; raw grid not redistributed).",
            "IMD GeoServer Warnings (DS-06): EXTERNALLY_RESTRICTED (undocumented endpoint).",
            "MOSDAC INSAT-3DR LST/Insolation (DS-09): Awaiting MOSDAC account approval.",
            "VEDAS API Console (DS-10): Awaiting documented endpoints & pricing confirmation; 4 zero-quota services disabled.",
            "CartoDEM 30m Hyderabad raster (DS-08): Actual elevation/slope computed locally and kept private pending NRSC EULA confirmation.",
        ],
    }


SATELLITE_TOOL_HANDLERS = {
    "get_satellite_dataset_metadata": tool_get_satellite_dataset_metadata,
    "get_regional_vegetation_profile": tool_get_regional_vegetation_profile,
    "get_regional_terrain_context": tool_get_regional_terrain_context,
    "get_groundwater_monitoring_profile": tool_get_groundwater_monitoring_profile,
    "get_regional_air_quality": tool_get_regional_air_quality,
    "get_regional_rainfall_history": tool_get_regional_rainfall_history,
    "get_solar_forecast": tool_get_solar_forecast,
    "compare_environmental_context": tool_compare_environmental_context,
    "get_environmental_data_limitations": tool_get_environmental_data_limitations,
}

SATELLITE_TOOL_DECLARATIONS = [
    {"name": "get_satellite_dataset_metadata", "description": "Get Phase 23 ISRO/government satellite & environmental dataset licensing, origin, and free-only status.", "parameters": {"type": "OBJECT", "properties": {"dataset_id": {"type": "STRING"}}}},
    {"name": "get_regional_vegetation_profile", "description": "Check regional NDVI/NDMI vegetation index profile status (VEDAS).", "parameters": {"type": "OBJECT", "properties": {"hub": {"type": "STRING"}}}},
    {"name": "get_regional_terrain_context", "description": "Check Bhoonidhi CartoDEM 30m metadata/processing status (LOCAL_RESEARCH_ONLY; never exposes restricted elevation values publicly).", "parameters": {"type": "OBJECT", "properties": {"hub": {"type": "STRING"}}}},
    {"name": "get_groundwater_monitoring_profile", "description": "Retrieve verified NWDP open-license numerical groundwater observations (distinct from CGWB extraction stage).", "parameters": {"type": "OBJECT", "properties": {"hub": {"type": "STRING"}}}},
    {"name": "get_regional_air_quality", "description": "Retrieve live GODL-India CPCB station pollutant concentrations (pollutant-specific units, NOT composite AQI).", "parameters": {"type": "OBJECT", "properties": {"city": {"type": "STRING"}}}},
    {"name": "get_regional_rainfall_history", "description": "Check IMD Pune 0.25° gridded rainfall licensing and provenance status.", "parameters": {"type": "OBJECT", "properties": {"hub": {"type": "STRING"}}}},
    {"name": "get_solar_forecast", "description": "Check regional solar insolation forecast availability (VEDAS/MOSDAC).", "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "compare_environmental_context", "description": "Compare compatible published regional environmental observations between two hubs.", "parameters": {"type": "OBJECT", "properties": {"hub_a": {"type": "STRING"}, "hub_b": {"type": "STRING"}}}},
    {"name": "get_environmental_data_limitations", "description": "Summarize Phase 23 satellite/environmental licensing restrictions, pending approvals, and scientific boundaries.", "parameters": {"type": "OBJECT", "properties": {}}},
]
