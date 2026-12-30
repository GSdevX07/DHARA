"""
Phase 22 Upgrade — Intelligent Gemini Research, Context Retrieval & Comparison Engine

HONEST CAPABILITY NOTE:
- Built-in Gemini `google_search` grounding returns HTTP 429 on the current API key tier.
- Real live web discovery therefore uses permitted public sources:
    1. Google News RSS (news.google.com/rss/search — free, dated, en-IN)
    2. Permitted public data center directories (DC Atlas, Global DC Wiki, DataCenters Intel, Map of DC)
    3. Official public operator web pages & PDFs (parsed with lxml / pypdf)
    4. Open scholarly & environmental APIs (OpenAlex, Crossref, NASA POWER, CGWB, CEA)
- Real Gemini structured JSON extraction (`gemini-3.1-flash-lite` with `responseMimeType: application/json`)
  reads ACTUAL retrieved source text alongside targeted V8 research context.
- Every extracted observation is checked for passage grounding AND compared against
  all existing V8 + overlay + staged records using the 11-class comparison engine.
- ZERO writes to authoritative V8 DB, sustainability_platform.db, or calculation engines.
- ZERO automatic approvals or publications.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sqlite3
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
from lxml import html as lxml_html
from pypdf import PdfReader

from . import evidence_overlay as eo
from . import india_map_v8_router as v8

GEMINI_EXTRACTION_MODELS = (
    "gemini-3.1-flash-lite-preview",
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3-flash-preview",
)
SAFE_UA = "IndiaDCResearchBot/1.0 (Academic Sustainability Research; respects robots.txt)"
MAX_DOC_CHARS = 14_000
MAX_PDF_PAGES = 10
MAX_PDF_BYTES = int(os.getenv("AUTOMATION_MAX_PDF_BYTES", str(12 * 1024 * 1024)))  # 12 MB safe cap for operator/env PDFs

CITY_TO_DISTRICT_ALIASES: Dict[str, Tuple[str, ...]] = {
    "noida": ("gautam buddha nagar", "gautambuddhnagar", "noida"),
    "greater noida": ("gautam buddha nagar", "noida"),
    "bengaluru": ("bangalore urban", "bengaluru urban", "bengaluru", "bangalore"),
    "bangalore": ("bangalore urban", "bengaluru urban", "bengaluru", "bangalore"),
    "gurugram": ("gurgaon", "gurugram"),
    "gurgaon": ("gurgaon", "gurugram"),
    "navi mumbai": ("thane", "raigad", "mumbai suburban", "navi mumbai"),
    "panvel": ("raigad", "panvel"),
    "hyderabad": ("hyderabad", "rangareddy", "medchal malkajgiri", "medchal"),
    "chennai": ("chennai", "chengalpattu", "kancheepuram", "thiruvallur"),
    "pune": ("pune",),
    "mumbai": ("mumbai", "mumbai suburban", "mumbai city", "thane"),
}

OPERATOR_SHORT_ALIASES: Dict[str, Tuple[str, ...]] = {
    "stt": ("stt", "sttgdc", "st telemedia", "stt global"),
    "ctrl": ("ctrls", "ctrl s"),
    "yotta": ("yotta",),
    "ntt": ("ntt", "netmagic"),
    "sify": ("sify",),
    "nxtgen": ("nxtgen",),
    "adani": ("adani", "adaniconnex"),
    "airtel": ("airtel", "nxtra"),
    "anant raj": ("anant raj", "ashok cloud"),
    "equinix": ("equinix",),
    "aws": ("aws", "amazon web services"),
    "microsoft": ("microsoft", "azure"),
    "google": ("google",),
}

COMPARISON_CLASSES = (
    "new_facility",
    "recovered_missing",
    "updated_period",
    "correction",
    "corroborating_source",
    "no_change",
    "duplicate",
    "conflict",
    "unsupported",
    "irrelevant",
    "insufficient",
    "identity_unresolved",
    "discovery_lead_only",
)

PRIORITY_PARAMETERS = (
    "operational_it_mw",
    "pue",
    "wue",
    "cooling_technology",
    "external_heat_rejection",
    "annual_facility_electricity_mwh",
    "annual_it_electricity_mwh",
    "average_it_load_pct",
    "water_withdrawal_ml",
    "water_consumption_ml",
    "water_discharge_ml",
    "water_source",
    "water_recycling",
    "renewable_energy",
    "commissioning_date",
)

# Simple in-process search cache to avoid duplicate queries within runs
_search_cache: Dict[str, Tuple[float, List[Dict[str, str]]]] = {}
SEARCH_CACHE_TTL = 3600.0  # 1 hour


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _open_v8_ro() -> sqlite3.Connection:
    return v8._open_ro(v8.DEFAULT_V8_DB, v8.EXPECTED_V8_DB_SHA256)


def _rows(cur: sqlite3.Cursor) -> List[Dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def _clean_space(s: Optional[str], max_len: int = 1000) -> str:
    t = re.sub(r"\s+", " ", str(s or "")).strip()
    return t[:max_len]


def _extract_year(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    m = re.search(r"\b(20[12]\d)\b", str(text))
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------------------
# 1. Targeted Existing Research Context Packet (V8 + Overlay + Conflicts)
# ---------------------------------------------------------------------------

def build_facility_context(canonical_entity_id: str) -> Dict[str, Any]:
    """Assemble targeted accepted evidence for ONE facility (never dumps whole DB)."""
    conn = _open_v8_ro()
    try:
        ent = conn.execute(
            """
            SELECT m.canonical_entity_id, m.historical_facility_id, m.entity_name, m.operator_label,
                   m.state_ut, m.district, m.national_lifecycle, m.national_proposed_operating,
                   m.precision_class, m.web_url, m.source_url,
                   c.operational_it_mw, c.planned_or_uc_mw, c.capacity_classification
            FROM map_entities m
            LEFT JOIN v8_verified_capacity_inventory c ON c.canonical_entity_id = m.canonical_entity_id
            WHERE m.canonical_entity_id = ? OR m.historical_facility_id = ?
            LIMIT 1
            """,
            (canonical_entity_id, canonical_entity_id),
        ).fetchone()
        if not ent:
            return {"found": False, "canonical_entity_id": canonical_entity_id}
        e = dict(ent)
        cid = e["canonical_entity_id"]
        hist_id = e.get("historical_facility_id")

        # Existing V3/V7 verified web observations
        existing_obs: Dict[str, Dict[str, Any]] = {}
        if e.get("operational_it_mw") is not None:
            existing_obs["operational_it_mw"] = {
                "value": str(e["operational_it_mw"]),
                "unit": "MW",
                "reporting_period": "V8 baseline",
                "boundary": e.get("capacity_classification") or "reported_capacity",
                "source": e.get("web_url") or e.get("source_url"),
            }
        if e.get("planned_or_uc_mw") is not None:
            existing_obs["planned_capacity_mw"] = {
                "value": str(e["planned_or_uc_mw"]),
                "unit": "MW",
                "reporting_period": "V8 baseline",
                "boundary": "planned_or_under_construction",
                "source": e.get("web_url") or e.get("source_url"),
            }

        for r in _rows(conn.execute(
            "SELECT parameter_id, value_text, unit, measurement_basis, reporting_period, source_url FROM v3_web_verified_observations WHERE canonical_entity_id = ? LIMIT 25",
            (cid,),
        )):
            key = str(r.get("parameter_id") or "").lower().strip()
            if key and r.get("value_text"):
                existing_obs[key] = {
                    "value": str(r["value_text"]),
                    "unit": r.get("unit"),
                    "reporting_period": r.get("reporting_period"),
                    "boundary": r.get("measurement_basis"),
                    "source": r.get("source_url"),
                }

        for r in _rows(conn.execute(
            "SELECT granular_param_id, value_text, unit, value_type, reporting_period, source_url FROM v7_new_verified_observations WHERE canonical_entity_id = ? LIMIT 25",
            (cid,),
        )):
            key = str(r.get("granular_param_id") or "").lower().strip()
            if key and r.get("value_text"):
                existing_obs.setdefault(key, {
                    "value": str(r["value_text"]),
                    "unit": r.get("unit"),
                    "reporting_period": r.get("reporting_period"),
                    "boundary": r.get("value_type"),
                    "source": r.get("source_url"),
                })

        # Cooling & water sources
        if hist_id:
            cw = conn.execute(
                "SELECT cooling_technology_class, primary_water_source, recycled_or_zld_flag FROM facility_cooling_and_water_sources WHERE facility_id = ? LIMIT 1",
                (hist_id,),
            ).fetchone()
            if cw:
                if cw["cooling_technology_class"]:
                    existing_obs.setdefault("cooling_technology", {"value": cw["cooling_technology_class"], "unit": None, "reporting_period": "V8 baseline", "boundary": "reported_record", "source": e.get("web_url")})
                if cw["primary_water_source"]:
                    existing_obs.setdefault("water_source", {"value": cw["primary_water_source"], "unit": None, "reporting_period": "V8 baseline", "boundary": "reported_record", "source": e.get("web_url")})
            pc = _rows(conn.execute(
                "SELECT metric_class, metric_value, measurement_basis, reporting_year FROM pue_and_carbon_observations WHERE facility_id = ? LIMIT 10",
                (hist_id,),
            ))
            for r in pc:
                mc = str(r.get("metric_class") or "").lower()
                if "pue" in mc and r.get("metric_value") is not None:
                    existing_obs.setdefault("pue", {"value": str(r["metric_value"]), "unit": "ratio", "reporting_period": str(r.get("reporting_year") or ""), "boundary": r.get("measurement_basis"), "source": e.get("web_url")})

        # Aliases / rebranding
        op_lower = (e.get("operator_label") or "").lower()
        aliases = []
        for r in _rows(conn.execute("SELECT legacy_brand_or_name, current_canonical_operator, affected_v4_entity_ids FROM v4_operator_rebranding_aliases")):
            if cid in str(r.get("affected_v4_entity_ids") or "") or (op_lower and op_lower[:10] in str(r.get("current_canonical_operator") or "").lower()):
                aliases.append(f"{r['legacy_brand_or_name']} -> {r['current_canonical_operator']}")

        # Known conflicts
        conflicts = _rows(conn.execute(
            "SELECT conflict_category, directory_a_claim, directory_b_or_primary_claim, resolution_decision FROM v6_source_conflict_register WHERE canonical_entity_id = ?",
            (cid,),
        ))

        # Published community overlay overrides
        pub_overlay = eo.get_published_for_facility(cid)
        for ov in pub_overlay:
            if ov.get("parameter_key") and ov.get("new_value") is not None:
                existing_obs[ov["parameter_key"]] = {
                    "value": str(ov["new_value"]),
                    "unit": ov.get("new_unit"),
                    "reporting_period": ov.get("reporting_period"),
                    "boundary": ov.get("measurement_boundary"),
                    "source": ov.get("new_source_url"),
                    "from_community_overlay": True,
                }

        missing = [p for p in PRIORITY_PARAMETERS if p not in existing_obs and not any(p in k for k in existing_obs)]

        return {
            "found": True,
            "canonical_entity_id": cid,
            "historical_facility_id": hist_id,
            "entity_name": e["entity_name"],
            "operator": e.get("operator_label"),
            "state_ut": e.get("state_ut"),
            "district": e.get("district"),
            "lifecycle": e.get("national_lifecycle"),
            "is_operating": bool(e.get("national_proposed_operating")),
            "web_url": e.get("web_url") if (e.get("web_url") or "").startswith("http") and "google.com" not in (e.get("web_url") or "") else None,
            "existing_observations": existing_obs,
            "aliases": aliases,
            "known_conflicts": conflicts,
            "missing_parameters": missing,
        }
    finally:
        conn.close()


def get_priority_research_batch(limit: int = 3, exclude_ids: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """
    Phase 22G Effective Research Inventory:
    Select rotating highest-value Indian facilities combining baseline V8 DB AND
    explicitly published overlay facilities (evidence_overlay.py).
    Does NOT require >= 1 MW capacity or an existing web_url — missing-capacity
    facilities and newly published facilities are themselves priority candidates!
    """
    from . import evidence_overlay as eo
    excl = set(exclude_ids or [])
    conn = _open_v8_ro()
    try:
        rows = _rows(conn.execute(
            """
            SELECT m.canonical_entity_id, m.entity_name, m.operator_label, m.state_ut,
                   c.operational_it_mw, c.planned_or_uc_mw, m.web_url,
                   m.national_proposed_operating, 0 AS is_published_new
            FROM map_entities m
            LEFT JOIN v8_verified_capacity_inventory c ON c.canonical_entity_id = m.canonical_entity_id
            WHERE m.is_sensitive_withheld IS NULL OR m.is_sensitive_withheld = 0
            ORDER BY
              CASE WHEN m.national_proposed_operating = 1 AND c.operational_it_mw IS NULL THEN 0
                   WHEN m.national_proposed_operating = 1 AND c.operational_it_mw >= 1 THEN 1
                   ELSE 2 END ASC,
              COALESCE(c.operational_it_mw, c.planned_or_uc_mw, 0) DESC,
              m.entity_name ASC
            """
        ))
    except sqlite3.Error:
        rows = _rows(conn.execute(
            """
            SELECT m.canonical_entity_id, m.entity_name, m.operator_label, m.state_ut,
                   c.operational_it_mw, c.planned_or_uc_mw, m.web_url,
                   m.national_proposed_operating, 0 AS is_published_new
            FROM map_entities m
            LEFT JOIN v8_verified_capacity_inventory c ON c.canonical_entity_id = m.canonical_entity_id
            """
        ))
    finally:
        conn.close()

    # Apply effective published overlay updates to baseline rows
    overlay_by_id = eo.get_published_by_entity()
    effective_rows: List[Dict[str, Any]] = []
    seen_ids = set()
    for r in rows:
        cid = r["canonical_entity_id"]
        seen_ids.add(cid)
        if cid in overlay_by_id:
            r = eo.apply_overlay_to_entity_summary(r, overlay_by_id[cid])
        effective_rows.append(r)

    # Prepend newly published overlay facilities so they enter research batches immediately!
    new_fac_rows: List[Dict[str, Any]] = []
    for nf in eo.get_published_new_facilities():
        cid = nf["canonical_entity_id"]
        if cid in seen_ids:
            continue
        new_fac_rows.append({
            "canonical_entity_id": cid,
            "entity_name": nf.get("entity_name"),
            "operator_label": nf.get("operator_label"),
            "state_ut": nf.get("state_ut"),
            "operational_it_mw": nf.get("operational_it_mw"),
            "planned_or_uc_mw": nf.get("planned_or_uc_mw"),
            "web_url": nf.get("source_url"),
            "national_proposed_operating": nf.get("national_proposed_operating"),
            "is_published_new": 1,
        })

    combined = new_fac_rows + effective_rows
    fresh = [r for r in combined if r["canonical_entity_id"] not in excl]
    return (fresh if len(fresh) >= limit else combined)[:limit]


# ---------------------------------------------------------------------------
# 2. Free Permitted External Web Search (Google News RSS + Directory HTML)
# ---------------------------------------------------------------------------

def search_google_news_rss(query: str, max_results: int = 5) -> Dict[str, Any]:
    """Live Google News RSS search (free, dated, India-localized, cached 1h)."""
    qkey = query.strip().lower()
    cached = _search_cache.get(qkey)
    if cached and (time.monotonic() - cached[0]) < SEARCH_CACHE_TTL:
        return {"ok": True, "query": query, "cached": True, "results": cached[1], "error": None}
    rss_url = f"https://news.google.com/rss/search?q={urllib.parse.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True, headers={"User-Agent": SAFE_UA}) as client:
            r = client.get(rss_url)
        if r.status_code != 200:
            return {"ok": False, "query": query, "cached": False, "results": [], "error": f"HTTP {r.status_code}"}
        root = ET.fromstring(r.content)
        results: List[Dict[str, str]] = []
        for item in root.findall("./channel/item")[:max_results]:
            title = _clean_space(item.findtext("title"), 240)
            link = _clean_space(item.findtext("link"), 500)
            pub_date = _clean_space(item.findtext("pubDate"), 80)
            src_el = item.find("source")
            publisher = _clean_space(src_el.text if src_el is not None else "", 120)
            desc = _clean_space(re.sub(r"<[^>]+>", " ", item.findtext("description") or ""), 400)
            if title and link:
                results.append({"title": title, "url": link, "publisher": publisher, "published_at": pub_date, "snippet": desc})
        _search_cache[qkey] = (time.monotonic(), results)
        return {"ok": True, "query": query, "cached": False, "results": results, "error": None}
    except Exception as exc:
        return {"ok": False, "query": query, "cached": False, "results": [], "error": str(exc)[:200]}


def _extract_tokens(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def smart_match_existing_facilities(
    facility_name: str,
    operator: str = "",
    state_ut: str = "",
    city: str = "",
    planned_mw: Optional[float] = None,
    operational_mw: Optional[float] = None,
    passage: str = "",
) -> Dict[str, Any]:
    """
    Strengthened canonical duplicate & identity matcher:
    - Maps city names to official revenue districts (e.g. Noida -> Gautam Buddha Nagar).
    - Uses operator aliases (e.g. STT GDC India -> STTGDC).
    - Checks capacity match (e.g. 22 MW in Noida == NAT-DC-0500 STTGDC NOI2 22.0 MW!).
    - Distinguishes exact facility match vs campus/city-only ambiguity (IDENTITY_UNRESOLVED).
    """
    op_low = (operator or "").lower()
    city_low = (city or "").lower().strip()
    state_low = (state_ut or "").lower().strip()
    fn_low = (facility_name or "").lower()
    pass_low = (passage or "").lower()

    # Check target MW from structured fields OR supporting passage
    target_mws = [float(x) for x in (planned_mw, operational_mw) if isinstance(x, (int, float)) and x > 0]
    for m in re.findall(r"(\d+(?:\.\d+)?)\s*mw\b", f"{fn_low} {pass_low}"):
        try:
            target_mws.append(float(m))
        except ValueError:
            pass

    district_aliases = set(CITY_TO_DISTRICT_ALIASES.get(city_low, (city_low,) if city_low else ()))
    op_group = None
    for grp, toks in OPERATOR_SHORT_ALIASES.items():
        if any(t in op_low or t in fn_low for t in toks):
            op_group = grp
            break

    conn = _open_v8_ro()
    try:
        rows = _rows(conn.execute(
            """
            SELECT m.canonical_entity_id, m.entity_name, m.operator_label, m.state_ut, m.district,
                   m.national_lifecycle, c.operational_it_mw, c.planned_or_uc_mw
            FROM map_entities m
            LEFT JOIN v8_verified_capacity_inventory c ON c.canonical_entity_id = m.canonical_entity_id
            """
        ))
    finally:
        conn.close()

    # Phase 22G: Merge effective published overlays AND published new facilities into duplicate matching!
    from . import evidence_overlay as eo
    overlay_by_id = eo.get_published_by_entity()
    eff_rows: List[Dict[str, Any]] = []
    seen_ids = set()
    for r in rows:
        cid = r["canonical_entity_id"]
        seen_ids.add(cid)
        if cid in overlay_by_id:
            r = eo.apply_overlay_to_entity_summary(r, overlay_by_id[cid])
        eff_rows.append(r)
    for nf in eo.get_published_new_facilities():
        cid = nf["canonical_entity_id"]
        if cid in seen_ids:
            continue
        eff_rows.append({
            "canonical_entity_id": cid,
            "entity_name": nf.get("entity_name"),
            "operator_label": nf.get("operator_label"),
            "state_ut": nf.get("state_ut"),
            "district": nf.get("district"),
            "national_lifecycle": nf.get("national_lifecycle"),
            "operational_it_mw": nf.get("operational_it_mw"),
            "planned_or_uc_mw": nf.get("planned_or_uc_mw"),
        })
    rows = eff_rows

    strong_matches = []
    same_op_city = []
    for r in rows:
        r_name = (r["entity_name"] or "").lower()
        r_op = (r["operator_label"] or "").lower()
        r_state = (r["state_ut"] or "").lower()
        r_dist = (r["district"] or "").lower()

        if state_low and state_low not in r_state and r_state not in state_low:
            continue
        loc_hit = (not district_aliases) or any(da in r_dist or da in r_name for da in district_aliases)
        if not loc_hit:
            continue

        op_hit = False
        if op_group:
            op_hit = any(t in r_op or t in r_name for t in OPERATOR_SHORT_ALIASES[op_group])
        elif op_low:
            op_hit = op_low[:6] in r_op

        if not op_hit:
            continue

        # Check explicit building code (e.g. NOI2, CHN2, NM1, BLR1)
        b_codes = re.findall(r"\b(?:noi|chn|blr|bom|hyd|del|pun|kol|nm|dc)\s*-?\d+\b", r_name)
        code_hit = any(bc.replace(" ", "") in f"{fn_low} {pass_low}".replace(" ", "") for bc in b_codes)

        # Check MW capacity match against operational OR planned MW
        mw_hit = False
        existing_mws = [float(x) for x in (r.get("operational_it_mw"), r.get("planned_or_uc_mw")) if x is not None and float(x) > 0]
        for tm in target_mws:
            for em in existing_mws:
                if abs(tm - em) <= 0.5:
                    mw_hit = True
                    break

        entry = {
            "canonical_entity_id": r["canonical_entity_id"],
            "entity_name": r["entity_name"],
            "district": r["district"],
            "operational_it_mw": r.get("operational_it_mw"),
            "planned_or_uc_mw": r.get("planned_or_uc_mw"),
            "reason": "building_code_match" if code_hit else ("operator_location_mw_match" if mw_hit else "operator_city_match"),
        }
        same_op_city.append(entry)
        if code_hit or mw_hit:
            strong_matches.append(entry)

    if strong_matches:
        return {"status": "duplicate", "matches": strong_matches, "all_same_op_city": same_op_city}
    if same_op_city:
        return {"status": "identity_unresolved", "matches": same_op_city, "all_same_op_city": same_op_city}
    return {"status": "new_facility", "matches": [], "all_same_op_city": []}


def verify_explicit_facility_identity(context: Dict[str, Any], supporting_passage: str, source_title: str = "") -> Tuple[bool, str]:
    """
    Require EXPLICIT facility identity (building code like CHN2/NOI2/NM1, or unique campus name).
    Operator + city match alone returns (False, 'IDENTITY_UNRESOLVED').
    Also rejects plural city-wide statements like 'data centres in Chennai'.
    """
    combined = f"{source_title} {supporting_passage}".lower()
    if any(p in combined for p in ("data centres in ", "data centers in ", "across india", "portfolio", "global esg")):
        return False, "IDENTITY_UNRESOLVED: Plural/city-wide or portfolio statement cannot be assigned to a single building."

    ename = (context.get("entity_name") or "").lower()
    b_codes = re.findall(r"\b(?:noi|chn|blr|bom|hyd|del|pun|kol|nm|dc)\s*-?\d+\b", ename)
    compact = re.sub(r"[\s\-_]+", "", combined)
    for bc in b_codes:
        bc_c = re.sub(r"[\s\-_]+", "", bc)
        # Also accept spelled-out city + digit (e.g. "Chennai 2" for "CHN2", "Noida 2" for "NOI2")
        if bc_c in compact:
            return True, f"EXPLICIT_CODE_MATCH:{bc.upper()}"
        num = re.search(r"\d+", bc_c)
        if num:
            for city_alias in ("chennai", "noida", "bangalore", "bengaluru", "mumbai", "hyderabad", "delhi", "pune", "kolkata"):
                if f"{city_alias}{num.group(0)}" in compact:
                    return True, f"EXPLICIT_CITY_NUM_MATCH:{city_alias} {num.group(0)}"

    # Check distinctive campus name token (e.g. "ambattur", "siruseri", "panvel", "manesar")
    campus_toks = [t for t in ("ambattur", "siruseri", "chintadripet", "panvel", "manesar", "sector 143a", "panchkula", "mahape", "chandigarh") if t in ename]
    if any(ct in combined for ct in campus_toks):
        return True, f"EXPLICIT_CAMPUS_MATCH"

    return False, "IDENTITY_UNRESOLVED: Source does not explicitly name this building/campus (operator+city alone is insufficient)."


def normalize_scientific_parameter(obs: Dict[str, Any]) -> Dict[str, Any]:
    """
    Enforce strict scientific parameter taxonomy:
    - MWp solar PPA != MWh renewable electricity consumption -> solar_ppa_capacity_mwp
    - Investment commitment ('commits') != actual expenditure -> investment_commitment
    - 'launches X MW' without IT/planned label -> announced_or_launched_capacity_mw
    """
    pkey = (obs.get("parameter_key") or "").lower().strip()
    unit = (obs.get("unit") or "").lower().strip()
    passage = (obs.get("supporting_passage") or "").lower()

    if pkey == "renewable_energy" and ("mwp" in unit or "solar ppa" in passage or "ppa" in passage):
        obs["parameter_key"] = "solar_ppa_capacity_mwp"
        obs["measurement_boundary"] = "contracted_generation_capacity_not_mwh"
    elif pkey == "investment" and ("commit" in passage or "plan" in passage or "pledge" in passage):
        obs["parameter_key"] = "investment_commitment"
        obs["measurement_boundary"] = "commitment_not_actual_expenditure"
    elif pkey in ("planned_capacity_mw", "operational_it_mw") and "launch" in passage and "it " not in passage and "planned" not in passage:
        obs["parameter_key"] = "announced_or_launched_capacity_mw"
        obs["measurement_boundary"] = "capacity_type_unspecified_gross_or_it"
    return obs


def extract_clean_text_from_bytes(raw: bytes, content_type: str = "", keywords: Tuple[str, ...] = ("pue", "wue", "cooling", "water", "mw", "electricity", "renewable", "solar", "campus", "chennai", "noida", "manesar")) -> str:
    """Extract meaningful text from HTML or PDF bytes (strips nav, scripts, cookies, boilerplate)."""
    if not raw:
        return ""
    ct = (content_type or "").lower()
    if "pdf" in ct or raw.startswith(b"%PDF-"):
        try:
            reader = PdfReader(io.BytesIO(raw))
            scored = []
            for idx, pg in enumerate(reader.pages[:60]):
                txt = pg.extract_text() or ""
                if not txt.strip():
                    continue
                low = txt.lower()
                score = sum(1 for k in keywords if k in low)
                if score > 0 or idx < 2:
                    scored.append((score, idx, txt))
            scored.sort(key=lambda x: (-x[0], x[1]))
            chunks = [t for _, _, t in scored[:MAX_PDF_PAGES]]
            return _clean_space("\n".join(chunks), MAX_DOC_CHARS)
        except Exception:
            return ""
    try:
        text = raw.decode("utf-8", errors="replace")
        doc = lxml_html.fromstring(text)
        for bad in doc.xpath("//script|//style|//noscript|//nav|//footer|//header|//svg"):
            parent = bad.getparent()
            if parent is not None:
                parent.remove(bad)
        body_text = doc.text_content()
        return _clean_space(body_text, MAX_DOC_CHARS)
    except Exception:
        cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw.decode("utf-8", errors="replace"), flags=re.I | re.S)
        return _clean_space(re.sub(r"<[^>]+>", " ", cleaned), MAX_DOC_CHARS)


def extract_directory_dc_snippets(raw_html: bytes, base_url: str, max_items: int = 12) -> List[Dict[str, str]]:
    """Extract meaningful data center names/links from permitted directory HTML."""
    items: List[Dict[str, str]] = []
    seen = set()
    try:
        doc = lxml_html.fromstring(raw_html.decode("utf-8", errors="replace"))
        for a in doc.xpath("//a[@href]"):
            txt = _clean_space(a.text_content(), 120)
            href = (a.get("href") or "").strip()
            if len(txt) < 5 or len(txt) > 95:
                continue
            low = txt.lower()
            if any(k in low for k in ("data center", "data centre", "campus", "hyperscale", "yotta", "ctrls", "stt", "nxtgen", "sify", "adani", "equinix", "ntt", "airtel", "reliance", "colocation")):
                full_url = urllib.parse.urljoin(base_url, href)
                key = low
                if key not in seen:
                    seen.add(key)
                    items.append({"title": txt, "url": full_url})
                    if len(items) >= max_items:
                        break
    except Exception:
        pass
    return items


# ---------------------------------------------------------------------------
# 3. Real Gemini Structured JSON Extraction (Read-only, Budgeted, Validated)
# ---------------------------------------------------------------------------

def _gemini_key() -> str:
    return os.getenv("GEMINI_API_KEY", "").strip()


def call_gemini_json(prompt: str, max_tokens: int = 900) -> Tuple[bool, Optional[Dict[str, Any]], str, str]:
    """Call Gemini plain generateContent (responseMimeType=application/json) with model fallback."""
    key = _gemini_key()
    if not key:
        return False, None, "", "GEMINI_API_KEY not configured"
    last_err = ""
    for model in GEMINI_EXTRACTION_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": max_tokens,
                "responseMimeType": "application/json",
            },
        }
        try:
            r = httpx.post(url, json=payload, timeout=25.0)
            if r.status_code == 503:
                time.sleep(1.5)
                r = httpx.post(url, json=payload, timeout=25.0)
            if r.status_code == 429:
                last_err = f"{model}: HTTP 429 quota/rate limit"
                continue
            if r.status_code != 200:
                last_err = f"{model}: HTTP {r.status_code}"
                continue
            d = r.json()
            cand = (d.get("candidates") or [{}])[0]
            raw_txt = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", [])).strip()
            if not raw_txt:
                last_err = f"{model}: empty response"
                continue
            # Strip optional markdown code fences before parsing JSON
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_txt.strip(), flags=re.I)
            try:
                parsed = json.loads(cleaned)
            except json.JSONDecodeError:
                m_obj = re.search(r"\{[\s\S]*\}", cleaned)
                if not m_obj:
                    raise
                parsed = json.loads(m_obj.group(0))
            return True, parsed, model, ""
        except json.JSONDecodeError:
            last_err = f"{model}: invalid JSON returned"
        except Exception as exc:
            last_err = f"{model}: {str(exc)[:120]}"
    return False, None, "", last_err or "Gemini extraction failed"


def gemini_extract_facility_observations(
    context: Dict[str, Any],
    source_text: str,
    source_url: str,
    source_title: str,
) -> Dict[str, Any]:
    """Extract grounded scientific observations from ACTUAL retrieved text + V8 context."""
    trimmed = source_text[:7000]
    if len(trimmed.strip()) < 60:
        return {"ok": False, "observations": [], "model": "", "error": "Insufficient retrieved source text"}

    ctx_json = json.dumps(
        {
            "id": context.get("canonical_entity_id"),
            "name": context.get("entity_name"),
            "operator": context.get("operator"),
            "location": f"{context.get('district')}, {context.get('state_ut')}",
            "existing_values": context.get("existing_observations", {}),
            "missing_parameters": context.get("missing_parameters", [])[:10],
        },
        ensure_ascii=False,
    )
    prompt = (
        "You are a careful scientific research extractor for Indian data centers.\n"
        "ONLY extract facts EXPLICITLY stated in the SOURCE_TEXT below.\n"
        "NEVER guess, invent, or fill missing values. If the source does not contain a concrete value for this facility, return an empty observations array.\n"
        "CRITICAL SCIENTIFIC DISTINCTIONS:\n"
        "- Operational IT capacity MW vs planned/total power MW\n"
        "- Actual measured PUE/WUE vs design target PUE/WUE\n"
        "- Facility-specific vs company-wide portfolio\n"
        "- Water withdrawal vs consumption\n"
        "- Ignore cookie notices, menus, timestamps, and boilerplate.\n\n"
        f"EXISTING_FACILITY_CONTEXT:\n{ctx_json}\n\n"
        f"SOURCE_TITLE: {source_title}\n"
        f"SOURCE_URL: {source_url}\n"
        f"SOURCE_TEXT:\n{trimmed}\n\n"
        "Return STRICT JSON matching this schema:\n"
        '{"observations": [{"parameter_key": "operational_it_mw|planned_capacity_mw|pue|wue|cooling_technology|external_heat_rejection|annual_facility_electricity_mwh|water_withdrawal_ml|water_consumption_ml|water_source|water_recycling|renewable_energy|commissioning_date|operational_status|investment", "value": "exact string or number", "unit": "unit or null", "reporting_period": "year/FY or null", "measurement_boundary": "actual_measurement|design_specification|planned_capacity|reported_estimate|company_wide|campus_level|unknown", "evidence_classification": "reported|inferred|conflicting", "supporting_passage": "exact short quote copied verbatim from SOURCE_TEXT (10 to 25 words)"}]}'
    )
    ok, parsed, model, err = call_gemini_json(prompt, max_tokens=1800)
    if not ok or not isinstance(parsed, dict):
        return {"ok": False, "observations": [], "model": model, "error": err}

    raw_obs = parsed.get("observations")
    if not isinstance(raw_obs, list):
        return {"ok": False, "observations": [], "model": model, "error": "Missing 'observations' list"}

    # Passage grounding check! Verify quote tokens overlap actual retrieved source text
    src_low = trimmed.lower()
    verified: List[Dict[str, Any]] = []
    for item in raw_obs[:12]:
        if not isinstance(item, dict):
            continue
        pkey = str(item.get("parameter_key") or "").strip().lower()
        val = item.get("value")
        passage = _clean_space(item.get("supporting_passage"), 320)
        if not pkey or val is None or str(val).strip() == "":
            continue
        words = [w for w in re.findall(r"[a-z0-9.]+", passage.lower()) if len(w) >= 4]
        overlap = sum(1 for w in words if w in src_low) / max(len(words), 1) if words else 0.0
        grounded = overlap >= 0.55 and len(words) >= 2
        verified.append({
            "parameter_key": pkey[:80],
            "value_text": _clean_space(str(val), 240),
            "unit": _clean_space(item.get("unit"), 40) or None,
            "reporting_period": _clean_space(item.get("reporting_period"), 60) or None,
            "measurement_boundary": _clean_space(item.get("measurement_boundary"), 60) or "unknown",
            "evidence_classification": str(item.get("evidence_classification") or "reported").lower(),
            "supporting_passage": passage or None,
            "passage_grounded": grounded,
            "grounding_overlap": round(overlap, 2),
        })
    return {"ok": True, "observations": verified, "model": model, "error": ""}


def gemini_extract_new_dc_candidates(items: List[Dict[str, str]], existing_names_sample: List[str]) -> Dict[str, Any]:
    """Use Gemini to extract structured Indian data center announcements from live RSS/directory items."""
    if not items:
        return {"ok": False, "candidates": [], "model": "", "error": "No items supplied"}
    prompt = (
        "You are an Indian data center research analyst.\n"
        "From the REAL retrieved news/directory items below, extract ONLY concrete, genuinely identifiable Indian data center facilities or announced campuses.\n"
        "Ignore generic market reports, stock commentary, AI hype, or foreign facilities.\n"
        "Copy the exact title and URL from the item.\n"
        f"SOME ALREADY DOCUMENTED OPERATORS/FACILITIES: {json.dumps(existing_names_sample[:30])}\n\n"
        f"ITEMS:\n{json.dumps(items[:14], ensure_ascii=False)}\n\n"
        "Return STRICT JSON:\n"
        '{"candidates": [{"facility_name": "...", "operator": "...", "state_ut": "...", "city": "...", "operational_status": "operating|under_construction|announced|unknown", "planned_capacity_mw": number_or_null, "operational_capacity_mw": number_or_null, "source_title": "...", "source_url": "...", "supporting_passage": "...", "reason_relevant": "..."}]}'
    )
    ok, parsed, model, err = call_gemini_json(prompt, max_tokens=2048)
    if not ok or not isinstance(parsed, dict) or not isinstance(parsed.get("candidates"), list):
        return {"ok": False, "candidates": [], "model": model, "error": err or "Invalid candidate list"}
    valid_urls = {i.get("url", "") for i in items}
    out = []
    for c in parsed["candidates"][:10]:
        if not isinstance(c, dict):
            continue
        fname = _clean_space(c.get("facility_name"), 180)
        surl = str(c.get("source_url") or "").strip()
        # Reject hallucinated URLs!
        if not fname or surl not in valid_urls:
            continue
        out.append({
            "facility_name": fname,
            "operator": _clean_space(c.get("operator"), 140) or None,
            "state_ut": _clean_space(c.get("state_ut"), 80) or None,
            "city": _clean_space(c.get("city"), 80) or None,
            "operational_status": _clean_space(c.get("operational_status"), 60) or "announced",
            "planned_capacity_mw": c.get("planned_capacity_mw") if isinstance(c.get("planned_capacity_mw"), (int, float)) else None,
            "operational_capacity_mw": c.get("operational_capacity_mw") if isinstance(c.get("operational_capacity_mw"), (int, float)) else None,
            "source_title": _clean_space(c.get("source_title"), 240) or None,
            "source_url": surl,
            "supporting_passage": _clean_space(c.get("supporting_passage"), 320) or None,
            "reason_relevant": _clean_space(c.get("reason_relevant"), 240) or None,
        })
    return {"ok": True, "candidates": out, "model": model, "error": ""}


# ---------------------------------------------------------------------------
# 4. Structured 11-Class Research Comparison Engine
# ---------------------------------------------------------------------------

def compare_observation_against_db(
    obs: Dict[str, Any],
    context: Dict[str, Any],
    source_url: str,
) -> Dict[str, Any]:
    """Compare one Gemini-extracted observation against existing V8 + overlay research."""
    if not obs.get("passage_grounded", False):
        return {
            "comparison_class": "unsupported",
            "existing_value": None,
            "reason_new": f"Supporting quote could not be verified in retrieved source text (overlap={obs.get('grounding_overlap')}).",
            "is_genuinely_new": False,
        }

    pkey = obs.get("parameter_key", "")
    new_val = str(obs.get("value_text") or "").strip()
    new_period = obs.get("reporting_period")
    new_yr = _extract_year(new_period)
    existing_map = context.get("existing_observations") or {}
    ex = existing_map.get(pkey)

    if not ex:
        return {
            "comparison_class": "recovered_missing",
            "existing_value": None,
            "reason_new": f"Parameter '{pkey}' was missing from V8 baseline and published overlay; newly grounded evidence recovered.",
            "is_genuinely_new": True,
        }

    ex_val = str(ex.get("value") or "").strip()
    ex_yr = _extract_year(ex.get("reporting_period"))
    ex_src = str(ex.get("source") or "").strip()

    # Exact match check (numeric or text)
    same_value = ex_val.lower() == new_val.lower()
    if not same_value:
        try:
            same_value = abs(float(ex_val.replace(",", "")) - float(new_val.replace(",", ""))) <= 0.05
        except Exception:
            same_value = False

    if same_value:
        if ex_src and source_url and source_url.split("#")[0] != ex_src.split("#")[0]:
            return {
                "comparison_class": "corroborating_source",
                "existing_value": ex_val,
                "reason_new": f"Matches existing value ({ex_val}) from an additional independent source URL.",
                "is_genuinely_new": False,
            }
        return {
            "comparison_class": "no_change",
            "existing_value": ex_val,
            "reason_new": f"Matches existing accepted value ({ex_val}) with no change.",
            "is_genuinely_new": False,
        }

    # Different value! Check reporting period first to preserve history!
    if new_yr and ex_yr and new_yr > ex_yr:
        return {
            "comparison_class": "updated_period",
            "existing_value": f"{ex_val} ({ex_yr})",
            "reason_new": f"Newer reporting period ({new_yr} vs {ex_yr}); preserve historical {ex_yr} value and review {new_yr} update.",
            "is_genuinely_new": True,
        }

    if obs.get("evidence_classification") == "conflicting" or (ex.get("boundary") and obs.get("measurement_boundary") and ex["boundary"] != obs["measurement_boundary"]):
        return {
            "comparison_class": "conflict",
            "existing_value": ex_val,
            "reason_new": f"Differs from existing value ({ex_val}) with potential boundary/source conflict; requires human review.",
            "is_genuinely_new": True,
        }

    return {
        "comparison_class": "correction",
        "existing_value": ex_val,
        "reason_new": f"Differs from existing documented value ({ex_val} vs {new_val}); staged as proposed correction for review.",
        "is_genuinely_new": True,
    }


# ---------------------------------------------------------------------------
# 5. Audit Previous V3-V8 Gemini Evidence Integration Gaps
# ---------------------------------------------------------------------------

def audit_previous_gemini_gaps() -> Dict[str, Any]:
    """Read-only check confirming whether V3/V4/V6/V7/V8 Gemini evidence is exposed in V8 map_entities."""
    conn = _open_v8_ro()
    try:
        map_ids = {r[0] for r in conn.execute("SELECT canonical_entity_id FROM map_entities").fetchall()}
        v4_ids = {r[0] for r in conn.execute("SELECT canonical_entity_id FROM v4_new_verified_facilities").fetchall()}
        v6_ids = {r[0] for r in conn.execute("SELECT canonical_entity_id FROM v6_new_verified_facilities").fetchall()}
        v3_obs = conn.execute("SELECT COUNT(*) FROM v3_web_verified_observations").fetchone()[0]
        v7_obs = conn.execute("SELECT COUNT(*) FROM v7_new_verified_observations").fetchone()[0]
        v8_meas = conn.execute("SELECT COUNT(*) FROM v8_indian_measured_resource_register").fetchone()[0]
        v8_lit = conn.execute("SELECT COUNT(*) FROM v8_scientific_literature_coefficients").fetchone()[0]
        return {
            "v4_facilities_missing_from_map": sorted(v4_ids - map_ids),
            "v6_facilities_missing_from_map": sorted(v6_ids - map_ids),
            "v3_verified_obs_count": v3_obs,
            "v7_verified_obs_count": v7_obs,
            "v8_indian_measured_register_count": v8_meas,
            "v8_literature_coefficients_count": v8_lit,
        }
    finally:
        conn.close()
