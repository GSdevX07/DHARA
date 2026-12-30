"""
Phase 22G — Bounded Environmental Dataset Ingestion Service (WF-F, WF-G, WF-H / ISS-13)
=======================================================================================
Retrieves actual permitted environmental CSV, JSON, and PDF datasets via
DNS-pinned secure_fetch.py (no redirect bypass, no unbounded buffering, no
paywall/403/429 bypass).

Strictly separates:
  - dataset_observation : actual structured numerical value with unit, period & provenance
  - announcement        : press release / news / listing without machine-readable dataset
  - externally_restricted : HTTP 401/403/429 or blocked source (honestly logged)
"""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import secure_fetch


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_csv_observations(
    raw_bytes: bytes,
    *,
    source_name: str,
    source_url: str,
    domain: str,
    max_rows: int = 50,
) -> List[Dict[str, Any]]:
    """Parse bounded CSV bytes into structured environmental observations."""
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    out: List[Dict[str, Any]] = []
    for i, row in enumerate(reader):
        if i >= max_rows:
            break
        cleaned = {str(k).strip(): str(v).strip() for k, v in row.items() if k is not None}
        num_fields = {}
        for k, v in cleaned.items():
            try:
                num_fields[k] = float(v.replace(",", ""))
            except ValueError:
                pass
        if not num_fields:
            continue
        out.append({
            "classification": "dataset_observation",
            "domain": domain,
            "source_name": source_name,
            "source_url": source_url,
            "retrieved_at": _now_iso(),
            "record_index": i + 1,
            "raw_row": cleaned,
            "numeric_values": num_fields,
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
    """Parse bounded JSON bytes (e.g. NASA POWER / Open-Meteo / open govt JSON) into observations."""
    data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    out: List[Dict[str, Any]] = []
    if isinstance(data, dict) and "properties" in data and isinstance(data["properties"], dict):
        params = data["properties"].get("parameter") or {}
        for pkey, series in list(params.items())[:10]:
            if isinstance(series, dict):
                vals = [v for v in series.values() if isinstance(v, (int, float)) and v > -900]
                if vals:
                    out.append({
                        "classification": "dataset_observation",
                        "domain": domain,
                        "parameter": pkey,
                        "source_name": source_name,
                        "source_url": source_url,
                        "retrieved_at": _now_iso(),
                        "count": len(vals),
                        "mean": round(sum(vals) / len(vals), 4),
                        "min": round(min(vals), 4),
                        "max": round(max(vals), 4),
                        "sample_periods": list(series.keys())[:3] + list(series.keys())[-2:],
                        "review_status": "staged_pending_admin_review",
                    })
    elif isinstance(data, list):
        for idx, item in enumerate(data[:max_items]):
            if isinstance(item, dict):
                nums = {k: v for k, v in item.items() if isinstance(v, (int, float))}
                if nums:
                    out.append({
                        "classification": "dataset_observation",
                        "domain": domain,
                        "source_name": source_name,
                        "source_url": source_url,
                        "retrieved_at": _now_iso(),
                        "record_index": idx + 1,
                        "numeric_values": nums,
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
        r"(0\.\d{2,4})\s*(?:tCO2|t\s*CO2|kg\s*CO2)\s*/\s*(?:MWh|kWh)",
        r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:stage of ground\s*water extraction|extraction)",
        r"(\d{1,4}(?:\.\d+)?)\s*(?:mm|BCM|MCM)\b",
    ]
    hits: List[Dict[str, Any]] = []
    for p_idx in range(max_pages):
        txt = reader.pages[p_idx].extract_text() or ""
        for pat in default_pats:
            for m in re.finditer(pat, txt, re.I):
                start = max(0, m.start() - 60)
                end = min(len(txt), m.end() + 60)
                hits.append({
                    "classification": "dataset_observation",
                    "domain": domain,
                    "source_name": source_name,
                    "source_url": source_url,
                    "page": p_idx + 1,
                    "matched_value": m.group(1),
                    "context_excerpt": re.sub(r"\s+", " ", txt[start:end]).strip(),
                    "retrieved_at": _now_iso(),
                    "review_status": "staged_pending_admin_review",
                })
                if len(hits) >= 25:
                    return hits
    return hits


def fetch_and_ingest_environmental_source(
    url: str,
    *,
    source_name: str,
    domain: str,
    max_bytes: int = 8 * 1024 * 1024,
    timeout_s: float = 18.0,
    compare_baseline: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Retrieve an external environmental URL securely and parse structured observations
    if CSV/JSON/PDF. Never bypasses 401/403/429. Compares against baseline values if supplied.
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
