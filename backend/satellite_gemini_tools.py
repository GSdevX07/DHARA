"""
Phase 23 — Read-Only Satellite & Environmental Intelligence Gemini AI Tools
===========================================================================
All 9 tools strictly enforce:
  - Dataset licensing permissions (never leak LOCAL_RESEARCH_ONLY or restricted data publicly)
  - Honest abstention when providers are pending approval / externally restricted
  - Clear distinction between satellite indices, forecasts, and ground-station measurements
  - Zero approval/publication authority for Gemini
"""

from __future__ import annotations

from typing import Any, Dict

from . import data_gov_client as dg
from . import environmental_quality as eq
from . import mosdac_client as mos
from . import nwdp_client as nwdp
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
        return {"found": True, "dataset": d}
    return {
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
        "classification": "externally_restricted_or_pricing_unconfirmed",
        "source": "ISRO SAC VEDAS (DS-10)",
        "reason": vs["connectivity_note"],
        "scientific_boundary": "NDVI is a vegetation index (NOT coverage %). NDMI is a vegetation moisture index (NOT groundwater or facility water consumption).",
    }


def tool_get_regional_terrain_context(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    hub = str(args.get("hub") or "Hyderabad").strip()
    match = next((h for h in lic.PRIORITY_HUBS_12 if h["hub"].lower() == hub.lower()), None)
    if not match:
        return {"available": False, "error": f"Hub '{hub}' is not in the 12 Phase 23 regional hubs."}
    buf = sp.build_geodesic_buffer(match["lat"], match["lon"], 10.0)
    conn = sat_db.get_sat_conn()
    try:
        cnt = conn.execute("SELECT COUNT(*) FROM satellite_catalogue_items WHERE lower(metadata_json) LIKE lower(?)", (f"%{match['hub']}%",)).fetchone()[0]
    finally:
        conn.close()
    return {
        "hub": match["hub"],
        "source": "ISRO NRSC Bhoonidhi CartoSat-1 CartoDEM 30m (DS-08, LOCAL_RESEARCH_ONLY)",
        "catalogue_scenes_indexed": cnt,
        "geodesic_buffer_10km": buf,
        "numerical_elevation_public": False,
        "note": "Raw CartoDEM GeoTIFF scenes are indexed as metadata only (LOCAL_RESEARCH_ONLY). Terrain metrics never imply facility flood probability.",
    }


def tool_get_groundwater_monitoring_profile(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    q = str(args.get("query") or "Ground Water Level").strip()
    res = nwdp.search_open_packages(q, rows=5)
    return {
        "source": "NWIC National Water Data Portal CKAN (DS-04, license_id='other-open')",
        "ok": res.get("ok", False),
        "total_open_packages": res.get("total_open_count", 0),
        "sample_packages": res.get("packages", [])[:3],
        "scientific_boundary": "Ground-station groundwater depth (mbgl) is strictly distinct from CGWB extraction-stage classifications and reservoir surface elevation (m MSL). Never implies facility pumping.",
    }


def tool_get_regional_air_quality(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    city = str(args.get("city") or "Hyderabad").strip()
    res = dg.fetch_cpcb_air_quality(city=city, limit=15, use_cache=True)
    if not res.get("ok"):
        return {"ok": False, "city": city, "error": res.get("error")}
    return {
        "ok": True,
        "city": city,
        "source": res["source"],
        "license": res["license"],
        "attribution": res["attribution"],
        "records_returned": res["records_returned"],
        "na_avg_count": res["na_avg_count"],
        "sample_readings": res["records"][:8],
        "scientific_boundary": "Raw ground-station pollutant concentrations (µg/m³) — NOT composite AQI.",
    }


def tool_get_regional_rainfall_history(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    hub = str(args.get("hub") or "Hyderabad").strip()
    return {
        "hub": hub,
        "source": "IMD Pune 0.25° Daily Gridded Rainfall NetCDF (DS-05, Pai et al., 2014)",
        "public_raw_export_permitted": False,
        "classification": "LOCAL_RESEARCH_ONLY; LICENSE_UNCONFIRMED",
        "note": "Raw IMD gridded rainfall series are held for local academic research only until redistribution is confirmed by IMD Pune. Distinct from NASA POWER reanalysis.",
    }


def tool_get_solar_forecast(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    return {
        "available": False,
        "classification": "awaiting_approval_or_externally_restricted",
        "vedas_status": "externally_restricted (WinError 10054; pricing unconfirmed)",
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
            "hub_a": hub_a, "hub_b": hub_b, "compatible_pairs": [],
            "note": "No published public regional observations currently available for both hubs. Unapproved or LOCAL_RESEARCH_ONLY datasets are excluded.",
        }
    pairs = []
    for a in oa:
        for b in ob:
            if a["parameter"] == b["parameter"]:
                comp = eq.check_comparison_compatibility(a, b)
                pairs.append({"parameter": a["parameter"], "compatible": comp["compatible"], "mismatches": comp["mismatches"], "a": a["normalized_value"], "b": b["normalized_value"], "unit": a["unit"]})
    return {"hub_a": hub_a, "hub_b": hub_b, "compatible_pairs": pairs}


def tool_get_environmental_data_limitations(args: Dict[str, Any], ctx: Any = None) -> Dict[str, Any]:
    return {
        "zero_cost_policy": "₹0.00 additional expenditure strictly enforced.",
        "limitations": [
            "Bhuvan LULC WMS (DS-01/DS-02): LICENSE_UNCONFIRMED (view-only; no proxy, caching, or RGB land-cover %).",
            "Bhuvan Flood Hazard Zonation WMS (DS-03): SCIENTIFICALLY_UNSUITABLE (Assam only; 0/12 DHARA hubs).",
            "IMD Pune 0.25° Rainfall (DS-05): LOCAL_RESEARCH_ONLY (Pai et al., 2014 citation; raw grid not redistributed).",
            "IMD GeoServer Warnings (DS-06): EXTERNALLY_RESTRICTED (undocumented endpoint).",
            "MOSDAC INSAT-3DR LST/Insolation (DS-09): Awaiting MOSDAC account approval.",
            "VEDAS API Console (DS-10): Host reset (WinError 10054) & pricing unconfirmed; 4 zero-quota services disabled.",
            "Satellite & station metrics NEVER replace metered facility IT load, electricity, water consumption, PUE, or WUE.",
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
    {"name": "get_satellite_dataset_metadata", "description": "Get Phase 23 ISRO/government satellite & environmental dataset licensing, origin, and free-only status.", "parameters": {"type": "OBJECT", "properties": {"dataset_id": {"type": "STRING", "description": "Optional dataset ID (DS-01..DS-10)"}}}},
    {"name": "get_regional_vegetation_profile", "description": "Check regional NDVI/NDMI vegetation index profile status for a hub (distinguishes index from coverage % and groundwater).", "parameters": {"type": "OBJECT", "properties": {"hub": {"type": "STRING"}}}},
    {"name": "get_regional_terrain_context", "description": "Get Bhoonidhi CartoDEM 30m metadata index & geodesic 10 km buffer context for one of the 12 DHARA regional hubs.", "parameters": {"type": "OBJECT", "properties": {"hub": {"type": "STRING"}}}},
    {"name": "get_groundwater_monitoring_profile", "description": "Search open-license NWDP CKAN groundwater monitoring packages (strictly distinct from CGWB extraction stage).", "parameters": {"type": "OBJECT", "properties": {"query": {"type": "STRING"}}}},
    {"name": "get_regional_air_quality", "description": "Retrieve live GODL-India CPCB ground-station pollutant concentrations (NOT composite AQI) for an Indian city.", "parameters": {"type": "OBJECT", "properties": {"city": {"type": "STRING"}}}},
    {"name": "get_regional_rainfall_history", "description": "Check IMD Pune 0.25° gridded rainfall licensing and provenance status for a hub.", "parameters": {"type": "OBJECT", "properties": {"hub": {"type": "STRING"}}}},
    {"name": "get_solar_forecast", "description": "Check regional solar insolation forecast availability (VEDAS/MOSDAC) and irradiance vs irradiation distinction.", "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "compare_environmental_context", "description": "Compare compatible published regional environmental observations between two Indian hubs.", "parameters": {"type": "OBJECT", "properties": {"hub_a": {"type": "STRING"}, "hub_b": {"type": "STRING"}}}},
    {"name": "get_environmental_data_limitations", "description": "Summarize Phase 23 satellite/environmental licensing restrictions, pending approvals, and scientific boundaries.", "parameters": {"type": "OBJECT", "properties": {}}},
]
