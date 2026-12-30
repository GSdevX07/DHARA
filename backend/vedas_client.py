"""
Phase 23 Final — Hardened ISRO SAC VEDAS VAPI v0.3 Server-Side Adapter
======================================================================
Verified directly from official SDK:
  URL:     https://vedas.sac.gov.in/vconsole/static/js/lib/vapi-0.3.js
  Size:    27,866 bytes
  SHA-256: cdc0c78853ea2477c4093e072d3c535b45613dbff1290fb5d8cec5c9a6281f07

STRICT ZERO-COST & SCIENTIFIC GUARANTEES:
  - ZERO production pricing-gate bypass parameters (NO bypass_pricing_gate_for_test,
    NO allow_local_research_auth!).
  - Every authenticated /vapi/ operation calls check_dataset_action_allowed("DS-10",
    "numerical_analysis") BEFORE opening any network socket. While DS-10 is
    PRICING_UNCONFIRMED, ZERO authenticated upstream requests can occur!
  - Parameter-specific scientific validation for NDVI, NDMI, MODIS NDVI, cloud masks,
    WRF solar irradiance, and temperature forecasts (raw vs normalized separated;
    NO assumed MODIS /10000 scaling without product-specific evidence; exact polygon
    spatial statistic marked undisclosed; forecast issue & valid time separated).
  - NEVER exposes VEDAS_API_KEY anywhere. NEVER uses MapMyIndia key from SDK.
  - NEVER bypasses /vapi/ gateway authentication.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.parse
from datetime import datetime
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from . import satellite_db as sat_db
from . import satellite_http as shttp
from . import satellite_license_registry as lic

VAPI_SDK_URL = "https://vedas.sac.gov.in/vconsole/static/js/lib/vapi-0.3.js"
VAPI_SDK_VERSION = "0.3"
VAPI_SDK_SHA256 = "cdc0c78853ea2477c4093e072d3c535b45613dbff1290fb5d8cec5c9a6281f07"
VAPI_TIMESTAMP_URL = "https://vedas.sac.gov.in/ridam_server3/meta/dataset_timestamp?prefix="
VEDAS_ALLOWED_HOSTS: FrozenSet[str] = frozenset({"vedas.sac.gov.in"})
MAX_POLYGON_VERTICES = 64
EMPIRICAL_PILOT_POLYGON_RADIUS_KM = 5.0  # Observed working on Hyderabad pilot; NOT claimed as universal provider limit
MIN_RATE_LIMIT_DELAY_S = 0.5
_last_call_ts: Dict[str, float] = {}

VAPI_SERVICE_CATALOG: Dict[str, Dict[str, Any]] = {
    "NDVI": {
        "sdk_keys": ["NDVI"], "param": "NDVI", "dataset_id": "T3S1P1",
        "wms_server": "ridam_server3", "info_server": "ridam_server3", "info_layer": "T5S1I1",
        "polygon_supported": True, "polygon_layer": "T5S1I2", "cloud_mask_layer": "T5S1I3",
        "kind": "historical_observation", "scientific_unit": "dimensionless index [-1, 1]",
        "enabled": True,
    },
    "NDMI": {
        "sdk_keys": ["NDMI"], "param": "NDMI", "dataset_id": "T3S6P1",
        "wms_server": "ridam_server3", "info_server": "ridam_server3", "info_layer": "T5S1I1",
        "polygon_supported": True, "polygon_layer": "T5S1I2", "cloud_mask_layer": "T5S1I3",
        "kind": "historical_observation", "scientific_unit": "dimensionless index [-1, 1]",
        "enabled": True,
    },
    "modis_ndvi": {
        "sdk_keys": ["modis_ndvi"], "param": "modis_ndvi", "dataset_id": "T3S1P2",
        "wms_server": "ridam_server3", "info_server": "ridam_server3", "info_layer": "T0S0I0",
        "polygon_supported": False, "cloud_mask_layer": None,
        "kind": "historical_observation", "scientific_unit": "raw MODIS scaled integer (scaling factor unverified in API response)",
        "enabled": True,
    },
    "WRF": {
        "sdk_keys": ["WRF"], "param": "WRF", "dataset_id": "T2S1P24",
        "wms_server": "ridam_server", "info_server": "ridam_server", "info_layer": "T0S0I0",
        "polygon_supported": False, "cloud_mask_layer": None,
        "kind": "forecast", "scientific_unit": "W/m² (forecast irradiance — distinct from historical measured irradiation)",
        "enabled": True,
    },
    "TEMPERATURE_FORECAST": {
        "sdk_keys": ["TEMPERATURE_FORECAST"], "param": "TEMPERATURE_FORECAST", "dataset_id": "T5S2P4",
        "wms_server": "ridam_server3", "info_server": "ridam_server", "info_layer": "T0S0I0",
        "polygon_supported": False, "cloud_mask_layer": None,
        "kind": "forecast", "scientific_unit": "°C (forecast — NOT substituted directly into AEC-PI equations)",
        "enabled": True,
    },
    "sentinel2_CLOUD_MASK": {
        "sdk_keys": ["sentinel2_CLOUD_MASK"], "param": "FUSED_CLOUD_MASK", "dataset_id": "T0S5P1",
        "wms_server": "ridam_server2", "info_server": "ridam_server2", "info_layer": "T5S1I1",
        "polygon_supported": False, "cloud_mask_layer": "T5S1I3",
        "kind": "quality_flag", "scientific_unit": "binary/categorical cloud-mask flag",
        "enabled": True,
    },
    "NDWI": {
        "sdk_keys": ["NDWI"], "param": "NDWI", "dataset_id": "T0S1P0",
        "wms_server": "ridam_server2", "info_server": "ridam_server2", "info_layer": "T5S1I1",
        "polygon_supported": False, "cloud_mask_layer": "T5S1I3",
        "kind": "historical_observation", "scientific_unit": "dimensionless index (surface water indicator)",
        "enabled": True,
    },
    "MNDWI": {
        "sdk_keys": ["MNDWI"], "param": "MNDWI", "dataset_id": "T0S1P0",
        "wms_server": "ridam_server2", "info_server": "ridam_server2", "info_layer": "T5S1I1",
        "polygon_supported": False, "cloud_mask_layer": "T5S1I3",
        "kind": "historical_observation", "scientific_unit": "dimensionless index (modified water indicator)",
        "enabled": True,
    },
    "sentinel2_fcc": {
        "sdk_keys": ["sentinel2_fcc"], "param": None, "dataset_id": "T0S1P0",
        "wms_server": "ridam_server2", "info_server": None, "info_layer": None,
        "polygon_supported": False, "kind": "wms_imagery", "scientific_unit": "RGB imagery", "enabled": True,
    },
    "awifs_fcc": {
        "sdk_keys": ["awifs_fcc"], "param": None, "dataset_id": "T0S1P1",
        "wms_server": "ridam_server3", "info_server": None, "info_layer": None,
        "polygon_supported": False, "kind": "wms_imagery", "scientific_unit": "RGB imagery", "enabled": True,
    },
    "Sentinel-2 NDVI Difference (A-B)": {
        "sdk_keys": ["Sentinel-2 NDVI Difference (A-B)"], "param": None, "dataset_id": "T3S1P1",
        "wms_server": "ridam_server3", "info_server": None, "info_layer": None,
        "polygon_supported": False, "kind": "wms_diff", "scientific_unit": "difference imagery", "enabled": True,
    },
}

_ALIAS_MAP: Dict[str, str] = {
    "ndvi": "NDVI", "sentinel2_ndvi": "NDVI", "sentinel2_ndvi_rgb": "NDVI",
    "ndmi": "NDMI", "sentinel2_ndmi": "NDMI", "sentinel2_ndmi_cloud_mask": "NDMI",
    "modis_ndvi": "modis_ndvi", "wrf": "WRF", "temperature_forecast": "TEMPERATURE_FORECAST",
    "ndwi": "NDWI", "mndwi": "MNDWI",
    "sentinel2_cloud_mask": "sentinel2_CLOUD_MASK", "fused_cloud_mask": "sentinel2_CLOUD_MASK",
    "sentinel2_fcc": "sentinel2_fcc", "awifs_fcc": "awifs_fcc",
    "sentinel-2 ndvi difference (a-b)": "Sentinel-2 NDVI Difference (A-B)",
}


def resolve_service_name(name: str) -> Optional[str]:
    return _ALIAS_MAP.get((name or "").strip().lower())


def _check_api_key_format(raw_key: str) -> Tuple[bool, str]:
    k = (raw_key or "").strip()
    if not k:
        return False, "awaiting_credentials"
    if any(ch.isspace() for ch in k):
        return False, "invalid_api_key_format"
    return True, "ok"


def validate_yyyymmdd(date_str: str) -> bool:
    s = str(date_str or "").strip()
    if not re.fullmatch(r"\d{8}", s):
        return False
    try:
        datetime.strptime(s, "%Y%m%d")
        return True
    except ValueError:
        return False


def validate_vapi_timestamp(ts_str: str) -> bool:
    """Validate VAPI point-profile timestamps (YYYYMMDD, ISO-8601, or RFC-2822 forecast GMT dates)."""
    s = str(ts_str or "").strip()
    if not s:
        return False
    if validate_yyyymmdd(s):
        return True
    for fmt in (
        "%Y-%m-%d",
        "%Y%m%d %H:%M:%S",
        "%Y%m%d %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%SZ",
    ):
        try:
            dt = datetime.strptime(s, fmt)
            return 1990 <= dt.year <= 2100
        except ValueError:
            continue
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(s)
        return dt is not None and 1990 <= dt.year <= 2100
    except (TypeError, ValueError, IndexError):
        return False


def validate_lon_lat(lon: float, lat: float) -> Tuple[bool, str]:
    try:
        lo, la = float(lon), float(lat)
    except (TypeError, ValueError):
        return False, "Non-numeric coordinates"
    if not (math.isfinite(lo) and math.isfinite(la)):
        return False, "Non-finite coordinates"
    if not (68.0 <= lo <= 98.0 and 6.0 <= la <= 38.5):
        return False, f"Coordinates (lon={lo}, lat={la}) outside India bounds — check lon,lat ordering!"
    return True, "ok"


def validate_closed_polygon(coords: List[List[float]]) -> Tuple[bool, str]:
    if not isinstance(coords, list) or len(coords) < 4:
        return False, "Polygon must contain at least 4 coordinates (3 vertices + closing point)."
    if len(coords) > MAX_POLYGON_VERTICES:
        return False, f"Polygon vertex count ({len(coords)}) exceeds safe limit ({MAX_POLYGON_VERTICES})."
    for pt in coords:
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            return False, "Each polygon coordinate must be [lon, lat]."
        ok, msg = validate_lon_lat(pt[0], pt[1])
        if not ok:
            return False, msg
    if abs(float(coords[0][0]) - float(coords[-1][0])) > 1e-9 or abs(float(coords[0][1]) - float(coords[-1][1])) > 1e-9:
        return False, "Polygon ring is not closed (first coordinate must equal last coordinate)."
    return True, "ok"


def validate_index_value(val: Any, *, index_name: str = "NDVI", nodata_values: Tuple[float, ...] = (-9999.0, -32768.0)) -> Dict[str, Any]:
    """Validate NDVI / NDMI values; never treats unknown byte-scaled integers as validated physical indices."""
    if val is None:
        return {"valid": False, "reason": "null_or_cloud_masked", "raw_value": None, "normalized_value": None, "value": None}
    try:
        f = float(val)
    except (TypeError, ValueError):
        return {"valid": False, "reason": "non_numeric", "raw_value": val, "normalized_value": None, "value": None}
    if not math.isfinite(f) or f in nodata_values:
        return {"valid": False, "reason": "nodata_or_non_finite", "raw_value": f, "normalized_value": None, "value": None}
    if -1.0 <= f <= 1.0:
        nf = round(f, 4)
        return {"valid": True, "scale": "physical_normalized", "raw_value": f, "normalized_value": nf, "value": nf, "index": index_name}
    if 0.0 <= f <= 255.0:
        return {"valid": False, "scale": "byte_scaled_unverified_divisor", "reason": "scaling_unverified", "raw_value": f, "normalized_value": None, "value": None, "index": index_name}
    return {"valid": False, "reason": "out_of_physical_range", "raw_value": f, "normalized_value": None, "value": None}


def validate_parameter_value(param: str, val: Any, *, nodata_values: Tuple[float, ...] = (-9999.0, -32768.0)) -> Dict[str, Any]:
    """
    Parameter-specific scientific validator preserving raw_value and normalized_value separately.
    - NDVI / NDMI: physical [-1, 1] (byte-scaled flagged unverified, normalized_value=None)
    - modis_ndvi: NEVER blindly divides by 10000 without product metadata! Keeps raw_value & scale_unverified.
    - CLOUD_MASK: binary/categorical integer flag
    - WRF: solar irradiance W/m² in [0, 1400] (above top-of-atmosphere solar constant 1361 W/m² rejected!)
    - TEMPERATURE_FORECAST: ambient °C in [-60, 60]
    """
    p = (param or "").strip()
    pu = p.upper()
    if val is None:
        return {"valid": False, "reason": "null_value", "raw_value": None, "normalized_value": None}
    try:
        f = float(val)
    except (TypeError, ValueError):
        return {"valid": False, "reason": "non_numeric", "raw_value": val, "normalized_value": None}
    if not math.isfinite(f) or f in nodata_values:
        return {"valid": False, "reason": "nodata_or_non_finite", "raw_value": f, "normalized_value": None}

    if pu in ("NDVI", "NDMI", "NDWI", "MNDWI"):
        return validate_index_value(f, index_name=pu, nodata_values=nodata_values)
    if p.lower() == "modis_ndvi":
        if -1.0 <= f <= 1.0:
            return {"valid": True, "scale": "physical_normalized", "raw_value": f, "normalized_value": round(f, 4)}
        # Do NOT assume /10000 scaling without authoritative product metadata!
        return {
            "valid": False,
            "scale": "raw_modis_scale_factor_unverified",
            "reason": "product_scale_factor_unverified",
            "raw_value": f,
            "normalized_value": None,
        }
    if "CLOUD" in pu:
        if f in (0.0, 1.0) or (0 <= f <= 11 and f == int(f)):
            return {"valid": True, "scale": "categorical_flag", "raw_value": int(f), "normalized_value": int(f)}
        return {"valid": False, "reason": "invalid_cloud_flag", "raw_value": f, "normalized_value": None}
    if pu == "WRF":
        if 0.0 <= f <= 1400.0:
            return {"valid": True, "scale": "W/m2_forecast_irradiance", "raw_value": f, "normalized_value": round(f, 4)}
        return {"valid": False, "reason": "irradiance_out_of_physical_bounds", "raw_value": f, "normalized_value": None}
    if pu == "TEMPERATURE_FORECAST":
        if -60.0 <= f <= 60.0:
            return {"valid": True, "scale": "celsius_forecast", "raw_value": f, "normalized_value": round(f, 4)}
        return {"valid": False, "reason": "temperature_out_of_physical_bounds", "raw_value": f, "normalized_value": None}
    return {"valid": False, "reason": f"unknown_parameter:{param}", "raw_value": f, "normalized_value": None}


def _pace(bucket: str) -> None:
    now = time.monotonic()
    prev = _last_call_ts.get(bucket, 0.0)
    wait = MIN_RATE_LIMIT_DELAY_S - (now - prev)
    if wait > 0:
        time.sleep(min(wait, 1.0))
    _last_call_ts[bucket] = time.monotonic()


def build_vapi_chart_request(lon: float, lat: float, param: str, from_time: str, to_time: str, *, key: str) -> Tuple[str, Dict[str, Any]]:
    canon = resolve_service_name(param)
    if not canon or not VAPI_SERVICE_CATALOG[canon].get("info_layer"):
        raise ValueError(f"Unsupported numerical VAPI parameter: {param}")
    ok_ll, msg_ll = validate_lon_lat(lon, lat)
    if not ok_ll:
        raise ValueError(msg_ll)
    if not (validate_yyyymmdd(from_time) and validate_yyyymmdd(to_time) and from_time <= to_time):
        raise ValueError(f"Invalid YYYYMMDD date range: {from_time}..{to_time}")
    cfg = VAPI_SERVICE_CATALOG[canon]
    args: Dict[str, Any] = {
        "dataset_id": cfg["dataset_id"],
        "from_time": from_time,
        "to_time": to_time,
        "param": cfg["param"],
        "lon": float(lon),
        "lat": float(lat),
    }
    if canon not in ("WRF", "TEMPERATURE_FORECAST", "modis_ndvi"):
        args["filter_nodata"] = "no"
        args["composite"] = False
    url = f"https://vedas.sac.gov.in/vapi/{cfg['info_server']}/info/?X-API-KEY={urllib.parse.quote(key)}"
    return url, {"layer": cfg["info_layer"], "args": args}


def build_vapi_polygon_request(polygon_coords: List[List[float]], dataset: str, from_time: str, to_time: str, *, key: str, interval: int = 10, merge_method: str = "max") -> Tuple[str, Dict[str, Any]]:
    canon = resolve_service_name(dataset)
    if canon not in ("NDVI", "NDMI"):
        raise ValueError("vapi-0.3.js getVAPIPolygonChartData supports ONLY 'NDVI' and 'NDMI'.")
    ok_p, msg_p = validate_closed_polygon(polygon_coords)
    if not ok_p:
        raise ValueError(msg_p)
    if not (validate_yyyymmdd(from_time) and validate_yyyymmdd(to_time) and from_time <= to_time):
        raise ValueError(f"Invalid YYYYMMDD date range: {from_time}..{to_time}")
    cfg = VAPI_SERVICE_CATALOG[canon]
    url = f"https://vedas.sac.gov.in/vapi/ridam_server3/info/?X-API-KEY={urllib.parse.quote(key)}"
    payload = {
        "layer": "T5S1I2",
        "args": {
            "dataset_id": cfg["dataset_id"],
            "filter_nodata": "no",
            "polygon": polygon_coords,
            "indexes": [1],
            "from_time": from_time,
            "to_time": to_time,
            "interval": int(interval),
            "merge_method": merge_method,
        },
    }
    return url, payload


def build_vapi_cloud_mask_request(lon: float, lat: float, from_time: str, to_time: str, *, key: str) -> Tuple[str, Dict[str, Any]]:
    ok_ll, msg_ll = validate_lon_lat(lon, lat)
    if not ok_ll:
        raise ValueError(msg_ll)
    if not (validate_yyyymmdd(from_time) and validate_yyyymmdd(to_time) and from_time <= to_time):
        raise ValueError(f"Invalid YYYYMMDD date range: {from_time}..{to_time}")
    url = f"https://vedas.sac.gov.in/vapi/ridam_server3/info/?X-API-KEY={urllib.parse.quote(key)}"
    return url, {"layer": "T5S1I3", "args": {"lon": float(lon), "lat": float(lat), "from_time": from_time, "to_time": to_time}}


def build_geodesic_polygon(lat: float, lon: float, radius_km: float, *, quad_segs: int = 4) -> List[List[float]]:
    from pyproj import CRS, Transformer
    from shapely.geometry import Point
    from shapely.ops import transform as st

    aeqd = CRS.from_proj4(f"+proj=aeqd +lat_0={lat} +lon_0={lon} +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs")
    inv = Transformer.from_crs(aeqd, CRS.from_epsg(4326), always_xy=True).transform
    ring = st(inv, Point(0, 0).buffer(float(radius_km) * 1000.0, quad_segs=quad_segs)).exterior.coords
    return [[round(float(x), 6), round(float(y), 6)] for x, y in ring]


def get_timestamps(service_name: str, *, timeout_s: float = 15.0) -> Dict[str, Any]:
    """Unauthenticated public observation-date metadata endpoint (per official vapi-0.3.js line 238)."""
    canon = resolve_service_name(service_name)
    if not canon:
        return {"ok": False, "classification": "invalid_service", "error": f"Unknown VAPI service '{service_name}'"}
    ds_id = VAPI_SERVICE_CATALOG[canon]["dataset_id"]
    _pace("vapi_meta")
    res = shttp.pinned_provider_request("GET", f"{VAPI_TIMESTAMP_URL}{urllib.parse.quote(ds_id)}", allowed_hosts=VEDAS_ALLOWED_HOSTS, timeout_s=timeout_s)
    if not res["ok"]:
        return {"ok": False, "service": canon, "dataset_id": ds_id, "classification": "external_retrieval_failure", "error": res.get("error")}
    data = json.loads(res["data"].decode("utf-8", errors="replace"))
    raw_dates = (data.get("result") or {}).get(ds_id) or []
    formatted = []
    for item in raw_dates:
        dpart = str(item).split(" ")[0]
        if validate_yyyymmdd(dpart):
            formatted.append({"lbl": f"{dpart[:4]}-{dpart[4:6]}-{dpart[6:8]}", "val": dpart})
    formatted.sort(key=lambda x: x["val"], reverse=True)
    return {
        "ok": True,
        "service": canon,
        "dataset_id": ds_id,
        "kind": VAPI_SERVICE_CATALOG[canon]["kind"],
        "count": len(formatted),
        "latest_date": formatted[0]["val"] if formatted else None,
        "earliest_date": formatted[-1]["val"] if formatted else None,
        "recent_5": formatted[:5],
    }


def _check_vapi_auth_and_pricing() -> Tuple[bool, str, str]:
    """MANDATORY unconditional ₹0 pricing gate — NO production bypasses permitted!"""
    ok_p, reason = lic.check_dataset_action_allowed("DS-10", "numerical_analysis")
    if not ok_p:
        return False, "pricing_restriction", reason
    raw_key = os.getenv("VEDAS_API_KEY", "").strip()
    ok_k, k_status = _check_api_key_format(raw_key)
    if not ok_k:
        return False, k_status, "Missing or invalid single-token VEDAS_API_KEY in .env."
    return True, "ok", raw_key


def _classify_point_response(param: str, raw_list: Any) -> Dict[str, Any]:
    if isinstance(raw_list, dict) and raw_list.get("error"):
        return {"ok": False, "classification": "provider_parameter_error", "error": raw_list.get("error"), "valid_records": [], "invalid_count": 0}
    if not isinstance(raw_list, list) or len(raw_list) == 0:
        return {"ok": False, "classification": "empty_response", "valid_records": [], "invalid_count": 0}
    seen = set()
    valid_recs = []
    invalid_cnt = 0
    is_fcst = VAPI_SERVICE_CATALOG.get(resolve_service_name(param) or "", {}).get("kind") == "forecast"
    for entry in raw_list:
        if not (isinstance(entry, list) and len(entry) >= 2):
            invalid_cnt += 1
            continue
        ts = str(entry[0]).strip()
        if not validate_vapi_timestamp(ts):
            invalid_cnt += 1
            continue
        if ts in seen:
            continue
        seen.add(ts)
        raw_v = entry[1][0] if isinstance(entry[1], list) and entry[1] else entry[1]
        vcheck = validate_parameter_value(param, raw_v)
        if vcheck["valid"]:
            rec: Dict[str, Any] = {
                "timestamp": ts,
                "raw_value": vcheck["raw_value"],
                "normalized_value": vcheck["normalized_value"],
                "scale": vcheck.get("scale"),
            }
            if is_fcst:
                rec["valid_time"] = ts
                rec["issue_time"] = None  # VAPI response does not disclose model run issue_time
                rec["kind"] = "forecast"
            valid_recs.append(rec)
        else:
            invalid_cnt += 1
    if not valid_recs:
        return {"ok": False, "classification": "invalid_scientific_values", "valid_records": [], "invalid_count": invalid_cnt}
    return {"ok": True, "classification": "valid_numerical_retrieval", "valid_records": valid_recs, "invalid_count": invalid_cnt}


def get_vapi_chart_data(lon: float, lat: float, param: str, from_time: str, to_time: str) -> Dict[str, Any]:
    """Authenticated server-side VAPI point profile — strictly gated by DS-10 pricing check!"""
    ok_g, cls, info = _check_vapi_auth_and_pricing()
    if not ok_g:
        return {"ok": False, "classification": cls, "error": info}
    url, payload = build_vapi_chart_request(lon, lat, param, from_time, to_time, key=info)
    _pace("vapi_info")
    res = shttp.pinned_provider_request(
        "POST", url, allowed_hosts=VEDAS_ALLOWED_HOSTS,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        body_bytes=json.dumps(payload).encode("utf-8"),
        timeout_s=20.0, secret_values=(info,),
    )
    if not res["ok"]:
        return {"ok": False, "status": res.get("status"), "classification": "auth_failure" if res.get("status") == 401 else "complete_failure", "error": res.get("error")}
    body = json.loads(res["data"].decode("utf-8", errors="replace"))
    classified = _classify_point_response(param, body.get("result"))
    return {
        "ok": classified["ok"],
        "service": resolve_service_name(param),
        "kind": VAPI_SERVICE_CATALOG[resolve_service_name(param)]["kind"],
        "classification": classified["classification"],
        "valid_count": len(classified["valid_records"]),
        "invalid_count": classified["invalid_count"],
        "records": classified["valid_records"],
        "error": classified.get("error"),
    }


def get_vapi_polygon_chart_data(polygon_coords: List[List[float]], dataset: str, from_time: str, to_time: str, *, interval: int = 10, merge_method: str = "max") -> Dict[str, Any]:
    """Authenticated server-side VAPI polygon profile — strictly gated by DS-10 pricing check!"""
    ok_g, cls, info = _check_vapi_auth_and_pricing()
    if not ok_g:
        return {"ok": False, "classification": cls, "error": info}
    url, payload = build_vapi_polygon_request(polygon_coords, dataset, from_time, to_time, key=info, interval=interval, merge_method=merge_method)
    _pace("vapi_info")
    res = shttp.pinned_provider_request(
        "POST", url, allowed_hosts=VEDAS_ALLOWED_HOSTS,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        body_bytes=json.dumps(payload).encode("utf-8"),
        timeout_s=25.0, secret_values=(info,),
    )
    if not res["ok"]:
        return {"ok": False, "status": res.get("status"), "classification": "complete_failure", "error": res.get("error")}
    j = json.loads(res["data"].decode("utf-8", errors="replace"))
    raw = j.get("result")
    if isinstance(raw, dict) and raw.get("error"):
        return {"ok": False, "classification": "provider_parameter_error", "error": raw.get("error")}
    if not isinstance(raw, list) or not raw:
        return {"ok": False, "classification": "empty_response", "series": []}
    cleaned = []
    invalid_cnt = 0
    for row in raw:
        if isinstance(row, list) and len(row) >= 2 and validate_yyyymmdd(str(row[0])):
            vc = validate_index_value(row[1], index_name=dataset)
            if vc["valid"] and vc["normalized_value"] is not None:
                cleaned.append({"date": str(row[0]), "raw_value": vc["raw_value"], "normalized_value": vc["normalized_value"], "scale": vc["scale"]})
            else:
                invalid_cnt += 1
        else:
            invalid_cnt += 1
    if not cleaned:
        return {"ok": False, "classification": "invalid_scientific_values", "series": [], "invalid_count": invalid_cnt}
    return {
        "ok": True,
        "service": resolve_service_name(dataset),
        "dataset_id": VAPI_SERVICE_CATALOG[resolve_service_name(dataset)]["dataset_id"],
        "spatial_statistic": "undisclosed_by_provider_not_verified_mean",
        "aggregation": f"interval={interval}d, merge_method={merge_method} (exact spatial statistic mean/median NOT disclosed)",
        "count": len(cleaned),
        "invalid_count": invalid_cnt,
        "series": cleaned,
    }


def get_vapi_cloud_mask(lon: float, lat: float, from_time: str, to_time: str) -> Dict[str, Any]:
    """Authenticated cloud-mask profile — strictly gated by DS-10 pricing check!"""
    ok_g, cls, info = _check_vapi_auth_and_pricing()
    if not ok_g:
        return {"ok": False, "classification": cls, "error": info}
    url, payload = build_vapi_cloud_mask_request(lon, lat, from_time, to_time, key=info)
    _pace("vapi_info")
    res = shttp.pinned_provider_request(
        "POST", url, allowed_hosts=VEDAS_ALLOWED_HOSTS,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        body_bytes=json.dumps(payload).encode("utf-8"),
        timeout_s=20.0, secret_values=(info,),
    )
    if not res["ok"]:
        return {"ok": False, "status": res.get("status"), "classification": "complete_failure", "error": res.get("error")}
    j = json.loads(res["data"].decode("utf-8", errors="replace"))
    classified = _classify_point_response("CLOUD_MASK", j.get("result"))
    return {"ok": classified["ok"], "layer": "T5S1I3", "classification": classified["classification"], "count": len(classified["valid_records"]), "series": classified["valid_records"]}


def run_hyderabad_local_research_pilot() -> Dict[str, Any]:
    """Strictly gated by DS-10 pricing policy — ZERO bypasses!"""
    ok_g, cls, info = _check_vapi_auth_and_pricing()
    if not ok_g:
        return {
            "ok": False,
            "authenticated_numerical_retrieval": False,
            "classification": cls,
            "staged_inserted": 0,
            "staged_deduped": 0,
            "error": info,
            "auto_published": False,
        }
    return run_vedas_regional_monitor(hub_override="Hyderabad")


def run_vedas_regional_monitor(*, hub_override: Optional[str] = None) -> Dict[str, Any]:
    """
    Bounded rotating regional VEDAS monitor across the 12 DHARA hubs.
    Hard-blocked whenever DS-10 is PRICING_UNCONFIRMED (zero upstream calls!).
    """
    ok_g, cls, info = _check_vapi_auth_and_pricing()
    if not ok_g:
        return {
            "ok": False,
            "authenticated_numerical_retrieval": False,
            "classification": cls,
            "staged_inserted": 0,
            "staged_deduped": 0,
            "error": info,
            "auto_published": False,
        }

    hubs = lic.PRIORITY_HUBS_12
    conn = sat_db.get_sat_conn()
    try:
        cursor = 0
        row = conn.execute("SELECT last_result_note FROM provider_registry WHERE provider_id='vedas'").fetchone()
        if row and row[0]:
            try:
                cursor = int(json.loads(row[0]).get("rotation_cursor", 0))
            except Exception:
                cursor = 0
        hub = next((h for h in hubs if hub_override and h["hub"].lower() == hub_override.lower()), hubs[cursor % len(hubs)])

        ts_info = get_timestamps("NDVI")
        if not ts_info.get("ok") or not ts_info.get("latest_date"):
            return {"ok": False, "authenticated_numerical_retrieval": False, "classification": "complete_failure", "error": "Could not discover observation dates"}
        to_dt = ts_info["latest_date"]
        from_dt = (ts_info.get("recent_5") or [{"val": to_dt}])[-1]["val"]
        poly = build_geodesic_polygon(hub["lat"], hub["lon"], EMPIRICAL_PILOT_POLYGON_RADIUS_KM, quad_segs=4)

        per_service: Dict[str, Any] = {}
        inserted = 0
        deduped = 0
        succeeded = 0
        for svc in ("NDVI", "NDMI"):
            res = get_vapi_polygon_chart_data(poly, svc, from_dt, to_dt)
            per_service[svc] = {"ok": bool(res.get("ok")), "classification": res.get("classification"), "count": res.get("count", 0)}
            if not res.get("ok"):
                continue
            succeeded += 1
            for item in res.get("series") or []:
                nv = item["normalized_value"]
                dk = sat_db.build_scientific_identity_key("DS-10", f"{svc} (5 km polygon)", hub["hub"], "dimensionless [-1,1]", item["date"], "vapi_0.3_T5S1I2", nv)
                cur = conn.execute(
                    """INSERT OR IGNORE INTO staged_observations(
                        dedup_key, dataset_id, provider_id, hub_name, parameter, proposed_value_text,
                        normalized_value, unit, observation_period, dataset_version, geographic_boundary,
                        scientific_classification, quality_status, license_status, reason_proposed,
                        source_url, review_status, details_json, created_at
                    ) VALUES (?, 'DS-10', 'vedas', ?, ?, ?, ?, 'dimensionless [-1,1]', ?, 'vapi_0.3_T5S1I2', ?, 'newly_discovered_observation', 'verified', 'LOCAL_RESEARCH_ONLY', ?, 'https://vedas.sac.gov.in/vapi/ridam_server3/info/', 'pending', ?, ?)""",
                    (
                        dk, hub["hub"], f"{svc} (5 km polygon)", str(item["raw_value"]), nv,
                        item["date"], f"aeqd_5km_polygon_{hub['hub'].lower()}",
                        f"Rotating VEDAS VAPI v0.3 ({hub['hub']}, 5 km polygon)",
                        json.dumps({"data_origin": "Satellite-derived (Sentinel-2 via ISRO SAC VEDAS VAPI v0.3)", "spatial_statistic": "undisclosed_by_provider_not_verified_mean", "aggregation": res.get("aggregation")}),
                        sat_db.now_utc_iso(),
                    ),
                )
                if cur.rowcount:
                    inserted += 1
                else:
                    deduped += 1

        if succeeded == 0:
            overall_cls, overall_ok = "complete_failure", False
        elif succeeded < 2:
            overall_cls, overall_ok = "partial_success", True
        else:
            overall_cls, overall_ok = "valid_numerical_retrieval", True

        conn.execute("UPDATE provider_registry SET last_checked_at=?, last_result_note=? WHERE provider_id='vedas'", (sat_db.now_utc_iso(), json.dumps({"rotation_cursor": cursor + 1, "last_hub": hub["hub"], "classification": overall_cls})))
        conn.execute("INSERT INTO retrieval_history(provider_id, dataset_id, operation, http_status, ok, items_count, error_message, retrieved_at) VALUES ('vedas','DS-10','rotating_vapi_monitor',?, ?, ?, ?, ?)", (200 if overall_ok else None, int(overall_ok), inserted + deduped, None if overall_ok else overall_cls, sat_db.now_utc_iso()))
        conn.commit()
        return {
            "ok": overall_ok,
            "authenticated_numerical_retrieval": succeeded > 0,
            "hub": hub["hub"],
            "rotation_cursor": cursor,
            "classification": overall_cls,
            "per_service": per_service,
            "staged_inserted": inserted,
            "staged_deduped": deduped,
            "auto_published": False,
        }
    finally:
        conn.close()


def get_vedas_status() -> Dict[str, Any]:
    raw_key = os.getenv("VEDAS_API_KEY", "").strip()
    ok_k, k_status = _check_api_key_format(raw_key)
    ok_pricing, _ = lic.check_dataset_action_allowed("DS-10", "numerical_analysis")
    enabled_services = [s for s in lic.VEDAS_SERVICES if s["enabled"]]
    disabled_services = [s for s in lic.VEDAS_SERVICES if not s["enabled"]]
    if not raw_key:
        svc_status = "awaiting_credentials"
        note = "VEDAS_API_KEY not configured."
    elif not ok_k:
        svc_status = "invalid_api_key_format"
        note = "VEDAS_API_KEY contains whitespace; single-token key required."
    elif not ok_pricing:
        svc_status = "pricing_unconfirmed_blocked"
        note = (
            "Official vapi-0.3.js SDK verified (SHA-256 cdc0c788...). "
            "All production pricing-gate bypasses REMOVED: authenticated /vapi/ calls are strictly BLOCKED "
            "until official free-tier entitlement and redistribution licensing are confirmed by ISRO/SAC. "
            "10 previously retrieved Hyderabad observations are preserved privately as LOCAL_RESEARCH_ONLY."
        )
    else:
        svc_status = "authorized_ready"
        note = "Official VEDAS VAPI v0.3 free entitlement verified and ready."
    return {
        "provider_id": "vedas",
        "sdk_version": VAPI_SDK_VERSION,
        "sdk_sha256": VAPI_SDK_SHA256,
        "credential_configured": bool(raw_key),
        "credential_format_valid": ok_k,
        "credential_status": k_status,
        "service_status": svc_status,
        "free_access_status": "PRICING_UNCONFIRMED" if not ok_pricing else "CONFIRMED_FREE",
        "enabled_services_count": len(enabled_services),
        "disabled_zero_quota_count": len(disabled_services),
        "catalog_services_count": len(VAPI_SERVICE_CATALOG),
        "enabled_services": enabled_services,
        "disabled_services": disabled_services,
        "connectivity_note": note,
    }
