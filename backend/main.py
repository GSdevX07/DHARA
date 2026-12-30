"""
Phase 6 Patched FastAPI Backend (on Audited Phase 4/5 Architecture)
Data Center Natural Resource Depletion & Sustainability Platform
- Explicit .env loading via python-dotenv (API keys stay strictly on backend)
- Restricted CORS (ALLOWED_ORIGINS)
- Authenticated, schema-validated, idempotent /api/environmental/ingest (X-Ingest-Key)
  with automatic observation_type classification AND automatic spatial-match refresh
- /api/environmental/refresh-matches (authenticated spatial-match refresh)
- /api/regional-water-context (Singapore PUB national water supply & demand — isolated from facility metrics)
- /api/groundwater-timeseries/{record_id} (historical groundwater well series + OLS slope + non-causal caution)
- IMD 0.25° x 0.25° historical rainfall (2021–2025) GeoJSON layer & strict separation from NASA POWER
"""

from __future__ import annotations

import csv
import hmac
import json
import math
import os
import re
import sqlite3
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field

from . import calculation_engine_v4 as ce
from . import automation_router, contributions_router, gemini_chat_router, india_map_v2_router, india_map_v3_router, india_map_v6_router, india_map_v7_router, india_map_v8_router, india_research_router, national_v2_router, research_router, research_service, satellite_router

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DB_PATH = BASE_DIR / "data" / "sustainability_platform.db"
research_service.configure_db_path_resolver(lambda: DB_PATH)
GEOJSON_DIR = BASE_DIR / "data" / "geojson"
CGWB_PROCESSED_DIR = BASE_DIR / "data" / "processed" / "cgwb"

ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
    if o.strip()
]

# Phase 14A (DEP-01): Explicit development vs production authentication mode
APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
KNOWN_PLACEHOLDER_INGEST_KEYS = {
    "",
    "dev-local-ingest-key-change-me",
    "replace-with-strong-local-secret",
    "changeme",
    "change-me",
    "secret",
    "test",
    "your-secret-here",
}


def validate_runtime_security_config(
    app_env: str,
    raw_ingest_key: Optional[str],
    enable_public_ingest: bool,
) -> str:
    """
    Validate ingestion authentication configuration safely.
    - In production: ingestion endpoints are disabled by default (enable_public_ingest=False).
      If explicitly enabled, INGEST_API_KEY must be non-blank, non-placeholder, and >= 16 chars.
    - In development: falls back cleanly to local-only key when unset.
    """
    env = (app_env or "development").strip().lower()
    if env not in ("development", "production", "test"):
        raise RuntimeError(f"Invalid APP_ENV '{app_env}'. Allowed values: development, production, test.")
    key = (raw_ingest_key or "").strip()
    if env == "production":
        if enable_public_ingest:
            if key.lower() in KNOWN_PLACEHOLDER_INGEST_KEYS or len(key) < 16:
                raise RuntimeError(
                    "Production startup blocked (DEP-01): ENABLE_PUBLIC_INGEST=true requires a strong "
                    "non-placeholder INGEST_API_KEY (>= 16 characters)."
                )
        return key
    return key if key else "dev-local-ingest-key-change-me"


ENABLE_PUBLIC_INGEST = os.getenv(
    "ENABLE_PUBLIC_INGEST",
    "false" if APP_ENV == "production" else "true",
).strip().lower() in ("1", "true", "yes")

INGEST_API_KEY = validate_runtime_security_config(
    APP_ENV,
    os.getenv("INGEST_API_KEY"),
    ENABLE_PUBLIC_INGEST,
)


def _verify_ingest_key(x_ingest_key: Optional[str]) -> None:
    """Timing-safe credential check honoring APP_ENV and ENABLE_PUBLIC_INGEST."""
    if APP_ENV == "production" and not ENABLE_PUBLIC_INGEST:
        raise HTTPException(
            status_code=403,
            detail="Ingestion endpoints are disabled in production mode unless ENABLE_PUBLIC_INGEST=true.",
        )
    if not x_ingest_key:
        raise HTTPException(status_code=401, detail="Missing X-Ingest-Key authentication header.")
    if not INGEST_API_KEY or not hmac.compare_digest(
        x_ingest_key.strip().encode("utf-8"),
        INGEST_API_KEY.encode("utf-8"),
    ):
        raise HTTPException(status_code=403, detail="Invalid X-Ingest-Key credentials.")


# Phase 14A (DEP-04): Chatbot scope & cost-governance controls
ENABLE_CHATBOT = os.getenv("ENABLE_CHATBOT", "true").strip().lower() in ("1", "true", "yes")
CHAT_MAX_MESSAGE_LENGTH = max(50, int(os.getenv("CHAT_MAX_MESSAGE_LENGTH", "1000")))
CHAT_RATE_LIMIT_PER_MINUTE = max(1, int(os.getenv("CHAT_RATE_LIMIT_PER_MINUTE", "20")))
CHAT_GEMINI_TIMEOUT_SECONDS = min(30.0, max(3.0, float(os.getenv("CHAT_GEMINI_TIMEOUT_SECONDS", "15"))))
CHAT_SUPPORTED_SCOPE = (
    "Legacy v4 baseline (29 entity records, 24 unique entities, 110 measurement provenance rows, "
    "5 US community concerns) plus nearest matched environmental station context. "
    "Does NOT query all 508 Phase 13B tracked entities or 75 canonical corporate operators; "
    "use the Research Explorer tab (/api/research/*) for full Phase 10A-13B coverage."
)
_chat_rate_hits: Dict[str, deque] = defaultdict(deque)


def _redact_secrets(text: str) -> str:
    """Ensure API key query params or secret values never leak into error strings."""
    return re.sub(r"([?&]key=)[^&\s]+", r"\1[REDACTED]", str(text or ""))

app = FastAPI(
    title="Data Center Sustainability & Resource Depletion Platform API (Phase 6)",
    version="4.3.0-phase6-regional-gis",
    description=(
        "Audited FastAPI backend serving the frozen v4 baseline (29 entity records, 24 unique "
        "physical/regional entities, 110 measurement-level provenance rows), classified USGS/NEA/NASA POWER/"
        "WRI Aqueduct 4.0/IMD 0.25° rainfall layers, Singapore PUB national water context, "
        "groundwater time series, auto-refreshing spatial matches, and grounded chat."
    ),
)

app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Ingest-Key", "Authorization", "X-Admin-Session", "X-Webhook-Secret"],
)

MAX_REQUEST_BODY_BYTES = int(os.getenv("MAX_REQUEST_BODY_BYTES", "1048576"))


@app.middleware("http")
async def _security_headers_and_body_guard(request: Request, call_next):
    cl = request.headers.get("content-length")
    if cl:
        try:
            if int(cl) > MAX_REQUEST_BODY_BYTES:
                from fastapi.responses import JSONResponse
                return JSONResponse(status_code=413, content={"detail": "Request payload exceeds maximum allowed size."})
        except ValueError:
            pass
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    # Part F3: Enable strict CSP & HSTS in production HTTPS mode ONLY (never on localhost HTTP)
    if APP_ENV == "production":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: https:; script-src 'self' https://accounts.google.com; style-src 'self' 'unsafe-inline'; connect-src 'self' https://accounts.google.com; frame-ancestors 'none';",
        )
    return response


app.include_router(research_router.router)
app.include_router(national_v2_router.router)
app.include_router(india_research_router.router)
app.include_router(contributions_router.router)
app.include_router(automation_router.router)
app.include_router(satellite_router.router)
app.include_router(gemini_chat_router.router)
app.include_router(india_map_v2_router.router)
app.include_router(india_map_v3_router.router)
app.include_router(india_map_v6_router.router)
app.include_router(india_map_v7_router.router)
app.include_router(india_map_v8_router.router)


def get_conn() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise RuntimeError(f"SQLite database not found at {DB_PATH}")
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(math.sqrt(a))


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?", (name,)
    ).fetchone()
    return row is not None


def _refresh_spatial_matches_in_conn(conn: sqlite3.Connection) -> int:
    """Recompute facility_environmental_matches for all verified sites (nearest_dc_eligible=1)."""
    entities = conn.execute(
        """
        SELECT record_id, country, latitude, longitude
        FROM entities
        WHERE latitude IS NOT NULL AND longitude IS NOT NULL
        """
    ).fetchall()

    obs_rows = conn.execute(
        """
        SELECT id, source_system, category, observation_type, station_id, country,
               latitude, longitude, parameter, value, observed_at, observation_period
        FROM environmental_observations_v4
        WHERE value IS NOT NULL
          AND observation_type IS NOT NULL
          AND observation_type != 'Automated test fixture'
        """
    ).fetchall()

    latest_obs: Dict[Tuple[str, str, str], Any] = {}
    for o in obs_rows:
        key = (o["source_system"], o["station_id"], o["parameter"])
        prev = latest_obs.get(key)
        if prev is None or str(o["observed_at"]) > str(prev["observed_at"]):
            latest_obs[key] = o

    dedup_obs = list(latest_obs.values())
    conn.execute("DELETE FROM facility_environmental_matches")
    inserted = 0

    for e in entities:
        rec_id, e_country, e_lat, e_lon = e["record_id"], e["country"], e["latitude"], e["longitude"]
        best_by_bucket: Dict[Tuple[str, str, str], Tuple[float, Any]] = {}
        for o in dedup_obs:
            o_lat, o_lon = o["latitude"], o["longitude"]
            if o_lat is None or o_lon is None:
                continue
            if o["country"] and e_country and o["country"].lower() != e_country.lower():
                continue
            dist = round(_haversine_km(e_lat, e_lon, o_lat, o_lon), 2)
            otype = o["observation_type"]
            cat = o["category"]
            param = o["parameter"]

            if otype == "Modelled environmental indicator":
                max_km = 250.0
            elif otype == "Long-term climatology":
                max_km = 65.0
            elif param == "imd_annual_rainfall_025deg":
                max_km = 50.0
            elif cat in ("Groundwater", "Surface Water"):
                max_km = 50.0
            else:
                max_km = 25.0

            if dist > max_km:
                continue

            pgroup = "imd_025deg" if param == "imd_annual_rainfall_025deg" else param
            bucket_key = (cat, otype, pgroup)
            prev = best_by_bucket.get(bucket_key)
            if prev is None or dist < prev[0]:
                best_by_bucket[bucket_key] = (dist, o)

        for (cat, otype, _), (dist, o) in best_by_bucket.items():
            param = o["parameter"]
            obs_at = o["observed_at"]
            warn = None
            status = "Eligible (Screening <=25 km)"
            if otype == "Modelled environmental indicator":
                status = "Basin Polygon Containment (WRI HydroBASINS)"
            elif otype == "Long-term climatology":
                status = "Gridded Cell Context (~55 km, NOT on-site gauge)"
            elif param == "imd_annual_rainfall_025deg":
                status = f"IMD 0.25° Gridded Land Cell ({dist} km offset; separate from NASA POWER)"
            elif cat == "Groundwater" and dist > 15.0:
                status = "Eligible with Distance Warning (>15 km groundwater screening)"
                warn = f"DISTANT STATION WARNING ({dist} km > 15 km local groundwater screening threshold): NOT representative of local facility aquifer drawdown."
            elif cat == "Surface Water" and dist > 25.0:
                status = "Eligible with Distance Warning (>25 km watershed screening)"
                warn = f"DISTANT STREAMGAGE WARNING ({dist} km > 25 km watershed screening threshold): NOT representative of local intake/discharge reach."
            elif dist > 25.0:
                status = "Eligible with Distance Warning (25–50 km screening)"
                warn = f"DISTANT STATION WARNING: {dist} km away (>25 km); screening proximity only — aquifer/watershed continuity not established."

            recency = "Current / Recent"
            if otype == "Long-term climatology":
                recency = "20-yr Climatology (2001–2020)"
            elif otype == "Modelled environmental indicator":
                recency = "Model Baseline (1979–2019)"
            elif str(obs_at)[:4] < "2024":
                recency = f"Historical ({str(obs_at)[:10]})"

            cur_m = conn.execute(
                """
                INSERT OR IGNORE INTO facility_environmental_matches (
                    record_id, observation_id, category, observation_type, distance_km,
                    spatial_eligibility_status, distance_warning, recency_status, aquifer_or_basin_note, matched_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    rec_id, o["id"], cat, otype, dist, status, warn, recency,
                    "Regional environmental context only — does NOT prove data-center-caused resource depletion.",
                    datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                ),
            )
            if cur_m.rowcount > 0:
                inserted += 1

    conn.commit()
    return inserted


def _infer_ingest_metadata(item: "EnvironmentalObservationIn", now_date: str) -> Tuple[str, str, str, str, str]:
    src = item.source_system.lower()
    if item.observation_type:
        obs_type = item.observation_type
    elif "e2e auth test" in src:
        obs_type = "Automated test fixture"
    elif "nea" in src or "real-time" in src:
        obs_type = "Real-time observation"
    elif "nasa power" in src or "climatology" in src:
        obs_type = "Long-term climatology"
    elif "wri" in src or "aqueduct" in src:
        obs_type = "Modelled environmental indicator"
    else:
        obs_type = "Historical observation"

    obs_period = item.observation_period or item.observed_at
    ret_date = item.retrieval_date or now_date
    if item.spatial_resolution:
        sp_res = item.spatial_resolution
    elif "nea" in src:
        sp_res = "Physical station point (Singapore NEA)"
    elif "usgs" in src:
        sp_res = "Physical USGS monitoring station point"
    elif "cgwb" in src or "wris" in src:
        sp_res = "Physical CGWB / India-WRIS station point"
    else:
        sp_res = "Point observation"
    basis = item.measurement_basis or f"Automated ingestion ({item.source_system})"
    return (obs_type, obs_period, ret_date, sp_res, basis)


def _parse_wri_label(label: Optional[str]) -> Tuple[str, Optional[str]]:
    if not label:
        return ("Unavailable", None)
    m = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", label.strip())
    if m:
        return (m.group(1).strip(), m.group(2).strip())
    return (label.strip(), None)


def _fetch_wri_indicator(conn: sqlite3.Connection, record_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM wri_aqueduct_site_indicators WHERE record_id = ?",
        (record_id,),
    ).fetchone()
    if not row:
        return None
    w = dict(row)
    bws_cat, bws_pct = _parse_wri_label(w.get("bws_label"))
    bwd_cat, bwd_pct = _parse_wri_label(w.get("bwd_label"))
    bws_score = w.get("bws_score")
    bws_special = bws_score is not None and bws_score < 0
    gtd_score = w.get("gtd_score")
    gtd_special = gtd_score is not None and gtd_score < 0
    return {
        "pfaf_id": w["pfaf_id"],
        "basin_country": w["basin_country"],
        "basin_admin1": w["basin_admin1"],
        "bws_raw": w["bws_raw"],
        "bws_score": bws_score,
        "bws_score_display": (
            f"Special WRI Code ({int(bws_score)})"
            if bws_special
            else (f"{round(float(bws_score), 2)}/5" if bws_score is not None else "Unavailable")
        ),
        "bws_label": w["bws_label"],
        "bws_category": bws_cat,
        "bws_percentage_range": bws_pct,
        "bws_is_special_code": bws_special,
        "bwd_score": w["bwd_score"],
        "bwd_label": w["bwd_label"],
        "bwd_category": bwd_cat,
        "bwd_percentage_range": bwd_pct,
        "gtd_score": gtd_score,
        "gtd_label": w["gtd_label"],
        "gtd_is_special_code": gtd_special,
        "observation_type": w["observation_type"],
        "observation_period": w["observation_period"],
        "retrieval_date": w["retrieval_date"],
        "spatial_resolution": w["spatial_resolution"],
        "official_source": "WRI Aqueduct 4.0",
        "source_url": w["source_url"],
        "singapore_limitation_note": (
            "HydroBASINS Level 6 polygon pfaf_id=444055 aggregates Singapore with southern Johor, Malaysia. "
            "It does NOT capture Singapore's Four National Taps (imported water, NEWater, desalination, local catchments) "
            "or island-level municipal water constraints."
            if w["pfaf_id"] == 444055
            else None
        ),
    }


def _compute_ols_slope_per_year(points: List[Tuple[str, float]]) -> Optional[float]:
    parsed = []
    for d_str, val in points:
        try:
            dt = datetime.strptime(str(d_str)[:10], "%Y-%m-%d")
            parsed.append((dt.toordinal() / 365.25, float(val)))
        except ValueError:
            continue
    if len(parsed) < 3:
        return None
    xs = [p[0] for p in parsed]
    ys = [p[1] for p in parsed]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    denom = sum((x - mx) ** 2 for x in xs)
    if denom == 0:
        return None
    return round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom, 4)


# --- Pydantic Schemas ---
class SimulationRequest(BaseModel):
    rated_it_power_mw: float = Field(..., gt=0)
    load_factor: float = Field(..., gt=0, le=1.0)
    pue: float = Field(..., ge=1.0)
    wue_site_l_per_kwh: float = Field(..., ge=0.0)
    grid_wcf_l_per_kwh: float = Field(1.25, ge=0.0)
    grid_ef_kg_co2_per_kwh: float = Field(..., ge=0.0)
    hours_per_year: float = Field(8760.0, gt=0, le=8784.0)
    entity_id: str = "SCENARIO-SIM"
    entity_scope: str = "Individual Facility"
    pue_entity_id: Optional[str] = None
    pue_scope: str = "Individual Facility"
    pue_period: str = "CY 2025"
    wue_entity_id: Optional[str] = None
    wue_scope: str = "Individual Facility"
    wue_period: str = "CY 2025"
    water_accounting_boundary: str = "Consumptive Water Use"
    wcf_accounting_boundary: str = "Consumptive Water Use"
    allow_proxy_scenario: bool = False
    sensitivity_ranges: Optional[Dict[str, List[float]]] = None


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    entity_id: Optional[str] = None


class EnvironmentalObservationIn(BaseModel):
    source_system: str = Field(..., min_length=2)
    category: str = Field("Environmental", min_length=2)
    observation_type: Optional[str] = None
    station_id: str = Field(..., min_length=1)
    station_name: Optional[str] = None
    country: str = Field(..., min_length=2)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    parameter: str = Field(..., min_length=2)
    parameter_code: Optional[str] = None
    value: Optional[float] = None
    unit: str = Field(..., min_length=1)
    observed_at: str = Field(..., min_length=8)
    observation_period: Optional[str] = None
    retrieval_date: Optional[str] = None
    spatial_resolution: Optional[str] = None
    measurement_basis: Optional[str] = None
    source_url: str = Field(..., min_length=8)


# --- Endpoints ---
@app.get("/api/health")
def health_check() -> Dict[str, Any]:
    with get_conn() as conn:
        total_records = conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
        unique_entities = conn.execute(
            "SELECT COUNT(*) FROM entities WHERE parent_entity_id IS NULL"
        ).fetchone()[0]
        prov_count = conn.execute("SELECT COUNT(*) FROM measurement_provenance").fetchone()[0]
        concerns_count = conn.execute("SELECT COUNT(*) FROM community_concerns").fetchone()[0]
        verified_sites = conn.execute(
            "SELECT COUNT(*) FROM entities WHERE nearest_dc_eligible = 1"
        ).fetchone()[0]
        env_obs_count = conn.execute("SELECT COUNT(*) FROM environmental_observations_v4").fetchone()[0]
        env_by_type = dict(
            conn.execute(
                "SELECT COALESCE(observation_type, 'Unclassified'), COUNT(*) FROM environmental_observations_v4 GROUP BY COALESCE(observation_type, 'Unclassified')"
            ).fetchall()
        )
        spatial_matches = conn.execute("SELECT COUNT(*) FROM facility_environmental_matches").fetchone()[0]
        reg_ctx = (
            conn.execute("SELECT COUNT(*) FROM regional_water_context").fetchone()[0]
            if _table_exists(conn, "regional_water_context")
            else 0
        )
        gw_ts = (
            conn.execute("SELECT COUNT(*) FROM groundwater_timeseries").fetchone()[0]
            if _table_exists(conn, "groundwater_timeseries")
            else 0
        )
    gemini_configured = bool(os.getenv("GEMINI_API_KEY", "").strip())
    return {
        "status": "ok",
        "engine_version": "calculation_engine_v4.py (Frozen Baseline)",
        "total_entity_records": total_records,
        "unique_physical_or_regional_entities": unique_entities,
        "verified_nearest_dc_eligible_records": verified_sites,
        "measurement_provenance_rows": prov_count,
        "documented_us_concerns": concerns_count,
        "environmental_records_total": env_obs_count,
        "environmental_records_by_type": env_by_type,
        "live_environmental_observations": env_obs_count,
        "facility_environmental_matches": spatial_matches,
        "regional_water_context_rows": reg_ctx,
        "groundwater_timeseries_rows": gw_ts,
        "chatbot_mode": "live_gemini_api" if gemini_configured else "deterministic_sqlite_fallback",
    }


@app.get("/api/entities")
def list_entities(
    country: Optional[str] = None,
    city: Optional[str] = None,
    entity_scope: Optional[str] = None,
    nearest_dc_eligible: Optional[bool] = None,
    top_level_only: bool = Query(False),
) -> Dict[str, Any]:
    clauses = []
    params: List[Any] = []
    if country:
        clauses.append("LOWER(country) = LOWER(?)")
        params.append(country)
    if city:
        clauses.append("LOWER(city) = LOWER(?)")
        params.append(city)
    if entity_scope:
        clauses.append("entity_scope = ?")
        params.append(entity_scope)
    if nearest_dc_eligible is not None:
        clauses.append("nearest_dc_eligible = ?")
        params.append(1 if nearest_dc_eligible else 0)
    if top_level_only:
        clauses.append("parent_entity_id IS NULL")

    sql = "SELECT * FROM entities"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY record_id"

    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    return {"count": len(rows), "top_level_only": top_level_only, "entities": rows}


def _fetch_env_matches(conn: sqlite3.Connection, record_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT m.category, m.observation_type, m.distance_km,
               m.spatial_eligibility_status, m.distance_warning, m.recency_status, m.aquifer_or_basin_note,
               o.source_system, o.station_id, o.station_name,
               o.parameter, o.parameter_code, o.value, o.unit, o.observed_at,
               o.observation_period, o.retrieval_date, o.spatial_resolution, o.measurement_basis, o.source_url
        FROM facility_environmental_matches m
        JOIN environmental_observations_v4 o ON o.id = m.observation_id
        WHERE m.record_id = ?
        ORDER BY m.category, m.observation_type, m.distance_km
        """,
        (record_id,),
    ).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/entities/{record_id}")
def get_entity_detail(record_id: str) -> Dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM entities WHERE record_id = ?", (record_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Entity '{record_id}' not found.")
        entity = dict(row)
        prov = [
            dict(p)
            for p in conn.execute(
                "SELECT * FROM measurement_provenance WHERE record_id = ? ORDER BY id",
                (record_id,),
            ).fetchall()
        ]
        children = [
            dict(c)
            for c in conn.execute(
                "SELECT record_id, facility_name, entity_scope, operational_quarterly_pue, operational_ttm_pue "
                "FROM entities WHERE parent_entity_id = ? ORDER BY record_id",
                (record_id,),
            ).fetchall()
        ]
        parent = None
        if entity.get("parent_entity_id"):
            prow = conn.execute(
                "SELECT record_id, facility_name, entity_scope, annual_water_withdrawal_mgal, "
                "annual_water_consumption_mgal, annual_water_discharge_mgal "
                "FROM entities WHERE record_id = ?",
                (entity["parent_entity_id"],),
            ).fetchone()
            if prow:
                parent = dict(prow)
        concerns = [
            dict(c)
            for c in conn.execute(
                "SELECT * FROM community_concerns WHERE entity_id = ? OR entity_id = ?",
                (record_id, entity.get("parent_entity_id") or ""),
            ).fetchall()
        ]
        env_matches = _fetch_env_matches(conn, record_id)
        wri_aqueduct = _fetch_wri_indicator(conn, record_id)
    return {
        "entity": entity,
        "parent_campus": parent,
        "child_facilities": children,
        "wri_aqueduct": wri_aqueduct,
        "measurement_provenance": prov,
        "environmental_matches": env_matches,
        "community_concerns": concerns,
    }


@app.get("/api/regional-water-context")
def get_regional_water_context(country: str = Query("Singapore")) -> Dict[str, Any]:
    """
    Official regional/national water-resource context (e.g., Singapore PUB Four National Taps
    and SingStat/PUB 2015–2025 annual water sales). Strictly isolated from facility metrics.
    """
    with get_conn() as conn:
        if not _table_exists(conn, "regional_water_context"):
            return {
                "country": country,
                "count": 0,
                "four_national_taps": [],
                "annual_sales": [],
                "non_attribution_note": "Run scripts/phase6_integrate_regional_gis.py to populate regional water context.",
            }
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM regional_water_context WHERE LOWER(country) = LOWER(?) ORDER BY category, series_name, reporting_year",
                (country,),
            ).fetchall()
        ]
    taps = [r for r in rows if r["category"] == "Four National Taps Supply Architecture"]
    sales = [r for r in rows if r["category"] == "Water Sales & Demand (Annual)"]
    return {
        "country": country,
        "count": len(rows),
        "scope": "National-Level System Context (NOT Facility-Specific)",
        "non_attribution_note": "National water supply and demand statistics provide macro system context only — DO NOT assign national figures to individual data centers.",
        "four_national_taps": taps,
        "annual_sales": sales,
    }


@app.get("/api/groundwater-timeseries/{record_id}")
def get_groundwater_timeseries(
    record_id: str,
    max_distance_km: float = Query(50.0, ge=1.0, le=150.0),
) -> Dict[str, Any]:
    """
    Returns nearest groundwater monitoring well time series within the spatial screening
    threshold plus OLS trend slope (when >=3 dated observations exist) and non-causal caution.
    """
    with get_conn() as conn:
        ent = conn.execute("SELECT * FROM entities WHERE record_id = ?", (record_id,)).fetchone()
        if not ent:
            raise HTTPException(status_code=404, detail=f"Entity '{record_id}' not found.")
        entity = dict(ent)
        if not _table_exists(conn, "groundwater_timeseries"):
            return {
                "record_id": record_id,
                "country": entity["country"],
                "wells": [],
                "status_note": "Run scripts/phase6_integrate_regional_gis.py to initialize groundwater_timeseries.",
                "scientific_caution": "Groundwater depth trends provide regional hydrological context only and do NOT prove data-center-caused groundwater depletion.",
            }
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM groundwater_timeseries WHERE LOWER(country) = LOWER(?) ORDER BY well_id, observed_date",
                (entity["country"],),
            ).fetchall()
        ]

    by_well: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        dist = round(_haversine_km(entity["latitude"], entity["longitude"], r["latitude"], r["longitude"]), 2)
        if dist > max_distance_km:
            continue
        wid = r["well_id"]
        if wid not in by_well:
            by_well[wid] = {
                "well_id": wid,
                "well_name": r["well_name"],
                "source_system": r["source_system"],
                "state_region": r["state_region"],
                "district": r["district"],
                "latitude": r["latitude"],
                "longitude": r["longitude"],
                "distance_km": dist,
                "unit": r["unit"],
                "aquifer_context": r["aquifer_context"],
                "source_url": r["source_url"],
                "distance_warning": (
                    f"DISTANT WELL WARNING: {dist} km away (>25 km screening threshold); aquifer continuity not established."
                    if dist > 25.0
                    else None
                ),
                "observations": [],
            }
        by_well[wid]["observations"].append({"date": r["observed_date"], "depth": r["depth_value"]})

    wells_out = []
    for w in sorted(by_well.values(), key=lambda x: x["distance_km"])[:5]:
        pts = [(o["date"], o["depth"]) for o in w["observations"]]
        vals = [o["depth"] for o in w["observations"]]
        w["observation_count"] = len(pts)
        w["min_depth"] = round(min(vals), 3)
        w["max_depth"] = round(max(vals), 3)
        w["ols_slope_per_year"] = _compute_ols_slope_per_year(pts)
        wells_out.append(w)

    status_note = None
    if not wells_out:
        c_low = (entity["country"] or "").lower()
        if c_low == "india":
            status_note = (
                "No CGWB / India-WRIS well CSVs imported yet for this Indian site. "
                "Download official CGWB well data from indiawris.gov.in and run: "
                "python scripts/import_phase6_manual_portals.py --cgwb-csv <file.csv>"
            )
        elif c_low == "singapore":
            status_note = "Singapore relies on the Four National Taps (catchment, imported, NEWater, desalination) rather than local groundwater aquifers."
        else:
            status_note = f"No groundwater observation wells found within {max_distance_km} km screening radius."

    return {
        "record_id": record_id,
        "facility_name": entity["facility_name"],
        "country": entity["country"],
        "screening_radius_km": max_distance_km,
        "wells": wells_out,
        "status_note": status_note,
        "scientific_caution": "Historical groundwater trends provide regional hydrological context only and do NOT prove data-center-caused groundwater depletion.",
    }


def _read_csv_rows(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@app.get("/api/cgwb/summary")
def get_cgwb_summary() -> Dict[str, Any]:
    """Return Phase 7/8 CGWB extraction, coverage, validation, and trend summary."""
    with get_conn() as conn:
        in_sqlite = _table_exists(conn, "groundwater_observations_cgwb")
        if in_sqlite:
            sqlite_count = conn.execute("SELECT COUNT(*) FROM groundwater_observations_cgwb").fetchone()[0]
            study_win_count = conn.execute(
                "SELECT COUNT(*) FROM groundwater_observations_cgwb WHERE observation_year BETWEEN 2016 AND 2025"
            ).fetchone()[0]
            hyd_rr_count = conn.execute(
                "SELECT COUNT(*) FROM groundwater_observations_cgwb WHERE canonical_district IN ('Hyderabad', 'Ranga Reddy')"
            ).fetchone()[0]
            cand_count = conn.execute(
                "SELECT COUNT(DISTINCT candidate_location_id) FROM groundwater_observations_cgwb WHERE candidate_location_id IS NOT NULL"
            ).fetchone()[0]
        else:
            sqlite_count = 0
            obs_rows = _read_csv_rows(CGWB_PROCESSED_DIR / "cgwb_groundwater_observations.csv")
            cand_rows = _read_csv_rows(CGWB_PROCESSED_DIR / "cgwb_monitoring_location_candidates.csv")
            study_win_count = sum(1 for r in obs_rows if r.get("observation_year", "").isdigit() and 2016 <= int(r["observation_year"]) <= 2025)
            hyd_rr_count = sum(1 for r in obs_rows if r.get("canonical_district") in ("Hyderabad", "Ranga Reddy"))
            cand_count = len(cand_rows)
            sqlite_obs_total = len(obs_rows)

    trend_rows = _read_csv_rows(CGWB_PROCESSED_DIR / "cgwb_groundwater_trends.csv")
    spatial_rows = _read_csv_rows(CGWB_PROCESSED_DIR / "cgwb_datacenter_spatial_matches.csv")

    trend_counts: Dict[str, int] = {}
    for t in trend_rows:
        tc = t.get("trend_classification") or "Unknown"
        trend_counts[tc] = trend_counts.get(tc, 0) + 1

    return {
        "storage_source": "sqlite:groundwater_observations_cgwb" if in_sqlite else "processed_csv_staging",
        "sqlite_table_exists": in_sqlite,
        "sqlite_rows": sqlite_count,
        "total_observations": sqlite_count if in_sqlite else sqlite_obs_total,
        "study_window_2016_2025": study_win_count,
        "hyderabad_rangareddy_all": hyd_rr_count,
        "candidate_locations": cand_count,
        "sufficient_trend_series": sum(1 for t in trend_rows if str(t.get("meets_min_data_rule")).lower() == "true"),
        "trend_classifications": trend_counts,
        "verified_dc_spatial_matches": len(spatial_rows),
        "local_screening_matches_15km": sum(1 for s in spatial_rows if str(s.get("is_distant_flag")).lower() == "false"),
        "source_coverage_note": "Pre-monsoon & January cover through 2025; August & November/Post-monsoon compilations end in 2023.",
        "scientific_caution": "CGWB regional well levels (m bgl) describe local hydrogeological context only and do NOT prove data-center-caused groundwater depletion.",
    }


@app.get("/api/cgwb/trends")
def get_cgwb_trends(
    district: Optional[str] = None,
    season: Optional[str] = None,
    classification: Optional[str] = None,
    sufficient_only: bool = False,
    limit: int = Query(200, ge=1, le=1200),
) -> Dict[str, Any]:
    """Return location-season OLS and Theil-Sen groundwater depth trends (backed by SQLite when imported)."""
    with get_conn() as conn:
        in_sqlite = _table_exists(conn, "groundwater_observations_cgwb")
        sqlite_obs_by_loc_season: Dict[Tuple[str, str], int] = {}
        if in_sqlite:
            for r in conn.execute(
                "SELECT candidate_location_id, season, COUNT(*) AS cnt FROM groundwater_observations_cgwb "
                "WHERE observation_year BETWEEN 2016 AND 2025 GROUP BY candidate_location_id, season"
            ).fetchall():
                sqlite_obs_by_loc_season[(r["candidate_location_id"], r["season"])] = r["cnt"]

    rows = _read_csv_rows(CGWB_PROCESSED_DIR / "cgwb_groundwater_trends.csv")
    filtered = []
    for r in rows:
        if district and (r.get("canonical_district") or "").lower() != district.lower():
            continue
        if season and (r.get("season") or "").lower() != season.lower():
            continue
        if classification and (r.get("trend_classification") or "").lower() != classification.lower():
            continue
        if sufficient_only and str(r.get("meets_min_data_rule")).lower() != "true":
            continue
        item = dict(r)
        if in_sqlite:
            item["sqlite_observation_count_2016_2025"] = sqlite_obs_by_loc_season.get(
                (r.get("candidate_location_id", ""), r.get("season", "")), 0
            )
        filtered.append(item)
    return {
        "storage_source": "sqlite:groundwater_observations_cgwb" if in_sqlite else "processed_csv_staging",
        "count": len(filtered[:limit]),
        "total_matching": len(filtered),
        "trend_scope": "Candidate monitoring-location trend (not a confirmed permanent well)",
        "well_identifier_status": "Missing in CGWB PDF compilation (candidate location ID only; manual confirmation required)",
        "trends": filtered[:limit],
        "non_causal_note": "Higher m bgl = deeper water level below ground. Candidate monitoring-location trends do not establish aquifer connectivity or data-center causation.",
    }


@app.get("/api/cgwb/spatial-matches/{record_id}")
def get_cgwb_spatial_matches(
    record_id: str,
    max_distance_km: float = Query(50.0, ge=1.0, le=150.0),
    limit: int = Query(15, ge=1, le=100),
) -> Dict[str, Any]:
    """
    Return nearby CGWB candidate monitoring locations and historical seasonal time series
    strictly for verified physical Indian facilities (nearest_dc_eligible = 1).
    """
    with get_conn() as conn:
        ent = conn.execute("SELECT * FROM entities WHERE record_id = ?", (record_id,)).fetchone()
        if not ent:
            raise HTTPException(status_code=404, detail=f"Entity '{record_id}' not found.")
        entity = dict(ent)
        in_sqlite = _table_exists(conn, "groundwater_observations_cgwb")

    if not entity.get("nearest_dc_eligible"):
        return {
            "record_id": record_id,
            "facility_name": entity["facility_name"],
            "country": entity["country"],
            "eligible": False,
            "matches": [],
            "status_note": (
                f"Facility proximity matching excluded: '{entity['facility_name']}' uses '{entity['coordinate_classification']}' "
                "approximate coordinates, not a verified physical building/campus."
            ),
            "scientific_caution": "Proximity screening requires verified facility coordinates and does NOT establish aquifer connectivity or causation.",
        }

    if (entity.get("country") or "").lower() != "india":
        return {
            "record_id": record_id,
            "facility_name": entity["facility_name"],
            "country": entity["country"],
            "eligible": True,
            "matches": [],
            "status_note": "CGWB regional groundwater compilations cover Indian study districts only.",
            "scientific_caution": "CGWB observations provide Indian regional hydrological context only.",
        }

    spatial_rows = [
        r for r in _read_csv_rows(CGWB_PROCESSED_DIR / "cgwb_datacenter_spatial_matches.csv")
        if r.get("record_id") == record_id and float(r.get("distance_km") or 9999) <= max_distance_km
    ][:limit]

    cids = {r["candidate_location_id"] for r in spatial_rows}
    series_by_cid: Dict[str, List[Dict[str, Any]]] = {cid: [] for cid in cids}
    if cids:
        if in_sqlite:
            placeholders = ",".join("?" for _ in cids)
            with get_conn() as conn:
                q_rows = conn.execute(
                    f"SELECT candidate_location_id, observation_date, season, depth_to_water_m_bgl, "
                    f"original_source_file, flag_zero_reading, flag_exact_duplicate "
                    f"FROM groundwater_observations_cgwb "
                    f"WHERE candidate_location_id IN ({placeholders}) ORDER BY observation_date",
                    tuple(cids),
                ).fetchall()
                for qr in q_rows:
                    series_by_cid[qr["candidate_location_id"]].append({
                        "date": qr["observation_date"],
                        "season": qr["season"],
                        "depth_m_bgl": qr["depth_to_water_m_bgl"],
                        "source_file": qr["original_source_file"],
                        "zero_flagged": bool(qr["flag_zero_reading"]),
                    })
        else:
            for r in _read_csv_rows(CGWB_PROCESSED_DIR / "cgwb_groundwater_observations.csv"):
                cid = r.get("candidate_location_id")
                if cid in series_by_cid and r.get("depth_to_water_m_bgl"):
                    series_by_cid[cid].append({
                        "date": r["observation_date"],
                        "season": r["season"],
                        "depth_m_bgl": float(r["depth_to_water_m_bgl"]),
                        "source_file": r["original_source_file"],
                        "zero_flagged": str(r.get("flag_zero_reading")).lower() == "true",
                    })
            for cid in series_by_cid:
                series_by_cid[cid].sort(key=lambda x: x["date"])

    trends_by_cid: Dict[str, List[Dict[str, Any]]] = {cid: [] for cid in cids}
    if cids:
        for tr in _read_csv_rows(CGWB_PROCESSED_DIR / "cgwb_groundwater_trends.csv"):
            cid = tr.get("candidate_location_id")
            if cid in trends_by_cid:
                trends_by_cid[cid].append({
                    "season": tr["season"],
                    "observation_count": int(tr["observation_count"]),
                    "unique_years_count": int(tr["unique_years_count"]),
                    "ols_slope_m_per_yr": float(tr["ols_slope_m_per_yr"]) if tr.get("ols_slope_m_per_yr") else None,
                    "theil_sen_slope_m_per_yr": float(tr["theil_sen_slope_m_per_yr"]) if tr.get("theil_sen_slope_m_per_yr") else None,
                    "r_squared": float(tr["r_squared"]) if tr.get("r_squared") else None,
                    "ols_p_value": float(tr["ols_p_value"]) if tr.get("ols_p_value") else None,
                    "trend_classification": tr["trend_classification"],
                })

    enriched = []
    for r in spatial_rows:
        cid = r["candidate_location_id"]
        obs_list = series_by_cid.get(cid, [])
        latest_src = obs_list[-1]["source_file"] if obs_list else None
        enriched.append({
            "candidate_location_id": cid,
            "well_state": r["well_state"],
            "well_district": r["well_district"],
            "well_block": r["well_block"],
            "well_village": r["well_village"],
            "well_latitude": float(r["well_latitude"]),
            "well_longitude": float(r["well_longitude"]),
            "distance_km": float(r["distance_km"]),
            "screening_band": r["screening_band"],
            "is_distant_flag": str(r["is_distant_flag"]).lower() == "true",
            "latest_observation_date": r["latest_observation_date"],
            "latest_season": r["latest_season"],
            "latest_depth_m_bgl": float(r["latest_depth_m_bgl"]) if r.get("latest_depth_m_bgl") else None,
            "latest_source_file": latest_src,
            "location_matching_confidence": r["location_matching_confidence"],
            "well_identifier_status": "Missing permanent well ID in CGWB PDF (candidate location only)",
            "requires_manual_confirmation": True,
            "trend_scope": "Candidate monitoring-location trend (not a confirmed permanent well)",
            "trends_by_season": trends_by_cid.get(cid, []),
            "observations": obs_list,
        })

    return {
        "record_id": record_id,
        "facility_name": entity["facility_name"],
        "country": entity["country"],
        "eligible": True,
        "storage_source": "sqlite:groundwater_observations_cgwb" if in_sqlite else "processed_csv_staging",
        "screening_radius_km": max_distance_km,
        "local_screening_threshold_km": 15.0,
        "match_count": len(enriched),
        "matches": enriched,
        "scientific_caution": "15 km is a preliminary screening threshold only. Geographic proximity and groundwater trends do NOT establish aquifer connectivity or prove data-center-caused depletion.",
    }


@app.get("/api/compare/pair")
def compare_two_facilities(
    left_id: str = Query(..., description="First selectable entity record_id"),
    right_id: str = Query(..., description="Second selectable entity record_id"),
) -> Dict[str, Any]:
    if left_id == right_id:
        raise HTTPException(status_code=400, detail="Select two distinct entities to compare.")

    with get_conn() as conn:
        l_row = conn.execute("SELECT * FROM entities WHERE record_id = ?", (left_id,)).fetchone()
        r_row = conn.execute("SELECT * FROM entities WHERE record_id = ?", (right_id,)).fetchone()
        if not l_row or not r_row:
            raise HTTPException(status_code=404, detail="One or both selected entity IDs were not found.")
        left = dict(l_row)
        right = dict(r_row)
        l_env = _fetch_env_matches(conn, left_id)
        r_env = _fetch_env_matches(conn, right_id)
        l_wri = _fetch_wri_indicator(conn, left_id)
        r_wri = _fetch_wri_indicator(conn, right_id)
        l_prov = [
            dict(p)
            for p in conn.execute(
                "SELECT parameter, value_display, unit, quality_class, reporting_year, "
                "accounting_boundary, assumptions, limitations, source_url "
                "FROM measurement_provenance WHERE record_id = ?",
                (left_id,),
            ).fetchall()
        ]
        r_prov = [
            dict(p)
            for p in conn.execute(
                "SELECT parameter, value_display, unit, quality_class, reporting_year, "
                "accounting_boundary, assumptions, limitations, source_url "
                "FROM measurement_provenance WHERE record_id = ?",
                (right_id,),
            ).fetchall()
        ]

    def find_prov(prov_list: List[Dict[str, Any]], params: Tuple[str, ...]) -> Optional[Dict[str, Any]]:
        for pname in params:
            for p in prov_list:
                if p["parameter"] == pname:
                    return p
        return None

    def find_env(matches: List[Dict[str, Any]], cat: str, obs_type: Optional[str] = None, param: Optional[str] = None) -> Optional[Dict[str, Any]]:
        hits = [
            m for m in matches
            if m["category"] == cat
            and (obs_type is None or m["observation_type"] == obs_type)
            and (param is None or m["parameter"] == param)
        ]
        return hits[0] if hits else None

    def fmt_env(matches: List[Dict[str, Any]], cat: str, obs_type: Optional[str] = None, param: Optional[str] = None) -> Tuple[str, Optional[str], Optional[str]]:
        m = find_env(matches, cat, obs_type, param)
        if not m:
            return (
                "Unavailable locally (no eligible station within parameter screening threshold or non-site centroid)",
                None,
                None,
            )
        warn = f" | WARNING: {m['distance_warning']}" if m.get("distance_warning") else ""
        if m["observation_type"] == "Long-term climatology":
            txt = f"{m['value']} {m['unit']} [{m['observation_type']}, {m['observation_period']}, {m['spatial_resolution']}] (NOT a physical on-site gauge)"
            return (txt, m.get("source_url"), m.get("observation_period"))
        if m["observation_type"] == "Modelled environmental indicator":
            txt = f"{m['station_name']} | Score {m['value']} ({m['observation_period']}, {m['spatial_resolution']})"
            return (txt, m.get("source_url"), m.get("observation_period"))
        txt = f"{m['value']} {m['unit']} [{m['observation_type']}, {m['distance_km']} km, {m['observed_at']}, {m['recency_status']}]{warn}"
        return (txt, m.get("source_url"), m.get("observation_period"))

    def fmt_wri(wri: Optional[Dict[str, Any]]) -> Tuple[str, Optional[str], Optional[str]]:
        if not wri:
            return (
                "Unavailable (approximate city/region centroid — WRI basin extraction applies to verified facility/campus sites only)",
                None,
                None,
            )
        base = (
            f"Water Stress: {wri['bws_score_display']} | Category: {wri['bws_label']} "
            f"[{wri['observation_type']}; Source: {wri['official_source']}; Baseline: {wri['observation_period']}]"
        )
        if wri.get("singapore_limitation_note"):
            base += " | Note: pfaf_id=444055 aggregates Singapore with southern Johor, Malaysia."
        return (base, wri.get("source_url"), wri.get("observation_period"))

    def fmt_groundwater(matches: List[Dict[str, Any]], entity: Dict[str, Any]) -> Tuple[str, Optional[str], Optional[str]]:
        m = find_env(matches, "Groundwater", "Historical observation")
        if m:
            warn = f" | WARNING: {m['distance_warning']}" if m.get("distance_warning") else ""
            txt = f"{m['value']} {m['unit']} [{m['observation_type']}, {m['distance_km']} km, {m['observed_at']}, {m['recency_status']}]{warn}"
            return (txt, m.get("source_url"), m.get("observation_period"))
        country = (entity.get("country") or "").strip().lower()
        if country == "india":
            return (
                "Regional groundwater dataset (CGWB / India-WRIS) has not yet been integrated in this build — local groundwater depth is pending manual CSV import.",
                None,
                "Pending manual import (CGWB / India-WRIS)",
            )
        if country == "singapore":
            return (
                "Regional groundwater / hydrological dataset (PUB Singapore) has not yet been integrated as local aquifers — Singapore relies on Four National Taps (see PUB National Context).",
                "https://www.mse.gov.sg/policies/water/",
                "National PUB Context Available",
            )
        return (
            "Unavailable locally (no eligible USGS groundwater station within 50 km screening threshold or non-site centroid)",
            None,
            None,
        )

    def fmt_pue(e: Dict[str, Any], prov_list: List[Dict[str, Any]]) -> Tuple[str, str, Optional[float], Optional[str], Optional[str]]:
        if e["operational_ttm_pue"] is not None:
            p = find_prov(prov_list, ("Operational_TTM_PUE",))
            return (
                f"{e['operational_ttm_pue']} (Operational TTM, Q2 2026)",
                "Operational_TTM_PUE",
                float(e["operational_ttm_pue"]),
                p["source_url"] if p else e["original_source_url"],
                p["reporting_year"] if p else "Q2 2026 (TTM)",
            )
        if e["operational_quarterly_pue"] is not None:
            p = find_prov(prov_list, ("Operational_Quarterly_PUE",))
            return (
                f"{e['operational_quarterly_pue']} (Operational Qtr Only, Q2 2026)",
                "Operational_Quarterly_PUE",
                float(e["operational_quarterly_pue"]),
                p["source_url"] if p else e["original_source_url"],
                p["reporting_year"] if p else "Q2 2026 (Quarterly)",
            )
        if e["design_pue"] is not None:
            p = find_prov(prov_list, ("Design_PUE",))
            is_corp_target = (
                "corporate" in (e.get("pue_category") or "").lower()
                or "operator design target" in ((p or {}).get("accounting_boundary") or "").lower()
            )
            if is_corp_target:
                label = (
                    f"{e['design_pue']} (Operator-Wide Corporate Design Target — NOT an independently verified "
                    f"facility-specific specification or metered PUE)"
                )
            else:
                label = f"{e['design_pue']} (Operator Design Spec — Non-Metered)"
            return (
                label,
                "Design_PUE",
                float(e["design_pue"]),
                p["source_url"] if p else e["original_source_url"],
                p["reporting_year"] if p else e["reporting_period"],
            )
        return ("Unavailable — Not publicly disclosed.", "Unavailable", None, None, None)

    def fmt_wue(e: Dict[str, Any], prov_list: List[Dict[str, Any]]) -> Tuple[str, str, Optional[str], Optional[str]]:
        if e["site_wue_l_per_kwh"] is not None:
            return (f"{e['site_wue_l_per_kwh']} L/kWh (Site WUE)", "Site_WUE", e["original_source_url"], e["reporting_period"])
        if e["regional_wue_l_per_kwh"] is not None:
            p = find_prov(prov_list, ("Regional_WUE",))
            return (
                f"{e['regional_wue_l_per_kwh']} L/kWh (Regional Proxy — Cloud Region; NOT site-specific)",
                "Regional_WUE",
                p["source_url"] if p else e["original_source_url"],
                p["reporting_year"] if p else e["reporting_period"],
            )
        if e["fleet_wue_l_per_kwh"] is not None:
            p = find_prov(prov_list, ("Fleet_WUE",))
            return (
                f"{e['fleet_wue_l_per_kwh']} L/kWh (Fleet Proxy — Global Portfolio; NOT site-specific)",
                "Fleet_WUE",
                p["source_url"] if p else e["original_source_url"],
                p["reporting_year"] if p else e["reporting_period"],
            )
        return ("Unavailable — Not publicly disclosed.", "Unavailable", None, None)

    def fmt_cooling_or_water_source(val: Optional[str], e: Dict[str, Any]) -> Tuple[str, Optional[str], Optional[str]]:
        if not val:
            return ("Unavailable — Not publicly disclosed.", None, None)
        note = ""
        if "undisclosed" in val.lower():
            note = " (Specific municipal/tanker share not publicly disclosed; based on operator/regional disclosure)"
        return (f"{val}{note}", e.get("original_source_url"), e.get("reporting_period"))

    l_pue_str, l_pue_type, l_pue_val, l_pue_url, l_pue_yr = fmt_pue(left, l_prov)
    r_pue_str, r_pue_type, r_pue_val, r_pue_url, r_pue_yr = fmt_pue(right, r_prov)
    l_wue_str, l_wue_type, l_wue_url, l_wue_yr = fmt_wue(left, l_prov)
    r_wue_str, r_wue_type, r_wue_url, r_wue_yr = fmt_wue(right, r_prov)

    l_ef_prov = find_prov(l_prov, ("Grid_Carbon_EF",))
    r_ef_prov = find_prov(r_prov, ("Grid_Carbon_EF",))
    l_ef_yr = (l_ef_prov or {}).get("reporting_year") or "Undisclosed vintage"
    r_ef_yr = (r_ef_prov or {}).get("reporting_year") or "Undisclosed vintage"
    l_ef_url = (l_ef_prov or {}).get("source_url")
    r_ef_url = (r_ef_prov or {}).get("source_url")

    l_wat_prov = find_prov(l_prov, ("Annual_Water_Consumption",))
    r_wat_prov = find_prov(r_prov, ("Annual_Water_Consumption",))
    l_cap_prov = find_prov(l_prov, ("IT_Power_Capacity_Rated",))
    r_cap_prov = find_prov(r_prov, ("IT_Power_Capacity_Rated",))
    l_coord_prov = find_prov(l_prov, ("Latitude_Longitude",))
    r_coord_prov = find_prov(r_prov, ("Latitude_Longitude",))

    comparable_findings: List[str] = []
    incompatible_or_unavailable: List[str] = []

    if l_pue_type == r_pue_type == "Operational_TTM_PUE" and l_pue_val is not None and r_pue_val is not None:
        if l_pue_val > r_pue_val:
            comparable_findings.append(
                f"Energy Overhead (Operational TTM PUE, Q2 2026): {left['facility_name']} ({l_pue_val}) has higher power overhead than {right['facility_name']} ({r_pue_val}) by {round(l_pue_val - r_pue_val, 3)}."
            )
        elif r_pue_val > l_pue_val:
            comparable_findings.append(
                f"Energy Overhead (Operational TTM PUE, Q2 2026): {right['facility_name']} ({r_pue_val}) has higher power overhead than {left['facility_name']} ({l_pue_val}) by {round(r_pue_val - l_pue_val, 3)}."
            )
        else:
            comparable_findings.append(
                f"Energy Overhead (Operational TTM PUE, Q2 2026): Both entities report identical TTM PUE ({l_pue_val})."
            )
    else:
        incompatible_or_unavailable.append(f"PUE: Not directly comparable ({l_pue_type} vs. {r_pue_type}).")

    l_wat = left["annual_water_consumption_mgal"]
    r_wat = right["annual_water_consumption_mgal"]
    l_cy25 = "CY 2025" in (left["reporting_period"] or "")
    r_cy25 = "CY 2025" in (right["reporting_period"] or "")
    if l_wat is not None and r_wat is not None and l_cy25 and r_cy25:
        higher, lower = (left, right) if l_wat > r_wat else (right, left)
        diff_mgal = abs(l_wat - r_wat)
        comparable_findings.append(
            f"Direct Water Consumption (CY 2025): {higher['facility_name']} ({max(l_wat, r_wat):,.1f}M gal) consumed {diff_mgal:,.1f}M US gal more than {lower['facility_name']} ({min(l_wat, r_wat):,.1f}M gal)."
        )
    else:
        incompatible_or_unavailable.append(
            f"Direct Water Consumption: Unavailable or period/boundary mismatch ({left['record_id']}: {l_wat if l_wat is not None else 'Unavailable'} [{left['reporting_period']}]; {right['record_id']}: {r_wat if r_wat is not None else 'Unavailable'} [{right['reporting_period']}])."
        )

    l_ef, r_ef = left["grid_carbon_ef_kg_per_kwh"], right["grid_carbon_ef_kg_per_kwh"]
    vintage_note = (
        f" Reporting-year difference: {left['country']} uses {l_ef_yr} whereas {right['country']} uses {r_ef_yr}."
        if l_ef_yr != r_ef_yr
        else f" Both grid factors use reporting period {l_ef_yr}."
    )
    if l_ef is not None and r_ef is not None:
        if l_ef > r_ef:
            comparable_findings.append(
                f"Location-Based Grid Carbon Intensity: {left['facility_name']} ({l_ef} kgCO2/kWh, {l_ef_yr}) operates on a more carbon-intensive grid than {right['facility_name']} ({r_ef} kgCO2/kWh, {r_ef_yr}).{vintage_note}"
            )
        elif r_ef > l_ef:
            comparable_findings.append(
                f"Location-Based Grid Carbon Intensity: {right['facility_name']} ({r_ef} kgCO2/kWh, {r_ef_yr}) operates on a more carbon-intensive grid than {left['facility_name']} ({l_ef} kgCO2/kWh, {l_ef_yr}).{vintage_note}"
            )
        else:
            comparable_findings.append(
                f"Location-Based Grid Carbon Intensity: Both operate on the same official grid factor ({l_ef} kgCO2/kWh).{vintage_note}"
            )
        if l_ef_yr != r_ef_yr:
            incompatible_or_unavailable.append(
                f"Grid Emission Factor Reporting-Year Difference: {left['record_id']} ({l_ef_yr}) vs. {right['record_id']} ({r_ef_yr}) — compare with vintage awareness."
            )

    incompatible_or_unavailable.append(
        "Annual Metered Electricity & Total Scope 2 Carbon (tCO2/yr): Metered site MWh is undisclosed for both entities; only Grid Carbon EF (kgCO2/kWh) is directly comparable."
    )
    incompatible_or_unavailable.append(f"WUE: Not directly comparable at site level ({l_wue_type} vs. {r_wue_type}).")
    incompatible_or_unavailable.append(
        "Indirect Grid Water Consumption: Regional measured Grid WCF is unavailable; illustrative 1.25 L/kWh scenario assumptions are excluded from factual comparisons."
    )

    l_wri_txt, l_wri_url, l_wri_yr = fmt_wri(l_wri)
    r_wri_txt, r_wri_url, r_wri_yr = fmt_wri(r_wri)
    l_rain_clim_txt, l_rain_clim_url, l_rain_clim_yr = fmt_env(l_env, "Rainfall", "Long-term climatology")
    r_rain_clim_txt, r_rain_clim_url, r_rain_clim_yr = fmt_env(r_env, "Rainfall", "Long-term climatology")
    l_rain_rt_txt, l_rain_rt_url, l_rain_rt_yr = fmt_env(l_env, "Rainfall", "Real-time observation")
    r_rain_rt_txt, r_rain_rt_url, r_rain_rt_yr = fmt_env(r_env, "Rainfall", "Real-time observation")
    l_gw_txt, l_gw_url, l_gw_yr = fmt_groundwater(l_env, left)
    r_gw_txt, r_gw_url, r_gw_yr = fmt_groundwater(r_env, right)
    l_cool_txt, l_cool_url, l_cool_yr = fmt_cooling_or_water_source(left["cooling_technology"], left)
    r_cool_txt, r_cool_url, r_cool_yr = fmt_cooling_or_water_source(right["cooling_technology"], right)
    l_wsrc_txt, l_wsrc_url, l_wsrc_yr = fmt_cooling_or_water_source(left["water_source"], left)
    r_wsrc_txt, r_wsrc_url, r_wsrc_yr = fmt_cooling_or_water_source(right["water_source"], right)

    rows = [
        {"metric": "Entity Scope / Classification", "left": f"{left['entity_scope']} ({left['facility_type']})", "right": f"{right['entity_scope']} ({right['facility_type']})", "left_source_url": left["original_source_url"], "left_reporting_period": left["reporting_period"], "right_source_url": right["original_source_url"], "right_reporting_period": right["reporting_period"], "status": "Context"},
        {"metric": "Coordinate Precision", "left": f"{left['coordinate_classification']} ({left['coordinate_precision']})", "right": f"{right['coordinate_classification']} ({right['coordinate_precision']})", "left_source_url": (l_coord_prov or {}).get("source_url") or left["original_source_url"], "left_reporting_period": (l_coord_prov or {}).get("reporting_year") or left["reporting_period"], "right_source_url": (r_coord_prov or {}).get("source_url") or right["original_source_url"], "right_reporting_period": (r_coord_prov or {}).get("reporting_year") or right["reporting_period"], "status": "Context"},
        {"metric": "Annual Metered Electricity (MWh)", "left": left["annual_electricity_mwh"] or "Unavailable — Not publicly disclosed.", "right": right["annual_electricity_mwh"] or "Unavailable — Not publicly disclosed.", "left_source_url": None, "left_reporting_period": None, "right_source_url": None, "right_reporting_period": None, "status": "Unavailable"},
        {"metric": "Rated IT Power Capacity (MW)", "left": f"{left['it_power_capacity_mw']} MW (Nameplate)" if left["it_power_capacity_mw"] else "Unavailable — Not publicly disclosed.", "right": f"{right['it_power_capacity_mw']} MW (Nameplate)" if right["it_power_capacity_mw"] else "Unavailable — Not publicly disclosed.", "left_source_url": (l_cap_prov or {}).get("source_url") if left["it_power_capacity_mw"] else None, "left_reporting_period": (l_cap_prov or {}).get("reporting_year") if left["it_power_capacity_mw"] else None, "right_source_url": (r_cap_prov or {}).get("source_url") if right["it_power_capacity_mw"] else None, "right_reporting_period": (r_cap_prov or {}).get("reporting_year") if right["it_power_capacity_mw"] else None, "status": "Unavailable / Spec Only"},
        {"metric": "Power Usage Effectiveness (PUE)", "left": l_pue_str, "right": r_pue_str, "left_source_url": l_pue_url, "left_reporting_period": l_pue_yr, "right_source_url": r_pue_url, "right_reporting_period": r_pue_yr, "status": "Comparable" if l_pue_type == r_pue_type == "Operational_TTM_PUE" else "Incompatible / Unavailable"},
        {"metric": "Water Usage Effectiveness (WUE)", "left": l_wue_str, "right": r_wue_str, "left_source_url": l_wue_url, "left_reporting_period": l_wue_yr, "right_source_url": r_wue_url, "right_reporting_period": r_wue_yr, "status": "Incompatible / Proxy"},
        {"metric": "Direct Annual Water Consumption", "left": f"{l_wat:,.1f}M US gal" if l_wat is not None else "Unavailable — Not publicly disclosed.", "right": f"{r_wat:,.1f}M US gal" if r_wat is not None else "Unavailable — Not publicly disclosed.", "left_source_url": (l_wat_prov or {}).get("source_url") if l_wat is not None else None, "left_reporting_period": (l_wat_prov or {}).get("reporting_year") if l_wat is not None else None, "right_source_url": (r_wat_prov or {}).get("source_url") if r_wat is not None else None, "right_reporting_period": (r_wat_prov or {}).get("reporting_year") if r_wat is not None else None, "status": "Comparable" if (l_wat is not None and r_wat is not None and l_cy25 and r_cy25) else "Incompatible / Unavailable"},
        {"metric": "Indirect Grid Water Consumption", "left": "Regional measured WCF unavailable (illustrative only)", "right": "Regional measured WCF unavailable (illustrative only)", "left_source_url": None, "left_reporting_period": None, "right_source_url": None, "right_reporting_period": None, "status": "Unavailable (Scenario Only)"},
        {"metric": "Grid Carbon Intensity (Location-Based)", "left": f"{l_ef} kgCO2/kWh ({l_ef_yr})" if l_ef is not None else "Unavailable", "right": f"{r_ef} kgCO2/kWh ({r_ef_yr})" if r_ef is not None else "Unavailable", "left_source_url": l_ef_url, "left_reporting_period": l_ef_yr if l_ef is not None else None, "right_source_url": r_ef_url, "right_reporting_period": r_ef_yr if r_ef is not None else None, "status": "Comparable (Same Vintage)" if (l_ef is not None and r_ef is not None and l_ef_yr == r_ef_yr) else "Comparable (Vintage Diff)"},
        {"metric": "Cooling Technology", "left": l_cool_txt, "right": r_cool_txt, "left_source_url": l_cool_url, "left_reporting_period": l_cool_yr, "right_source_url": r_cool_url, "right_reporting_period": r_cool_yr, "status": "Context"},
        {"metric": "Water Source & Regional Context", "left": l_wsrc_txt, "right": r_wsrc_txt, "left_source_url": l_wsrc_url, "left_reporting_period": l_wsrc_yr, "right_source_url": r_wsrc_url, "right_reporting_period": r_wsrc_yr, "status": "Context"},
        {"metric": "WRI Aqueduct 4.0 Baseline Water Stress (Modelled)", "left": l_wri_txt, "right": r_wri_txt, "left_source_url": l_wri_url, "left_reporting_period": l_wri_yr, "right_source_url": r_wri_url, "right_reporting_period": r_wri_yr, "status": "Modelled Indicator"},
        {"metric": "Long-Term Rainfall Climatology (NASA POWER 2001–2020, mm/day)", "left": l_rain_clim_txt, "right": r_rain_clim_txt, "left_source_url": l_rain_clim_url, "left_reporting_period": l_rain_clim_yr, "right_source_url": r_rain_clim_url, "right_reporting_period": r_rain_clim_yr, "status": "Gridded Climatology (NOT On-Site)"},
        {"metric": "Real-Time Physical Station Rainfall (NEA 5-min, mm)", "left": l_rain_rt_txt, "right": r_rain_rt_txt, "left_source_url": l_rain_rt_url, "left_reporting_period": l_rain_rt_yr, "right_source_url": r_rain_rt_url, "right_reporting_period": r_rain_rt_yr, "status": "Real-Time Station (Non-Equivalent to Climatology)"},
        {"metric": "Historical Groundwater Observation (USGS 72019, ft)", "left": l_gw_txt, "right": r_gw_txt, "left_source_url": l_gw_url, "left_reporting_period": l_gw_yr, "right_source_url": r_gw_url, "right_reporting_period": r_gw_yr, "status": "Historical Context (Distance-Checked)"},
        {"metric": "Server & Chip Information", "left": "Unavailable — Not publicly disclosed (5,555 racks disclosed for CtrlS Mumbai; server/chip counts undisclosed)" if left["record_id"] == "IN-MH-01" else "Unavailable — Not publicly disclosed.", "right": "Unavailable — Not publicly disclosed (5,555 racks disclosed for CtrlS Mumbai; server/chip counts undisclosed)" if right["record_id"] == "IN-MH-01" else "Unavailable — Not publicly disclosed.", "left_source_url": left["original_source_url"] if left["record_id"] == "IN-MH-01" else None, "left_reporting_period": left["reporting_period"] if left["record_id"] == "IN-MH-01" else None, "right_source_url": right["original_source_url"] if right["record_id"] == "IN-MH-01" else None, "right_reporting_period": right["reporting_period"] if right["record_id"] == "IN-MH-01" else None, "status": "Unavailable"},
        {"metric": "Reporting Period", "left": left["reporting_period"], "right": right["reporting_period"], "left_source_url": None, "left_reporting_period": None, "right_source_url": None, "right_reporting_period": None, "status": "Provenance"},
        {"metric": "Primary Source URL", "left": left["original_source_url"], "right": right["original_source_url"], "left_source_url": None, "left_reporting_period": None, "right_source_url": None, "right_reporting_period": None, "status": "Provenance"},
        {"metric": "Measurement Quality Summary", "left": f"{len(l_prov)} verified provenance entries", "right": f"{len(r_prov)} verified provenance entries", "left_source_url": None, "left_reporting_period": None, "right_source_url": None, "right_reporting_period": None, "status": "Provenance"},
    ]

    return {
        "left": {"record_id": left["record_id"], "facility_name": left["facility_name"], "country": left["country"], "entity_scope": left["entity_scope"]},
        "right": {"record_id": right["record_id"], "facility_name": right["facility_name"], "country": right["country"], "entity_scope": right["entity_scope"]},
        "comparison_rows": rows,
        "comparable_findings": comparable_findings,
        "incompatible_or_unavailable": incompatible_or_unavailable,
        "scientific_caution": "Regional rainfall, groundwater, or water-stress context does NOT prove data-center-caused groundwater depletion.",
    }


@app.get("/api/nearest")
def find_nearest_verified_dc(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    limit: int = Query(5, ge=1, le=20),
    deduplicate_campus: bool = Query(True),
) -> Dict[str, Any]:
    with get_conn() as conn:
        sql = "SELECT * FROM entities WHERE nearest_dc_eligible = 1"
        if deduplicate_campus:
            sql += " AND parent_entity_id IS NULL"
        rows = [dict(r) for r in conn.execute(sql).fetchall()]

    if deduplicate_campus:
        ce.validate_no_parent_child_overlap(rows)

    results = []
    for r in rows:
        dist_km = ce.haversine_distance_km(
            lat, lon, r["latitude"], r["longitude"],
            coord1_class="Exact Facility", coord2_class=r["coordinate_classification"],
            require_verified_site=True,
        )
        results.append({
            "record_id": r["record_id"],
            "facility_name": r["facility_name"],
            "operator": r["operator"],
            "entity_scope": r["entity_scope"],
            "city": r["city"],
            "state_region": r["state_region"],
            "country": r["country"],
            "latitude": r["latitude"],
            "longitude": r["longitude"],
            "coordinate_classification": r["coordinate_classification"],
            "coordinate_precision": r["coordinate_precision"],
            "distance_km": round(dist_km, 2),
        })
    results.sort(key=lambda x: x["distance_km"])
    return {
        "query": {"lat": lat, "lon": lon},
        "policy": "Only 'Exact Facility' and 'Verified Campus' coordinates are eligible; Approximate City and Regional Centroid records are excluded.",
        "nearest": results[:limit],
    }


@app.get("/api/comparisons")
def get_metric_compatible_comparisons() -> Dict[str, Any]:
    with get_conn() as conn:
        grp_a = [
            dict(r)
            for r in conn.execute(
                "SELECT record_id, facility_name, operator, entity_scope, parent_entity_id, country, "
                "operational_quarterly_pue, operational_ttm_pue, reporting_period, original_source_url "
                "FROM entities WHERE operational_ttm_pue IS NOT NULL ORDER BY operational_ttm_pue ASC"
            ).fetchall()
        ]
        ce.validate_no_parent_child_overlap(grp_a)
        ttm_vals = [r["operational_ttm_pue"] for r in grp_a]
        grp_a_mean = round(sum(ttm_vals) / len(ttm_vals), 4) if ttm_vals else None

        grp_b = [
            dict(r)
            for r in conn.execute(
                "SELECT record_id, facility_name, operator, entity_scope, parent_entity_id, country, "
                "annual_water_withdrawal_mgal, annual_water_consumption_mgal, annual_water_discharge_mgal, "
                "reporting_period, original_source_url "
                "FROM entities WHERE annual_water_consumption_mgal IS NOT NULL AND reporting_period LIKE '%CY 2025%' "
                "ORDER BY annual_water_consumption_mgal DESC"
            ).fetchall()
        ]
        ce.validate_no_parent_child_overlap(grp_b)
        for item in grp_b:
            item["consumption_m3"] = round(
                ce.liters_to_cubic_meters(ce.gallons_to_liters(item["annual_water_consumption_mgal"] * 1e6)), 1
            )
        grp_b_total_mgal = round(sum(r["annual_water_consumption_mgal"] for r in grp_b), 2)
        grp_b_total_m3 = round(
            ce.liters_to_cubic_meters(ce.gallons_to_liters(grp_b_total_mgal * 1e6)), 1
        )

        grp_c = [
            dict(r)
            for r in conn.execute(
                "SELECT DISTINCT country, state_region, grid_carbon_ef_kg_per_kwh "
                "FROM entities WHERE grid_carbon_ef_kg_per_kwh IS NOT NULL "
                "ORDER BY grid_carbon_ef_kg_per_kwh DESC"
            ).fetchall()
        ]

        grp_d = [
            dict(r)
            for r in conn.execute(
                "SELECT record_id, facility_name, operator, entity_scope, design_pue, "
                "operational_quarterly_pue, regional_wue_l_per_kwh, fleet_wue_l_per_kwh, "
                "pue_category, wue_boundary_class, reporting_period, original_source_url "
                "FROM entities WHERE record_id IN ('IN-MH-01', 'SG-03', 'US-AZ-01', 'US-AZ-03', 'US-OK-01')"
            ).fetchall()
        ]

    return {
        "policy": "Evidence-availability sample organized into metric-compatible homogeneous groups. Cross-category PUE/WUE averaging and parent-child double counting are programmatically prohibited.",
        "group_a_operational_ttm_pue_q2_2026": {
            "count": len(grp_a),
            "homogeneous_mean_ttm_pue": grp_a_mean,
            "min_ttm_pue": min(ttm_vals) if ttm_vals else None,
            "max_ttm_pue": max(ttm_vals) if ttm_vals else None,
            "items": grp_a,
        },
        "group_b_cy2025_direct_campus_water": {
            "count": len(grp_b),
            "total_consumption_mgal": grp_b_total_mgal,
            "total_consumption_m3": grp_b_total_m3,
            "excluded_note": "Google Pryor (US-OK-01, 815.0M gal) is excluded from CY 2025 sum due to CY 2023 reporting period mismatch.",
            "items": grp_b,
        },
        "group_c_location_based_grid_carbon_ef": {"count": len(grp_c), "items": grp_c},
        "group_d_excluded_proxies_and_design_specs": {"count": len(grp_d), "items": grp_d},
    }


@app.post("/api/simulate")
def run_scenario_simulation(req: SimulationRequest) -> Dict[str, Any]:
    try:
        inputs = ce.FacilityModelInputs(
            rated_it_power_mw=req.rated_it_power_mw,
            load_factor=req.load_factor,
            pue=req.pue,
            wue_site_l_per_kwh=req.wue_site_l_per_kwh,
            grid_wcf_l_per_kwh=req.grid_wcf_l_per_kwh,
            grid_ef_kg_co2_per_kwh=req.grid_ef_kg_co2_per_kwh,
            hours_per_year=req.hours_per_year,
            entity_id=req.entity_id,
            entity_scope=req.entity_scope,
            pue_entity_id=req.pue_entity_id,
            pue_scope=req.pue_scope,
            pue_period=req.pue_period,
            wue_entity_id=req.wue_entity_id,
            wue_scope=req.wue_scope,
            wue_period=req.wue_period,
            water_accounting_boundary=req.water_accounting_boundary,
            wcf_accounting_boundary=req.wcf_accounting_boundary,
            allow_proxy_scenario=req.allow_proxy_scenario,
        )
        default_ranges = {
            "load_factor": (max(0.10, round(req.load_factor - 0.15, 2)), min(1.00, round(req.load_factor + 0.15, 2))),
            "pue": (max(1.02, round(req.pue - 0.10, 2)), round(req.pue + 0.20, 2)),
            "wue_site_l_per_kwh": (max(0.0, round(req.wue_site_l_per_kwh - 0.50, 2)), round(req.wue_site_l_per_kwh + 0.50, 2)),
            "grid_wcf_l_per_kwh": (0.18, 2.00),
        }
        ranges = (
            {k: (v[0], v[1]) for k, v in req.sensitivity_ranges.items()}
            if req.sensitivity_ranges
            else default_ranges
        )
        result = ce.sensitivity_analysis(inputs, ranges)
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "classification": "Illustrative Scenario Modelling (NOT Site-Verified Operational Measurement)",
        "grid_wcf_uncertainty_note": "Thermoelectric consumptive WCF spans 0.00–4.4 L/kWh (Mytton 2021) and 0.18–2.0 L/kWh thermoelectric / 0.67–1,194 L/kWh hydro (Lei et al. 2025).",
        "result": result,
    }


@app.get("/api/concerns")
def list_us_community_concerns() -> Dict[str, Any]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM community_concerns ORDER BY concern_id").fetchall()]
    return {"count": len(rows), "concerns": rows}


@app.get("/api/geojson/{layer}")
def get_geojson_layer(layer: str) -> Dict[str, Any]:
    allowed = {
        "verified_facilities",
        "approximate_regions",
        "us_community_concerns",
        "environmental_observations",
        "wri_aqueduct40_basins",
        "imd_rainfall_grid_points",
        "cgwb_groundwater_observations",
    }
    safe = re.fullmatch(r"[A-Za-z0-9_\-]+", layer) is not None
    if not safe or (layer not in allowed and not layer.startswith(("bhuvan_", "wris_"))):
        raise HTTPException(status_code=404, detail=f"Unknown GeoJSON layer '{layer}'. Allowed: {sorted(allowed)}")
    if layer == "cgwb_groundwater_observations":
        path = CGWB_PROCESSED_DIR / "cgwb_groundwater_observations.geojson"
        if not path.exists():
            raise HTTPException(status_code=404, detail=f"GeoJSON file missing: {path.name}")
        with open(path, "r", encoding="utf-8") as f:
            geo = json.load(f)
        with get_conn() as conn:
            in_sqlite = _table_exists(conn, "groundwater_observations_cgwb")
            if in_sqlite:
                sqlite_obs = conn.execute("SELECT COUNT(*) FROM groundwater_observations_cgwb").fetchone()[0]
                geo.setdefault("metadata", {})["storage_source"] = "sqlite:groundwater_observations_cgwb"
                geo["metadata"]["sqlite_observations"] = sqlite_obs
            else:
                geo.setdefault("metadata", {})["storage_source"] = "processed_csv_staging"
        return geo
    path = GEOJSON_DIR / f"{layer}.geojson"
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"GeoJSON file missing: {path.name}")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


@app.get("/api/environmental")
def list_environmental_observations(
    country: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = Query(150, ge=1, le=500),
) -> Dict[str, Any]:
    clauses, params = [], []
    if country:
        clauses.append("LOWER(country) = LOWER(?)")
        params.append(country)
    if category:
        clauses.append("LOWER(category) = LOWER(?)")
        params.append(category)
    sql = "SELECT * FROM environmental_observations_v4"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        runs = [dict(r) for r in conn.execute("SELECT * FROM ingestion_runs ORDER BY id DESC LIMIT 10").fetchall()]
    return {"count": len(rows), "observations": rows, "recent_ingestion_runs": runs}


@app.post("/api/environmental/refresh-matches")
def refresh_matches_endpoint(
    x_ingest_key: Optional[str] = Header(default=None, alias="X-Ingest-Key"),
) -> Dict[str, Any]:
    """Authenticated on-demand refresh of facility_environmental_matches."""
    _verify_ingest_key(x_ingest_key)
    with get_conn() as conn:
        total = _refresh_spatial_matches_in_conn(conn)
    return {"status": "refreshed", "facility_environmental_matches": total}


@app.post("/api/environmental/ingest")
def ingest_environmental_observations(
    items: List[EnvironmentalObservationIn],
    x_ingest_key: Optional[str] = Header(default=None, alias="X-Ingest-Key"),
) -> Dict[str, Any]:
    """
    Authenticated, schema-validated, idempotent ingestion endpoint for n8n & ETL scripts.
    Automatically classifies observation_type/metadata and refreshes spatial matches on new rows.
    """
    _verify_ingest_key(x_ingest_key)
    if not items:
        raise HTTPException(status_code=400, detail="Payload must contain at least one observation.")

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    now_date = now_iso[:10]
    inserted = 0
    duplicates = 0
    rejected = 0
    refreshed_matches: Optional[int] = None

    with get_conn() as conn:
        cur = conn.cursor()
        for item in items:
            if item.value is None or not math.isfinite(item.value):
                rejected += 1
                continue
            obs_type, obs_period, ret_date, sp_res, basis = _infer_ingest_metadata(item, now_date)
            cur.execute(
                """
                INSERT OR IGNORE INTO environmental_observations_v4 (
                    source_system, category, observation_type, station_id, station_name, country,
                    latitude, longitude, parameter, parameter_code, value, unit,
                    observed_at, observation_period, retrieval_date, spatial_resolution,
                    measurement_basis, source_url, ingested_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    item.source_system, item.category, obs_type, item.station_id, item.station_name,
                    item.country, item.latitude, item.longitude, item.parameter,
                    item.parameter_code, item.value, item.unit, item.observed_at,
                    obs_period, ret_date, sp_res, basis, item.source_url, now_iso,
                ),
            )
            if cur.rowcount == 1:
                inserted += 1
                if item.category == "Groundwater" and _table_exists(conn, "groundwater_timeseries"):
                    cur.execute(
                        """
                        INSERT OR IGNORE INTO groundwater_timeseries (
                            source_system, well_id, well_name, country, state_region, district,
                            latitude, longitude, observed_date, depth_value, unit,
                            aquifer_context, source_url, retrieval_date
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """,
                        (
                            item.source_system, item.station_id, item.station_name, item.country,
                            None, None, item.latitude, item.longitude, str(item.observed_at)[:10],
                            float(item.value), item.unit, basis, item.source_url, ret_date,
                        ),
                    )
            else:
                duplicates += 1
        conn.commit()
        if inserted > 0:
            refreshed_matches = _refresh_spatial_matches_in_conn(conn)

    if inserted == 0 and duplicates == 0 and rejected > 0:
        raise HTTPException(status_code=400, detail="All observations rejected due to null or non-finite values.")

    return {
        "status": "ingested" if rejected == 0 else "partial_success",
        "inserted": inserted,
        "duplicates_ignored": duplicates,
        "rejected_invalid": rejected,
        "spatial_matches_refreshed": refreshed_matches,
    }


@app.post("/api/chat")
def grounded_chat(req: ChatRequest, request: Request) -> Dict[str, Any]:
    if not ENABLE_CHATBOT:
        raise HTTPException(
            status_code=503,
            detail="Chatbot endpoint is disabled via ENABLE_CHATBOT=false.",
        )
    q = (req.message or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="Chat message cannot be blank.")
    if len(q) > CHAT_MAX_MESSAGE_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"Chat message exceeds maximum allowed length of {CHAT_MAX_MESSAGE_LENGTH} characters.",
        )

    client_ip = request.client.host if request.client else "unknown"
    now_mono = time.monotonic()
    hits = _chat_rate_hits[client_ip]
    while hits and now_mono - hits[0] >= 60.0:
        hits.popleft()
    if len(hits) >= CHAT_RATE_LIMIT_PER_MINUTE:
        raise HTTPException(
            status_code=429,
            detail=f"Chat rate limit exceeded ({CHAT_RATE_LIMIT_PER_MINUTE} requests/minute). Please retry shortly.",
        )
    hits.append(now_mono)
    q_low = q.lower()

    with get_conn() as conn:
        entities = [dict(r) for r in conn.execute("SELECT * FROM entities").fetchall()]
        concerns = [dict(r) for r in conn.execute("SELECT * FROM community_concerns").fetchall()]

        matched = []
        if req.entity_id:
            matched = [e for e in entities if e["record_id"] == req.entity_id]
        if not matched:
            stop = {"the", "and", "for", "what", "with", "from", "are", "how", "does", "exact", "count", "water", "pue", "wue", "data", "center", "gpu", "chip", "server", "annual", "consumption"}
            tokens = [t.strip("?!.,()[]") for t in q_low.split() if len(t.strip("?!.,()[]")) >= 3 and t.strip("?!.,()[]") not in stop]
            scored = []
            for e in entities:
                haystack = f"{e['record_id']} {e['facility_name']} {e['operator']} {e['city']} {e['state_region']} {e['country']}".lower()
                score = sum(1 for tok in tokens if tok in haystack)
                if score > 0:
                    scored.append((score, e))
            scored.sort(key=lambda x: x[0], reverse=True)
            matched = [e for _, e in scored]
        matched = matched[:3] if matched else entities[:3]

        prov_context = []
        env_context = []
        for e in matched:
            prows = [
                {k: v for k, v in dict(p).items() if v is not None}
                for p in conn.execute(
                    "SELECT record_id, parameter, value_display, unit, reporting_year, quality_class, source_url "
                    "FROM measurement_provenance WHERE record_id = ? LIMIT 4",
                    (e["record_id"],),
                ).fetchall()
            ]
            prov_context.extend(prows)
            for m in _fetch_env_matches(conn, e["record_id"])[:2]:
                env_context.append({
                    k: m[k]
                    for k in ("station_id", "category", "parameter", "value", "unit", "distance_km", "observed_at", "observation_type", "distance_warning", "source_url")
                    if m.get(k) is not None
                })

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_error: Optional[str] = None
    if api_key:
        system_prompt = (
            "Grounded DC sustainability assistant. Answer concisely (2-4 sentences/bullets) using ONLY the JSON context. "
            "If a requested metric (e.g. water volume, server count) is missing/null, write UNAVAILABLE (all caps) and state it is undisclosed. "
            "Preserve exact numbers (e.g. 1346.0) and cite exact source_url and reporting_year."
        )
        compact_entities = [
            {k: v for k, v in e.items() if v is not None and k not in ("latitude", "longitude", "created_at")}
            for e in matched
        ]
        payload_ctx: Dict[str, Any] = {
            "entities": compact_entities,
            "provenance": prov_context,
            "env": env_context,
        }
        if any(w in q_low for w in ("concern", "community", "dalles", "mesa", "pryor", "loudoun", "council", "resident", "protest")):
            payload_ctx["us_concerns"] = concerns[:2]
        context_blob = json.dumps(payload_ctx, separators=(",", ":"))
        configured_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
        candidate_models = list(dict.fromkeys([configured_model, "gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-flash-latest"]))
        for model_name in candidate_models:
            try:
                resp = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}",
                    json={
                        "contents": [{"role": "user", "parts": [{"text": f"{system_prompt}\nCTX:{context_blob}\nQ:{q}"}]}],
                        "generationConfig": {"maxOutputTokens": 420, "temperature": 0.1},
                    },
                    timeout=CHAT_GEMINI_TIMEOUT_SECONDS,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    answer = data["candidates"][0]["content"]["parts"][0]["text"]
                    return {
                        "mode": "live_gemini_api",
                        "mode_label": f"Live Gemini API Mode ({model_name}, Token-Optimized)",
                        "model": model_name,
                        "supported_scope": CHAT_SUPPORTED_SCOPE,
                        "token_usage": data.get("usageMetadata"),
                        "answer": answer,
                        "cited_entities": [e["record_id"] for e in matched],
                        "sources": sorted({p["source_url"] for p in prov_context if p.get("source_url")}),
                    }
                try:
                    err_msg = _redact_secrets(resp.json().get("error", {}).get("message", resp.text[:200]))
                except Exception:
                    err_msg = _redact_secrets(resp.text[:200])
                if resp.status_code == 429:
                    gemini_error = f"HTTP 429 quota exhausted ({model_name}); returning deterministic SQLite fallback"
                    break
                gemini_error = f"HTTP {resp.status_code} ({model_name}): {err_msg}"
                if resp.status_code == 404:
                    continue
                break
            except Exception as exc:
                gemini_error = f"{model_name}: {_redact_secrets(exc)}"
                break

    asking_water = any(w in q_low for w in ("water", "wue", "gallon", "withdrawal", "consumption"))
    asking_servers = any(w in q_low for w in ("server", "chip", "gpu", "tpu"))
    fallback_reason = (
        f"Gemini API unavailable ({gemini_error})"
        if api_key and gemini_error
        else "GEMINI_API_KEY not configured on backend"
    )
    lines = [f"[Deterministic SQLite Fallback Mode — {fallback_reason}]"]

    for e in matched:
        parts = [f"{e['facility_name']} [{e['record_id']}, {e['entity_scope']}]"]
        if e["operational_ttm_pue"] is not None:
            parts.append(f"Operational TTM PUE = {e['operational_ttm_pue']} (Q2 2026)")
        elif e["design_pue"] is not None:
            parts.append(f"Design PUE = {e['design_pue']} (non-metered design spec)")
        if e["annual_water_consumption_mgal"] is not None:
            parts.append(f"Water Consumption = {e['annual_water_consumption_mgal']}M US gal ({e['reporting_period']})")
        elif asking_water:
            parts.append("Site Annual Water Consumption = UNAVAILABLE (undisclosed in public records)")
        if e["regional_wue_l_per_kwh"] is not None:
            parts.append(f"Regional WUE = {e['regional_wue_l_per_kwh']} L/kWh (Cloud Region proxy)")
        if e["fleet_wue_l_per_kwh"] is not None:
            parts.append(f"Fleet WUE = {e['fleet_wue_l_per_kwh']} L/kWh (Global Fleet proxy)")
        if asking_servers:
            parts.append("Server / Chip Count = UNAVAILABLE (undisclosed by operator)")
        if e["grid_carbon_ef_kg_per_kwh"] is not None:
            parts.append(f"Grid Carbon EF = {e['grid_carbon_ef_kg_per_kwh']} kgCO2/kWh")
        lines.append("• " + " | ".join(parts) + f" — Source: {e['original_source_url']}")

    if env_context:
        lines.append("\nMatched Live Environmental Context (Nearest Verified Stations):")
        for m in env_context[:3]:
            lines.append(f"• {m['category']}: {m['value']} {m['unit']} at {m['station_id']} ({m['distance_km']} km away, {m['observed_at']}) [{m['source_url']}]")

    if any(w in q_low for w in ("concern", "community", "dalles", "mesa", "pryor", "loudoun", "council")):
        lines.append("\nDocumented US Community Concerns:")
        for c in concerns[:3]:
            lines.append(f"• {c['location']} ({c['category']}): {c['summary']} [{c['source_url']}]")

    return {
        "mode": "deterministic_sqlite_fallback",
        "mode_label": f"Deterministic SQLite Fallback Mode ({fallback_reason})",
        "supported_scope": CHAT_SUPPORTED_SCOPE,
        "answer": "\n".join(lines),
        "cited_entities": [e["record_id"] for e in matched],
        "sources": sorted({e["original_source_url"] for e in matched if e.get("original_source_url")}),
    }
