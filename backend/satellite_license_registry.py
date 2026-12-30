"""
Phase 23 — DHARA Satellite & Environmental Licensing, Cost-Policy & Hub Registry
================================================================================
Strict ZERO-COST policy (₹0.00 permitted expenditure).
Enforces Phase 23A & Phase 23B licensing and redistribution permissions in backend
routes, exports, Gemini tools, and public map layers — never relying on UI hiding alone.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

# Explicit Phase 23 permission states
PERMISSION_STATES = frozenset({
    "APPROVED_FOR_PUBLIC_DISPLAY",
    "APPROVED_FOR_NUMERICAL_ANALYSIS",
    "LOCAL_RESEARCH_ONLY",
    "REQUIRES_REGISTRATION",
    "LICENSE_UNCONFIRMED",
    "EXTERNALLY_RESTRICTED",
    "SCIENTIFICALLY_UNSUITABLE",
    "PRICING_UNCONFIRMED",
    "PAID_SERVICE_BLOCKED",
})

# 12 DHARA priority regional hubs (public regional reference coordinates — NOT facility coordinates)
PRIORITY_HUBS_12: List[Dict[str, Any]] = [
    {"hub": "Hyderabad", "state_ut": "Telangana", "lat": 17.3850, "lon": 78.4867, "imd_2024_mm": 858.9, "imd_grid_lat": 17.5, "imd_grid_lon": 78.5, "coastal_fallback": False},
    {"hub": "Mumbai", "state_ut": "Maharashtra", "lat": 19.0760, "lon": 72.8777, "imd_2024_mm": 3778.83, "imd_grid_lat": 19.0, "imd_grid_lon": 73.0, "coastal_fallback": False},
    {"hub": "Navi Mumbai", "state_ut": "Maharashtra", "lat": 19.0330, "lon": 73.0297, "imd_2024_mm": 3778.83, "imd_grid_lat": 19.0, "imd_grid_lon": 73.0, "coastal_fallback": False},
    {"hub": "Chennai", "state_ut": "Tamil Nadu", "lat": 13.0827, "lon": 80.2707, "imd_2024_mm": 1773.94, "imd_grid_lat": 13.25, "imd_grid_lon": 80.25, "coastal_fallback": True},
    {"hub": "Bengaluru", "state_ut": "Karnataka", "lat": 12.9716, "lon": 77.5946, "imd_2024_mm": 989.97, "imd_grid_lat": 13.0, "imd_grid_lon": 77.5, "coastal_fallback": False},
    {"hub": "Pune", "state_ut": "Maharashtra", "lat": 18.5204, "lon": 73.8567, "imd_2024_mm": 1300.38, "imd_grid_lat": 18.5, "imd_grid_lon": 73.75, "coastal_fallback": False},
    {"hub": "Delhi NCR", "state_ut": "Delhi", "lat": 28.6139, "lon": 77.2090, "imd_2024_mm": 648.79, "imd_grid_lat": 28.5, "imd_grid_lon": 77.25, "coastal_fallback": False},
    {"hub": "Noida", "state_ut": "Uttar Pradesh", "lat": 28.5355, "lon": 77.3910, "imd_2024_mm": 499.63, "imd_grid_lat": 28.5, "imd_grid_lon": 77.5, "coastal_fallback": False},
    {"hub": "Gurugram", "state_ut": "Haryana", "lat": 28.4595, "lon": 77.0266, "imd_2024_mm": 996.13, "imd_grid_lat": 28.5, "imd_grid_lon": 77.0, "coastal_fallback": False},
    {"hub": "Ahmedabad", "state_ut": "Gujarat", "lat": 23.0225, "lon": 72.5714, "imd_2024_mm": 1003.77, "imd_grid_lat": 23.0, "imd_grid_lon": 72.5, "coastal_fallback": False},
    {"hub": "Kolkata", "state_ut": "West Bengal", "lat": 22.5726, "lon": 88.3639, "imd_2024_mm": 1711.36, "imd_grid_lat": 22.5, "imd_grid_lon": 88.25, "coastal_fallback": False},
    {"hub": "Kochi", "state_ut": "Kerala", "lat": 9.9312, "lon": 76.2673, "imd_2024_mm": 3208.98, "imd_grid_lat": 10.0, "imd_grid_lon": 76.25, "coastal_fallback": False},
]

# VEDAS API Console services — strictly respecting reported quotas
VEDAS_SERVICES: List[Dict[str, Any]] = [
    {"id": "wrf_solar_wms", "name": "WRF SOLAR INSOLATION FORECAST WMS", "quota_per_hour": 6000, "enabled": True, "kind": "wms"},
    {"id": "s2_index_wms", "name": "On-the-fly index map service using S2", "quota_per_hour": 7500, "enabled": True, "kind": "wms"},
    {"id": "ai_cloud_mask_wms", "name": "AI cloud mask map service", "quota_per_hour": 6000, "enabled": True, "kind": "wms"},
    {"id": "s2_fcc_wms", "name": "S2 False Color Composite", "quota_per_hour": 6000, "enabled": True, "kind": "wms"},
    {"id": "awifs_fcc_wms", "name": "AWiFS False Color Composite", "quota_per_hour": 12000, "enabled": True, "kind": "wms"},
    {"id": "modis_ndvi_wms", "name": "MODIS NDVI WMS", "quota_per_hour": 6000, "enabled": True, "kind": "wms"},
    {"id": "s2_ndvi_ndmi_wms", "name": "NDVI, NDMI Map using S2", "quota_per_hour": 7500, "enabled": True, "kind": "wms"},
    {"id": "s2_ndvi_diff_wms", "name": "NDVI Difference from S2", "quota_per_hour": 6000, "enabled": True, "kind": "wms"},
    {"id": "s2_temporal_rgb_wms", "name": "Temporal RGB from S2", "quota_per_hour": 6000, "enabled": True, "kind": "wms"},
    {"id": "s2_index_point", "name": "Point profile for On-the-fly index using S2", "quota_per_hour": 600, "enabled": True, "kind": "numerical_profile"},
    {"id": "s2_scl_cloud_profile", "name": "SCL Cloud mask profile using S2", "quota_per_hour": 600, "enabled": True, "kind": "numerical_profile"},
    {"id": "s2_ndvi_ndmi_point", "name": "Point profile for NDVI, NDMI using S2", "quota_per_hour": 600, "enabled": True, "kind": "numerical_profile"},
    {"id": "s2_ndvi_ndmi_polygon", "name": "Polygon profile for NDVI, NDMI using S2", "quota_per_hour": 600, "enabled": True, "kind": "numerical_profile"},
    {"id": "temp_forecast_info", "name": "TEMPERATURE FORECAST INFO", "quota_per_hour": 600, "enabled": True, "kind": "numerical_profile"},
    {"id": "wrf_solar_info", "name": "WRF SOLAR INSOLATION FORECAST INFO", "quota_per_hour": 600, "enabled": True, "kind": "numerical_profile"},
    # Zero-quota services MUST stay disabled
    {"id": "s2_cloud_free_wms", "name": "S2 Cloud Free WMS", "quota_per_hour": 0, "enabled": False, "kind": "wms", "disabled_reason": "Zero quota — disabled under ₹0 policy"},
    {"id": "modis_ndvi_info", "name": "MODIS NDVI INFO", "quota_per_hour": 0, "enabled": False, "kind": "numerical_profile", "disabled_reason": "Zero quota — disabled under ₹0 policy"},
    {"id": "annual_insolation_wms", "name": "Annual Insolation WMS", "quota_per_hour": 0, "enabled": False, "kind": "wms", "disabled_reason": "Zero quota — disabled under ₹0 policy"},
    {"id": "awifs_ndvi_wms", "name": "AWiFS NDVI WMS", "quota_per_hour": 0, "enabled": False, "kind": "wms", "disabled_reason": "Zero quota — disabled under ₹0 policy"},
]

PRIORITY_BHOONIDHI_COLLECTIONS: List[str] = [
    "CartoSat-1_PAN_CartoDEM_30m",
    "ResourceSat-2_LISS3_BOA",
    "ResourceSat-2A_LISS3_BOA",
    "ResourceSat-2_AWIFS_BOA",
    "ResourceSat-2A_AWIFS_BOA",
    "EOS-06_OCM-LAC_NDVI_8day_360m",
    "EOS-06_OCM-GAC_NDVI_8day_1km",
    "EOS-06_OCM-LAC_AOD_8day_500m",
    "EOS-04_SAR-MRS_L2A",
    "NISAR_SSAR_VSSM",
]

# Authoritative Phase 23B Dataset Permission Register (DS-01 .. DS-10)
DATASET_PERMISSION_REGISTER: List[Dict[str, Any]] = [
    {
        "dataset_id": "DS-01",
        "provider": "NRSC / ISRO (Bhuvan)",
        "dataset_name": "ISRO Bhuvan LULC 1:250,000 WMS (AWiFS)",
        "dataset_version": "Annual 2004-05 to 2025-26",
        "data_origin": "Satellite-derived (Resourcesat-2/2A AWiFS)",
        "official_source": "https://bhuvan.nrsc.gov.in/",
        "license": "Bhuvan Terms (no public redistribution confirmed)",
        "free_access_status": "CONFIRMED_FREE_VIEW_ONLY",
        "local_research_permission": True,
        "numerical_analysis_permission": False,
        "public_visualization_permission": False,
        "proxy_permission": False,
        "caching_permission": False,
        "raw_redistribution_permission": False,
        "derived_stats_redistribution_permission": False,
        "export_permission": False,
        "states": ["LICENSE_UNCONFIRMED", "LOCAL_RESEARCH_ONLY"],
        "verification_date": "2026-12-30",
        "supporting_evidence": "https://bhuvan.nrsc.gov.in/terms.php (Phase 23B: rendered PNG only, no RGB land-cover % extraction, no proxy/cache).",
    },
    {
        "dataset_id": "DS-02",
        "provider": "NRSC / ISRO (Bhuvan)",
        "dataset_name": "ISRO Bhuvan LULC 1:50,000 WMS (LISS-III)",
        "dataset_version": "2005-06, 2011-12, 2015-16",
        "data_origin": "Satellite-derived (Resourcesat-2 LISS-III)",
        "official_source": "https://bhuvan.nrsc.gov.in/",
        "license": "Bhuvan Terms (no public redistribution confirmed)",
        "free_access_status": "CONFIRMED_FREE_VIEW_ONLY",
        "local_research_permission": True,
        "numerical_analysis_permission": False,
        "public_visualization_permission": False,
        "proxy_permission": False,
        "caching_permission": False,
        "raw_redistribution_permission": False,
        "derived_stats_redistribution_permission": False,
        "export_permission": False,
        "states": ["LICENSE_UNCONFIRMED", "LOCAL_RESEARCH_ONLY"],
        "verification_date": "2026-12-30",
        "supporting_evidence": "https://bhuvan.nrsc.gov.in/terms.php (Phase 23B).",
    },
    {
        "dataset_id": "DS-03",
        "provider": "NRSC / ISRO (Bhuvan)",
        "dataset_name": "ISRO Bhuvan Flood Hazard Zonation WMS",
        "dataset_version": "Assam 1998-2023 only",
        "data_origin": "Satellite-derived (SAR + Optical historic zonation)",
        "official_source": "https://bhuvan.nrsc.gov.in/",
        "license": "Unconfirmed",
        "free_access_status": "CONFIRMED_FREE_VIEW_ONLY",
        "local_research_permission": False,
        "numerical_analysis_permission": False,
        "public_visualization_permission": False,
        "proxy_permission": False,
        "caching_permission": False,
        "raw_redistribution_permission": False,
        "derived_stats_redistribution_permission": False,
        "export_permission": False,
        "states": ["SCIENTIFICALLY_UNSUITABLE", "LICENSE_UNCONFIRMED"],
        "verification_date": "2026-12-30",
        "supporting_evidence": "Phase 23B: Live WMS covers Assam only (0/12 DHARA priority hubs). Excluded from nationwide rollout.",
    },
    {
        "dataset_id": "DS-04",
        "provider": "NWIC / Ministry of Jal Shakti (NWDP)",
        "dataset_name": "NWDP CKAN Water Data Portal (Groundwater, Reservoir, River, Rainfall)",
        "dataset_version": "CKAN live ('license_id:other-open')",
        "data_origin": "Ground-station / Telemetry / Manual Gauge (CGWB, CWC, State GW)",
        "official_source": "https://nwdp.nwic.gov.in/api/3/action/package_search",
        "license": "FAIR Open & Shared ('other-open' packages only)",
        "free_access_status": "CONFIRMED_FREE",
        "local_research_permission": True,
        "numerical_analysis_permission": True,
        "public_visualization_permission": True,
        "proxy_permission": True,
        "caching_permission": True,
        "raw_redistribution_permission": False,
        "derived_stats_redistribution_permission": True,
        "export_permission": True,
        "states": ["APPROVED_FOR_NUMERICAL_ANALYSIS", "APPROVED_FOR_PUBLIC_DISPLAY"],
        "verification_date": "2026-12-30",
        "supporting_evidence": "https://nwdp.nwic.gov.in/footer/copyrightPolicy (only packages with license_id='other-open'; third-party bulk raw export restricted).",
    },
    {
        "dataset_id": "DS-05",
        "provider": "IMD Pune",
        "dataset_name": "IMD Pune 0.25-Degree Daily Gridded Rainfall (NetCDF)",
        "dataset_version": "1901-2025 (2024 verified)",
        "data_origin": "Interpolated Ground-Station Network (6,955 gauges; NOT satellite)",
        "official_source": "https://www.imdpune.gov.in/cmpg/Griddata/RF25.php",
        "license": "Free research download (Pai et al., 2014 citation; redistribution unconfirmed)",
        "free_access_status": "CONFIRMED_FREE",
        "local_research_permission": True,
        "numerical_analysis_permission": True,
        "public_visualization_permission": False,
        "proxy_permission": False,
        "caching_permission": True,
        "raw_redistribution_permission": False,
        "derived_stats_redistribution_permission": False,
        "export_permission": False,
        "states": ["APPROVED_FOR_NUMERICAL_ANALYSIS", "LOCAL_RESEARCH_ONLY", "LICENSE_UNCONFIRMED"],
        "verification_date": "2026-12-30",
        "supporting_evidence": "https://www.imdpune.gov.in/cmpg/Griddata/Rainfall_25_NetCDF.html (raw NetCDF kept local only; Pai et al. 2014 Mausam citation required).",
    },
    {
        "dataset_id": "DS-06",
        "provider": "IMD",
        "dataset_name": "IMD GeoServer Weather Warnings WMS",
        "dataset_version": "Undocumented endpoint",
        "data_origin": "Meteorological forecast/warning polygons",
        "official_source": "https://mausam.imd.gov.in/",
        "license": "None published",
        "free_access_status": "PRICING_UNCONFIRMED",
        "local_research_permission": False,
        "numerical_analysis_permission": False,
        "public_visualization_permission": False,
        "proxy_permission": False,
        "caching_permission": False,
        "raw_redistribution_permission": False,
        "derived_stats_redistribution_permission": False,
        "export_permission": False,
        "states": ["LICENSE_UNCONFIRMED", "EXTERNALLY_RESTRICTED"],
        "verification_date": "2026-12-30",
        "supporting_evidence": "Phase 23B: Do not embed or proxy undocumented reactjs.imd.gov.in/geoserver/imd/wms.",
    },
    {
        "dataset_id": "DS-07",
        "provider": "CPCB via data.gov.in (OGD India)",
        "dataset_name": "CPCB Real-Time Air Quality Index (NAQI)",
        "dataset_version": "Resource 3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69",
        "data_origin": "Ground-station CAAQMS continuous monitors",
        "official_source": "https://api.data.gov.in/resource/3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69",
        "license": "Government Open Data License - India (GODL-India)",
        "free_access_status": "CONFIRMED_FREE",
        "local_research_permission": True,
        "numerical_analysis_permission": True,
        "public_visualization_permission": True,
        "proxy_permission": True,
        "caching_permission": True,
        "raw_redistribution_permission": True,
        "derived_stats_redistribution_permission": True,
        "export_permission": True,
        "states": ["APPROVED_FOR_PUBLIC_DISPLAY", "APPROVED_FOR_NUMERICAL_ANALYSIS"],
        "verification_date": "2026-12-30",
        "supporting_evidence": "GODL-India (https://data.gov.in/ogpl_apis) — verified live HTTP 200 on 2026-12-30 with free registered API key.",
    },
    {
        "dataset_id": "DS-08",
        "provider": "NRSC / ISRO (Bhoonidhi)",
        "dataset_name": "ISRO Bhoonidhi STAC API (CartoDEM 30m, Resourcesat-2/2A, EOS-06, NISAR)",
        "dataset_version": "STAC API live (61 accessible collections)",
        "data_origin": "Satellite-derived (Cartosat-1 DEM, LISS-III, AWiFS, OCM, SAR, NISAR)",
        "official_source": "https://bhoonidhi-api.nrsc.gov.in",
        "license": "Indian Space Policy 2023 / NRSC EULA (raw redistribution prohibited)",
        "free_access_status": "CONFIRMED_FREE_OPEN_COLLECTIONS_ONLY",
        "local_research_permission": True,
        "numerical_analysis_permission": True,
        "public_visualization_permission": False,
        "proxy_permission": False,
        "caching_permission": True,
        "raw_redistribution_permission": False,
        "derived_stats_redistribution_permission": False,
        "export_permission": False,
        "states": ["LOCAL_RESEARCH_ONLY", "LICENSE_UNCONFIRMED"],
        "verification_date": "2026-12-30",
        "supporting_evidence": "https://bhoonidhi.nrsc.gov.in/bhoonidhi-api/ — live auth, collections (61), and CartoDEM search verified HTTP 200 on 2026-12-30. Priced/delayed products strictly blocked.",
    },
    {
        "dataset_id": "DS-09",
        "provider": "SAC / ISRO (MOSDAC)",
        "dataset_name": "ISRO MOSDAC (INSAT-3D/3DR/3DS LST, Rainfall, Solar Insolation)",
        "dataset_version": "Pending account approval",
        "data_origin": "Satellite-derived (Geostationary INSAT Imager TIR & VIS)",
        "official_source": "https://mosdac.gov.in/signup/",
        "license": "MOSDAC Data Dissemination Policy (pending approval)",
        "free_access_status": "PRICING_UNCONFIRMED",
        "local_research_permission": False,
        "numerical_analysis_permission": False,
        "public_visualization_permission": False,
        "proxy_permission": False,
        "caching_permission": False,
        "raw_redistribution_permission": False,
        "derived_stats_redistribution_permission": False,
        "export_permission": False,
        "states": ["REQUIRES_REGISTRATION", "LOCAL_RESEARCH_ONLY", "LICENSE_UNCONFIRMED", "PRICING_UNCONFIRMED"],
        "verification_date": "2026-12-30",
        "supporting_evidence": "MOSDAC registration submitted; administrator approval pending. Adapter kept disabled (MOSDAC_ENABLED=false).",
    },
    {
        "dataset_id": "DS-10",
        "provider": "SAC / ISRO (VEDAS)",
        "dataset_name": "ISRO VEDAS API Console (15 nonzero-quota services)",
        "dataset_version": "DHARA project created (15 active quotas; 4 zero-quota disabled)",
        "data_origin": "Satellite-derived (Sentinel-2, AWiFS, MODIS, WRF forecasts)",
        "official_source": "https://vedas.sac.gov.in/vconsole/",
        "license": "VEDAS SAC terms (public display & redistribution unconfirmed)",
        "free_access_status": "PRICING_UNCONFIRMED",
        "local_research_permission": True,
        "numerical_analysis_permission": False,
        "public_visualization_permission": False,
        "proxy_permission": False,
        "caching_permission": False,
        "raw_redistribution_permission": False,
        "derived_stats_redistribution_permission": False,
        "export_permission": False,
        "states": ["REQUIRES_REGISTRATION", "LOCAL_RESEARCH_ONLY", "LICENSE_UNCONFIRMED", "PRICING_UNCONFIRMED"],
        "verification_date": "2026-12-30",
        "supporting_evidence": "Official vapi-0.3.js SDK verified (SHA-256 cdc0c788...); API authentication succeeded in prior local Hyderabad pilot. Currently blocked strictly pending official ISRO/SAC free-entitlement (PRICING_UNCONFIRMED) and redistribution permission (LICENSE_UNCONFIRMED) — NOT an invalid API key.",
    },
]

_BY_ID = {d["dataset_id"]: d for d in DATASET_PERMISSION_REGISTER}


def is_free_only_enforced() -> bool:
    """Backend free-only policy defaults to TRUE and cannot be overridden by public requests."""
    raw = os.getenv("SATELLITE_FREE_ONLY", "true").strip().lower()
    return raw not in ("0", "false", "no")


def requires_admin_approval() -> bool:
    raw = os.getenv("SATELLITE_PUBLICATION_REQUIRES_APPROVAL", "true").strip().lower()
    return raw not in ("0", "false", "no")


def get_dataset_permission(dataset_id: str) -> Optional[Dict[str, Any]]:
    return _BY_ID.get(dataset_id)


def check_dataset_action_allowed(dataset_id: str, action: str) -> tuple[bool, str]:
    """
    Phase 23B hardened backend gate for ALL actions:
      'auth' | 'public_display' | 'numerical_analysis' | 'download' | 'processing' |
      'proxy' | 'cache' | 'export' | 'raw_redistribution' | 'derived_redistribution' |
      'scheduled_automation' | 'local_research'.
    Strictly blocks paid AND unconfirmed-pricing actions when SATELLITE_FREE_ONLY=true.
    """
    ds = get_dataset_permission(dataset_id)
    if not ds:
        return False, f"Unknown dataset_id '{dataset_id}' — denied by default."
    if "PAID_SERVICE_BLOCKED" in ds["states"]:
        return False, f"{dataset_id} is PAID_SERVICE_BLOCKED under ₹0.00 zero-cost policy."
    if "SCIENTIFICALLY_UNSUITABLE" in ds["states"]:
        return False, f"{dataset_id} is SCIENTIFICALLY_UNSUITABLE ({ds['supporting_evidence']})."
    if is_free_only_enforced() and ds["free_access_status"] == "PRICING_UNCONFIRMED":
        if action in (
            "auth", "numerical_analysis", "download", "processing",
            "public_display", "export", "raw_redistribution", "proxy",
            "scheduled_automation", "cache",
        ):
            return False, f"{dataset_id} has PRICING_UNCONFIRMED — blocked for '{action}' under ₹0.00 free-only policy."

    field_map = {
        "auth": "local_research_permission",
        "download": "numerical_analysis_permission",
        "processing": "numerical_analysis_permission",
        "scheduled_automation": "numerical_analysis_permission",
        "public_display": "public_visualization_permission",
        "numerical_analysis": "numerical_analysis_permission",
        "proxy": "proxy_permission",
        "cache": "caching_permission",
        "export": "export_permission",
        "raw_redistribution": "raw_redistribution_permission",
        "derived_redistribution": "derived_stats_redistribution_permission",
        "local_research": "local_research_permission",
    }
    key = field_map.get(action)
    if not key:
        return False, f"Unsupported action '{action}'."
    if not ds.get(key):
        return False, f"{dataset_id} denies '{action}' (states={ds['states']})."
    return True, "ok"


def check_resource_permission(
    dataset_id: str,
    action: str,
    *,
    resource_license_id: Optional[str] = None,
    resource_license_evidence: Optional[str] = None,
    package_id: Optional[str] = None,
    resource_id: Optional[str] = None,
    source_url: Optional[str] = None,
) -> tuple[bool, str]:
    """
    Resource-level licensing gate enforced across retrieval, staging, approval,
    publication, public API, exports, Gemini tools, and rollback.
    Requires nonempty verified HTTPS source_url, package_id, resource_id, and
    approved open license for DS-04 public/export/publication actions.
    """
    ok_ds, ds_reason = check_dataset_action_allowed(dataset_id, action)
    if not ok_ds:
        return False, ds_reason

    ds_upper = str(dataset_id or "").strip().upper()
    if action in ("public_display", "export", "raw_redistribution", "derived_redistribution"):
        if ds_upper == "DS-04":
            lic_norm = str(resource_license_id or "").strip().lower()
            approved_open = {"other-open", "godl-india", "cc-by-4.0", "cc0-1.0"}
            if not lic_norm:
                return False, "Missing resource-level license_id for DS-04 (cannot assume unrestricted redistribution)."
            if lic_norm not in approved_open:
                return False, f"Resource license '{resource_license_id}' is not in approved open-redistribution allowlist."
            if not (package_id or "").strip() or not (resource_id or "").strip():
                return False, "Missing resource-level provenance (package_id / resource_id required for DS-04 publication/display)."
            if not (source_url or "").strip().startswith("https://"):
                return False, "Missing verified nonempty HTTPS resource source_url."
            if not str(resource_license_evidence or "").strip():
                return False, "Missing mandatory resource_license_evidence for DS-04 public/export/publication action."
    return True, "ok"


def get_cost_policy_summary() -> Dict[str, Any]:
    """Admin-only ₹0.00 cost-policy indicator (never exposes secrets or invented billing)."""
    confirmed_free = [d["dataset_id"] for d in DATASET_PERMISSION_REGISTER if d["free_access_status"].startswith("CONFIRMED_FREE")]
    unconfirmed = [d["dataset_id"] for d in DATASET_PERMISSION_REGISTER if d["free_access_status"] == "PRICING_UNCONFIRMED"]
    blocked_paid = [d["dataset_id"] for d in DATASET_PERMISSION_REGISTER if "PAID_SERVICE_BLOCKED" in d["states"]]
    disabled_vedas = [s["name"] for s in VEDAS_SERVICES if not s["enabled"]]
    return {
        "free_only_mode_enabled": is_free_only_enforced(),
        "permitted_additional_expenditure_inr": 0.0,
        "publication_requires_admin_approval": requires_admin_approval(),
        "confirmed_free_datasets": confirmed_free,
        "pricing_unconfirmed_datasets": unconfirmed,
        "paid_services_blocked": blocked_paid,
        "disabled_zero_quota_vedas_services": disabled_vedas,
        "billing_data_note": "Zero billing configured; quota counts reflect official provider console declarations where available (no invented billing figures).",
    }
