"""
Phase 22H (Final Environmental Data Corrections) — Bounded Environmental Dataset Ingestion Service
=================================================================================================
Retrieves actual permitted environmental CSV, JSON, and PDF datasets via
DNS-pinned secure_fetch.py (full TLS verification with trusted certifi CA bundle,
no redirect bypass, no unbounded buffering, no paywall/403/429 bypass).

Key Phase 22H scientific guarantees:
  1. NASA POWER JSON parser strictly separates the 12 monthly observations (JAN..DEC)
     from the official ANN statistic — NEVER averages ANN with monthly values.
     Excludes fill_value sentinels (e.g. -999.0) and non-finite values.
     Computes day-weighted annual mean over valid 12 monthly observations separately.
     Preserves exact unit, dataset version, coordinates, sources, and actual range period.
  2. Unified metadata field mapping across CSV/JSON/PDF (no raw_row vs row mismatch).
  3. Structured baseline comparison distinguishing:
       existing_observation | newly_discovered_observation | new_reporting_period |
       revised_observation | conflicting_observation | incomplete_metadata | announcement_only
  4. Scientific identity deduplication key hashing:
       dataset_id + geographic_boundary + parameter + unit + reporting_period +
       dataset_version + observation_value_or_revision
     so identical re-runs deduplicate strictly while revised values or new periods are captured.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import secure_fetch

MONTH_KEYS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
# Average calendar month day weights (365.25 days/year for multi-year climatology)
MONTH_DAY_WEIGHTS = {
    "JAN": 31.0,
    "FEB": 28.25,
    "MAR": 31.0,
    "APR": 30.0,
    "MAY": 31.0,
    "JUN": 30.0,
    "JUL": 31.0,
    "AUG": 31.0,
    "SEP": 30.0,
    "OCT": 31.0,
    "NOV": 30.0,
    "DEC": 31.0,
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _is_valid_numeric(val: Any, fill_value: Optional[float] = -999.0) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    f = float(val)
    if not math.isfinite(f):
        return False
    if fill_value is not None and abs(f - float(fill_value)) <= 1e-6:
        return False
    if f <= -900.0:
        return False
    return True


def _pick_field(row: Dict[str, Any], *candidates: str) -> str:
    low_map = {str(k).strip().lower(): str(v).strip() for k, v in row.items() if k is not None and v is not None}
    for c in candidates:
        val = low_map.get(c.lower())
        if val:
            return val
    return ""


def parse_csv_observations(
    raw_bytes: bytes,
    *,
    source_name: str,
    source_url: str,
    domain: str,
    max_rows: int = 50,
) -> List[Dict[str, Any]]:
    """Parse bounded CSV bytes into structured observations with unified metadata fields."""
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    out: List[Dict[str, Any]] = []
    for i, row in enumerate(reader):
        if i >= max_rows:
            break
        cleaned = {str(k).strip(): str(v).strip() for k, v in row.items() if k is not None}
        num_fields: Dict[str, float] = {}
        for k, v in cleaned.items():
            try:
                fv = float(v.replace(",", ""))
                if math.isfinite(fv):
                    num_fields[k] = fv
            except ValueError:
                pass
        if not num_fields:
            continue
        state_ut = _pick_field(cleaned, "state_ut", "state", "region")
        district = _pick_field(cleaned, "district")
        geo = f"{district}, {state_ut}".strip(", ") if (district or state_ut) else _pick_field(cleaned, "location", "grid_boundary")
        period = _pick_field(cleaned, "reporting_period", "assessment_year", "financial_year", "year", "period")
        unit = _pick_field(cleaned, "unit", "units")
        if not unit:
            for nk in num_fields:
                if "tco2_mwh" in nk.lower() or "tco2/mwh" in nk.lower():
                    unit = "tCO2/MWh"
                    break
        out.append({
            "classification": "dataset_observation",
            "dataset_id": _pick_field(cleaned, "dataset_id") or f"CSV_{domain.upper()}",
            "domain": domain,
            "source_name": source_name,
            "source_url": source_url,
            "retrieved_at": _now_iso(),
            "record_index": i + 1,
            "row": cleaned,       # unified key
            "raw_row": cleaned,   # backward compatibility
            "numeric_values": num_fields,
            "geographic_boundary": geo or None,
            "state_ut": state_ut or None,
            "district": district or None,
            "reporting_period": period or None,
            "unit": unit or None,
            "dataset_version": _pick_field(cleaned, "dataset_version", "publication_version", "version") or None,
            "category": _pick_field(cleaned, "category", "assessment_category") or None,
            "factor_type": _pick_field(cleaned, "factor_type") or None,
            "grid_boundary": _pick_field(cleaned, "grid_boundary") or None,
            "review_status": "staged_pending_admin_review",
        })
    return out


def parse_json_observations(
    raw_bytes: bytes,
    *,
    source_name: str,
    source_url: str,
    domain: str,
    max_items: int = 50,
) -> List[Dict[str, Any]]:
    """
    Parse bounded JSON bytes (e.g. NASA POWER Climatology API or open govt JSON).
    For NASA POWER climatology responses:
      - Preserves all 12 monthly observations (JAN..DEC) SEPARATELY.
      - Preserves official ANN value SEPARATELY.
      - NEVER averages ANN together with monthly observations.
      - Computes calendar day-weighted annual mean over valid 12 monthly values only.
      - Excludes fill_value sentinels (e.g. -999.0) and non-finite values.
    """
    data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    out: List[Dict[str, Any]] = []
    if isinstance(data, dict) and "properties" in data and isinstance(data["properties"], dict):
        header = data.get("header") if isinstance(data.get("header"), dict) else {}
        api_meta = header.get("api") if isinstance(header.get("api"), dict) else {}
        geom = data.get("geometry") if isinstance(data.get("geometry"), dict) else {}
        coords = geom.get("coordinates") if isinstance(geom.get("coordinates"), list) else []
        params_meta = data.get("parameters") if isinstance(data.get("parameters"), dict) else {}
        fill_val = header.get("fill_value", -999.0)
        try:
            fill_float: Optional[float] = float(fill_val)
        except (TypeError, ValueError):
            fill_float = -999.0

        dataset_version = str(api_meta.get("version") or "").strip() or None
        api_name = str(api_meta.get("name") or "").strip() or None
        actual_period = str(header.get("range") or "").strip() or None
        sources_list = header.get("sources") if isinstance(header.get("sources"), list) else []
        coord_obj = None
        geo_str = None
        if len(coords) >= 2:
            coord_obj = {
                "lon": coords[0],
                "lat": coords[1],
                "elev_m": coords[2] if len(coords) >= 3 else None,
            }
            geo_str = f"point({coords[1]},{coords[0]})"

        params = data["properties"].get("parameter") or {}
        for pkey, series in list(params.items())[:10]:
            if not isinstance(series, dict):
                continue
            p_meta = params_meta.get(pkey) if isinstance(params_meta.get(pkey), dict) else {}
            unit = str(p_meta.get("units") or "").strip() or None
            longname = str(p_meta.get("longname") or "").strip() or None

            has_climatology_months = any(k.upper() in MONTH_KEYS for k in series.keys())
            if has_climatology_months:
                monthly_obs: Dict[str, float] = {}
                excluded_count = 0
                for mk in MONTH_KEYS:
                    raw_v = series.get(mk)
                    if raw_v is None:
                        continue
                    if _is_valid_numeric(raw_v, fill_float):
                        monthly_obs[mk] = float(raw_v)
                    else:
                        excluded_count += 1

                raw_ann = series.get("ANN")
                official_ann: Optional[float] = None
                if raw_ann is not None:
                    if _is_valid_numeric(raw_ann, fill_float):
                        official_ann = round(float(raw_ann), 4)
                    else:
                        excluded_count += 1

                if not monthly_obs and official_ann is None:
                    continue

                weighted_annual_mean: Optional[float] = None
                if len(monthly_obs) == 12:
                    total_w = sum(MONTH_DAY_WEIGHTS[mk] for mk in MONTH_KEYS)
                    weighted_annual_mean = round(
                        sum(monthly_obs[mk] * MONTH_DAY_WEIGHTS[mk] for mk in MONTH_KEYS) / total_w,
                        4,
                    )

                m_vals = list(monthly_obs.values())
                obs_value_for_compare = official_ann if official_ann is not None else weighted_annual_mean
                out.append({
                    "classification": "dataset_observation",
                    "dataset_id": "NASA_POWER_CLIMATOLOGY",
                    "domain": domain,
                    "parameter": pkey,
                    "parameter_longname": longname,
                    "unit": unit,
                    "source_name": source_name,
                    "source_url": source_url,
                    "data_sources": sources_list,
                    "api_name": api_name,
                    "dataset_version": dataset_version,
                    "reporting_period": actual_period,
                    "observation_basis": "reanalysis",
                    "coordinates": coord_obj,
                    "geographic_boundary": geo_str,
                    "monthly_observations": monthly_obs,
                    "monthly_count": len(monthly_obs),
                    "official_annual_value": official_ann,
                    "derived_day_weighted_annual_mean": weighted_annual_mean,
                    "monthly_min": round(min(m_vals), 4) if m_vals else None,
                    "monthly_max": round(max(m_vals), 4) if m_vals else None,
                    "observed_value": obs_value_for_compare,
                    "fill_value_excluded": fill_float,
                    "excluded_sentinels_count": excluded_count,
                    "retrieved_at": _now_iso(),
                    "review_status": "staged_pending_admin_review",
                })
            else:
                # Generic non-climatology time series (e.g. YYYYMM keys) — exclude sentinels & non-finite
                valid_series: Dict[str, float] = {}
                excluded_count = 0
                for k, v in series.items():
                    if str(k).upper() == "ANN":
                        continue
                    if _is_valid_numeric(v, fill_float):
                        valid_series[str(k)] = float(v)
                    else:
                        excluded_count += 1
                if valid_series:
                    vals = list(valid_series.values())
                    keys_sorted = sorted(valid_series.keys())
                    out.append({
                        "classification": "dataset_observation",
                        "dataset_id": f"JSON_{domain.upper()}",
                        "domain": domain,
                        "parameter": pkey,
                        "parameter_longname": longname,
                        "unit": unit,
                        "source_name": source_name,
                        "source_url": source_url,
                        "dataset_version": dataset_version,
                        "reporting_period": actual_period or f"{keys_sorted[0]}..{keys_sorted[-1]}",
                        "observation_basis": "reanalysis" if "nasa" in source_name.lower() else None,
                        "coordinates": coord_obj,
                        "geographic_boundary": geo_str,
                        "series_observations": valid_series,
                        "count": len(vals),
                        "mean": round(sum(vals) / len(vals), 4),
                        "observed_value": round(sum(vals) / len(vals), 4),
                        "min": round(min(vals), 4),
                        "max": round(max(vals), 4),
                        "excluded_sentinels_count": excluded_count,
                        "retrieved_at": _now_iso(),
                        "review_status": "staged_pending_admin_review",
                    })
    elif isinstance(data, list):
        for idx, item in enumerate(data[:max_items]):
            if isinstance(item, dict):
                nums = {k: float(v) for k, v in item.items() if _is_valid_numeric(v, None)}
                if nums:
                    out.append({
                        "classification": "dataset_observation",
                        "dataset_id": f"JSON_{domain.upper()}",
                        "domain": domain,
                        "source_name": source_name,
                        "source_url": source_url,
                        "retrieved_at": _now_iso(),
                        "record_index": idx + 1,
                        "row": item,
                        "numeric_values": nums,
                        "reporting_period": _pick_field(item, "reporting_period", "assessment_year", "financial_year", "year", "period") or None,
                        "unit": _pick_field(item, "unit", "units") or None,
                        "geographic_boundary": _pick_field(item, "geographic_boundary", "location", "state_ut", "district") or None,
                        "dataset_version": _pick_field(item, "dataset_version", "version") or None,
                        "review_status": "staged_pending_admin_review",
                    })
    return out


def parse_pdf_numeric_mentions(
    raw_bytes: bytes,
    *,
    source_name: str,
    source_url: str,
    domain: str,
    patterns: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Extract bounded numeric indicator mentions from public environmental PDFs (e.g. CEA CO2 baseline)."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return []
    reader = PdfReader(io.BytesIO(raw_bytes))
    max_pages = min(len(reader.pages), 20)
    default_pats = patterns or [
        (r"(0\.\d{2,4})\s*(?:tCO2|t\s*CO2|t\s*CO₂)\s*/\s*MWh", "tCO2/MWh"),
        (r"(0\.\d{2,4})\s*(?:kg\s*CO2|kgCO2)\s*/\s*kWh", "kgCO2/kWh"),
        (r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:stage of ground\s*water extraction|extraction)", "%"),
        (r"(\d{1,4}(?:\.\d+)?)\s*(mm|BCM|MCM)\b", None),
    ]
    hits: List[Dict[str, Any]] = []
    for p_idx in range(max_pages):
        txt = reader.pages[p_idx].extract_text() or ""
        for entry in default_pats:
            if isinstance(entry, tuple):
                pat, fixed_unit = entry
            else:
                pat, fixed_unit = entry, None
            for m in re.finditer(pat, txt, re.I):
                start = max(0, m.start() - 70)
                end = min(len(txt), m.end() + 70)
                unit_val = fixed_unit or (m.group(2) if m.lastindex and m.lastindex >= 2 else None)
                hits.append({
                    "classification": "preliminary_unverified_mention",
                    "dataset_id": f"PDF_{domain.upper()}",
                    "domain": domain,
                    "source_name": source_name,
                    "source_url": source_url,
                    "page": p_idx + 1,
                    "matched_value": m.group(1),
                    "unit": unit_val,
                    "context_excerpt": re.sub(r"\s+", " ", txt[start:end]).strip(),
                    "retrieved_at": _now_iso(),
                    "review_status": "staged_pending_admin_review",
                })
                if len(hits) >= 25:
                    return hits
    return hits


def compare_observation_to_baseline(
    obs: Dict[str, Any],
    baseline_records: Optional[List[Dict[str, Any]]] = None,
    *,
    metadata_valid: bool = True,
    tolerance: float = 0.05,
) -> Dict[str, Any]:
    """
    Compare a structured environmental observation against accepted baseline records.
    Returns one of the exact Phase 22H classifications:
      - incomplete_metadata
      - newly_discovered_observation
      - existing_observation
      - revised_observation
      - new_reporting_period
      - conflicting_observation
      - announcement_only
    """
    if obs.get("classification") == "announcement":
        return {"comparison_status": "announcement_only", "baseline_match": None, "delta": None}

    if not metadata_valid or obs.get("classification") == "preliminary_unverified_mention":
        return {"comparison_status": "incomplete_metadata", "baseline_match": None, "delta": None}

    if not baseline_records:
        return {"comparison_status": "newly_discovered_observation", "baseline_match": None, "delta": None}

    param = str(obs.get("parameter") or "").strip().lower()
    unit = str(obs.get("unit") or "").strip().lower()
    period = str(obs.get("reporting_period") or "").strip().lower()
    geo = str(obs.get("geographic_boundary") or "").strip().lower()

    obs_val = obs.get("observed_value")
    if obs_val is None and obs.get("official_annual_value") is not None:
        obs_val = obs.get("official_annual_value")
    if obs_val is None and obs.get("numeric_values"):
        nv = obs["numeric_values"]
        if len(nv) == 1:
            obs_val = next(iter(nv.values()))

    same_param_geo = [
        b for b in baseline_records
        if str(b.get("parameter") or "").strip().lower() == param
        and (not geo or not b.get("geographic_boundary") or str(b.get("geographic_boundary")).strip().lower() == geo)
    ]
    if not same_param_geo:
        return {"comparison_status": "newly_discovered_observation", "baseline_match": None, "delta": None}

    # Check period match first
    same_period = [
        b for b in same_param_geo
        if str(b.get("reporting_period") or "").strip().lower() == period
    ]
    if not same_period:
        # Does unit match at least one baseline record for this param/geo?
        unit_matches = [b for b in same_param_geo if str(b.get("unit") or "").strip().lower() == unit]
        if not unit_matches and unit:
            return {"comparison_status": "conflicting_observation", "baseline_match": same_param_geo[0], "delta": None, "reason": "Incompatible unit against accepted baseline."}
        # Note: if baseline has missing period placeholder (e.g. "None-None" in V8), compare value transparently!
        unspecified_period = [b for b in unit_matches if str(b.get("reporting_period") or "").lower() in ("", "none-none", "unspecified")]
        if unspecified_period and obs_val is not None:
            b = unspecified_period[0]
            bval = b.get("value")
            if isinstance(bval, (int, float)):
                delta = round(float(obs_val) - float(bval), 4)
                if abs(delta) <= tolerance:
                    return {
                        "comparison_status": "existing_observation",
                        "baseline_match": b,
                        "delta": delta,
                        "note": "Matches accepted V8 baseline value; live source supplies explicit reporting period.",
                    }
                return {
                    "comparison_status": "revised_observation",
                    "baseline_match": b,
                    "delta": delta,
                    "note": "Value differs from accepted V8 baseline (baseline lacked explicit period).",
                }
        return {"comparison_status": "new_reporting_period", "baseline_match": same_param_geo[0], "delta": None}

    # Same parameter, geo, AND reporting period
    b = same_period[0]
    b_unit = str(b.get("unit") or "").strip().lower()
    if b_unit and unit and b_unit != unit:
        return {
            "comparison_status": "conflicting_observation",
            "baseline_match": b,
            "delta": None,
            "reason": f"Unit mismatch for same period: observed '{obs.get('unit')}' vs baseline '{b.get('unit')}'.",
        }
    bval = b.get("value")
    if isinstance(obs_val, (int, float)) and isinstance(bval, (int, float)):
        delta = round(float(obs_val) - float(bval), 4)
        if abs(delta) <= tolerance:
            return {"comparison_status": "existing_observation", "baseline_match": b, "delta": delta}
        return {"comparison_status": "revised_observation", "baseline_match": b, "delta": delta}
    return {"comparison_status": "existing_observation", "baseline_match": b, "delta": None}


def build_observation_dedup_key(obs: Dict[str, Any]) -> str:
    """
    Scientific identity deduplication key:
    Hashes dataset_id + geographic_boundary + parameter + unit + reporting_period +
    dataset_version + observation_value_or_revision.
    Identical repeated observations deduplicate cleanly; revised values or new reporting periods do NOT collide.
    """
    val_repr: Any
    if obs.get("monthly_observations") is not None or obs.get("official_annual_value") is not None:
        val_repr = {
            "official_ann": obs.get("official_annual_value"),
            "monthly": obs.get("monthly_observations"),
        }
    elif obs.get("observed_value") is not None:
        val_repr = obs.get("observed_value")
    elif obs.get("matched_value") is not None:
        val_repr = {"matched": obs.get("matched_value"), "page": obs.get("page")}
    else:
        val_repr = obs.get("numeric_values")

    canonical = {
        "dataset_id": str(obs.get("dataset_id") or "").strip(),
        "geographic_boundary": str(obs.get("geographic_boundary") or "").strip(),
        "parameter": str(obs.get("parameter") or "").strip(),
        "unit": str(obs.get("unit") or "").strip(),
        "reporting_period": str(obs.get("reporting_period") or "").strip(),
        "dataset_version": str(obs.get("dataset_version") or "").strip(),
        "value_or_revision": val_repr,
    }
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def fetch_and_ingest_environmental_source(
    url: str,
    *,
    source_name: str,
    domain: str,
    max_bytes: int = 8 * 1024 * 1024,
    timeout_s: float = 18.0,
    compare_baseline: Optional[Dict[str, float]] = None,
    baseline_records: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Retrieve an external environmental URL securely and parse structured observations
    if CSV/JSON/PDF. Never bypasses 401/403/429 or TLS errors.
    """
    res = secure_fetch.fetch_public_bytes_streaming(url, max_bytes=max_bytes, timeout_s=timeout_s)
    if not res["ok"]:
        status = res.get("status_code")
        return {
            "ok": False,
            "classification": "externally_restricted" if status in (401, 403, 429) else "unavailable",
            "domain": domain,
            "source_name": source_name,
            "source_url": url,
            "http_status": status,
            "error": res.get("error"),
            "observations": [],
            "announcements_only": False,
            "pinned_ips": res.get("pinned_ips", []),
        }

    ctype = (res.get("content_type") or "").lower()
    raw = res["data"]
    low_url = res["final_url"].lower()
    observations: List[Dict[str, Any]] = []
    kind = "announcement"

    if "csv" in ctype or low_url.endswith(".csv"):
        observations = parse_csv_observations(raw, source_name=source_name, source_url=res["final_url"], domain=domain)
        kind = "dataset" if observations else "announcement"
    elif "json" in ctype or low_url.endswith(".json"):
        try:
            observations = parse_json_observations(raw, source_name=source_name, source_url=res["final_url"], domain=domain)
            kind = "dataset" if observations else "announcement"
        except Exception:
            kind = "announcement"
    elif "pdf" in ctype or low_url.endswith(".pdf"):
        observations = parse_pdf_numeric_mentions(raw, source_name=source_name, source_url=res["final_url"], domain=domain)
        kind = "dataset" if observations else "announcement"

    deltas: List[Dict[str, Any]] = []
    if compare_baseline and observations:
        for obs in observations:
            nv = obs.get("numeric_values") or {}
            for k, bval in compare_baseline.items():
                if k in nv and abs(float(nv[k]) - float(bval)) > 1e-6:
                    deltas.append({"field": k, "baseline": bval, "observed": nv[k], "delta": round(float(nv[k]) - float(bval), 4)})

    return {
        "ok": True,
        "classification": "dataset_observations_staged" if observations else "announcement",
        "domain": domain,
        "source_name": source_name,
        "source_url": res["final_url"],
        "content_type": ctype,
        "bytes_read": res.get("bytes_read", len(raw)),
        "truncated": res.get("truncated", False),
        "kind": kind,
        "observation_count": len(observations),
        "observations": observations,
        "baseline_deltas": deltas,
        "announcements_only": len(observations) == 0,
        "pinned_ips": res.get("pinned_ips", []),
        "auto_published": False,
    }


def validate_cgwb_observation(obs: Dict[str, Any]) -> Dict[str, Any]:
    """Domain-specific scientific metadata validator for CGWB groundwater records (Phase 22H Req #2)."""
    required = ("assessment_year", "state_ut", "district", "total_extraction", "extractable_resource", "stage_pct", "category", "unit", "source_url")
    missing = [k for k in required if not obs.get(k) and obs.get(k) != 0]
    warnings: List[str] = []
    if obs.get("facility_id"):
        warnings.append("Regional CGWB data MUST NEVER be attributed as facility groundwater withdrawal.")
    return {"domain": "CGWB", "valid_for_staging": len(missing) == 0, "missing_metadata": missing, "warnings": warnings}


def validate_climate_observation(obs: Dict[str, Any]) -> Dict[str, Any]:
    """Domain-specific validator for Climate/Weather observations (station vs reanalysis distinction)."""
    required = ("location", "period", "parameter", "unit", "dataset_version", "observation_basis", "source_url")
    missing = [k for k in required if not obs.get(k)]
    period = str(obs.get("period") or "").strip().lower()
    if period in ("climatology", "none-none", "unspecified", ""):
        if "period" not in missing:
            missing.append("period (generic 'climatology' not permitted; actual date range required)")
    basis = str(obs.get("observation_basis") or "").lower()
    if basis and basis not in ("station_observation", "reanalysis", "monthly_climatology"):
        missing.append("observation_basis (must be station_observation | reanalysis | monthly_climatology)")
    return {"domain": "CLIMATE", "valid_for_staging": len(missing) == 0, "missing_metadata": missing, "warnings": []}


def validate_cea_observation(obs: Dict[str, Any]) -> Dict[str, Any]:
    """Domain-specific validator for CEA electricity/CO2 emission factors."""
    required = ("financial_year", "publication_version", "factor_type", "value", "unit", "grid_boundary", "source_url")
    missing = [k for k in required if not obs.get(k) and obs.get(k) != 0]
    ftype = str(obs.get("factor_type") or "").lower()
    if ftype and ftype not in ("weighted_average", "operating_margin", "build_margin"):
        missing.append("factor_type (must be weighted_average | operating_margin | build_margin)")
    return {"domain": "CEA", "valid_for_staging": len(missing) == 0, "missing_metadata": missing, "warnings": []}


def are_observations_comparable(unit_a: str, period_a: str, unit_b: str, period_b: str) -> bool:
    """Reject numerical comparison across incompatible units or reporting periods."""
    ua = (unit_a or "").strip().lower()
    ub = (unit_b or "").strip().lower()
    pa = (period_a or "").strip().lower()
    pb = (period_b or "").strip().lower()
    return bool(ua and ub and ua == ub and pa and pb and pa == pb)
