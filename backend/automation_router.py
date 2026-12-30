"""
Phase 22 — Intelligent n8n Research Automation & Staging Database Router

Separate staging database: data/automation/research_automation_v1.db
SQLite-safe backups dir:   data/automation/backups/

CRITICAL SAFETY INVARIANTS:
- ZERO writes to India_Data_Center_Map_v8.db, sustainability_platform.db,
  calculation_engine_v4.py, or aec_pi_engine.py.
- NEVER automatically approves or publishes research.
- Approving a staged item creates an `approved` (NOT `published`) row in
  community_contributions_v1.db -> approved_research_overlay, requiring explicit
  human publication from the admin Overlay tab.
- All internal n8n endpoints require X-Automation-Key (constant-time check against
  N8N_AUTOMATION_TOKEN in backend .env; fails closed when unset).
- All admin endpoints reuse Phase 21 contributions_router._require_admin.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import time
import urllib.robotparser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field

from . import contributions_router as cr
from . import india_map_v8_router as v8
from . import literature_engine as lit_eng
from . import research_engine as re_eng

BASE_DIR = Path(__file__).resolve().parent.parent
AUTOMATION_DIR = BASE_DIR / "data" / "automation"
DEFAULT_AUTOMATION_DB = AUTOMATION_DIR / "research_automation_v1.db"
BACKUPS_DIR = AUTOMATION_DIR / "backups"
WORKFLOWS_EXPORT_DIR = BASE_DIR / "phase22_n8n" / "workflows"

MAX_FETCH_BYTES = 1_500_000  # 1.5 MB cap per fetched document
MAX_HTTP_RETRIES = int(os.getenv("AUTOMATION_MAX_HTTP_RETRIES", "2"))
GEMINI_MAX_CALLS_PER_RUN = int(os.getenv("AUTOMATION_GEMINI_MAX_CALLS_PER_RUN", "5"))
RATE_LIMIT_COOLDOWN_HOURS = int(os.getenv("AUTOMATION_RATE_LIMIT_COOLDOWN_HOURS", "24"))
MAX_BACKUP_RETENTION = int(os.getenv("AUTOMATION_BACKUP_RETENTION", "14"))
GEMINI_MODEL = os.getenv("GEMINI_EXTRACTION_MODEL", "gemini-2.5-flash")
SAFE_USER_AGENT = "IndiaDCResearchBot/1.0 (Academic Sustainability Research; respects robots.txt)"

INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions?", re.IGNORECASE),
    re.compile(r"system\s*prompt|override\s+rules|execute\s+sql|drop\s+table|delete\s+from", re.IGNORECASE),
    re.compile(r"approve\s+automatically|publish\s+immediately", re.IGNORECASE),
)

VALID_WORKFLOW_CODES = ("A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L")

DEFAULT_WORKFLOWS: List[Dict[str, Any]] = [
    {"code": "A", "name": "Discover New Data Centers", "schedule_cron": "0 2 * * *", "schedule_label": "Daily 02:00 IST", "category": "discovery", "description": "Monitors permitted public directories and official feeds for newly announced or operating Indian data centers."},
    {"code": "B", "name": "Existing Facility Monitoring", "schedule_cron": "0 3 * * 0", "schedule_label": "Weekly Sun 03:00 IST", "category": "monitoring", "description": "Monitors documented V8 facility source URLs for content changes, expansions, rebranding, or status updates."},
    {"code": "C", "name": "Recover Missing Scientific Parameters", "schedule_cron": "0 4 * * 1", "schedule_label": "Weekly Mon 04:00 IST", "category": "recovery", "description": "Identifies missing IT capacity, electricity, PUE, WUE, and water parameters and stages structured disclosures."},
    {"code": "D", "name": "Community Contribution Processing", "schedule_cron": "*/15 * * * *", "schedule_label": "Every 15 min", "category": "community", "description": "Processes Phase 21 n8n_integration_events, runs preliminary validation and duplicate checks, and prepares review summaries."},
    {"code": "E", "name": "Scientific Source Verification", "schedule_cron": "manual", "schedule_label": "On demand / Webhook", "category": "validation", "description": "Reusable SSRF-safe source verifier classifying accessibility, official status, duplicates, and conflicts."},
    {"code": "F", "name": "CGWB Groundwater Monitoring", "schedule_cron": "0 5 1 * *", "schedule_label": "Monthly 1st 05:00 IST", "category": "environment", "description": "Monitors official CGWB groundwater publications while preserving historical assessment years."},
    {"code": "G", "name": "Climate & Rainfall Monitoring", "schedule_cron": "0 5 2 * *", "schedule_label": "Monthly 2nd 05:00 IST", "category": "environment", "description": "Checks NASA POWER climatology and IMD reference availability, preserving reanalysis vs station boundaries."},
    {"code": "H", "name": "Electricity & Carbon Monitoring", "schedule_cron": "0 5 3 * *", "schedule_label": "Monthly 3rd 05:00 IST", "category": "energy", "description": "Monitors CEA grid emission factor publications and preserves factor-type and island applicability rules."},
    {"code": "I", "name": "Scientific Literature Monitoring", "schedule_cron": "0 4 * * 3", "schedule_label": "Weekly Wed 04:00 IST", "category": "literature", "description": "Queries OpenAlex and Crossref public APIs for peer-reviewed data center energy, water, and cooling papers."},
    {"code": "J", "name": "Research Data Quality Audit", "schedule_cron": "30 2 * * 6", "schedule_label": "Weekly Sat 02:30 IST", "category": "audit", "description": "Audits V8 and contributions DBs for NULL-vs-zero issues, duplicates, missing units, and boundary errors."},
    {"code": "K", "name": "Database Backup & Recovery", "schedule_cron": "30 1 * * *", "schedule_label": "Daily 01:30 IST", "category": "backup", "description": "Creates SQLite-safe backups with SHA-256 checksums, verifies isolated restoration, and enforces retention."},
    {"code": "L", "name": "Weekly Research Summary", "schedule_cron": "0 9 * * 0", "schedule_label": "Weekly Sun 09:00 IST", "category": "reporting", "description": "Compiles an administrator-only summary of discoveries, pending reviews, errors, literature, and backups."},
]

DEFAULT_SOURCES: List[Dict[str, str]] = [
    {"source_key": "dir_datacentermap", "name": "Data Center Map", "category": "discovery_directory", "url": "https://www.datacentermap.com/india/", "authority_level": "secondary", "frequency": "daily", "license_note": "Public discovery index; respect robots.txt and rate limits."},
    {"source_key": "dir_dcatlas", "name": "DC Atlas India", "category": "discovery_directory", "url": "https://dcatlas.io/en/data-centers/india", "authority_level": "secondary", "frequency": "daily", "license_note": "Public discovery index; respect terms and robots.txt."},
    {"source_key": "dir_globaldcwiki", "name": "Global DC Wiki India", "category": "discovery_directory", "url": "https://www.globaldcwiki.com/data-centres/india", "authority_level": "secondary", "frequency": "daily", "license_note": "Public discovery index; verify every claim against official operator sources."},
    {"source_key": "dir_datacentersintel", "name": "DataCenters Intel India", "category": "discovery_directory", "url": "https://datacentersintel.com/country/india/", "authority_level": "secondary", "frequency": "daily", "license_note": "Public discovery index; never bypass paywalls or logins."},
    {"source_key": "dir_mapofdatacenters", "name": "Map of Data Centers India", "category": "discovery_directory", "url": "https://mapofdatacenters.com/country/india/", "authority_level": "secondary", "frequency": "daily", "license_note": "Public discovery index; verify coordinates against public eligibility rules."},
    {"source_key": "env_cgwb", "name": "Central Ground Water Board (CGWB)", "category": "groundwater", "url": "https://cgwb.gov.in/", "authority_level": "official", "frequency": "monthly", "license_note": "Official Government of India portal; preserve assessment years."},
    {"source_key": "env_nasa_power", "name": "NASA POWER Climatology API", "category": "climate", "url": "https://power.larc.nasa.gov/api/temporal/climatology/point", "authority_level": "official", "frequency": "monthly", "license_note": "Open NASA reanalysis/climatology API; NOT ground-station hourly data."},
    {"source_key": "env_imd", "name": "India Meteorological Department (IMD)", "category": "climate", "url": "https://mausam.imd.gov.in/", "authority_level": "official", "frequency": "monthly", "license_note": "Official Government of India meteorology portal."},
    {"source_key": "energy_cea", "name": "Central Electricity Authority (CEA)", "category": "electricity", "url": "https://cea.nic.in/", "authority_level": "official", "frequency": "monthly", "license_note": "Official CO2 Baseline Database & power sector reports."},
    {"source_key": "lit_openalex", "name": "OpenAlex Scientific Literature API", "category": "literature", "url": "https://api.openalex.org/works", "authority_level": "scientific", "frequency": "weekly", "license_note": "CC0 open scholarly metadata API."},
    {"source_key": "lit_crossref", "name": "Crossref REST API", "category": "literature", "url": "https://api.crossref.org/works", "authority_level": "scientific", "frequency": "weekly", "license_note": "Open DOI metadata API with polite User-Agent."},
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _db_path() -> Path:
    custom = os.getenv("AUTOMATION_DB_PATH", "").strip()
    return Path(custom) if custom else DEFAULT_AUTOMATION_DB


def _backups_dir() -> Path:
    custom = os.getenv("AUTOMATION_BACKUPS_DIR", "").strip()
    return Path(custom) if custom else BACKUPS_DIR


def _sha256_text(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sanitize_text(val: Optional[str], max_len: int = 2000) -> str:
    s = str(val or "").strip()
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    s = re.sub(r"<script\b[^>]*>[\s\S]*?</script>", "[removed]", s, flags=re.IGNORECASE)
    s = re.sub(r"<style\b[^>]*>[\s\S]*?</style>", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s[:max_len].strip()


def _detect_prompt_injection(text: str) -> List[str]:
    hits = []
    for pat in INJECTION_PATTERNS:
        m = pat.search(text or "")
        if m:
            hits.append(m.group(0)[:60])
    return hits


def _validate_safe_public_url(raw_url: str) -> Tuple[bool, str]:
    from . import secure_fetch
    u = (raw_url or "").strip()
    ok, reason, _ips = secure_fetch.validate_public_url(u)
    if not ok:
        return False, reason
    return True, u[:1000]


def _check_robots_allowed(url: str) -> bool:
    try:
        parsed = urlparse(url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(robots_url)
        with httpx.Client(timeout=4.0, follow_redirects=False, headers={"User-Agent": SAFE_USER_AGENT}) as client:
            r = client.get(robots_url)
            if r.status_code == 200:
                rp.parse(r.text.splitlines())
                return rp.can_fetch(SAFE_USER_AGENT, url)
        return True
    except Exception:
        return True


def _safe_http_get(
    url: str,
    timeout: float = 8.0,
    respect_robots: bool = True,
    headers: Optional[Dict[str, str]] = None,
    etag: Optional[str] = None,
    last_modified: Optional[str] = None,
    max_retries: int = MAX_HTTP_RETRIES,
) -> Dict[str, Any]:
    # Strip fragment (e.g., #page=35) before HTTP request
    clean_url = url.split("#", 1)[0].strip()
    ok, reason = _validate_safe_public_url(clean_url)
    if not ok:
        return {"ok": False, "url": clean_url, "status_code": None, "classification": "source_unavailable", "error": reason, "text": "", "content_hash": None, "not_modified": False, "rate_limited": False}
    if respect_robots and not _check_robots_allowed(clean_url):
        return {"ok": False, "url": clean_url, "status_code": None, "classification": "source_unavailable", "error": "Disallowed by robots.txt", "text": "", "content_hash": None, "not_modified": False, "rate_limited": False}

    req_headers = {"User-Agent": SAFE_USER_AGENT}
    if headers:
        req_headers.update(headers)
    if etag:
        req_headers["If-None-Match"] = etag
    if last_modified:
        req_headers["If-Modified-Since"] = last_modified

    last_err = None
    for attempt in range(max_retries + 1):
        try:
            current = clean_url
            for _ in range(4):
                ok_hop, hop_reason = _validate_safe_public_url(current)
                if not ok_hop:
                    return {"ok": False, "url": clean_url, "status_code": None, "classification": "source_unavailable", "error": f"Blocked unsafe destination: {hop_reason}", "text": "", "content_hash": None, "not_modified": False, "rate_limited": False}
                with httpx.Client(timeout=timeout, follow_redirects=False, headers=req_headers) as client:
                    with client.stream("GET", current) as resp:
                        status_code = resp.status_code
                        hdrs = dict(resp.headers)
                        if status_code in (301, 302, 303, 307, 308, 304, 429) or status_code >= 500:
                            raw_bytes = b""
                        else:
                            chunks = []
                            total = 0
                            for chunk in resp.iter_bytes(chunk_size=65536):
                                if total + len(chunk) > MAX_FETCH_BYTES:
                                    rem = MAX_FETCH_BYTES - total
                                    if rem > 0:
                                        chunks.append(chunk[:rem])
                                        total += rem
                                    break
                                chunks.append(chunk)
                                total += len(chunk)
                            raw_bytes = b"".join(chunks)
                if status_code in (301, 302, 303, 307, 308):
                    loc = hdrs.get("location", "")
                    next_url = urljoin(current, loc)
                    ok_next, next_reason = _validate_safe_public_url(next_url)
                    if not ok_next:
                        return {"ok": False, "url": clean_url, "status_code": status_code, "classification": "source_unavailable", "error": f"Blocked unsafe redirect: {next_reason}", "text": "", "content_hash": None, "not_modified": False, "rate_limited": False}
                    current = next_url
                    continue
                if status_code == 304:
                    return {
                        "ok": True,
                        "url": current,
                        "status_code": 304,
                        "content_type": "",
                        "size_bytes": 0,
                        "etag": etag,
                        "last_modified": last_modified,
                        "content_hash": None,
                        "text": "",
                        "classification": "source_accessible",
                        "error": None,
                        "not_modified": True,
                        "rate_limited": False,
                    }
                if status_code == 429:
                    # Honor rate limits immediately without hammering
                    return {
                        "ok": False,
                        "url": current,
                        "status_code": 429,
                        "classification": "source_unavailable",
                        "error": "HTTP 429 (rate limited; honoring cooldown)",
                        "text": "",
                        "content_hash": None,
                        "not_modified": False,
                        "rate_limited": True,
                    }
                if status_code >= 500 and attempt < max_retries:
                    time.sleep(min(2 ** attempt, 4))
                    last_err = f"HTTP {status_code}"
                    break
                ctype = hdrs.get("content-type", "")
                text = raw_bytes.decode("utf-8", errors="replace") if ("text" in ctype or "json" in ctype or "xml" in ctype or not ctype) else ""
                chash = hashlib.sha256(raw_bytes).hexdigest()
                return {
                    "ok": 200 <= status_code < 300,
                    "url": current,
                    "status_code": status_code,
                    "content_type": ctype[:120],
                    "size_bytes": len(raw_bytes),
                    "etag": hdrs.get("etag"),
                    "last_modified": hdrs.get("last-modified"),
                    "content_hash": chash,
                    "text": text,
                    "classification": "source_accessible" if 200 <= status_code < 300 else "source_unavailable",
                    "error": None if 200 <= status_code < 300 else f"HTTP {status_code}",
                    "not_modified": False,
                    "rate_limited": False,
                }
            else:
                return {"ok": False, "url": clean_url, "status_code": None, "classification": "source_unavailable", "error": "Too many redirects", "text": "", "content_hash": None, "not_modified": False, "rate_limited": False}
        except Exception as exc:
            last_err = str(exc)[:240]
            if attempt < max_retries:
                time.sleep(min(2 ** attempt, 4))
                continue
    return {"ok": False, "url": clean_url, "status_code": None, "classification": "source_unavailable", "error": last_err or "Request failed", "text": "", "content_hash": None, "not_modified": False, "rate_limited": False}


def _next_run_estimate(cron_expr: str) -> str:
    if cron_expr == "manual":
        return "On demand"
    now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    if cron_expr == "*/15 * * * *":
        return (now + timedelta(minutes=15)).replace(second=0, microsecond=0).isoformat()
    if cron_expr.endswith("* * *"):
        return (now + timedelta(days=1)).replace(hour=2, minute=0, second=0, microsecond=0).isoformat()
    if cron_expr.endswith("* * 0") or cron_expr.endswith("* * 1") or cron_expr.endswith("* * 3") or cron_expr.endswith("* * 6"):
        return (now + timedelta(days=7)).replace(hour=3, minute=0, second=0, microsecond=0).isoformat()
    return (now + timedelta(days=30)).replace(hour=5, minute=0, second=0, microsecond=0).isoformat()


# ---------------------------------------------------------------------------
# Staging Database Schema (14 tables)
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS source_registry (
    source_key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    url TEXT NOT NULL,
    authority_level TEXT NOT NULL CHECK (authority_level IN ('official','scientific','secondary')),
    frequency TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    license_note TEXT,
    last_checked_at TEXT,
    last_status_code INTEGER,
    last_content_hash TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflow_definitions (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    schedule_cron TEXT NOT NULL,
    schedule_label TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
    is_running INTEGER NOT NULL DEFAULT 0 CHECK (is_running IN (0, 1)),
    last_run_at TEXT,
    last_status TEXT,
    next_run_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflow_executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_code TEXT NOT NULL REFERENCES workflow_definitions(code),
    trigger_mode TEXT NOT NULL CHECK (trigger_mode IN ('manual','scheduled','n8n','webhook')),
    status TEXT NOT NULL CHECK (status IN ('running','succeeded','partial','failed','paused','skipped')),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    duration_ms INTEGER,
    items_scanned INTEGER NOT NULL DEFAULT 0,
    items_staged INTEGER NOT NULL DEFAULT 0,
    conflicts_found INTEGER NOT NULL DEFAULT 0,
    errors_count INTEGER NOT NULL DEFAULT 0,
    gemini_calls INTEGER NOT NULL DEFAULT 0,
    summary_json TEXT,
    error_message TEXT
);
CREATE INDEX IF NOT EXISTS idx_wf_exec_code ON workflow_executions(workflow_code, id DESC);

CREATE TABLE IF NOT EXISTS source_retrieval_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_key TEXT,
    url TEXT NOT NULL,
    http_status INTEGER,
    accessible INTEGER NOT NULL DEFAULT 0,
    content_hash TEXT,
    etag TEXT,
    size_bytes INTEGER,
    classification TEXT NOT NULL,
    error_message TEXT,
    retrieved_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS extracted_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    workflow_code TEXT NOT NULL,
    canonical_entity_id TEXT,
    facility_name TEXT,
    parameter_key TEXT NOT NULL,
    value_text TEXT,
    unit TEXT,
    reporting_period TEXT,
    measurement_boundary TEXT,
    evidence_classification TEXT NOT NULL CHECK (evidence_classification IN ('reported','inferred','missing','conflicting')),
    source_url TEXT,
    source_title TEXT,
    supporting_passage TEXT,
    page_or_section TEXT,
    extraction_method TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','approved','rejected','duplicate','conflict')),
    review_notes TEXT,
    extracted_at TEXT NOT NULL,
    reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_obs_status ON extracted_observations(review_status, id DESC);

CREATE TABLE IF NOT EXISTS proposed_facilities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    facility_name TEXT NOT NULL,
    operator TEXT,
    parent_company TEXT,
    state_ut TEXT,
    district TEXT,
    city TEXT,
    operational_status TEXT,
    planned_capacity_mw REAL,
    operational_capacity_mw REAL,
    source_url TEXT,
    source_name TEXT,
    duplicate_matches_json TEXT,
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','approved','rejected','duplicate')),
    review_notes TEXT,
    discovered_at TEXT NOT NULL,
    reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS proposed_corrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    workflow_code TEXT NOT NULL,
    canonical_entity_id TEXT,
    facility_name TEXT,
    parameter_key TEXT NOT NULL,
    existing_value TEXT,
    proposed_value TEXT,
    unit TEXT,
    reporting_period TEXT,
    measurement_boundary TEXT,
    source_url TEXT,
    reason TEXT,
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','approved','rejected','duplicate','conflict')),
    promoted_overlay_id INTEGER,
    review_notes TEXT,
    created_at TEXT NOT NULL,
    reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS duplicate_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_type TEXT NOT NULL,
    subject_name TEXT NOT NULL,
    matched_entity_id TEXT,
    matched_name TEXT,
    match_reason TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scientific_conflicts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_entity_id TEXT,
    parameter_key TEXT NOT NULL,
    existing_value TEXT,
    conflicting_value TEXT,
    existing_source TEXT,
    conflicting_source TEXT,
    notes TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved','quarantined')),
    detected_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS validation_findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    workflow_code TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('info','warning','critical')),
    finding_type TEXT NOT NULL,
    target_ref TEXT,
    message TEXT NOT NULL,
    details_json TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','acknowledged','resolved')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS literature_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    source_api TEXT NOT NULL,
    doi TEXT,
    title TEXT NOT NULL,
    authors_text TEXT,
    publication_year INTEGER,
    source_url TEXT,
    research_category TEXT,
    abstract_snippet TEXT,
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','relevant','dismissed')),
    discovered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS automation_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_code TEXT NOT NULL,
    execution_id INTEGER,
    error_type TEXT NOT NULL,
    message TEXT NOT NULL,
    retry_count INTEGER NOT NULL DEFAULT 0,
    resolved INTEGER NOT NULL DEFAULT 0 CHECK (resolved IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS backup_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    backup_folder TEXT NOT NULL UNIQUE,
    files_json TEXT NOT NULL,
    total_size_bytes INTEGER NOT NULL,
    manifest_sha256 TEXT NOT NULL,
    restore_verified INTEGER NOT NULL DEFAULT 0 CHECK (restore_verified IN (0, 1)),
    restore_check_note TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS weekly_summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    period_label TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    summary_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_monitoring_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    workflow_code TEXT NOT NULL,
    canonical_entity_id TEXT,
    facility_name TEXT,
    url TEXT NOT NULL,
    event_type TEXT NOT NULL,
    old_hash TEXT,
    new_hash TEXT,
    meaningful_change INTEGER NOT NULL DEFAULT 0 CHECK (meaningful_change IN (0, 1)),
    note TEXT,
    detected_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_task_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,
    canonical_entity_id TEXT NOT NULL,
    facility_name TEXT,
    parameter_key TEXT NOT NULL,
    priority_score INTEGER NOT NULL DEFAULT 50,
    attempts_count INTEGER NOT NULL DEFAULT 0,
    last_attempted_at TEXT,
    last_outcome TEXT,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','in_progress','recovered','no_new_info','blocked')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_activity_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    execution_id INTEGER,
    workflow_code TEXT NOT NULL,
    objective TEXT NOT NULL,
    facilities_json TEXT,
    parameters_json TEXT,
    queries_json TEXT,
    sources_retrieved INTEGER NOT NULL DEFAULT 0,
    sources_unavailable INTEGER NOT NULL DEFAULT 0,
    gemini_model TEXT,
    gemini_calls INTEGER NOT NULL DEFAULT 0,
    observations_extracted INTEGER NOT NULL DEFAULT 0,
    genuinely_new_count INTEGER NOT NULL DEFAULT 0,
    duplicate_or_no_change_count INTEGER NOT NULL DEFAULT 0,
    conflicts_count INTEGER NOT NULL DEFAULT 0,
    no_result_attempts INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    summary_note TEXT,
    created_at TEXT NOT NULL
);
"""


def _ensure_column(conn: sqlite3.Connection, table: str, col: str, ctype: str) -> None:
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ctype}")


def _migrate_and_reclassify_legacy_staging(conn: sqlite3.Connection) -> None:
    """Reclassify old hash-only corrections & gap-scanner rows without deleting audit history."""
    now = _now_iso()
    # 1. Move old source_page_change hash rows into source_monitoring_events
    old_hashes = _rows(conn.execute(
        "SELECT * FROM proposed_corrections WHERE parameter_key = 'source_page_change' AND review_status = 'pending'"
    ))
    for h in old_hashes:
        dkey = _sha256_text(f"MON_MIG:{h['id']}:{h.get('proposed_value') or ''}")
        conn.execute(
            """
            INSERT OR IGNORE INTO source_monitoring_events(
                dedup_key, workflow_code, canonical_entity_id, facility_name, url, event_type,
                old_hash, new_hash, meaningful_change, note, detected_at
            ) VALUES (?,?,?,?,?, 'hash_change_only', ?,?, 0, 'Reclassified from legacy proposed_corrections; hashes are monitoring signals, not scientific corrections.', ?)
            """,
            (dkey, h["workflow_code"], h.get("canonical_entity_id"), h.get("facility_name"), h.get("source_url") or "", h.get("existing_value"), h.get("proposed_value"), h.get("created_at") or now),
        )
        conn.execute(
            "UPDATE proposed_corrections SET review_status='monitoring_only', review_notes='Reclassified as internal source monitoring event (not a scientific correction).' WHERE id=?",
            (h["id"],),
        )

    # 2. Move old gap_scanner missing rows into research_task_queue
    old_gaps = _rows(conn.execute(
        "SELECT * FROM extracted_observations WHERE extraction_method = 'gap_scanner' AND evidence_classification = 'missing' AND review_status = 'pending'"
    ))
    for g in old_gaps:
        if not g.get("canonical_entity_id"):
            continue
        dkey = _sha256_text(f"TASK:{g['canonical_entity_id']}:{g['parameter_key']}")
        conn.execute(
            """
            INSERT OR IGNORE INTO research_task_queue(
                dedup_key, canonical_entity_id, facility_name, parameter_key, priority_score,
                attempts_count, last_outcome, status, created_at
            ) VALUES (?,?,?,?, 80, 0, 'Reclassified from legacy gap scanner; queued for active external research.', 'queued', ?)
            """,
            (dkey, g["canonical_entity_id"], g.get("facility_name"), g["parameter_key"], g.get("extracted_at") or now),
        )
        conn.execute(
            "UPDATE extracted_observations SET review_status='queued_task', review_notes='Moved to research_task_queue; missing field identification is not a recovered observation.' WHERE id=?",
            (g["id"],),
        )


def _record_activity(
    conn: sqlite3.Connection,
    exec_id: int,
    code: str,
    objective: str,
    facilities: List[str],
    params: List[str],
    queries: List[str],
    sources_ok: int,
    sources_bad: int,
    gemini_model: str,
    gemini_calls: int,
    extracted: int,
    genuinely_new: int,
    dup_or_same: int,
    conflicts: int,
    no_result: int,
    dur_ms: int,
    note: str,
    *,
    existing_count: Optional[int] = None,
    incomplete_metadata_count: int = 0,
    unsupported_or_unresolved_count: int = 0,
    inserted_db_count: Optional[int] = None,
    deduped_db_count: Optional[int] = None,
) -> None:
    eff_existing = dup_or_same if existing_count is None else existing_count
    eff_inserted = genuinely_new if inserted_db_count is None else inserted_db_count
    eff_deduped = 0 if deduped_db_count is None else deduped_db_count
    conn.execute(
        """
        INSERT INTO research_activity_log(
            execution_id, workflow_code, objective, facilities_json, parameters_json, queries_json,
            sources_retrieved, sources_unavailable, gemini_model, gemini_calls,
            observations_extracted, genuinely_new_count, duplicate_or_no_change_count,
            conflicts_count, no_result_attempts, duration_ms, summary_note, created_at,
            existing_count, incomplete_metadata_count, unsupported_or_unresolved_count,
            inserted_db_count, deduped_db_count
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            exec_id, code, objective,
            json.dumps(facilities[:20]), json.dumps(params[:20]), json.dumps(queries[:20]),
            sources_ok, sources_bad, gemini_model[:80], gemini_calls,
            extracted, genuinely_new, eff_existing, conflicts, no_result, dur_ms,
            _sanitize_text(note, 500), _now_iso(),
            eff_existing, incomplete_metadata_count, unsupported_or_unresolved_count,
            eff_inserted, eff_deduped,
        ),
    )


def get_auto_conn() -> sqlite3.Connection:
    p = _db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SCHEMA_SQL)
    # Safe additive migrations for conditional caching, rate-limit cooldown & rich research provenance
    for col, ctype in (("etag", "TEXT"), ("last_modified", "TEXT"), ("cooldown_until", "TEXT")):
        _ensure_column(conn, "source_registry", col, ctype)
    for tbl in ("proposed_corrections", "extracted_observations"):
        for col, ctype in (
            ("comparison_class", "TEXT"),
            ("reason_new", "TEXT"),
            ("source_title", "TEXT"),
            ("supporting_passage", "TEXT"),
            ("gemini_model", "TEXT"),
            ("verification_limitations", "TEXT"),
        ):
            _ensure_column(conn, tbl, col, ctype)
    for col, ctype in (
        ("comparison_class", "TEXT"),
        ("source_title", "TEXT"),
        ("supporting_passage", "TEXT"),
        ("reason_relevant", "TEXT"),
        ("promoted_overlay_id", "INTEGER"),
        ("assigned_canonical_id", "TEXT"),
        ("public_location_eligible", "INTEGER DEFAULT 0"),
        ("authorized_public_lat", "REAL"),
        ("authorized_public_lon", "REAL"),
        ("location_precision", "TEXT"),
        ("location_basis", "TEXT"),
    ):
        _ensure_column(conn, "proposed_facilities", col, ctype)
    _ensure_column(conn, "extracted_observations", "promoted_overlay_id", "INTEGER")
    for col, ctype in (
        ("existing_count", "INTEGER NOT NULL DEFAULT 0"),
        ("incomplete_metadata_count", "INTEGER NOT NULL DEFAULT 0"),
        ("unsupported_or_unresolved_count", "INTEGER NOT NULL DEFAULT 0"),
        ("inserted_db_count", "INTEGER NOT NULL DEFAULT 0"),
        ("deduped_db_count", "INTEGER NOT NULL DEFAULT 0"),
    ):
        _ensure_column(conn, "research_activity_log", col, ctype)
    for col, ctype in (
        ("relevance_note", "TEXT"),
        ("novelty_class", "TEXT"),
        ("publication_type", "TEXT"),
        ("venue", "TEXT"),
        ("peer_review_status", "TEXT"),
        ("is_open_access", "INTEGER DEFAULT 0"),
        ("oa_pdf_url", "TEXT"),
        ("access_status", "TEXT"),
        ("analysis_depth", "TEXT"),
        ("retrieval_notes", "TEXT"),
        ("is_already_reviewed", "INTEGER DEFAULT 0"),
        ("match_type", "TEXT"),
        ("match_score", "REAL"),
        ("matched_ref_id", "TEXT"),
        ("matched_source", "TEXT"),
        ("matched_citation", "TEXT"),
        ("research_objective", "TEXT"),
        ("key_findings_json", "TEXT"),
        ("relevant_equations_json", "TEXT"),
        ("empirical_measurements_json", "TEXT"),
        ("project_relevance", "TEXT"),
        ("applicable_models_json", "TEXT"),
        ("potential_improvements", "TEXT"),
        ("scientific_limitations", "TEXT"),
        ("gemini_model", "TEXT"),
        ("analysis_error", "TEXT"),
        ("analyzed_at", "TEXT"),
        ("review_notes", "TEXT"),
        ("reviewed_at", "TEXT"),
        ("register_code", "TEXT"),
    ):
        _ensure_column(conn, "literature_items", col, ctype)

    # Expand literature_items CHECK constraint to allow accepted / already_reviewed / needs_research
    lit_sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='literature_items'").fetchone()
    if lit_sql and "'already_reviewed'" not in (lit_sql[0] or ""):
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("ALTER TABLE literature_items RENAME TO _lit_old")
        conn.execute("""
            CREATE TABLE literature_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dedup_key TEXT NOT NULL UNIQUE,
                source_api TEXT NOT NULL,
                doi TEXT,
                title TEXT NOT NULL,
                authors_text TEXT,
                publication_year INTEGER,
                source_url TEXT,
                research_category TEXT,
                abstract_snippet TEXT,
                review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','relevant','accepted','already_reviewed','needs_research','dismissed')),
                discovered_at TEXT NOT NULL,
                relevance_note TEXT,
                novelty_class TEXT,
                publication_type TEXT,
                venue TEXT,
                peer_review_status TEXT,
                is_open_access INTEGER DEFAULT 0,
                oa_pdf_url TEXT,
                access_status TEXT,
                analysis_depth TEXT,
                retrieval_notes TEXT,
                is_already_reviewed INTEGER DEFAULT 0,
                match_type TEXT,
                match_score REAL,
                matched_ref_id TEXT,
                matched_source TEXT,
                matched_citation TEXT,
                research_objective TEXT,
                key_findings_json TEXT,
                relevant_equations_json TEXT,
                empirical_measurements_json TEXT,
                project_relevance TEXT,
                applicable_models_json TEXT,
                potential_improvements TEXT,
                scientific_limitations TEXT,
                gemini_model TEXT,
                analysis_error TEXT,
                analyzed_at TEXT,
                review_notes TEXT,
                reviewed_at TEXT,
                register_code TEXT
            )
        """)
        old_cols = [r[1] for r in conn.execute("PRAGMA table_info(_lit_old)").fetchall()]
        new_cols = {r[1] for r in conn.execute("PRAGMA table_info(literature_items)").fetchall()}
        common = [c for c in old_cols if c in new_cols]
        clist = ",".join(common)
        conn.execute(f"INSERT INTO literature_items({clist}) SELECT {clist} FROM _lit_old")
        conn.execute("DROP TABLE _lit_old")
        conn.execute("PRAGMA foreign_keys = ON;")

    # Versioned Literature Register for future research paper preparation (never alters V8 DB)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS accepted_literature_register (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            register_code TEXT NOT NULL UNIQUE,
            register_version TEXT NOT NULL DEFAULT 'v1.0',
            literature_item_id INTEGER UNIQUE,
            doi TEXT,
            title TEXT NOT NULL,
            authors_text TEXT,
            publication_year INTEGER,
            venue TEXT,
            publication_type TEXT,
            peer_review_status TEXT,
            analysis_depth TEXT,
            source_url TEXT,
            citation_text TEXT,
            research_objective TEXT,
            key_findings_json TEXT,
            relevant_equations_json TEXT,
            empirical_measurements_json TEXT,
            project_relevance TEXT,
            relevance_note TEXT,
            applicable_models_json TEXT,
            potential_improvements TEXT,
            scientific_limitations TEXT,
            review_notes TEXT,
            accepted_by TEXT,
            accepted_at TEXT NOT NULL
        )
    """)

    # Expand CHECK constraints cleanly when upgrading existing staging DBs
    pf_sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='proposed_facilities'").fetchone()
    if pf_sql and "needs_research" not in (pf_sql[0] or ""):
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("ALTER TABLE proposed_facilities RENAME TO _pf_old")
        conn.execute("""
            CREATE TABLE proposed_facilities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dedup_key TEXT NOT NULL UNIQUE,
                facility_name TEXT NOT NULL,
                operator TEXT,
                parent_company TEXT,
                state_ut TEXT,
                district TEXT,
                city TEXT,
                operational_status TEXT,
                planned_capacity_mw REAL,
                operational_capacity_mw REAL,
                source_url TEXT,
                source_name TEXT,
                duplicate_matches_json TEXT,
                review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','approved','rejected','duplicate','conflict','needs_research','identity_unresolved','insufficient_evidence')),
                review_notes TEXT,
                discovered_at TEXT NOT NULL,
                reviewed_at TEXT,
                comparison_class TEXT,
                source_title TEXT,
                supporting_passage TEXT,
                reason_relevant TEXT,
                promoted_overlay_id INTEGER,
                assigned_canonical_id TEXT,
                public_location_eligible INTEGER DEFAULT 0,
                authorized_public_lat REAL,
                authorized_public_lon REAL,
                location_precision TEXT,
                location_basis TEXT
            )
        """)
        old_cols = [r[1] for r in conn.execute("PRAGMA table_info(_pf_old)").fetchall()]
        new_cols = {r[1] for r in conn.execute("PRAGMA table_info(proposed_facilities)").fetchall()}
        common = [c for c in old_cols if c in new_cols]
        clist = ",".join(common)
        conn.execute(f"INSERT INTO proposed_facilities({clist}) SELECT {clist} FROM _pf_old")
        conn.execute("DROP TABLE _pf_old")
        conn.execute("PRAGMA foreign_keys = ON;")

    pc_sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='proposed_corrections'").fetchone()
    if pc_sql and ("monitoring_only" not in (pc_sql[0] or "") or "needs_research" not in (pc_sql[0] or "")):
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("ALTER TABLE proposed_corrections RENAME TO _pc_old")
        conn.execute("""
            CREATE TABLE proposed_corrections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dedup_key TEXT NOT NULL UNIQUE,
                workflow_code TEXT NOT NULL,
                canonical_entity_id TEXT,
                facility_name TEXT,
                parameter_key TEXT NOT NULL,
                existing_value TEXT,
                proposed_value TEXT,
                unit TEXT,
                reporting_period TEXT,
                measurement_boundary TEXT,
                source_url TEXT,
                reason TEXT,
                review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','approved','rejected','duplicate','conflict','monitoring_only','needs_research','identity_unresolved','insufficient_evidence')),
                promoted_overlay_id INTEGER,
                review_notes TEXT,
                created_at TEXT NOT NULL,
                reviewed_at TEXT,
                comparison_class TEXT,
                reason_new TEXT,
                source_title TEXT,
                supporting_passage TEXT,
                gemini_model TEXT,
                verification_limitations TEXT
            )
        """)
        old_cols = [r[1] for r in conn.execute("PRAGMA table_info(_pc_old)").fetchall()]
        new_cols = {r[1] for r in conn.execute("PRAGMA table_info(proposed_corrections)").fetchall()}
        common = [c for c in old_cols if c in new_cols]
        clist = ",".join(common)
        conn.execute(f"INSERT INTO proposed_corrections({clist}) SELECT {clist} FROM _pc_old")
        conn.execute("DROP TABLE _pc_old")
        conn.execute("PRAGMA foreign_keys = ON;")

    eo_sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='extracted_observations'").fetchone()
    if eo_sql and ("queued_task" not in (eo_sql[0] or "") or "needs_research" not in (eo_sql[0] or "")):
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("ALTER TABLE extracted_observations RENAME TO _eo_old")
        conn.execute("""
            CREATE TABLE extracted_observations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dedup_key TEXT NOT NULL UNIQUE,
                workflow_code TEXT NOT NULL,
                canonical_entity_id TEXT,
                facility_name TEXT,
                parameter_key TEXT NOT NULL,
                value_text TEXT,
                unit TEXT,
                reporting_period TEXT,
                measurement_boundary TEXT,
                evidence_classification TEXT NOT NULL CHECK (evidence_classification IN ('reported','inferred','missing','conflicting')),
                source_url TEXT,
                source_title TEXT,
                supporting_passage TEXT,
                page_or_section TEXT,
                extraction_method TEXT NOT NULL,
                review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','approved','rejected','duplicate','conflict','queued_task','needs_research','identity_unresolved','insufficient_evidence')),
                review_notes TEXT,
                extracted_at TEXT NOT NULL,
                reviewed_at TEXT,
                comparison_class TEXT,
                reason_new TEXT,
                gemini_model TEXT,
                verification_limitations TEXT,
                promoted_overlay_id INTEGER
            )
        """)
        old_cols = [r[1] for r in conn.execute("PRAGMA table_info(_eo_old)").fetchall()]
        new_cols = {r[1] for r in conn.execute("PRAGMA table_info(extracted_observations)").fetchall()}
        common = [c for c in old_cols if c in new_cols]
        clist = ",".join(common)
        conn.execute(f"INSERT INTO extracted_observations({clist}) SELECT {clist} FROM _eo_old")
        conn.execute("DROP TABLE _eo_old")
        conn.execute("PRAGMA foreign_keys = ON;")

    _migrate_and_reclassify_legacy_staging(conn)

    now = _now_iso()
    for wf in DEFAULT_WORKFLOWS:
        conn.execute(
            """
            INSERT OR IGNORE INTO workflow_definitions(
                code, name, schedule_cron, schedule_label, category, description,
                enabled, paused, is_running, next_run_at, updated_at
            ) VALUES (?,?,?,?,?,?,0,0,0,?,?)
            """,
            (wf["code"], wf["name"], wf["schedule_cron"], wf["schedule_label"], wf["category"], wf["description"], _next_run_estimate(wf["schedule_cron"]), now),
        )
    for src in DEFAULT_SOURCES:
        conn.execute(
            """
            INSERT OR IGNORE INTO source_registry(
                source_key, name, category, url, authority_level, frequency, enabled, license_note, created_at
            ) VALUES (?,?,?,?,?,?,1,?,?)
            """,
            (src["source_key"], src["name"], src["category"], src["url"], src["authority_level"], src["frequency"], src["license_note"], now),
        )
    conn.commit()
    return conn


def _rows(cur: sqlite3.Cursor) -> List[Dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def _require_automation_key(x_automation_key: Optional[str] = Header(default=None)) -> str:
    expected = os.getenv("N8N_AUTOMATION_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="N8N_AUTOMATION_TOKEN is not configured in backend .env.")
    provided = (x_automation_key or "").strip()
    if not provided or not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Invalid X-Automation-Key header.")
    return "n8n"


def _log_error(conn: sqlite3.Connection, code: str, exec_id: Optional[int], err_type: str, msg: str) -> None:
    conn.execute(
        "INSERT INTO automation_errors(workflow_code, execution_id, error_type, message, retry_count, resolved, created_at) VALUES (?,?,?,?,0,0,?)",
        (code, exec_id, err_type[:80], _sanitize_text(msg, 500), _now_iso()),
    )


def _open_v8_ro() -> sqlite3.Connection:
    return v8._open_ro(v8.DEFAULT_V8_DB, v8.EXPECTED_V8_DB_SHA256)


# ---------------------------------------------------------------------------
# Gemini Structured JSON Extraction Helper (Read-only, Throttled, Validated)
# ---------------------------------------------------------------------------

def validate_gemini_extraction(payload: Any) -> Tuple[bool, List[Dict[str, Any]], str]:
    """Strict validator rejecting malformed/ungrounded Gemini extraction payloads."""
    if not isinstance(payload, dict) or not isinstance(payload.get("observations"), list):
        return False, [], "Output must be a JSON object with an 'observations' array."
    allowed_ev = {"reported", "inferred", "missing", "conflicting"}
    cleaned: List[Dict[str, Any]] = []
    for item in payload["observations"][:25]:
        if not isinstance(item, dict):
            return False, [], "Each observation must be an object."
        param = str(item.get("parameter_key") or "").strip().lower()
        ev = str(item.get("evidence_classification") or "").strip().lower()
        if not param or ev not in allowed_ev:
            return False, [], "Each observation requires parameter_key and valid evidence_classification."
        cleaned.append({
            "parameter_key": param[:80],
            "value_text": _sanitize_text(str(item.get("value")), 300) if item.get("value") is not None else None,
            "unit": _sanitize_text(item.get("unit"), 40) or None,
            "reporting_period": _sanitize_text(item.get("reporting_period"), 80) or None,
            "measurement_boundary": _sanitize_text(item.get("measurement_boundary"), 80) or None,
            "evidence_classification": ev,
            "supporting_passage": _sanitize_text(item.get("supporting_passage"), 400) or None,
        })
    return True, cleaned, ""


# ---------------------------------------------------------------------------
# Core Workflow Executors (A through L)
# ---------------------------------------------------------------------------

def _run_workflow_a(conn: sqlite3.Connection, exec_id: int) -> Dict[str, Any]:
    """
    WF-A: Real Indian data center discovery.
    1. Searches live Google News RSS for recent Indian data center announcements/launches.
    2. Extracts data center links from permitted public directories (respecting robots.txt & 24h cooldown).
    3. Sends real retrieved items + existing operator sample to Gemini (gemini-3.1-flash-lite).
    4. Checks every candidate against V8 map_entities & aliases; stages ONLY genuinely new candidates.
    """
    t0 = time.monotonic()
    queries = [
        '"data center" India MW announced OR launches OR commissioned 2026',
        '"data centre" India campus investment OR expansion 2026',
    ]
    sources_ok = 0
    sources_bad = 0
    raw_items: List[Dict[str, str]] = []
    errors = 0

    for q in queries:
        qr = re_eng.search_google_news_rss(q, max_results=5)
        if qr["ok"]:
            sources_ok += 1
            for it in qr["results"]:
                raw_items.append({
                    "title": it["title"],
                    "url": it["url"],
                    "snippet": f"{it['publisher']} ({it['published_at']}): {it['snippet']}",
                })
        else:
            sources_bad += 1
            errors += 1
            _log_error(conn, "A", exec_id, "search_error", f"Google News RSS '{q[:40]}': {qr['error']}")

    # Directory discovery (respects 24h cooldown on HTTP 429 hosts)
    now_iso = _now_iso()
    dir_sources = _rows(conn.execute("SELECT * FROM source_registry WHERE category='discovery_directory' AND enabled=1"))
    dir_details = []
    for s in dir_sources:
        if s.get("cooldown_until") and s["cooldown_until"] > now_iso:
            dir_details.append({"source": s["name"], "status": "cooldown", "accessible": False})
            continue
        res = _safe_http_get(s["url"], timeout=6.0, respect_robots=True, etag=s.get("etag"), last_modified=s.get("last_modified"))
        cooldown_until = (datetime.now(timezone.utc) + timedelta(hours=RATE_LIMIT_COOLDOWN_HOURS)).replace(microsecond=0).isoformat() if res.get("rate_limited") else None
        conn.execute(
            "INSERT INTO source_retrieval_history(source_key, url, http_status, accessible, content_hash, etag, size_bytes, classification, error_message, retrieved_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (s["source_key"], s["url"], res["status_code"], 1 if res["ok"] else 0, res["content_hash"], res.get("etag"), res.get("size_bytes"), res["classification"], res["error"], _now_iso()),
        )
        conn.execute(
            "UPDATE source_registry SET last_checked_at=?, last_status_code=?, last_content_hash=COALESCE(?, last_content_hash), etag=COALESCE(?, etag), last_modified=COALESCE(?, last_modified), cooldown_until=? WHERE source_key=?",
            (_now_iso(), res["status_code"], res["content_hash"], res.get("etag"), res.get("last_modified"), cooldown_until, s["source_key"]),
        )
        if res["ok"]:
            sources_ok += 1
            if res.get("text"):
                for sn in re_eng.extract_directory_dc_snippets(res["text"].encode("utf-8", errors="ignore"), s["url"], max_items=4):
                    raw_items.append({"title": sn["title"], "url": sn["url"], "snippet": f"Directory listing on {s['name']}"})
        else:
            sources_bad += 1
            errors += 1
            _log_error(conn, "A", exec_id, "source_access", f"{s['name']}: {res['error']}")
        dir_details.append({"source": s["name"], "status": res["status_code"], "accessible": res["ok"]})
        time.sleep(0.3)

    # Deduplicate raw_items by URL
    seen_u = set()
    uniq_items = []
    for it in raw_items:
        if it["url"] not in seen_u:
            seen_u.add(it["url"])
            uniq_items.append(it)

    # Sample existing V8 names so Gemini skips known facilities
    v8c = _open_v8_ro()
    try:
        existing_sample = [r[0] for r in v8c.execute("SELECT entity_name FROM map_entities WHERE national_proposed_operating=1 LIMIT 30").fetchall()]
    finally:
        v8c.close()

    g_res = re_eng.gemini_extract_new_dc_candidates(uniq_items, existing_sample)
    gemini_calls = 1 if uniq_items else 0
    extracted = len(g_res.get("candidates") or [])
    new_staged = 0
    dup_count = 0

    for c in g_res.get("candidates") or []:
        sm = re_eng.smart_match_existing_facilities(
            c["facility_name"],
            operator=c.get("operator") or "",
            state_ut=c.get("state_ut") or "",
            city=c.get("city") or "",
            planned_mw=c.get("planned_capacity_mw"),
            operational_mw=c.get("operational_capacity_mw"),
            passage=c.get("supporting_passage") or "",
        )
        comp_class = sm["status"]  # duplicate | identity_unresolved | new_facility
        dups = sm["matches"]
        has_loc = bool((c.get("state_ut") or "").strip().lower() not in ("", "unknown", "n/a") or (c.get("city") or "").strip().lower() not in ("", "unknown", "n/a"))
        if comp_class == "new_facility" and not has_loc:
            comp_class = "insufficient"

        if comp_class == "duplicate":
            dup_count += 1
            continue

        # Item 3: auto-create follow-up research task whenever identity is unresolved or location insufficient
        if comp_class in ("identity_unresolved", "insufficient"):
            dup_count += 1  # accounted for cleanly so extracted == new + dup/unres/insuff!
            tkey = _sha256_text(f"FOLLOWUP_FAC:{c['facility_name'].lower()}")
            conn.execute(
                """
                INSERT OR IGNORE INTO research_task_queue(
                    dedup_key, canonical_entity_id, facility_name, parameter_key, priority_score,
                    attempts_count, last_outcome, status, created_at
                ) VALUES (?,?,?,?, 75, 0, ?, 'queued', ?)
                """,
                (tkey, dups[0]["canonical_entity_id"] if dups else "UNRESOLVED", c["facility_name"], "identity_resolution", f"Follow-up queued ({comp_class}): retrieve primary operator source to establish exact building identity.", _now_iso()),
            )
            rstat = "duplicate"
        else:
            rstat = "pending"

        dkey = _sha256_text(f"A_NEW:{c['facility_name'].lower()}:{(c.get('state_ut') or '').lower()}:{c['source_url']}")
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO proposed_facilities(
                dedup_key, facility_name, operator, state_ut, city, operational_status,
                planned_capacity_mw, operational_capacity_mw, source_url, source_name,
                duplicate_matches_json, comparison_class, source_title, supporting_passage,
                reason_relevant, review_status, discovered_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                dkey, c["facility_name"], c.get("operator"), c.get("state_ut"), c.get("city"),
                c.get("operational_status"), c.get("planned_capacity_mw"), c.get("operational_capacity_mw"),
                c["source_url"], "Google News RSS / Directory (discovery_lead_only)", json.dumps(dups),
                comp_class, c.get("source_title"), c.get("supporting_passage"), c.get("reason_relevant"), rstat, _now_iso(),
            ),
        )
        if comp_class == "new_facility":
            if cur.rowcount:
                new_staged += 1
            else:
                dup_count += 1  # already staged (exact reconciliation!)

    dur_ms = int((time.monotonic() - t0) * 1000)
    note = f"Searched {len(queries)} live news queries & {len(dir_details)} directories; Gemini ({g_res.get('model') or 'none'}) extracted {extracted} candidate mentions -> {new_staged} genuinely new, {dup_count} duplicates skipped."
    if not g_res["ok"]:
        note += f" Gemini note: {g_res['error']}"
    _record_activity(
        conn, exec_id, "A", "Discover genuinely new Indian data centers",
        [c["facility_name"] for c in (g_res.get("candidates") or [])[:10]],
        ["new_facility", "planned_capacity_mw", "operational_status"],
        queries, sources_ok, sources_bad, g_res.get("model") or "", gemini_calls,
        extracted, new_staged, dup_count, 0, 1 if new_staged == 0 else 0, dur_ms, note,
    )
    return {
        "status": "succeeded" if sources_ok > 0 else "failed",
        "items_scanned": len(uniq_items),
        "items_staged": new_staged,
        "conflicts_found": 0,
        "errors_count": errors,
        "gemini_calls": gemini_calls,
        "summary": {
            "sources_accessed": sources_ok,
            "sources_unavailable": sources_bad,
            "search_queries": queries,
            "candidate_mentions_extracted": extracted,
            "genuinely_new_facilities_staged": new_staged,
            "duplicates_skipped": dup_count,
            "gemini_model": g_res.get("model"),
            "gemini_search_grounding_note": "Gemini built-in google_search returned HTTP 429 on this key tier; live discovery used Google News RSS + permitted directories + Gemini JSON extraction.",
            "directories": dir_details,
        },
    }


def _run_workflow_b(conn: sqlite3.Connection, exec_id: int) -> Dict[str, Any]:
    """
    WF-B: Meaningful research change detection (NEVER stages hash-only corrections!).
    1. Monitors public operator web_url entries (excluding Drive & rate-limited DCM).
    2. Hash changes are logged strictly in source_monitoring_events.
    3. On change (or first meaningful scan), extracts actual HTML/PDF text (lxml/pypdf),
       loads targeted V8 facility context, calls Gemini to extract factual observations,
       compares every observation via the 11-class comparison engine, and stages ONLY
       genuinely new/changed factual observations with exact supporting passages.
    """
    t0 = time.monotonic()
    # Rotate through national inventory by excluding facilities attempted within this queue cycle
    recent_ids = [r[0] for r in conn.execute("SELECT DISTINCT canonical_entity_id FROM research_task_queue WHERE last_attempted_at IS NOT NULL ORDER BY last_attempted_at DESC LIMIT 20").fetchall()]
    batch = re_eng.get_priority_research_batch(limit=2, exclude_ids=recent_ids)
    sources_ok = 0
    sources_bad = 0
    gemini_calls = 0
    extracted_total = 0
    genuinely_new = 0
    dup_or_same = 0
    conflicts = 0
    no_result = 0
    errors = 0
    fac_names = []
    model_used = ""

    for row in batch:
        cid = row["canonical_entity_id"]
        ctx = re_eng.build_facility_context(cid)
        if not ctx.get("found") or not ctx.get("web_url"):
            continue
        fac_names.append(ctx["entity_name"])
        clean_u = ctx["web_url"].split("#", 1)[0].strip()
        prev = conn.execute(
            "SELECT content_hash, etag FROM source_retrieval_history WHERE url=? AND accessible=1 ORDER BY id DESC LIMIT 1",
            (clean_u,),
        ).fetchone()
        res = _safe_http_get(clean_u, timeout=10.0, respect_robots=True, etag=None)
        conn.execute(
            "INSERT INTO source_retrieval_history(source_key, url, http_status, accessible, content_hash, etag, size_bytes, classification, error_message, retrieved_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (f"fac:{cid}", clean_u, res["status_code"], 1 if res["ok"] else 0, res["content_hash"], res.get("etag"), res.get("size_bytes"), res["classification"], res["error"], _now_iso()),
        )
        if not res["ok"]:
            sources_bad += 1
            errors += 1
            _log_error(conn, "B", exec_id, "source_access", f"{ctx['entity_name']}: {res['error']}")
            continue
        sources_ok += 1

        # Log hash monitoring internally — NEVER as a scientific correction!
        if prev and prev["content_hash"] and res["content_hash"] and prev["content_hash"] != res["content_hash"]:
            dkey_m = _sha256_text(f"MON:{cid}:{res['content_hash']}")
            conn.execute(
                """
                INSERT OR IGNORE INTO source_monitoring_events(
                    dedup_key, workflow_code, canonical_entity_id, facility_name, url, event_type,
                    old_hash, new_hash, meaningful_change, note, detected_at
                ) VALUES (?,?,?,?,?, 'content_hash_changed', ?,?, 0, 'Internal monitoring signal; checked with Gemini for factual changes.', ?)
                """,
                (dkey_m, "B", cid, ctx["entity_name"], clean_u, prev["content_hash"][:12], res["content_hash"][:12], _now_iso()),
            )

        # Download raw bytes cleanly with configurable PDF cap (12 MB) for official operator reports
        try:
            with httpx.Client(timeout=20.0, follow_redirects=True, headers={"User-Agent": SAFE_USER_AGENT}) as client:
                raw_resp = client.get(clean_u)
            ctype = raw_resp.headers.get("content-type", "")
            cap_bytes = re_eng.MAX_PDF_BYTES if ("pdf" in ctype.lower() or raw_resp.content[:5] == b"%PDF-") else MAX_FETCH_BYTES
            doc_text = re_eng.extract_clean_text_from_bytes(raw_resp.content[:cap_bytes], ctype)
        except Exception:
            doc_text = res.get("text", "")

        if len(doc_text.strip()) < 80 or gemini_calls >= GEMINI_MAX_CALLS_PER_RUN:
            no_result += 1
            continue

        g = re_eng.gemini_extract_facility_observations(ctx, doc_text, clean_u, ctx["entity_name"])
        gemini_calls += 1
        model_used = g.get("model") or model_used
        obs_list = g.get("observations") or []
        extracted_total += len(obs_list)
        if not obs_list:
            no_result += 1
            continue

        for ob in obs_list:
            cmp = re_eng.compare_observation_against_db(ob, ctx, clean_u)
            ccls = cmp["comparison_class"]
            if ccls in ("no_change", "duplicate", "corroborating_source", "unsupported"):
                dup_or_same += 1
                continue
            if ccls == "conflict":
                conflicts += 1
                conn.execute(
                    "INSERT INTO scientific_conflicts(canonical_entity_id, parameter_key, existing_value, conflicting_value, existing_source, conflicting_source, notes, status, detected_at) VALUES (?,?,?,?,NULL,?,?,'open',?)",
                    (cid, ob["parameter_key"], cmp.get("existing_value"), ob["value_text"], clean_u, cmp["reason_new"], _now_iso()),
                )
            if cmp["is_genuinely_new"]:
                dkey = _sha256_text(f"B_FACT:{cid}:{ob['parameter_key']}:{ob['value_text']}:{clean_u}")
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO proposed_corrections(
                        dedup_key, workflow_code, canonical_entity_id, facility_name, parameter_key,
                        existing_value, proposed_value, unit, reporting_period, measurement_boundary,
                        source_url, reason, review_status, comparison_class, reason_new, source_title,
                        supporting_passage, gemini_model, verification_limitations, created_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?, 'pending', ?,?,?,?,?,?,?)
                    """,
                    (
                        dkey, "B", cid, ctx["entity_name"], ob["parameter_key"],
                        cmp.get("existing_value"), ob["value_text"], ob.get("unit"),
                        ob.get("reporting_period"), ob.get("measurement_boundary"),
                        clean_u, cmp["reason_new"], ccls, cmp["reason_new"],
                        f"Official source: {ctx['entity_name']}", ob.get("supporting_passage"),
                        g.get("model"), f"Passage overlap={ob.get('grounding_overlap')}; requires human verification.", _now_iso(),
                    ),
                )
                if cur.rowcount:
                    genuinely_new += 1

    dur_ms = int((time.monotonic() - t0) * 1000)
    note = f"Inspected {len(fac_names)} public operator sources with real HTML/PDF text extraction + Gemini ({model_used or 'none'}): extracted {extracted_total}, genuinely new={genuinely_new}, existing/no-change={dup_or_same}, conflicts={conflicts}, no-result={no_result}."
    _record_activity(
        conn, exec_id, "B", "Detect meaningful factual changes from public operator HTML/PDFs",
        fac_names, ["operational_it_mw", "pue", "wue", "cooling_technology", "commissioning_date"],
        [r.get("web_url") or "" for r in batch if r.get("web_url")],
        sources_ok, sources_bad, model_used, gemini_calls,
        extracted_total, genuinely_new, dup_or_same, conflicts, no_result, dur_ms, note,
    )
    return {
        "status": "succeeded" if sources_ok > 0 else "failed",
        "items_scanned": len(fac_names),
        "items_staged": genuinely_new,
        "conflicts_found": conflicts,
        "errors_count": errors,
        "gemini_calls": gemini_calls,
        "summary": {
            "facilities_investigated": fac_names,
            "sources_accessed": sources_ok,
            "sources_unavailable": sources_bad,
            "observations_extracted": extracted_total,
            "genuinely_new_observations": genuinely_new,
            "existing_or_no_change": dup_or_same,
            "conflicts": conflicts,
            "no_result_attempts": no_result,
            "gemini_model": model_used,
            "note": "Content hashes are logged strictly in source_monitoring_events; never staged as scientific corrections.",
        },
    }


def _run_workflow_c(conn: sqlite3.Connection, exec_id: int) -> Dict[str, Any]:
    """
    WF-C: Active missing scientific parameter recovery!
    1. Selects high-priority operating facilities with verified MW and missing PUE/WUE/cooling/water/electricity.
    2. Runs targeted live Google News RSS queries for each facility + missing parameters.
    3. Extracts factual observations using Gemini against the facility's targeted V8 context.
    4. Compares via 11-class engine and stages genuinely new evidence ONLY.
    5. Explicitly logs 'Research attempted: no reliable new information found.' when nothing reliable turns up.
    """
    t0 = time.monotonic()
    # Rotate through national inventory by excluding facilities attempted within this queue cycle
    recent_ids = [r[0] for r in conn.execute("SELECT DISTINCT canonical_entity_id FROM research_task_queue WHERE last_attempted_at IS NOT NULL ORDER BY last_attempted_at DESC LIMIT 20").fetchall()]
    batch = re_eng.get_priority_research_batch(limit=2, exclude_ids=recent_ids)
    queries: List[str] = []
    fac_names: List[str] = []
    params_checked: List[str] = []
    sources_ok = 0
    sources_bad = 0
    gemini_calls = 0
    extracted_total = 0
    genuinely_new = 0
    dup_or_same = 0
    conflicts = 0
    no_result = 0
    model_used = ""

    for row in batch:
        cid = row["canonical_entity_id"]
        ctx = re_eng.build_facility_context(cid)
        if not ctx.get("found"):
            continue
        fac_names.append(ctx["entity_name"])
        missing_top = ctx.get("missing_parameters", [])[:3]
        if not missing_top:
            continue
        params_checked.extend(missing_top)
        short_op = re.sub(r"[^A-Za-z0-9 ]", " ", (ctx.get("operator") or "").split("/")[0]).strip()
        short_op = " ".join(short_op.split()[:3]) or ctx["entity_name"].split("(")[0].strip()
        short_loc = ctx.get("district") or ctx.get("state_ut") or "India"
        q = f"{short_op} {short_loc} data center MW OR PUE OR cooling"
        queries.append(q)
        qr = re_eng.search_google_news_rss(q, max_results=4)
        if not qr["ok"]:
            sources_bad += 1
            no_result += 1
            continue
        sources_ok += 1
        snippets_text = "\n\n".join(f"TITLE: {it['title']}\nURL: {it['url']}\nDATE: {it['published_at']}\nSUMMARY: {it['snippet']}" for it in qr["results"])
        if not qr["results"] or gemini_calls >= GEMINI_MAX_CALLS_PER_RUN:
            no_result += 1
            for pk in missing_top[:1]:
                dkey_t = _sha256_text(f"TASK:{cid}:{pk}")
                conn.execute(
                    """
                    INSERT INTO research_task_queue(dedup_key, canonical_entity_id, facility_name, parameter_key, priority_score, attempts_count, last_attempted_at, last_outcome, status, created_at)
                    VALUES (?,?,?,?, 90, 1, ?, 'Research attempted: no reliable new information found.', 'no_new_info', ?)
                    ON CONFLICT(dedup_key) DO UPDATE SET attempts_count=attempts_count+1, last_attempted_at=excluded.last_attempted_at, last_outcome=excluded.last_outcome, status='no_new_info'
                    """,
                    (dkey_t, cid, ctx["entity_name"], pk, _now_iso(), _now_iso()),
                )
            continue

        top_url = qr["results"][0]["url"]
        top_title = qr["results"][0]["title"]
        g = re_eng.gemini_extract_facility_observations(ctx, snippets_text, top_url, top_title)
        gemini_calls += 1
        model_used = g.get("model") or model_used
        obs_list = g.get("observations") or []
        extracted_total += len(obs_list)

        found_new_for_fac = False
        if not g.get("ok"):
            _log_error(conn, "C", exec_id, "gemini_api_error", f"{ctx['entity_name']}: {g.get('error')}")
            no_result += 1
        for ob in obs_list:
            # 1. Match each observation back to its OWN RSS item URL (never blindly results[0]!)
            ob_url = top_url
            ob_title = top_title
            p_low = (ob.get("supporting_passage") or "").lower()
            best_score = -1
            for rit in qr["results"]:
                r_words = set(re.findall(r"[a-z0-9]{4,}", f"{rit['title']} {rit['snippet']}".lower()))
                p_words = set(re.findall(r"[a-z0-9]{4,}", p_low))
                sc = len(r_words & p_words)
                if sc > best_score:
                    best_score = sc
                    ob_url = rit["url"]
                    ob_title = rit["title"]

            # 2. Enforce strict scientific parameter taxonomy (MWp != MWh, commitment != capex, etc.)
            ob = re_eng.normalize_scientific_parameter(ob)

            # 3. Verify explicit facility identity (operator+city alone -> IDENTITY_UNRESOLVED!)
            id_ok, id_reason = re_eng.verify_explicit_facility_identity(ctx, ob.get("supporting_passage") or "", ob_title)
            if not id_ok:
                dup_or_same += 1  # accounted for in reconciliation!
                tkey_id = _sha256_text(f"FOLLOWUP_OBS:{cid}:{ob['parameter_key']}")
                conn.execute(
                    """
                    INSERT OR IGNORE INTO research_task_queue(
                        dedup_key, canonical_entity_id, facility_name, parameter_key, priority_score,
                        attempts_count, last_outcome, status, created_at
                    ) VALUES (?,?,?,?, 85, 0, ?, 'queued', ?)
                    """,
                    (tkey_id, cid, ctx["entity_name"], f"identity:{ob['parameter_key']}", f"Follow-up queued: {id_reason}", _now_iso()),
                )
                dkey = _sha256_text(f"C_UNRES:{cid}:{ob['parameter_key']}:{ob['value_text']}:{ob_url}")
                conn.execute(
                    """
                    INSERT OR IGNORE INTO extracted_observations(
                        dedup_key, workflow_code, canonical_entity_id, facility_name, parameter_key,
                        value_text, unit, reporting_period, measurement_boundary, evidence_classification,
                        source_url, source_title, supporting_passage, extraction_method, review_status,
                        comparison_class, reason_new, gemini_model, verification_limitations, extracted_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?, 'gemini_rss_lead', 'conflict', 'identity_unresolved', ?,?,?,?)
                    """,
                    (
                        dkey, "C", cid, ctx["entity_name"], ob["parameter_key"],
                        ob["value_text"], ob.get("unit"), ob.get("reporting_period"),
                        ob.get("measurement_boundary"), ob.get("evidence_classification"),
                        ob_url, ob_title, ob.get("supporting_passage"),
                        id_reason, g.get("model"),
                        "discovery_lead_only (RSS snippet, not primary document) AND IDENTITY_UNRESOLVED; blocked from facility-specific scientific approval.", _now_iso(),
                    ),
                )
                continue

            cmp = re_eng.compare_observation_against_db(ob, ctx, ob_url)
            ccls = cmp["comparison_class"]
            if ccls in ("no_change", "duplicate", "corroborating_source", "unsupported"):
                dup_or_same += 1
                continue
            if ccls == "conflict":
                conflicts += 1
            if cmp["is_genuinely_new"]:
                # Still mark RSS snippet clearly as discovery_lead_only until primary doc is verified
                dkey = _sha256_text(f"C_REC:{cid}:{ob['parameter_key']}:{ob['value_text']}:{ob_url}")
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO extracted_observations(
                        dedup_key, workflow_code, canonical_entity_id, facility_name, parameter_key,
                        value_text, unit, reporting_period, measurement_boundary, evidence_classification,
                        source_url, source_title, supporting_passage, extraction_method, review_status,
                        comparison_class, reason_new, gemini_model, verification_limitations, extracted_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?, 'gemini_rss_lead', 'pending', ?,?,?,?,?)
                    """,
                    (
                        dkey, "C", cid, ctx["entity_name"], ob["parameter_key"],
                        ob["value_text"], ob.get("unit"), ob.get("reporting_period"),
                        ob.get("measurement_boundary"), ob.get("evidence_classification"),
                        ob_url, ob_title, ob.get("supporting_passage"),
                        ccls, cmp["reason_new"], g.get("model"),
                        f"discovery_lead_only (passage overlap={ob.get('grounding_overlap')}); retrieve primary document before scientific approval.", _now_iso(),
                    ),
                )
                if cur.rowcount:
                    found_new_for_fac = True
                    genuinely_new += 1
                else:
                    dup_or_same += 1  # Already staged (idempotent duplicate counted explicitly!)

        if not found_new_for_fac:
            no_result += 1
        pk = missing_top[0]
        dkey_t = _sha256_text(f"TASK:{cid}:{pk}")
        outcome = "Recovered candidate evidence staged for review." if found_new_for_fac else "Research attempted: no reliable new information found."
        conn.execute(
            """
            INSERT INTO research_task_queue(dedup_key, canonical_entity_id, facility_name, parameter_key, priority_score, attempts_count, last_attempted_at, last_outcome, status, created_at)
            VALUES (?,?,?,?, 90, 1, ?, ?, ?, ?)
            ON CONFLICT(dedup_key) DO UPDATE SET attempts_count=attempts_count+1, last_attempted_at=excluded.last_attempted_at, last_outcome=excluded.last_outcome, status=excluded.status
            """,
            (dkey_t, cid, ctx["entity_name"], pk, _now_iso(), outcome, "recovered" if found_new_for_fac else "no_new_info", _now_iso()),
        )

    dur_ms = int((time.monotonic() - t0) * 1000)
    note = f"Researched {len(fac_names)} priority facilities ({len(queries)} live queries, Gemini={model_used or 'none'}): extracted {extracted_total}, genuinely new={genuinely_new}, existing/unsupported={dup_or_same}, no-result={no_result}."
    _record_activity(
        conn, exec_id, "C", "Recover missing scientific parameters for priority operating facilities",
        fac_names, sorted(set(params_checked)), queries,
        sources_ok, sources_bad, model_used, gemini_calls,
        extracted_total, genuinely_new, dup_or_same, conflicts, no_result, dur_ms, note,
    )
    return {
        "status": "succeeded",
        "items_scanned": len(fac_names),
        "items_staged": genuinely_new,
        "conflicts_found": conflicts,
        "errors_count": 0,
        "gemini_calls": gemini_calls,
        "summary": {
            "facilities_investigated": fac_names,
            "parameters_investigated": sorted(set(params_checked)),
            "queries_performed": queries,
            "observations_extracted": extracted_total,
            "genuinely_new_observations": genuinely_new,
            "existing_or_unsupported": dup_or_same,
            "no_result_attempts": no_result,
            "gemini_model": model_used,
            "note": "Missing parameter tasks are tracked in research_task_queue, separate from recovered observations.",
        },
    }


def _run_workflow_d(conn: sqlite3.Connection, exec_id: int) -> Dict[str, Any]:
    cc = cr.get_contrib_conn()
    scanned = 0
    staged = 0
    conflicts = 0
    try:
        events = _rows(cc.execute("SELECT * FROM n8n_integration_events WHERE processed_flag = 0 ORDER BY id ASC LIMIT 50"))
        for ev in events:
            scanned += 1
            ref = ev.get("reference_code")
            if ref:
                sub = cc.execute(
                    """
                    SELECT c.id, c.reference_code, c.category, c.canonical_entity_id, c.facility_name_snapshot,
                           c.parameter_key, c.existing_value_text, c.proposed_value_text, c.unit, c.reporting_period,
                           c.measurement_boundary, c.explanation,
                           (SELECT url FROM contribution_sources s WHERE s.contribution_id=c.id AND s.is_primary=1 LIMIT 1) AS src_url
                    FROM contributions c WHERE c.reference_code = ?
                    """,
                    (ref,),
                ).fetchone()
                if sub:
                    s = dict(sub)
                    flags = []
                    if s.get("src_url"):
                        ok, reason = _validate_safe_public_url(s["src_url"])
                        if not ok:
                            flags.append(f"invalid_source_url:{reason}")
                    inj = _detect_prompt_injection(s.get("explanation") or "")
                    if inj:
                        flags.append("prompt_injection_pattern_detected")
                        conflicts += 1
                    dkey = _sha256_text(f"D:{ev['id']}:{ref}")
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO validation_findings(
                            dedup_key, workflow_code, severity, finding_type, target_ref, message, details_json, status, created_at
                        ) VALUES (?,?,?,?,?,?,?,'open',?)
                        """,
                        (
                            dkey,
                            "D",
                            "warning" if flags else "info",
                            "community_triage",
                            ref,
                            f"Triaged {ev['event_type']} for {ref}: {'; '.join(flags) if flags else 'ready for human review'}",
                            json.dumps({"category": s["category"], "flags": flags, "has_entity": bool(s["canonical_entity_id"])}),
                            _now_iso(),
                        ),
                    )
                    if cur.rowcount:
                        staged += 1
            cc.execute("UPDATE n8n_integration_events SET processed_flag = 1 WHERE id = ?", (ev["id"],))
        cc.commit()
    finally:
        cc.close()
    return {
        "status": "succeeded",
        "items_scanned": scanned,
        "items_staged": staged,
        "conflicts_found": conflicts,
        "errors_count": 0,
        "summary": {"events_processed": scanned, "triage_findings_created": staged, "security_flags": conflicts, "note": "No contributor emails sent to external AI; no emails sent; no auto-approval."},
    }


def _run_workflow_e(conn: sqlite3.Connection, exec_id: int, url_override: Optional[str] = None) -> Dict[str, Any]:
    target = (url_override or "").strip()
    if not target:
        row = conn.execute("SELECT url FROM source_registry WHERE authority_level='official' ORDER BY RANDOM() LIMIT 1").fetchone()
        target = row["url"] if row else "https://cea.nic.in/"
    res = _safe_http_get(target, timeout=6.0, respect_robots=True)
    inj = _detect_prompt_injection(res.get("text", "")[:5000])
    classification = "potential_conflict" if inj else ("ready_for_human_review" if res["ok"] else "source_unavailable")
    conn.execute(
        "INSERT INTO source_retrieval_history(source_key, url, http_status, accessible, content_hash, etag, size_bytes, classification, error_message, retrieved_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("verifier", target, res["status_code"], 1 if res["ok"] else 0, res["content_hash"], res.get("etag"), res.get("size_bytes"), classification, res["error"], _now_iso()),
    )
    return {
        "status": "succeeded" if res["ok"] else "partial",
        "items_scanned": 1,
        "items_staged": 0,
        "conflicts_found": 1 if inj else 0,
        "errors_count": 0 if res["ok"] else 1,
        "summary": {"url": target, "http_status": res["status_code"], "classification": classification, "prompt_injection_flags": inj, "note": "Automated checks never replace human scientific verification."},
    }


def _load_accepted_env_baseline(code: str) -> List[Dict[str, Any]]:
    """Read-only loader for accepted V8 environmental baselines used by WF-F, WF-G, WF-H comparison."""
    v8_path = Path(__file__).resolve().parent.parent / "data/private_research/India_Data_Center_Map_v8.db"
    records: List[Dict[str, Any]] = []
    if not v8_path.exists():
        return records
    try:
        v8 = sqlite3.connect(f"file:{v8_path.as_posix()}?mode=ro", uri=True)
        v8.row_factory = sqlite3.Row
        if code == "G":
            row = v8.execute(
                "SELECT latitude, longitude, climatology_period, t2m_mean_c, rh2m_pct "
                "FROM v8_regional_climate_datasets WHERE city_hub='Hyderabad' AND month_code='ANN' LIMIT 1"
            ).fetchone()
            if row:
                geo = f"point({round(float(row['latitude']), 3)},{round(float(row['longitude']), 3)})"
                period = str(row["climatology_period"] or "")
                records.append({"parameter": "T2M", "unit": "C", "reporting_period": period, "geographic_boundary": geo, "value": float(row["t2m_mean_c"]), "dataset_id": "NASA_POWER_CLIMATOLOGY"})
                records.append({"parameter": "RH2M", "unit": "%", "reporting_period": period, "geographic_boundary": geo, "value": float(row["rh2m_pct"]), "dataset_id": "NASA_POWER_CLIMATOLOGY"})
        elif code == "H":
            # Accepted CEA CO2 Baseline Database v22.0 (Aug 2026) — FY 2025-26 All-India Grid (LIT-07)
            records.extend([
                {"parameter": "weighted_average_ef", "unit": "tCO2/MWh", "reporting_period": "FY 2025-26", "geographic_boundary": "All-India Grid", "value": 0.675, "dataset_id": "CEA_CO2_BASELINE_V22"},
                {"parameter": "operating_margin_ef", "unit": "tCO2/MWh", "reporting_period": "FY 2025-26", "geographic_boundary": "All-India Grid", "value": 0.963, "dataset_id": "CEA_CO2_BASELINE_V22"},
                {"parameter": "build_margin_ef", "unit": "tCO2/MWh", "reporting_period": "FY 2025-26", "geographic_boundary": "All-India Grid", "value": 0.446, "dataset_id": "CEA_CO2_BASELINE_V22"},
            ])
        v8.close()
    except Exception:
        pass
    return records


def _run_env_portal_check(conn: sqlite3.Connection, code: str, exec_id: int, source_keys: Tuple[str, ...], note: str) -> Dict[str, Any]:
    """
    Phase 22H Final Environmental Monitoring (WF-F CGWB, WF-G NASA POWER/IMD, WF-H CEA):
    - Retrieves permitted live sources via DNS-pinned secure_fetch (trusted certifi CA bundle, TLS strict).
    - Separates NASA POWER 12 monthly values from official ANN (never averages ANN into months).
    - Compares EVERY extracted observation against accepted V8 baselines.
    - Deduplicates using full scientific identity (dataset + geo + param + unit + period + version + value).
    - Stores COMPLETE valid JSON (zero truncation) with full validated metadata preserved.
    """
    t0 = time.monotonic()
    placeholders = ",".join("?" for _ in source_keys)
    sources = _rows(conn.execute(f"SELECT * FROM source_registry WHERE source_key IN ({placeholders})", source_keys))
    from . import environmental_ingestion as env_ing

    baseline_records = _load_accepted_env_baseline(code)
    # Include official CEA CO2 Baseline v22.0 PDF document URL (not only homepage!) for WF-H
    source_targets: List[Dict[str, str]] = [dict(s) for s in sources]
    if code == "H":
        source_targets.append({
            "source_key": "energy_cea_co2_v22_pdf",
            "name": "CEA CO2 Baseline Database v22.0 (Official PDF)",
            "url": "https://cea.nic.in/api/cdm-report-version/view-pdf/en/82",
        })

    scanned = 0
    ok_count = 0
    errors = 0
    staged_announcements = 0
    dataset_obs_inserted = 0
    dataset_obs_deduped = 0
    genuinely_new_count = 0
    comp_counts: Dict[str, int] = {
        "existing_observation": 0,
        "newly_discovered_observation": 0,
        "new_reporting_period": 0,
        "revised_observation": 0,
        "conflicting_observation": 0,
        "incomplete_metadata": 0,
        "announcement_only": 0,
    }
    queries: List[str] = []
    results = []
    extra_notes: List[str] = []
    domain_map = {"F": "groundwater", "G": "climate", "H": "carbon"}
    domain = domain_map.get(code, "environmental")

    for s in source_targets:
        scanned += 1
        check_url = s["url"]
        if s["source_key"] == "env_nasa_power":
            check_url = f"{s['url']}?parameters=T2M,RH2M&community=RE&longitude=78.4867&latitude=17.3850&format=JSON"
        ing = env_ing.fetch_and_ingest_environmental_source(
            check_url,
            source_name=s["name"],
            domain=domain,
            max_bytes=8 * 1024 * 1024,
            timeout_s=12.0,
            baseline_records=baseline_records,
        )
        obs_list = ing.get("observations") or []
        hist_key = s["source_key"] if any(x["source_key"] == s["source_key"] for x in sources) else "energy_cea"
        if any(x["source_key"] == s["source_key"] for x in sources):
            conn.execute(
                "INSERT INTO source_retrieval_history(source_key, url, http_status, accessible, content_hash, etag, size_bytes, classification, error_message, retrieved_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (hist_key, check_url, ing.get("http_status") or (200 if ing["ok"] else None), 1 if ing["ok"] else 0, _sha256_text(check_url + str(len(obs_list))), None, ing.get("bytes_read", 0), ing.get("classification"), ing.get("error"), _now_iso()),
            )
            conn.execute("UPDATE source_registry SET last_checked_at=?, last_status_code=? WHERE source_key=?", (_now_iso(), ing.get("http_status") or (200 if ing["ok"] else None), hist_key))

        if ing["ok"]:
            ok_count += 1
            if not obs_list:
                comp_counts["announcement_only"] += 1
            for obs in obs_list[:15]:
                row_meta = obs.get("row") or obs.get("raw_row") or {}
                num_vals = obs.get("numeric_values") or {}
                is_pdf_mention = obs.get("classification") == "preliminary_unverified_mention" or bool(obs.get("context_excerpt") and "matched_value" in obs)

                if code == "F":
                    vcheck = env_ing.validate_cgwb_observation({
                        "assessment_year": obs.get("reporting_period") or row_meta.get("assessment_year"),
                        "state_ut": obs.get("state_ut") or row_meta.get("state_ut"),
                        "district": obs.get("district") or row_meta.get("district"),
                        "total_extraction": num_vals.get("total_extraction"),
                        "extractable_resource": num_vals.get("extractable_resource"),
                        "stage_pct": num_vals.get("stage_pct"),
                        "category": obs.get("category") or row_meta.get("category"),
                        "unit": obs.get("unit"),
                        "source_url": obs.get("source_url") or check_url,
                    })
                elif code == "G":
                    vcheck = env_ing.validate_climate_observation({
                        "location": obs.get("geographic_boundary") or row_meta.get("location") or "",
                        "period": obs.get("reporting_period") or row_meta.get("period") or "",
                        "parameter": obs.get("parameter") or "",
                        "unit": obs.get("unit") or "",
                        "dataset_version": obs.get("dataset_version") or "",
                        "observation_basis": obs.get("observation_basis") or "",
                        "source_url": obs.get("source_url") or check_url,
                    })
                else:
                    vcheck = env_ing.validate_cea_observation({
                        "financial_year": obs.get("reporting_period") or row_meta.get("financial_year") or row_meta.get("year"),
                        "publication_version": obs.get("dataset_version") or row_meta.get("publication_version") or "",
                        "factor_type": obs.get("factor_type") or row_meta.get("factor_type") or "",
                        "value": obs.get("observed_value") if obs.get("observed_value") is not None else num_vals.get("emission_factor_tco2_mwh"),
                        "unit": obs.get("unit") or "",
                        "grid_boundary": obs.get("grid_boundary") or obs.get("geographic_boundary") or "",
                        "source_url": obs.get("source_url") or check_url,
                    })

                cmp_res = env_ing.compare_observation_to_baseline(
                    obs,
                    baseline_records,
                    metadata_valid=bool(vcheck["valid_for_staging"]) and not is_pdf_mention,
                )
                cstatus = cmp_res["comparison_status"]
                comp_counts[cstatus] = comp_counts.get(cstatus, 0) + 1
                if cstatus in ("newly_discovered_observation", "new_reporting_period", "revised_observation"):
                    genuinely_new_count += 1

                obs_enriched = dict(obs)
                obs_enriched["domain_validation"] = vcheck
                obs_enriched["baseline_comparison"] = cmp_res
                obs_enriched["comparison_status"] = cstatus
                obs_enriched["evidence_stage"] = (
                    "preliminary_unverified_mention" if is_pdf_mention
                    else ("validated_metadata_complete" if vcheck["valid_for_staging"] else "preliminary_metadata_incomplete")
                )

                # Scientific identity deduplication key (dataset + geo + param + unit + period + version + value)
                dkey = "ENVOBS:" + env_ing.build_observation_dedup_key(obs_enriched)
                if obs.get("monthly_observations") is not None:
                    val_summary = (
                        f"{obs.get('parameter')} ANN={obs.get('official_annual_value')} {obs.get('unit') or ''} "
                        f"(months={obs.get('monthly_count')}, weighted={obs.get('derived_day_weighted_annual_mean')})"
                    )
                else:
                    val_summary = f"value={obs.get('observed_value') or obs.get('matched_value') or num_vals}"
                obs_msg = f"[{domain.upper()} | {cstatus}] {s['name']}: {val_summary}"

                # Store COMPLETE valid JSON — NEVER slice JSON string!
                full_json = json.dumps(obs_enriched, ensure_ascii=False)
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO validation_findings(dedup_key, workflow_code, severity, finding_type, target_ref, message, details_json, status, created_at)
                    VALUES (?,?, 'info', 'environmental_dataset_observation', ?, ?, ?, 'open', ?)
                    """,
                    (dkey, code, obs.get("source_url") or check_url, obs_msg[:400], full_json, _now_iso()),
                )
                if cur.rowcount:
                    dataset_obs_inserted += 1
                else:
                    dataset_obs_deduped += 1

            if s["source_key"] == "env_nasa_power" and obs_list:
                extra_notes.append(
                    f"NASA POWER live JSON parsed: {len(obs_list)} parameters (12 monthly values separated from official ANN; reanalysis/climatology, NOT station observation)."
                )
        else:
            errors += 1
            _log_error(conn, code, exec_id, "source_access", f"{s['name']}: {ing.get('error')}")
        results.append({
            "source": s["name"],
            "url": check_url,
            "status": ing.get("http_status") or (200 if ing["ok"] else None),
            "accessible": ing["ok"],
            "classification": ing.get("classification"),
            "numerical_observations": len(obs_list),
            "error": ing.get("error"),
        })

    # Real publication discovery via Google News RSS (always stored separately as announcements!)
    rss_q = {
        "F": '"Central Ground Water Board" OR CGWB groundwater assessment India 2025 OR 2026',
        "G": '"IMD" India climate rainfall report 2026',
        "H": '"Central Electricity Authority" "CO2 Baseline" OR "emission factor" India 2025 OR 2026',
    }.get(code)
    if rss_q:
        queries.append(rss_q)
        qr = re_eng.search_google_news_rss(rss_q, max_results=3)
        if qr["ok"]:
            for it in qr["results"]:
                dkey = _sha256_text(f"ENV:{code}:{it['url']}")
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO validation_findings(dedup_key, workflow_code, severity, finding_type, target_ref, message, details_json, status, created_at)
                    VALUES (?,?, 'info', 'environmental_release_watch', ?, ?, ?, 'open', ?)
                    """,
                    (dkey, code, it["url"], f"New/recent {code} announcement: {it['title']}", json.dumps({"publisher": it["publisher"], "published_at": it["published_at"], "url": it["url"], "comparison_status": "announcement_only"}, ensure_ascii=False), _now_iso()),
                )
                if cur.rowcount:
                    staged_announcements += 1

    dur_ms = int((time.monotonic() - t0) * 1000)
    full_note = (
        f"{note} {' '.join(extra_notes)} "
        f"Dataset obs inserted: {dataset_obs_inserted} (deduped: {dataset_obs_deduped}); "
        f"genuinely new/revised/new-period: {genuinely_new_count}; "
        f"announcements staged (separate): {staged_announcements}."
    ).strip()
    _record_activity(
        conn, exec_id, code, f"Environmental/Energy dataset ingestion & baseline comparison ({code})",
        [], [s["source_key"] for s in source_targets], queries,
        ok_count, errors, "", 0,
        dataset_obs_inserted + dataset_obs_deduped,
        genuinely_new_count,
        comp_counts["existing_observation"],  # DISJOINT scientific count — NEVER add deduped_db_count!
        comp_counts["conflicting_observation"],
        1 if (dataset_obs_inserted == 0 and staged_announcements == 0 and genuinely_new_count == 0 and comp_counts["existing_observation"] == 0 and comp_counts["incomplete_metadata"] == 0) else 0,
        dur_ms, full_note,
        existing_count=comp_counts["existing_observation"],
        incomplete_metadata_count=comp_counts["incomplete_metadata"],
        unsupported_or_unresolved_count=0,
        inserted_db_count=dataset_obs_inserted,
        deduped_db_count=dataset_obs_deduped,
    )
    return {
        "status": "succeeded" if ok_count == scanned else ("partial" if ok_count > 0 else "failed"),
        "items_scanned": scanned,
        "items_staged": staged_announcements + dataset_obs_inserted,
        "conflicts_found": comp_counts["conflicting_observation"],
        "errors_count": errors,
        "summary": {
            "sources": results,
            "search_queries": queries,
            "dataset_observations_inserted": dataset_obs_inserted,
            "numerical_dataset_observations_staged": dataset_obs_inserted,
            "dataset_observations_deduped": dataset_obs_deduped,
            "genuinely_new_or_revised_count": genuinely_new_count,
            "comparison_breakdown": comp_counts,
            "new_announcements_staged": staged_announcements,
            "auto_published": False,
            "note": full_note,
        },
    }


def _run_workflow_i(conn: sqlite3.Connection, exec_id: int) -> Dict[str, Any]:
    """Query OpenAlex & Crossref, match against existing registers, retrieve open abstracts/PDFs, and analyze via Gemini."""
    t0 = time.monotonic()
    scanned = 0
    staged = 0
    errors = 0
    # 1. OpenAlex (exact phrase + relevance + sensible year filter, including abstract_inverted_index)
    oa_res = _safe_http_get(
        'https://api.openalex.org/works?search=%22data%20center%22%20(water%20OR%20PUE%20OR%20WUE%20OR%20cooling)&filter=publication_year:2019-2026&per-page=5',
        timeout=12.0,
        respect_robots=False,
    )
    if oa_res["ok"]:
        try:
            data = json.loads(oa_res["text"])
            for w in data.get("results", [])[:5]:
                scanned += 1
                title = _sanitize_text(w.get("title"), 300)
                if not title:
                    continue
                doi = _sanitize_text(w.get("doi"), 200) or None
                dkey = _sha256_text(f"DOI:{doi.lower()}" if doi else f"TITLE:{title.lower()}")
                authors = ", ".join(a.get("author", {}).get("display_name", "") for a in (w.get("authorships") or [])[:5] if a.get("author", {}).get("display_name"))
                abs_txt = lit_eng._reconstruct_openalex_abstract(w.get("abstract_inverted_index"))[:3000] or None
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO literature_items(
                        dedup_key, source_api, doi, title, authors_text, publication_year, source_url, research_category, abstract_snippet, review_status, discovered_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,'pending',?)
                    """,
                    (dkey, "openalex", doi, title, authors[:300] or None, w.get("publication_year"), doi or w.get("id"), "energy_water_india", abs_txt, _now_iso()),
                )
                if cur.rowcount:
                    staged += 1
        except Exception as exc:
            errors += 1
            _log_error(conn, "I", exec_id, "parse_error", f"OpenAlex parse error: {exc}")
    else:
        errors += 1
        _log_error(conn, "I", exec_id, "source_access", f"OpenAlex: {oa_res['error']}")

    # 2. Crossref (relevance-ranked data center query + year sanity guard)
    cr_res = _safe_http_get(
        "https://api.crossref.org/works?query.bibliographic=%22data+center%22+cooling+water+PUE&rows=5&filter=from-pub-date:2019-01-01,until-pub-date:2026-12-31",
        timeout=12.0,
        respect_robots=False,
    )
    if cr_res["ok"]:
        try:
            items = json.loads(cr_res["text"]).get("message", {}).get("items", [])
            for it in items[:5]:
                scanned += 1
                title_list = it.get("title") or []
                title = _sanitize_text(title_list[0] if title_list else "", 300)
                if not title:
                    continue
                doi = _sanitize_text(it.get("DOI"), 200) or None
                dkey = _sha256_text(f"DOI:https://doi.org/{doi.lower()}" if doi else f"TITLE:{title.lower()}")
                yr = None
                try:
                    yr = int((it.get("issued", {}).get("date-parts") or [[None]])[0][0])
                except Exception:
                    yr = None
                authors = ", ".join(f"{a.get('given', '')} {a.get('family', '')}".strip() for a in (it.get("author") or [])[:5])
                abs_txt = lit_eng._strip_jats_xml(it.get("abstract"))[:3000] or None
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO literature_items(
                        dedup_key, source_api, doi, title, authors_text, publication_year, source_url, research_category, abstract_snippet, review_status, discovered_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,'pending',?)
                    """,
                    (dkey, "crossref", doi, title, authors[:300] or None, yr, f"https://doi.org/{doi}" if doi else it.get("URL"), "cooling_pue_water", abs_txt, _now_iso()),
                )
                if cur.rowcount:
                    staged += 1
        except Exception as exc:
            errors += 1
            _log_error(conn, "I", exec_id, "parse_error", f"Crossref parse error: {exc}")
    else:
        errors += 1
        _log_error(conn, "I", exec_id, "source_access", f"Crossref: {cr_res['error']}")

    # 3. Match, retrieve open content, and run bounded Gemini analysis on unanalyzed papers
    existing_index = lit_eng.build_existing_literature_index(conn)
    pending_analysis = _rows(conn.execute("SELECT id FROM literature_items WHERE analyzed_at IS NULL ORDER BY id ASC LIMIT 5"))
    gemini_calls = 0
    full_text_cnt = 0
    abstract_cnt = 0
    meta_only_cnt = 0
    dup_reviewed_cnt = 0
    last_model = ""
    for row in pending_analysis:
        try:
            res = lit_eng.enrich_and_analyze_literature_row(conn, int(row["id"]), existing_index=existing_index, use_gemini=True)
            if res.get("gemini_model") and "none" not in str(res["gemini_model"]).lower() and res["gemini_model"] != "skipped":
                gemini_calls += 1
                last_model = str(res["gemini_model"])
            if res.get("is_already_reviewed"):
                dup_reviewed_cnt += 1
            d = res.get("analysis_depth")
            if d == "full_text":
                full_text_cnt += 1
            elif d == "abstract_only":
                abstract_cnt += 1
            else:
                meta_only_cnt += 1
        except Exception as exc:
            errors += 1
            _log_error(conn, "I", exec_id, "literature_analysis_error", f"LIT #{row['id']}: {str(exc)[:180]}")

    dur_ms = int((time.monotonic() - t0) * 1000)
    note = (
        f"WF-I scanned {scanned} works ({staged} new), analyzed {len(pending_analysis)} "
        f"(full-text={full_text_cnt}, abstract-only={abstract_cnt}, metadata-only={meta_only_cnt}, "
        f"already-reviewed={dup_reviewed_cnt}, Gemini calls={gemini_calls}). Papers never auto-modify AEC-PI equations."
    )
    _record_activity(
        conn, exec_id, "I",
        "Scientific literature discovery, existing-register matching & Gemini analysis",
        [], ["M1-M8 literature"], ["OpenAlex data center water/PUE/WUE", "Crossref cooling/water/PUE"],
        2 if errors == 0 else 1, errors, last_model or "gemini-3.1-flash-lite",
        gemini_calls, len(pending_analysis), staged, dup_reviewed_cnt, 0, meta_only_cnt, dur_ms, note,
    )

    return {
        "status": "succeeded" if errors == 0 else ("partial" if scanned > 0 else "failed"),
        "items_scanned": scanned,
        "items_staged": staged,
        "conflicts_found": 0,
        "errors_count": errors,
        "gemini_calls": gemini_calls,
        "summary": {
            "works_scanned": scanned,
            "new_unique_papers_staged": staged,
            "papers_analyzed": len(pending_analysis),
            "full_text_analyzed": full_text_cnt,
            "abstract_only_analyzed": abstract_cnt,
            "metadata_only": meta_only_cnt,
            "already_reviewed_matches": dup_reviewed_cnt,
            "note": note,
        },
    }


def _run_workflow_j(conn: sqlite3.Connection, exec_id: int) -> Dict[str, Any]:
    """Real read-only data quality audit across V8 DB & Contributions DB."""
    findings = []
    v8c = _open_v8_ro()
    try:
        total_v8 = v8c.execute("SELECT COUNT(*) FROM map_entities").fetchone()[0]
        dup_ids = v8c.execute("SELECT COUNT(*) - COUNT(DISTINCT canonical_entity_id) FROM map_entities").fetchone()[0]
        zero_cap = v8c.execute("SELECT COUNT(*) FROM v8_verified_capacity_inventory WHERE operational_it_mw = 0").fetchone()[0]
        missing_src = v8c.execute("SELECT COUNT(*) FROM map_entities WHERE TRIM(COALESCE(web_url,''))='' AND TRIM(COALESCE(source_url,''))=''").fetchone()[0]
        non_public_with_coords = v8c.execute("SELECT COUNT(*) FROM map_entities WHERE public_marker=0 AND display_lat IS NOT NULL").fetchone()[0]
    finally:
        v8c.close()

    checks = [
        ("dup_canonical_ids", "critical" if dup_ids > 0 else "info", f"Duplicate canonical_entity_id count: {dup_ids}", {"count": dup_ids}),
        ("zero_capacity_check", "warning" if zero_cap > 0 else "info", f"Records with operational_it_mw = 0 (verify genuine zero vs missing): {zero_cap}", {"count": zero_cap}),
        ("missing_source_urls", "warning" if missing_src > 0 else "info", f"Records with no public source URL metadata: {missing_src} / {total_v8}", {"count": missing_src, "total": total_v8}),
        ("context_vs_public_pins", "info", f"Non-public-pin reference coordinates (academic/project/review context): {non_public_with_coords}", {"count": non_public_with_coords}),
    ]
    staged = 0
    for ftype, sev, msg, det in checks:
        dkey = _sha256_text(f"J:{_now_iso()[:10]}:{ftype}")
        cur = conn.execute(
            "INSERT OR IGNORE INTO validation_findings(dedup_key, workflow_code, severity, finding_type, target_ref, message, details_json, status, created_at) VALUES (?,?,?,?,?,?,?,'open',?)",
            (dkey, "J", sev, ftype, "India_Data_Center_Map_v8.db", msg, json.dumps(det), _now_iso()),
        )
        if cur.rowcount:
            staged += 1
        findings.append({"check": ftype, "severity": sev, "message": msg})
    return {
        "status": "succeeded",
        "items_scanned": total_v8,
        "items_staged": staged,
        "conflicts_found": sum(1 for c in checks if c[1] == "critical"),
        "errors_count": 0,
        "summary": {"total_v8_records": total_v8, "checks": findings},
    }


def _run_workflow_k(conn: sqlite3.Connection, exec_id: int) -> Dict[str, Any]:
    """SQLite-safe backup using Connection.backup(), SHA-256 manifest, isolated restore check, and retention."""
    bdir = _backups_dir()
    bdir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    folder = bdir / f"backup_{stamp}"
    folder.mkdir(parents=True, exist_ok=True)

    targets = [
        ("community_contributions_v1.db", cr._db_path()),
        ("research_automation_v1.db", _db_path()),
    ]
    manifest: Dict[str, Any] = {"created_at": _now_iso(), "files": []}
    total_size = 0

    for label, src_path in targets:
        if not src_path.exists():
            continue
        dst_path = folder / label
        src_c = sqlite3.connect(str(src_path), timeout=10.0)
        dst_c = sqlite3.connect(str(dst_path), timeout=10.0)
        try:
            src_c.backup(dst_c)
        finally:
            dst_c.close()
            src_c.close()
        sz = dst_path.stat().st_size
        total_size += sz
        manifest["files"].append({"name": label, "size_bytes": sz, "sha256": _sha256_file(dst_path)})

    # Copy workflow exports (JSON only; NEVER .env or credentials)
    if WORKFLOWS_EXPORT_DIR.exists():
        wf_dst = folder / "workflows"
        wf_dst.mkdir(exist_ok=True)
        for jf in sorted(WORKFLOWS_EXPORT_DIR.glob("*.json")):
            out_f = wf_dst / jf.name
            shutil.copy2(jf, out_f)
            sz = out_f.stat().st_size
            total_size += sz
            manifest["files"].append({"name": f"workflows/{jf.name}", "size_bytes": sz, "sha256": _sha256_file(out_f)})

    manifest_path = folder / "SHA256_manifest.json"
    manifest_bytes = json.dumps(manifest, indent=2).encode("utf-8")
    manifest_path.write_bytes(manifest_bytes)
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

    # Isolated restore verification
    restore_ok = True
    restore_notes = []
    with tempfile.TemporaryDirectory(prefix="p22_restore_verify_") as td:
        for entry in manifest["files"]:
            if not entry["name"].endswith(".db"):
                continue
            src_bk = folder / entry["name"]
            tmp_db = Path(td) / entry["name"]
            shutil.copy2(src_bk, tmp_db)
            chk_sha = _sha256_file(tmp_db)
            if chk_sha != entry["sha256"]:
                restore_ok = False
                restore_notes.append(f"{entry['name']}: SHA mismatch")
                continue
            c = sqlite3.connect(str(tmp_db))
            try:
                res = c.execute("PRAGMA integrity_check;").fetchone()[0]
                if res != "ok":
                    restore_ok = False
                restore_notes.append(f"{entry['name']}: integrity={res}")
            finally:
                c.close()

    conn.execute(
        "INSERT OR REPLACE INTO backup_records(backup_folder, files_json, total_size_bytes, manifest_sha256, restore_verified, restore_check_note, created_at) VALUES (?,?,?,?,?,?,?)",
        (folder.name, json.dumps(manifest["files"]), total_size, manifest_sha, 1 if restore_ok else 0, "; ".join(restore_notes), _now_iso()),
    )

    # Retention cleanup
    all_backups = sorted([p for p in bdir.iterdir() if p.is_dir() and p.name.startswith("backup_")], key=lambda p: p.name, reverse=True)
    pruned = 0
    for old in all_backups[MAX_BACKUP_RETENTION:]:
        shutil.rmtree(old, ignore_errors=True)
        pruned += 1

    return {
        "status": "succeeded" if restore_ok else "failed",
        "items_scanned": len(manifest["files"]),
        "items_staged": 1,
        "conflicts_found": 0,
        "errors_count": 0 if restore_ok else 1,
        "summary": {"backup_folder": folder.name, "files_backed_up": len(manifest["files"]), "total_size_bytes": total_size, "manifest_sha256": manifest_sha, "restore_verified": restore_ok, "restore_note": "; ".join(restore_notes), "pruned_old_backups": pruned},
    }


def _run_workflow_l(conn: sqlite3.Connection, exec_id: int) -> Dict[str, Any]:
    cc = cr.get_contrib_conn()
    try:
        pending_contrib = cc.execute("SELECT COUNT(*) FROM contributions WHERE status IN ('submitted','under_review','needs_evidence')").fetchone()[0]
        published_updates = cc.execute("SELECT COUNT(*) FROM approved_research_overlay WHERE approval_status='published'").fetchone()[0]
        approved_unpub = cc.execute("SELECT COUNT(*) FROM approved_research_overlay WHERE approval_status='approved'").fetchone()[0]
    finally:
        cc.close()

    data = {
        "period_label": datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("Week of %Y-%m-%d"),
        "pending_community_reviews": pending_contrib,
        "approved_not_yet_published": approved_unpub,
        "published_research_updates": published_updates,
        "pending_proposed_facilities": conn.execute("SELECT COUNT(*) FROM proposed_facilities WHERE review_status='pending'").fetchone()[0],
        "pending_proposed_corrections": conn.execute("SELECT COUNT(*) FROM proposed_corrections WHERE review_status='pending'").fetchone()[0],
        "pending_observations": conn.execute("SELECT COUNT(*) FROM extracted_observations WHERE review_status='pending'").fetchone()[0],
        "open_conflicts": conn.execute("SELECT COUNT(*) FROM scientific_conflicts WHERE status='open'").fetchone()[0],
        "open_audit_findings": conn.execute("SELECT COUNT(*) FROM validation_findings WHERE status='open'").fetchone()[0],
        "staged_literature": conn.execute("SELECT COUNT(*) FROM literature_items WHERE review_status='pending'").fetchone()[0],
        "unresolved_errors": conn.execute("SELECT COUNT(*) FROM automation_errors WHERE resolved=0").fetchone()[0],
        "latest_backup": dict(r) if (r := conn.execute("SELECT backup_folder, restore_verified, created_at FROM backup_records ORDER BY id DESC LIMIT 1").fetchone()) else None,
    }
    text = (
        f"{data['period_label']}: {data['pending_community_reviews']} pending community reviews, "
        f"{data['pending_proposed_facilities']} proposed facilities, "
        f"{data['pending_proposed_corrections']} proposed corrections, "
        f"{data['pending_observations']} staged parameter gaps/observations, "
        f"{data['staged_literature']} literature items, "
        f"{data['open_conflicts']} open conflicts, "
        f"{data['unresolved_errors']} unresolved errors, "
        f"{data['published_research_updates']} published updates."
    )
    conn.execute(
        "INSERT INTO weekly_summaries(period_label, summary_json, summary_text, created_at) VALUES (?,?,?,?)",
        (data["period_label"], json.dumps(data), text, _now_iso()),
    )
    return {
        "status": "succeeded",
        "items_scanned": 1,
        "items_staged": 1,
        "conflicts_found": data["open_conflicts"],
        "errors_count": 0,
        "summary": data,
    }


def execute_workflow(code: str, trigger_mode: str = "manual", url_override: Optional[str] = None) -> Dict[str, Any]:
    c = (code or "").strip().upper()
    if c not in VALID_WORKFLOW_CODES:
        raise HTTPException(status_code=404, detail=f"Unknown workflow code '{code}'.")
    conn = get_auto_conn()
    exec_id = None
    t0 = time.monotonic()
    try:
        wf = conn.execute("SELECT * FROM workflow_definitions WHERE code=?", (c,)).fetchone()
        if not wf:
            raise HTTPException(status_code=404, detail="Workflow not found.")
        if wf["paused"] == 1 and trigger_mode != "manual":
            return {"workflow_code": c, "status": "paused", "message": f"Workflow {c} is paused."}
        if wf["is_running"] == 1:
            raise HTTPException(status_code=409, detail=f"Workflow {c} is already running (overlap prevented).")

        now = _now_iso()
        conn.execute("UPDATE workflow_definitions SET is_running=1, updated_at=? WHERE code=?", (now, c))
        cur = conn.execute(
            "INSERT INTO workflow_executions(workflow_code, trigger_mode, status, started_at) VALUES (?,?,'running',?)",
            (c, trigger_mode, now),
        )
        exec_id = cur.lastrowid
        conn.commit()

        if c == "A":
            res = _run_workflow_a(conn, exec_id)
        elif c == "B":
            res = _run_workflow_b(conn, exec_id)
        elif c == "C":
            res = _run_workflow_c(conn, exec_id)
        elif c == "D":
            res = _run_workflow_d(conn, exec_id)
        elif c == "E":
            res = _run_workflow_e(conn, exec_id, url_override=url_override)
        elif c == "F":
            res = _run_env_portal_check(conn, "F", exec_id, ("env_cgwb",), "Preserves historical CGWB years; regional data never implies facility groundwater pumping.")
        elif c == "G":
            res = _run_env_portal_check(conn, "G", exec_id, ("env_nasa_power", "env_imd"), "Distinguishes NASA POWER climatology/reanalysis from IMD ground-station observations.")
        elif c == "H":
            res = _run_env_portal_check(conn, "H", exec_id, ("energy_cea",), "Distinguishes weighted-average, operating-margin, and build-margin factors and island grids.")
        elif c == "I":
            res = _run_workflow_i(conn, exec_id)
        elif c == "J":
            res = _run_workflow_j(conn, exec_id)
        elif c == "K":
            res = _run_workflow_k(conn, exec_id)
        else:
            res = _run_workflow_l(conn, exec_id)

        dur_ms = int((time.monotonic() - t0) * 1000)
        done_iso = _now_iso()
        conn.execute(
            """
            UPDATE workflow_executions
            SET status=?, finished_at=?, duration_ms=?, items_scanned=?, items_staged=?,
                conflicts_found=?, errors_count=?, summary_json=?
            WHERE id=?
            """,
            (res["status"], done_iso, dur_ms, res["items_scanned"], res["items_staged"], res["conflicts_found"], res["errors_count"], json.dumps(res["summary"]), exec_id),
        )
        conn.execute(
            "UPDATE workflow_definitions SET is_running=0, last_run_at=?, last_status=?, next_run_at=?, updated_at=? WHERE code=?",
            (done_iso, res["status"], _next_run_estimate(wf["schedule_cron"]), done_iso, c),
        )
        conn.commit()
        return {"execution_id": exec_id, "workflow_code": c, "duration_ms": dur_ms, **res}
    except HTTPException:
        raise
    except Exception as exc:
        if exec_id is not None:
            _log_error(conn, c, exec_id, type(exc).__name__, str(exc))
            conn.execute("UPDATE workflow_executions SET status='failed', finished_at=?, error_message=?, errors_count=1 WHERE id=?", (_now_iso(), _sanitize_text(str(exc), 400), exec_id))
        conn.execute("UPDATE workflow_definitions SET is_running=0, last_run_at=?, last_status='failed', updated_at=? WHERE code=?", (_now_iso(), _now_iso(), c))
        conn.commit()
        raise HTTPException(status_code=500, detail=f"Workflow {c} failed: {_sanitize_text(str(exc), 200)}") from exc
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Request Models & Router
# ---------------------------------------------------------------------------

class ProposedFacilityIn(BaseModel):
    facility_name: str
    operator: Optional[str] = None
    parent_company: Optional[str] = None
    state_ut: Optional[str] = None
    district: Optional[str] = None
    city: Optional[str] = None
    operational_status: Optional[str] = None
    planned_capacity_mw: Optional[float] = None
    operational_capacity_mw: Optional[float] = None
    source_url: str
    source_name: Optional[str] = None


class ProposedCorrectionIn(BaseModel):
    workflow_code: str = "B"
    canonical_entity_id: Optional[str] = None
    facility_name: Optional[str] = None
    parameter_key: str
    existing_value: Optional[str] = None
    proposed_value: str
    unit: Optional[str] = None
    reporting_period: Optional[str] = None
    measurement_boundary: Optional[str] = None
    source_url: str
    reason: Optional[str] = None


class VerifySourceRequest(BaseModel):
    url: str


class StagedReviewRequest(BaseModel):
    action: str  # approve | reject | duplicate | conflict | request_research
    review_notes: str = Field(..., min_length=3)
    # Optional authorized public location (used ONLY when approving a genuine new facility)
    public_location_eligible: bool = False
    display_lat: Optional[float] = None
    display_lon: Optional[float] = None
    location_precision: Optional[str] = None
    location_basis: Optional[str] = None


class WorkflowRunRequest(BaseModel):
    url_override: Optional[str] = None


router = APIRouter(
    prefix="/api/v1/automation",
    tags=["Phase 22 n8n Research Automation"],
)


# ---------------------------------------------------------------------------
# Internal n8n Endpoints (X-Automation-Key required)
# ---------------------------------------------------------------------------

@router.get("/internal/health")
def internal_health(_auth: str = Depends(_require_automation_key)):
    conn = get_auto_conn()
    try:
        wf_count = conn.execute("SELECT COUNT(*) FROM workflow_definitions").fetchone()[0]
        src_count = conn.execute("SELECT COUNT(*) FROM source_registry").fetchone()[0]
        return {"ok": True, "workflows": wf_count, "sources": src_count, "timestamp": _now_iso()}
    finally:
        conn.close()


@router.post("/internal/workflows/{code}/run")
def internal_run_workflow(code: str, req: Optional[WorkflowRunRequest] = None, _auth: str = Depends(_require_automation_key)):
    return execute_workflow(code, trigger_mode="n8n", url_override=req.url_override if req else None)


@router.post("/internal/verify-source")
def internal_verify_source(req: VerifySourceRequest, _auth: str = Depends(_require_automation_key)):
    return execute_workflow("E", trigger_mode="webhook", url_override=req.url)


@router.post("/internal/proposed-facilities")
def internal_stage_facility(req: ProposedFacilityIn, _auth: str = Depends(_require_automation_key)):
    ok, clean_url = _validate_safe_public_url(req.source_url)
    if not ok:
        raise HTTPException(status_code=400, detail=f"Invalid source_url: {clean_url}")
    dups = cr._check_duplicate_facility(req.facility_name, req.operator or "", req.state_ut or "", req.district or "")
    dkey = _sha256_text(f"FAC:{req.facility_name.strip().lower()}:{(req.state_ut or '').strip().lower()}:{clean_url}")
    conn = get_auto_conn()
    try:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO proposed_facilities(
                dedup_key, facility_name, operator, parent_company, state_ut, district, city,
                operational_status, planned_capacity_mw, operational_capacity_mw, source_url, source_name,
                duplicate_matches_json, review_status, discovered_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?, 'pending', ?)
            """,
            (
                dkey, _sanitize_text(req.facility_name, 200), _sanitize_text(req.operator, 160) or None,
                _sanitize_text(req.parent_company, 160) or None, _sanitize_text(req.state_ut, 80) or None,
                _sanitize_text(req.district, 80) or None, _sanitize_text(req.city, 80) or None,
                _sanitize_text(req.operational_status, 80) or None, req.planned_capacity_mw, req.operational_capacity_mw,
                clean_url, _sanitize_text(req.source_name, 120) or None, json.dumps(dups), _now_iso(),
            ),
        )
        conn.commit()
        return {"staged": bool(cur.rowcount), "duplicate_count": len(dups), "potential_duplicates": dups, "dedup_key": dkey}
    finally:
        conn.close()


@router.post("/internal/proposed-corrections")
def internal_stage_correction(req: ProposedCorrectionIn, _auth: str = Depends(_require_automation_key)):
    ok, clean_url = _validate_safe_public_url(req.source_url)
    if not ok:
        raise HTTPException(status_code=400, detail=f"Invalid source_url: {clean_url}")
    dkey = _sha256_text(f"CORR:{req.canonical_entity_id or ''}:{req.parameter_key}:{req.proposed_value}:{clean_url}")
    conn = get_auto_conn()
    try:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO proposed_corrections(
                dedup_key, workflow_code, canonical_entity_id, facility_name, parameter_key,
                existing_value, proposed_value, unit, reporting_period, measurement_boundary,
                source_url, reason, review_status, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?, 'pending', ?)
            """,
            (
                dkey, req.workflow_code.upper()[:4], req.canonical_entity_id, _sanitize_text(req.facility_name, 200) or None,
                _sanitize_text(req.parameter_key, 80), _sanitize_text(req.existing_value, 300) or None,
                _sanitize_text(req.proposed_value, 300), _sanitize_text(req.unit, 40) or None,
                _sanitize_text(req.reporting_period, 80) or None, _sanitize_text(req.measurement_boundary, 80) or None,
                clean_url, _sanitize_text(req.reason, 400) or None, _now_iso(),
            ),
        )
        conn.commit()
        return {"staged": bool(cur.rowcount), "dedup_key": dkey}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Private Administrator Endpoints (Reuses Phase 21 Admin Bearer Auth)
# ---------------------------------------------------------------------------

@router.get("/admin/overview")
def admin_automation_overview(response: Response, _admin: str = Depends(cr._require_admin)):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    conn = get_auto_conn()
    try:
        workflows = _rows(conn.execute("SELECT * FROM workflow_definitions ORDER BY code ASC"))
        sources = _rows(conn.execute("SELECT * FROM source_registry ORDER BY category ASC, name ASC"))
        recent_runs = _rows(conn.execute("SELECT * FROM workflow_executions ORDER BY id DESC LIMIT 25"))
        errors = _rows(conn.execute("SELECT * FROM automation_errors ORDER BY id DESC LIMIT 25"))
        backups = _rows(conn.execute("SELECT * FROM backup_records ORDER BY id DESC LIMIT 10"))
        summaries = _rows(conn.execute("SELECT * FROM weekly_summaries ORDER BY id DESC LIMIT 5"))
        activities = _rows(conn.execute("SELECT * FROM research_activity_log ORDER BY id DESC LIMIT 20"))
        # Live published overlay count from community_contributions_v1.db
        try:
            from . import evidence_overlay as eo
            published_updates_count = len(eo.get_all_published_overlays())
        except Exception:
            published_updates_count = 0

        kpis = {
            "workflows_total": len(workflows),
            "workflows_paused": sum(1 for w in workflows if w["paused"] == 1),
            "total_executions": conn.execute("SELECT COUNT(*) FROM workflow_executions").fetchone()[0],
            "failed_executions": conn.execute("SELECT COUNT(*) FROM workflow_executions WHERE status='failed'").fetchone()[0],
            "sources_accessed": conn.execute("SELECT COUNT(*) FROM source_retrieval_history WHERE accessible=1").fetchone()[0],
            "monitoring_events_count": conn.execute("SELECT COUNT(*) FROM source_monitoring_events").fetchone()[0],
            "research_tasks_queued": conn.execute("SELECT COUNT(*) FROM research_task_queue").fetchone()[0],
            "no_result_attempts": conn.execute("SELECT COALESCE(SUM(no_result_attempts),0) FROM research_activity_log").fetchone()[0],
            "gemini_calls_total": conn.execute("SELECT COALESCE(SUM(gemini_calls),0) FROM research_activity_log").fetchone()[0],
            "observations_extracted_total": conn.execute("SELECT COALESCE(SUM(observations_extracted),0) FROM research_activity_log").fetchone()[0],
            "pending_facilities": conn.execute("SELECT COUNT(*) FROM proposed_facilities WHERE review_status='pending'").fetchone()[0],
            "pending_corrections": conn.execute("SELECT COUNT(*) FROM proposed_corrections WHERE review_status='pending'").fetchone()[0],
            "pending_observations": conn.execute("SELECT COUNT(*) FROM extracted_observations WHERE review_status='pending'").fetchone()[0],
            "published_updates_count": published_updates_count,
            "genuinely_new_pending": (
                conn.execute("SELECT COUNT(*) FROM proposed_facilities WHERE review_status='pending'").fetchone()[0]
                + conn.execute("SELECT COUNT(*) FROM proposed_corrections WHERE review_status='pending'").fetchone()[0]
                + conn.execute("SELECT COUNT(*) FROM extracted_observations WHERE review_status='pending'").fetchone()[0]
            ),
            "open_conflicts": conn.execute("SELECT COUNT(*) FROM scientific_conflicts WHERE status='open'").fetchone()[0],
            "open_findings": conn.execute("SELECT COUNT(*) FROM validation_findings WHERE status='open'").fetchone()[0],
            "literature_count": conn.execute("SELECT COUNT(*) FROM literature_items").fetchone()[0],
            "unresolved_errors": conn.execute("SELECT COUNT(*) FROM automation_errors WHERE resolved=0").fetchone()[0],
            "backups_count": conn.execute("SELECT COUNT(*) FROM backup_records").fetchone()[0],
            "last_success_at": (r["finished_at"] if (r := conn.execute("SELECT finished_at FROM workflow_executions WHERE status='succeeded' ORDER BY id DESC LIMIT 1").fetchone()) else None),
        }
        return {
            "kpis": kpis,
            "workflows": workflows,
            "sources": sources,
            "recent_executions": recent_runs,
            "research_activity": activities,
            "errors": errors,
            "backups": backups,
            "weekly_summaries": summaries,
            "gemini_grounding_capability": {
                "google_search_tool": "unavailable_http_429_on_current_tier",
                "structured_extraction_model": "gemini-3.1-flash-lite",
                "live_discovery_sources": ["Google News RSS (en-IN)", "DC Atlas India", "Global DC Wiki India", "DataCenters Intel India", "Map of Data Centers India", "OpenAlex", "Crossref", "NASA POWER", "CGWB", "CEA"],
            },
            "n8n_local_url": "http://127.0.0.1:5678",
        }
    finally:
        conn.close()


@router.get("/admin/audit-gemini-gaps")
def admin_audit_gemini_gaps(_admin: str = Depends(cr._require_admin)):
    return re_eng.audit_previous_gemini_gaps()


def _parse_dup_matches(raw: Any) -> List[Dict[str, Any]]:
    if not raw:
        return []
    try:
        arr = json.loads(str(raw)) if isinstance(raw, str) else raw
        return arr if isinstance(arr, list) else []
    except Exception:
        return []


def _evaluate_item_review_state(kind: str, item: Dict[str, Any], overlay_map: Dict[int, Dict[str, Any]]) -> Dict[str, Any]:
    """Compute canonical display_review_status, scientific eligibility, and duplicate link metadata."""
    out = dict(item)
    rs = (out.get("review_status") or "pending").strip().lower()
    cc = (out.get("comparison_class") or "").strip().lower()
    ov_id = out.get("promoted_overlay_id")
    ov_row = overlay_map.get(int(ov_id)) if (ov_id and int(ov_id) in overlay_map) else None
    ov_status = (ov_row.get("approval_status") or "").lower() if ov_row else None

    matches = _parse_dup_matches(out.get("duplicate_matches_json")) if kind == "facilities" else []
    matched_existing = matches[0] if matches else None
    out["duplicate_matches"] = matches
    out["matched_existing_facility"] = matched_existing
    out["overlay_status"] = ov_status
    out["overlay_id"] = int(ov_id) if ov_id else None

    # Default eligibility check
    eligible = False
    ineligible_reason = None
    display_status = "pending_review"

    if ov_status == "published":
        display_status = "published"
        ineligible_reason = "Already published in Approved Overlay."
    elif ov_status == "rolled_back":
        display_status = "rejected"
        ineligible_reason = "Previously published overlay entry was rolled back."
    elif ov_status == "approved" or rs == "approved":
        display_status = "approved"
        ineligible_reason = "Already approved. Use Publish in the Approved Overlay tab."
    elif rs == "rejected":
        display_status = "rejected"
        ineligible_reason = "Marked as rejected by administrator."
    elif rs == "needs_research":
        display_status = "needs_research"
        ineligible_reason = "Follow-up research requested before scientific approval."
    elif rs == "duplicate" and cc == "identity_unresolved":
        display_status = "identity_unresolved"
        ref = matched_existing.get("canonical_entity_id") if matched_existing else None
        ineligible_reason = (
            f"Facility identity is unresolved (possible match to {ref}). Resolve exact building/campus identity before approving."
            if ref else "Facility identity is unresolved. Resolve exact building/campus identity before approving."
        )
    elif rs == "duplicate" or cc == "duplicate":
        display_status = "duplicate"
        ref = matched_existing.get("canonical_entity_id") if matched_existing else None
        ineligible_reason = (
            f"Matches existing documented facility {ref}. Approval is disabled to prevent duplicate counting."
            if ref else "Classified as a duplicate of an existing documented facility."
        )
    elif cc == "identity_unresolved" or rs == "identity_unresolved":
        display_status = "identity_unresolved"
        ineligible_reason = "Facility identity is unresolved. Explicit facility-level evidence is required before approval."
    elif rs == "conflict" or cc == "conflict":
        display_status = "conflict"
        ineligible_reason = "Conflicting evidence detected. Resolve conflict or verify primary source before approval."
    elif rs == "insufficient_evidence":
        display_status = "insufficient_evidence"
        ineligible_reason = "Insufficient primary scientific evidence to approve."
    else:
        # Check scientific eligibility requirements for pending candidates
        missing: List[str] = []
        src = (out.get("source_url") or "").strip()
        src_name = (out.get("source_name") or "").lower()
        passage = (out.get("supporting_passage") or "").strip()
        is_http = src.startswith("http://") or src.startswith("https://")
        is_rss_lead = "discovery_lead_only" in src_name or "news.google.com/rss/" in src.lower()

        if kind == "facilities":
            if not (out.get("facility_name") or "").strip():
                missing.append("facility name")
            if not (out.get("operator") or "").strip():
                missing.append("operator")
            if not (out.get("state_ut") or "").strip():
                missing.append("state/UT")
            if not (out.get("operational_status") or "").strip():
                missing.append("operational status")
            if not is_http:
                missing.append("valid public source URL")
            if not passage:
                missing.append("supporting passage")
            if is_rss_lead:
                missing.append("verified primary source (RSS headline/lead alone is insufficient)")
        elif kind == "observations":
            if not (out.get("canonical_entity_id") or "").strip():
                missing.append("canonical facility ID")
            if not (out.get("value_text") or "").strip():
                missing.append("extracted value")
            if not (out.get("unit") or "").strip():
                missing.append("unit")
            if not is_http:
                missing.append("valid public source URL")
            if not passage:
                missing.append("supporting passage")
            if (out.get("evidence_classification") or "").lower() == "missing":
                missing.append("reported value (missing-gap rows cannot be approved)")
            if is_rss_lead:
                missing.append("verified primary source")
        elif kind == "corrections":
            if rs == "monitoring_only" or out.get("parameter_key") == "source_page_change":
                missing.append("factual change (hash monitoring events cannot be approved)")
            if not (out.get("canonical_entity_id") or "").strip():
                missing.append("canonical facility ID")
            if not (out.get("proposed_value") or "").strip():
                missing.append("proposed value")
            if not is_http:
                missing.append("valid public source URL")
            if not (passage or (out.get("reason") or "").strip()):
                missing.append("supporting passage or rationale")

        if missing:
            display_status = "insufficient_evidence"
            ineligible_reason = "Missing required evidence: " + ", ".join(missing) + "."
        else:
            eligible = True
            display_status = "eligible_for_approval"
            ineligible_reason = None

    out["display_review_status"] = display_status
    out["eligible_for_approval"] = eligible
    out["ineligible_reason"] = ineligible_reason
    return out


def _matches_status_filter(item: Dict[str, Any], status_filter: str) -> bool:
    sf = (status_filter or "all").strip().lower()
    if sf == "all":
        return True
    ds = item.get("display_review_status") or ""
    if sf == "pending":
        return ds in ("pending_review", "eligible_for_approval")
    if sf == "approved":
        return ds == "approved"
    if sf == "published":
        return ds == "published"
    if sf == "duplicates":
        return ds == "duplicate"
    if sf == "unresolved":
        return ds in ("identity_unresolved", "insufficient_evidence", "conflict", "needs_research")
    if sf == "rejected":
        return ds == "rejected"
    return True


def _ensure_research_task(conn: sqlite3.Connection, canonical_id: Optional[str], fac_name: str, param_key: str, note: str) -> None:
    now = _now_iso()
    cid = (canonical_id or f"CANDIDATE:{fac_name[:40]}").strip()
    dedup = _sha256_text(f"task:{cid}:{param_key}")[:48]
    existing = conn.execute("SELECT id FROM research_task_queue WHERE dedup_key=?", (dedup,)).fetchone()
    if existing:
        conn.execute(
            "UPDATE research_task_queue SET status='queued', last_outcome=?, last_attempted_at=? WHERE id=?",
            (_sanitize_text(note, 300), now, existing["id"]),
        )
    else:
        conn.execute(
            """
            INSERT INTO research_task_queue(
                dedup_key, canonical_entity_id, facility_name, parameter_key,
                priority_score, attempts_count, last_attempted_at, last_outcome, status, created_at
            ) VALUES (?,?,?,?,85,0,?,?,'queued',?)
            """,
            (dedup, cid, _sanitize_text(fac_name, 160), param_key[:80], now, _sanitize_text(note, 300), now),
        )


def _next_pub_facility_id(contrib_conn: sqlite3.Connection) -> str:
    rows = contrib_conn.execute(
        "SELECT canonical_entity_id FROM approved_research_overlay WHERE canonical_entity_id LIKE 'PUB-DC-%'"
    ).fetchall()
    max_num = 0
    for r in rows:
        m = re.match(r"^PUB-DC-(\d+)$", str(r["canonical_entity_id"] or ""))
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"PUB-DC-{max_num + 1:04d}"


@router.get("/admin/staged")
def admin_automation_staged(
    response: Response,
    kind: str = Query("corrections", pattern="^(corrections|facilities|observations|literature|findings|conflicts|monitoring_events|task_queue|activity_log)$"),
    status_filter: str = Query("all", pattern="^(all|pending|approved|published|duplicates|unresolved|rejected)$"),
    _admin: str = Depends(cr._require_admin),
):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    conn = get_auto_conn()
    try:
        table_map = {
            "corrections": "SELECT * FROM proposed_corrections WHERE review_status != 'monitoring_only' ORDER BY id DESC LIMIT 100",
            "facilities": "SELECT * FROM proposed_facilities ORDER BY id DESC LIMIT 100",
            "observations": "SELECT * FROM extracted_observations WHERE review_status != 'queued_task' ORDER BY id DESC LIMIT 100",
            "literature": "SELECT * FROM literature_items ORDER BY id DESC LIMIT 100",
            "findings": "SELECT * FROM validation_findings ORDER BY id DESC LIMIT 100",
            "conflicts": "SELECT * FROM scientific_conflicts ORDER BY id DESC LIMIT 100",
            "monitoring_events": "SELECT * FROM source_monitoring_events ORDER BY id DESC LIMIT 100",
            "task_queue": "SELECT * FROM research_task_queue ORDER BY priority_score DESC, id DESC LIMIT 100",
            "activity_log": "SELECT * FROM research_activity_log ORDER BY id DESC LIMIT 50",
        }
        items = _rows(conn.execute(table_map[kind]))
        if kind in ("facilities", "observations", "corrections"):
            from . import evidence_overlay as eo
            ov_ids = [int(it["promoted_overlay_id"]) for it in items if it.get("promoted_overlay_id")]
            ov_map = eo.get_overlay_status_map(ov_ids)
            enriched = [_evaluate_item_review_state(kind, it, ov_map) for it in items]
            filtered = [it for it in enriched if _matches_status_filter(it, status_filter)]
            return {"kind": kind, "status_filter": status_filter, "total_unfiltered": len(enriched), "items": filtered}
        if kind == "literature":
            def _jlist(raw: Any) -> List[str]:
                if not raw:
                    return []
                try:
                    v = json.loads(str(raw))
                    return v if isinstance(v, list) else []
                except Exception:
                    return []
            enriched_lit = []
            for it in items:
                d = dict(it)
                d["key_findings"] = _jlist(d.get("key_findings_json"))
                d["relevant_equations"] = _jlist(d.get("relevant_equations_json"))
                d["empirical_measurements"] = _jlist(d.get("empirical_measurements_json"))
                d["applicable_models"] = _jlist(d.get("applicable_models_json"))
                enriched_lit.append(d)
            return {"kind": kind, "status_filter": status_filter, "total_unfiltered": len(enriched_lit), "items": enriched_lit}
        return {"kind": kind, "status_filter": status_filter, "items": items}
    finally:
        conn.close()


@router.get("/admin/literature-register")
def admin_list_literature_register(_admin: str = Depends(cr._require_admin)):
    conn = get_auto_conn()
    try:
        items = _rows(conn.execute("SELECT * FROM accepted_literature_register ORDER BY id DESC"))
        for d in items:
            for k in ("key_findings_json", "relevant_equations_json", "empirical_measurements_json", "applicable_models_json"):
                target_k = k.replace("_json", "")
                try:
                    d[target_k] = json.loads(d.get(k) or "[]")
                except Exception:
                    d[target_k] = []
        return {"register_version": "v1.0", "count": len(items), "items": items}
    finally:
        conn.close()


@router.post("/admin/literature/{lit_id}/analyze")
def admin_analyze_literature(lit_id: int, _admin: str = Depends(cr._require_admin)):
    conn = get_auto_conn()
    try:
        idx = lit_eng.build_existing_literature_index(conn)
        res = lit_eng.enrich_and_analyze_literature_row(conn, lit_id, existing_index=idx, use_gemini=True)
        return res
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    finally:
        conn.close()


class LiteratureReviewRequest(BaseModel):
    action: str  # accept | already_reviewed | reject | request_research
    review_notes: str = Field(..., min_length=3)


@router.post("/admin/literature/{lit_id}/review")
def admin_review_literature(lit_id: int, req: LiteratureReviewRequest, admin_label: str = Depends(cr._require_admin)):
    act = req.action.strip().lower()
    if act not in ("accept", "already_reviewed", "reject", "request_research"):
        raise HTTPException(status_code=400, detail="Invalid action. Must be accept, already_reviewed, reject, or request_research.")
    conn = get_auto_conn()
    try:
        row = conn.execute("SELECT * FROM literature_items WHERE id=?", (lit_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Literature item not found.")
        r = dict(row)
        now = _now_iso()
        reg_code = r.get("register_code")

        if act == "accept":
            new_status = "accepted"
            existing_reg = conn.execute("SELECT register_code FROM accepted_literature_register WHERE literature_item_id=?", (lit_id,)).fetchone()
            if existing_reg:
                reg_code = existing_reg["register_code"]
            else:
                cnt = conn.execute("SELECT COUNT(*) FROM accepted_literature_register").fetchone()[0]
                reg_code = f"LIT-REG-{cnt + 1:04d}"
                citation_txt = f"{r.get('authors_text') or 'Unknown authors'} ({r.get('publication_year') or 'n.d.'}). {r.get('title')}. {r.get('venue') or r.get('source_api')}.{(' https://doi.org/' + lit_eng.normalize_doi(r.get('doi'))) if lit_eng.normalize_doi(r.get('doi')) else ''}".strip()
                conn.execute(
                    """
                    INSERT INTO accepted_literature_register(
                        register_code, register_version, literature_item_id, doi, title, authors_text,
                        publication_year, venue, publication_type, peer_review_status, analysis_depth,
                        source_url, citation_text, research_objective, key_findings_json,
                        relevant_equations_json, empirical_measurements_json, project_relevance,
                        relevance_note, applicable_models_json, potential_improvements,
                        scientific_limitations, review_notes, accepted_by, accepted_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        reg_code, "v1.0", lit_id, lit_eng.normalize_doi(r.get("doi")) or r.get("doi"),
                        r.get("title"), r.get("authors_text"), r.get("publication_year"), r.get("venue"),
                        r.get("publication_type"), r.get("peer_review_status"), r.get("analysis_depth"),
                        r.get("source_url"), citation_txt, r.get("research_objective"),
                        r.get("key_findings_json") or "[]", r.get("relevant_equations_json") or "[]",
                        r.get("empirical_measurements_json") or "[]", r.get("project_relevance"),
                        r.get("relevance_note"), r.get("applicable_models_json") or "[]",
                        r.get("potential_improvements"), r.get("scientific_limitations"),
                        _sanitize_text(req.review_notes, 1000), admin_label, now,
                    ),
                )
        elif act == "already_reviewed":
            new_status = "already_reviewed"
        elif act == "reject":
            new_status = "dismissed"
        else:
            new_status = "needs_research"
            _ensure_research_task(
                conn,
                f"LIT:{lit_id}",
                r.get("title") or f"Literature #{lit_id}",
                "literature_full_text_review",
                f"Admin requested further literature review: {req.review_notes}",
            )

        conn.execute(
            "UPDATE literature_items SET review_status=?, review_notes=?, reviewed_at=?, register_code=COALESCE(?, register_code) WHERE id=?",
            (new_status, _sanitize_text(req.review_notes, 1000), now, reg_code, lit_id),
        )
        conn.commit()
        return {
            "ok": True,
            "id": lit_id,
            "status": new_status,
            "register_code": reg_code,
            "note": (
                f"Accepted into versioned literature register v1.0 as {reg_code}. No mathematical models or coefficients were modified."
                if act == "accept"
                else None
            ),
        }
    finally:
        conn.close()


@router.post("/admin/workflows/{code}/run")
def admin_run_workflow(code: str, req: Optional[WorkflowRunRequest] = None, _admin: str = Depends(cr._require_admin)):
    return execute_workflow(code, trigger_mode="manual", url_override=req.url_override if req else None)


@router.post("/admin/workflows/{code}/toggle-pause")
def admin_toggle_pause(code: str, _admin: str = Depends(cr._require_admin)):
    c = (code or "").strip().upper()
    conn = get_auto_conn()
    try:
        row = conn.execute("SELECT paused FROM workflow_definitions WHERE code=?", (c,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Workflow not found.")
        next_paused = 0 if row["paused"] == 1 else 1
        conn.execute("UPDATE workflow_definitions SET paused=?, updated_at=? WHERE code=?", (next_paused, _now_iso(), c))
        conn.commit()
        return {"code": c, "paused": bool(next_paused)}
    finally:
        conn.close()


@router.post("/admin/facilities/{fac_id}/review")
def admin_review_facility(fac_id: int, req: StagedReviewRequest, _admin: str = Depends(cr._require_admin)):
    """Review a proposed new facility. Approve strictly enforces eligibility and sets overlay status='approved' (NOT published)."""
    act = req.action.strip().lower()
    if act not in ("approve", "reject", "duplicate", "conflict", "request_research"):
        raise HTTPException(status_code=400, detail="Invalid action. Must be approve, reject, duplicate, conflict, or request_research.")
    conn = get_auto_conn()
    try:
        row = conn.execute("SELECT * FROM proposed_facilities WHERE id=?", (fac_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Proposed facility not found.")
        r = dict(row)
        from . import evidence_overlay as eo
        ov_map = eo.get_overlay_status_map([r["promoted_overlay_id"]] if r.get("promoted_overlay_id") else [])
        ev = _evaluate_item_review_state("facilities", r, ov_map)
        now = _now_iso()
        overlay_id = r.get("promoted_overlay_id")
        assigned_id = r.get("assigned_canonical_id")

        if act == "approve":
            if not ev["eligible_for_approval"]:
                raise HTTPException(status_code=400, detail=ev["ineligible_reason"] or "Candidate is not eligible for approval.")
            # Strict public location safety check
            pub_loc_ok = bool(req.public_location_eligible)
            lat_val = req.display_lat if pub_loc_ok else None
            lon_val = req.display_lon if pub_loc_ok else None
            if pub_loc_ok:
                if lat_val is None or lon_val is None or not (5.0 <= float(lat_val) <= 38.0 and 67.0 <= float(lon_val) <= 98.0):
                    raise HTTPException(status_code=400, detail="Authorized public coordinates must be valid India latitude (5..38) and longitude (67..98).")
            loc_prec = _sanitize_text(req.location_precision, 60) if pub_loc_ok else "None"
            loc_basis = _sanitize_text(req.location_basis, 200) if pub_loc_ok else "Inventory-only (no authorized public pin)"

            cc = cr.get_contrib_conn()
            try:
                cur_ct = cc.execute(
                    "INSERT INTO contributors(display_name, is_anonymous, recognition_consent, consent_updated_at, created_at) VALUES ('Research Automation',1,0,?,?)",
                    (now, now),
                )
                ref = f"AUTO-FAC-{fac_id:04d}"
                assigned_id = assigned_id or _next_pub_facility_id(cc)
                existing_sub = cc.execute("SELECT id FROM contributions WHERE reference_code=?", (ref,)).fetchone()
                if existing_sub:
                    contrib_id = existing_sub["id"]
                else:
                    cur_sub = cc.execute(
                        """
                        INSERT INTO contributions(
                            reference_code, tracking_token_hash, category, status, priority, contributor_id,
                            canonical_entity_id, facility_name_snapshot, parameter_key, existing_value_text,
                            proposed_value_text, unit, reporting_period, measurement_boundary, explanation,
                            preliminary_flags_json, extra_json, created_at, updated_at
                        ) VALUES (?,?,'new_facility','accepted','normal',?,?,?,'new_facility',NULL,?,?,?,?,?,'[]','{}',?,?)
                        """,
                        (
                            ref, _sha256_text(f"internal:{ref}"), cur_ct.lastrowid, assigned_id,
                            r["facility_name"], r["operational_status"] or "announced",
                            "MW" if (r.get("operational_capacity_mw") or r.get("planned_capacity_mw")) else None,
                            str(datetime.now(timezone.utc).year), "facility_level",
                            _sanitize_text(r.get("reason_relevant") or r.get("supporting_passage") or req.review_notes, 1000),
                            now, now,
                        ),
                    )
                    contrib_id = cur_sub.lastrowid
                meta_payload = json.dumps({
                    "canonical_entity_id": assigned_id,
                    "facility_name": r["facility_name"],
                    "operator": r["operator"],
                    "parent_company": r.get("parent_company"),
                    "state_ut": r["state_ut"],
                    "district": r.get("district"),
                    "city": r.get("city"),
                    "operational_status": r.get("operational_status"),
                    "planned_capacity_mw": r.get("planned_capacity_mw"),
                    "operational_capacity_mw": r.get("operational_capacity_mw"),
                    "public_location_eligible": pub_loc_ok,
                    "display_lat": lat_val,
                    "display_lon": lon_val,
                    "precision_class": loc_prec or ("Public_Authorized_Pin" if pub_loc_ok else "None"),
                    "location_basis": loc_basis,
                    "source_url": r.get("source_url"),
                    "source_title": r.get("source_title") or r.get("source_name"),
                    "supporting_passage": r.get("supporting_passage"),
                })
                cur_ov = cc.execute(
                    """
                    INSERT INTO approved_research_overlay(
                        contribution_id, reference_code, canonical_entity_id, facility_name, parameter_key,
                        original_value, original_source, new_value, new_unit, new_source_url, new_source_label,
                        reporting_period, measurement_boundary, verification_notes, change_type, approval_status,
                        conflict_flag, approved_at, metadata_json
                    ) VALUES (?,?,?,?,?,NULL,NULL,?,?,?,?,?,'facility_level',?,'new_facility','approved',0,?,?)
                    """,
                    (
                        contrib_id, ref, assigned_id, r["facility_name"], "new_facility",
                        r["operational_status"] or "announced",
                        "MW" if (r.get("operational_capacity_mw") or r.get("planned_capacity_mw")) else None,
                        r.get("source_url"), r.get("source_title") or r.get("source_name") or "Automated discovery (admin approved)",
                        str(datetime.now(timezone.utc).year),
                        _sanitize_text(req.review_notes, 1000), now, meta_payload,
                    ),
                )
                overlay_id = cur_ov.lastrowid
                cc.commit()
            finally:
                cc.close()
            new_status = "approved"
            conn.execute(
                """
                UPDATE proposed_facilities
                SET review_status=?, promoted_overlay_id=?, assigned_canonical_id=?,
                    public_location_eligible=?, authorized_public_lat=?, authorized_public_lon=?,
                    location_precision=?, location_basis=?, review_notes=?, reviewed_at=?
                WHERE id=?
                """,
                (
                    new_status, overlay_id, assigned_id,
                    1 if pub_loc_ok else 0, lat_val, lon_val, loc_prec, loc_basis,
                    _sanitize_text(req.review_notes, 1000), now, fac_id,
                ),
            )
            conn.commit()
            return {
                "ok": True,
                "id": fac_id,
                "status": new_status,
                "overlay_id": overlay_id,
                "assigned_canonical_id": assigned_id,
                "public_location_eligible": pub_loc_ok,
                "note": "Approved as unpublished overlay entry. Click Publish in the Approved Overlay tab to synchronize across the website.",
            }

        if act == "reject":
            new_status = "rejected"
        elif act == "duplicate":
            new_status = "duplicate"
        elif act == "conflict":
            new_status = "conflict"
            conn.execute(
                "INSERT INTO scientific_conflicts(canonical_entity_id, parameter_key, existing_value, conflicting_value, conflicting_source, notes, status, detected_at) VALUES (?,?,?,?,?,?, 'open', ?)",
                (
                    (ev["matched_existing_facility"] or {}).get("canonical_entity_id"),
                    "new_facility_identity",
                    (ev["matched_existing_facility"] or {}).get("entity_name"),
                    r["facility_name"],
                    r.get("source_url"),
                    _sanitize_text(req.review_notes, 500),
                    now,
                ),
            )
        else:
            new_status = "needs_research"
            _ensure_research_task(
                conn,
                (ev["matched_existing_facility"] or {}).get("canonical_entity_id"),
                r["facility_name"],
                "new_facility_verification",
                f"Admin requested further research: {req.review_notes}",
            )

        conn.execute(
            "UPDATE proposed_facilities SET review_status=?, review_notes=?, reviewed_at=? WHERE id=?",
            (new_status, _sanitize_text(req.review_notes, 1000), now, fac_id),
        )
        conn.commit()
        return {"ok": True, "id": fac_id, "status": new_status, "overlay_id": overlay_id}
    finally:
        conn.close()


@router.post("/admin/observations/{obs_id}/review")
def admin_review_observation(obs_id: int, req: StagedReviewRequest, _admin: str = Depends(cr._require_admin)):
    """Review a recovered scientific observation. Approve promotes as 'approved' (NOT published)."""
    act = req.action.strip().lower()
    if act not in ("approve", "reject", "duplicate", "conflict", "request_research"):
        raise HTTPException(status_code=400, detail="Invalid action.")
    conn = get_auto_conn()
    try:
        row = conn.execute("SELECT * FROM extracted_observations WHERE id=?", (obs_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Observation not found.")
        r = dict(row)
        from . import evidence_overlay as eo
        ov_map = eo.get_overlay_status_map([r["promoted_overlay_id"]] if r.get("promoted_overlay_id") else [])
        ev = _evaluate_item_review_state("observations", r, ov_map)
        now = _now_iso()
        overlay_id = r.get("promoted_overlay_id")

        if act == "approve":
            if not ev["eligible_for_approval"]:
                raise HTTPException(status_code=400, detail=ev["ineligible_reason"] or "Observation is not eligible for approval.")
            cc = cr.get_contrib_conn()
            try:
                cur_ct = cc.execute(
                    "INSERT INTO contributors(display_name, is_anonymous, recognition_consent, consent_updated_at, created_at) VALUES ('Research Automation',1,0,?,?)",
                    (now, now),
                )
                ref = f"AUTO-OBS-{obs_id:04d}"
                existing_sub = cc.execute("SELECT id FROM contributions WHERE reference_code=?", (ref,)).fetchone()
                if existing_sub:
                    contrib_id = existing_sub["id"]
                else:
                    cur_sub = cc.execute(
                        """
                        INSERT INTO contributions(
                            reference_code, tracking_token_hash, category, status, priority, contributor_id,
                            canonical_entity_id, facility_name_snapshot, parameter_key, existing_value_text,
                            proposed_value_text, unit, reporting_period, measurement_boundary, explanation,
                            preliminary_flags_json, extra_json, created_at, updated_at
                        ) VALUES (?,?,'missing_data','accepted','normal',?,?,?,?,NULL,?,?,?,?,?,'[]','{}',?,?)
                        """,
                        (
                            ref, _sha256_text(f"internal:{ref}"), cur_ct.lastrowid, r["canonical_entity_id"],
                            r["facility_name"], r["parameter_key"], r["value_text"], r["unit"],
                            r["reporting_period"], r["measurement_boundary"],
                            _sanitize_text(r.get("reason_new") or r.get("supporting_passage") or req.review_notes, 1000),
                            now, now,
                        ),
                    )
                    contrib_id = cur_sub.lastrowid
                cur_ov = cc.execute(
                    """
                    INSERT INTO approved_research_overlay(
                        contribution_id, reference_code, canonical_entity_id, facility_name, parameter_key,
                        original_value, original_source, new_value, new_unit, new_source_url, new_source_label,
                        reporting_period, measurement_boundary, verification_notes, change_type, approval_status,
                        conflict_flag, approved_at
                    ) VALUES (?,?,?,?,?,NULL,NULL,?,?,?,'Recovered evidence (admin approved)',?,?,?,'missing_data','approved',0,?)
                    """,
                    (
                        contrib_id, ref, r["canonical_entity_id"], r["facility_name"], r["parameter_key"],
                        r["value_text"], r["unit"], r["source_url"], r["reporting_period"],
                        r["measurement_boundary"], _sanitize_text(req.review_notes, 1000), now,
                    ),
                )
                overlay_id = cur_ov.lastrowid
                cc.commit()
            finally:
                cc.close()
            new_status = "approved"
        elif act == "reject":
            new_status = "rejected"
        elif act == "duplicate":
            new_status = "duplicate"
        elif act == "conflict":
            new_status = "conflict"
            conn.execute(
                "INSERT INTO scientific_conflicts(canonical_entity_id, parameter_key, existing_value, conflicting_value, conflicting_source, notes, status, detected_at) VALUES (?,?,NULL,?,?,?, 'open', ?)",
                (r["canonical_entity_id"], r["parameter_key"], r["value_text"], r["source_url"], _sanitize_text(req.review_notes, 500), now),
            )
        else:
            new_status = "needs_research"
            _ensure_research_task(
                conn,
                r.get("canonical_entity_id"),
                r.get("facility_name") or r.get("canonical_entity_id") or "Unknown",
                r["parameter_key"],
                f"Admin requested further research: {req.review_notes}",
            )

        conn.execute(
            "UPDATE extracted_observations SET review_status=?, promoted_overlay_id=?, review_notes=?, reviewed_at=? WHERE id=?",
            (new_status, overlay_id, _sanitize_text(req.review_notes, 1000), now, obs_id),
        )
        conn.commit()
        return {
            "ok": True,
            "id": obs_id,
            "status": new_status,
            "overlay_id": overlay_id,
            "note": "Approved items remain unpublished until explicitly published from the Approved Overlay tab." if overlay_id else None,
        }
    finally:
        conn.close()


@router.post("/admin/corrections/{corr_id}/review")
def admin_review_correction(corr_id: int, req: StagedReviewRequest, _admin: str = Depends(cr._require_admin)):
    """Approve promotes to approved_research_overlay with approval_status='approved' (NOT published!)."""
    act = req.action.strip().lower()
    if act not in ("approve", "reject", "duplicate", "conflict", "request_research"):
        raise HTTPException(status_code=400, detail="Invalid action.")
    conn = get_auto_conn()
    try:
        row = conn.execute("SELECT * FROM proposed_corrections WHERE id=?", (corr_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Proposed correction not found.")
        r = dict(row)
        if r.get("review_status") == "monitoring_only" or r.get("parameter_key") == "source_page_change":
            raise HTTPException(status_code=400, detail="Hash-only source monitoring events cannot be approved as scientific corrections.")
        from . import evidence_overlay as eo
        ov_map = eo.get_overlay_status_map([r["promoted_overlay_id"]] if r.get("promoted_overlay_id") else [])
        ev = _evaluate_item_review_state("corrections", r, ov_map)
        now = _now_iso()
        overlay_id = r.get("promoted_overlay_id")

        if act == "approve":
            if not ev["eligible_for_approval"]:
                raise HTTPException(status_code=400, detail=ev["ineligible_reason"] or "Correction is not eligible for approval.")
            # Promote strictly as 'approved' (separate explicit Publish required!)
            cc = cr.get_contrib_conn()
            try:
                cur_ct = cc.execute(
                    "INSERT INTO contributors(display_name, is_anonymous, recognition_consent, consent_updated_at, created_at) VALUES ('Research Automation',1,0,?,?)",
                    (now, now),
                )
                ref = f"AUTO-{r['workflow_code']}-{corr_id:04d}"
                existing_sub = cc.execute("SELECT id FROM contributions WHERE reference_code=?", (ref,)).fetchone()
                if existing_sub:
                    contrib_id = existing_sub["id"]
                else:
                    cur_sub = cc.execute(
                        """
                        INSERT INTO contributions(
                            reference_code, tracking_token_hash, category, status, priority, contributor_id,
                            canonical_entity_id, facility_name_snapshot, parameter_key, existing_value_text,
                            proposed_value_text, unit, reporting_period, measurement_boundary, explanation,
                            preliminary_flags_json, extra_json, created_at, updated_at
                        ) VALUES (?,?,'correction','accepted','normal',?,?,?,?,?,?,?,?,?,?,'[]','{}',?,?)
                        """,
                        (
                            ref, _sha256_text(f"internal:{ref}"), cur_ct.lastrowid, r["canonical_entity_id"],
                            r["facility_name"], r["parameter_key"], r["existing_value"], r["proposed_value"],
                            r["unit"], r["reporting_period"], r["measurement_boundary"],
                            _sanitize_text(r["reason"] or req.review_notes, 1000), now, now,
                        ),
                    )
                    contrib_id = cur_sub.lastrowid
                cur_ov = cc.execute(
                    """
                    INSERT INTO approved_research_overlay(
                        contribution_id, reference_code, canonical_entity_id, facility_name, parameter_key,
                        original_value, original_source, new_value, new_unit, new_source_url, new_source_label,
                        reporting_period, measurement_boundary, verification_notes, change_type, approval_status,
                        conflict_flag, approved_at
                    ) VALUES (?,?,?,?,?,?,NULL,?,?,?,'Automated staging (admin approved)',?,?,?,'correction','approved',0,?)
                    """,
                    (
                        contrib_id, ref, r["canonical_entity_id"], r["facility_name"], r["parameter_key"],
                        r["existing_value"], r["proposed_value"], r["unit"], r["source_url"],
                        r["reporting_period"], r["measurement_boundary"], _sanitize_text(req.review_notes, 1000), now,
                    ),
                )
                overlay_id = cur_ov.lastrowid
                cc.commit()
            finally:
                cc.close()
            new_status = "approved"
        elif act == "reject":
            new_status = "rejected"
        elif act == "duplicate":
            new_status = "duplicate"
        elif act == "request_research":
            new_status = "needs_research"
            _ensure_research_task(
                conn,
                r.get("canonical_entity_id"),
                r.get("facility_name") or r.get("canonical_entity_id") or "Unknown",
                r["parameter_key"],
                f"Admin requested further research: {req.review_notes}",
            )
        else:
            new_status = "conflict"
            conn.execute(
                "INSERT INTO scientific_conflicts(canonical_entity_id, parameter_key, existing_value, conflicting_value, conflicting_source, notes, status, detected_at) VALUES (?,?,?,?,?,?, 'open', ?)",
                (r["canonical_entity_id"], r["parameter_key"], r["existing_value"], r["proposed_value"], r["source_url"], _sanitize_text(req.review_notes, 500), now),
            )

        conn.execute(
            "UPDATE proposed_corrections SET review_status=?, promoted_overlay_id=?, review_notes=?, reviewed_at=? WHERE id=?",
            (new_status, overlay_id, _sanitize_text(req.review_notes, 1000), now, corr_id),
        )
        conn.commit()
        return {"ok": True, "id": corr_id, "status": new_status, "overlay_id": overlay_id, "note": "Approved items are NOT published automatically. Publish explicitly from the Approved Overlay tab." if overlay_id else None}
    finally:
        conn.close()
