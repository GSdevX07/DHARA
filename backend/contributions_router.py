"""
Phase 21 — Community Contributions, Data Corrections, Research Feedback & Contributor Recognition

Separate versioned database: data/contributions/community_contributions_v1.db
Private attachments dir:     data/contributions/uploads/

ZERO writes to India_Data_Center_Map_v8.db, sustainability_platform.db,
calculation_engine_v4.py, or aec_pi_engine.py.

Workflow:
  Visitor submission -> Preliminary validation -> Admin review -> Scientific approval
  -> Explicit versioned publication (separate step!) -> Public overlay & contributor recognition.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import india_map_v8_router as v8

BASE_DIR = Path(__file__).resolve().parent.parent
CONTRIB_DIR = BASE_DIR / "data" / "contributions"
DEFAULT_CONTRIB_DB = CONTRIB_DIR / "community_contributions_v1.db"
UPLOAD_DIR = CONTRIB_DIR / "uploads"

VALID_CATEGORIES = ("correction", "missing_data", "new_facility", "feature", "problem")
VALID_STATUSES = (
    "submitted",
    "under_review",
    "needs_evidence",
    "accepted",
    "rejected",
    "implemented",
    "duplicate",
    "withdrawn",
)
VALID_BOUNDARIES = (
    "actual_measurement",
    "design_specification",
    "planned_capacity",
    "reported_estimate",
    "calculated_value",
    "company_wide",
    "campus_level",
    "regional_information",
    "not_applicable",
)
ALLOWED_PARAMETERS = (
    "facility_name",
    "operator",
    "parent_company",
    "ownership",
    "operational_status",
    "commissioning_date",
    "public_location",
    "state_district_city",
    "it_capacity_mw",
    "annual_facility_electricity_mwh",
    "annual_it_electricity_mwh",
    "average_it_load_pct",
    "rack_count",
    "server_count",
    "pue",
    "wue",
    "water_withdrawal_ml",
    "water_consumption_ml",
    "water_discharge_ml",
    "cooling_technology",
    "external_heat_rejection",
    "water_recycling",
    "water_source",
    "renewable_energy",
    "carbon_emissions",
    "investment",
    "certifications",
    "other",
)
NUMERIC_PARAMS = frozenset({
    "it_capacity_mw",
    "annual_facility_electricity_mwh",
    "annual_it_electricity_mwh",
    "average_it_load_pct",
    "rack_count",
    "server_count",
    "pue",
    "wue",
    "water_withdrawal_ml",
    "water_consumption_ml",
    "water_discharge_ml",
})
ALLOWED_ATTACHMENT_EXTS = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".webp"})
ALLOWED_MIME_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB

# Simple per-IP sliding-window rate limiters
_submit_hits: Dict[str, deque] = defaultdict(deque)
_login_hits: Dict[str, deque] = defaultdict(deque)
SUBMIT_RATE_LIMIT = int(os.getenv("CONTRIB_SUBMIT_RATE_LIMIT", "25"))
LOGIN_RATE_LIMIT = int(os.getenv("CONTRIB_LOGIN_RATE_LIMIT", "12"))


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _db_path() -> Path:
    custom = os.getenv("CONTRIBUTIONS_DB_PATH", "").strip()
    return Path(custom) if custom else DEFAULT_CONTRIB_DB


def _uploads_dir() -> Path:
    custom = os.getenv("CONTRIBUTIONS_UPLOAD_DIR", "").strip()
    return Path(custom) if custom else UPLOAD_DIR


def _sha256_text(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


def _sanitize_text(val: Optional[str], max_len: int = 2000) -> str:
    s = str(val or "").strip()
    # Strip control characters and neutralize embedded script/HTML tags
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    s = re.sub(r"<script\b[^>]*>[\s\S]*?</script>", "[removed]", s, flags=re.IGNORECASE)
    s = re.sub(r"<[^>]+>", "", s)
    return s[:max_len].strip()


def _validate_public_url(raw: str) -> str:
    u = (raw or "").strip()
    if not u:
        return ""
    parsed = urlparse(u)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Source URL must start with https:// or http:// and include a valid domain.")
    host = (parsed.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or host.endswith(".local"):
        raise HTTPException(status_code=400, detail="Private or local network URLs are not accepted as public sources.")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise HTTPException(status_code=400, detail="Private IP URLs are not accepted as public sources.")
    except ValueError:
        pass
    return u[:1000]


def _rate_check(bucket: Dict[str, deque], key: str, limit: int, label: str) -> None:
    now = time.monotonic()
    dq = bucket[key]
    while dq and now - dq[0] >= 60.0:
        dq.popleft()
    if len(dq) >= limit:
        raise HTTPException(status_code=429, detail=f"Too many {label} requests. Please wait a minute and retry.")
    dq.append(now)


def _check_magic_bytes(data: bytes, ext: str) -> bool:
    if ext == ".pdf":
        return data.startswith(b"%PDF-")
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def hash_admin_password(password: str, iterations: int = 260000) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations).hex()
    return f"pbkdf2_sha256${iterations}${salt}${dk}"


def _verify_admin_password(provided: str) -> bool:
    stored_hash = os.getenv("CONTRIB_ADMIN_PASSWORD_HASH", "").strip()
    plain = os.getenv("CONTRIB_ADMIN_PASSWORD", "").strip()
    if not stored_hash and not plain:
        raise HTTPException(
            status_code=503,
            detail="Administrator authentication is not configured. Set CONTRIB_ADMIN_PASSWORD_HASH or CONTRIB_ADMIN_PASSWORD in the backend .env file.",
        )
    if stored_hash:
        parts = stored_hash.split("$")
        if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
            raise HTTPException(status_code=503, detail="Invalid CONTRIB_ADMIN_PASSWORD_HASH format.")
        try:
            iters = int(parts[1])
            salt, expected_hex = parts[2], parts[3]
        except ValueError as exc:
            raise HTTPException(status_code=503, detail="Invalid CONTRIB_ADMIN_PASSWORD_HASH format.") from exc
        actual_hex = hashlib.pbkdf2_hmac("sha256", provided.encode("utf-8"), salt.encode("utf-8"), iters).hex()
        return hmac.compare_digest(actual_hex, expected_hex)
    return hmac.compare_digest(provided.encode("utf-8"), plain.encode("utf-8"))


# ---------------------------------------------------------------------------
# Database Init & Connection
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS google_users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    google_sub TEXT NOT NULL UNIQUE,
    email_private TEXT NOT NULL,
    display_name TEXT NOT NULL,
    picture_url TEXT,
    created_at TEXT NOT NULL,
    last_login_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash TEXT PRIMARY KEY,
    google_user_id INTEGER NOT NULL REFERENCES google_users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS contributors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    display_name TEXT NOT NULL,
    organization_self_reported TEXT,
    contact_email_private TEXT,
    public_profile_url TEXT,
    google_user_id INTEGER REFERENCES google_users(id) ON DELETE SET NULL,
    is_anonymous INTEGER NOT NULL DEFAULT 0 CHECK (is_anonymous IN (0, 1)),
    recognition_consent INTEGER NOT NULL DEFAULT 0 CHECK (recognition_consent IN (0, 1)),
    consent_updated_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS contributions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reference_code TEXT NOT NULL UNIQUE,
    tracking_token_hash TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('correction','missing_data','new_facility','feature','problem')),
    status TEXT NOT NULL CHECK (status IN ('submitted','under_review','needs_evidence','accepted','rejected','implemented','duplicate','withdrawn')),
    priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('low','normal','high')),
    contributor_id INTEGER NOT NULL REFERENCES contributors(id) ON DELETE RESTRICT,
    canonical_entity_id TEXT,
    facility_name_snapshot TEXT,
    parameter_key TEXT,
    existing_value_text TEXT,
    proposed_value_text TEXT,
    unit TEXT,
    reporting_period TEXT,
    measurement_boundary TEXT,
    explanation TEXT NOT NULL,
    page_route TEXT,
    duplicate_of_ref TEXT,
    preliminary_flags_json TEXT,
    extra_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_contrib_status ON contributions(status);
CREATE INDEX IF NOT EXISTS idx_contrib_cat ON contributions(category);
CREATE INDEX IF NOT EXISTS idx_contrib_entity ON contributions(canonical_entity_id);
CREATE INDEX IF NOT EXISTS idx_contrib_ref ON contributions(reference_code);

CREATE TABLE IF NOT EXISTS contribution_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contribution_id INTEGER NOT NULL REFERENCES contributions(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    label TEXT,
    page_or_section TEXT,
    is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS supporting_attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contribution_id INTEGER NOT NULL REFERENCES contributions(id) ON DELETE CASCADE,
    original_filename TEXT NOT NULL,
    stored_filename TEXT NOT NULL UNIQUE,
    mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 5242880),
    sha256 TEXT NOT NULL,
    uploaded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contribution_id INTEGER NOT NULL REFERENCES contributions(id) ON DELETE CASCADE,
    admin_label TEXT NOT NULL,
    decision TEXT NOT NULL,
    verification_notes TEXT NOT NULL,
    existing_snapshot_json TEXT,
    decided_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contribution_id INTEGER NOT NULL REFERENCES contributions(id) ON DELETE CASCADE,
    old_status TEXT,
    new_status TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT,
    changed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approved_research_overlay (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contribution_id INTEGER NOT NULL REFERENCES contributions(id) ON DELETE RESTRICT,
    reference_code TEXT NOT NULL,
    canonical_entity_id TEXT,
    facility_name TEXT,
    parameter_key TEXT NOT NULL,
    original_value TEXT,
    original_source TEXT,
    new_value TEXT NOT NULL,
    new_unit TEXT,
    new_source_url TEXT,
    new_source_label TEXT,
    reporting_period TEXT,
    measurement_boundary TEXT,
    verification_notes TEXT,
    change_type TEXT NOT NULL,
    approval_status TEXT NOT NULL CHECK (approval_status IN ('approved','published','superseded','rolled_back')),
    conflict_flag INTEGER NOT NULL DEFAULT 0 CHECK (conflict_flag IN (0, 1)),
    superseded_by_id INTEGER REFERENCES approved_research_overlay(id),
    approved_at TEXT NOT NULL,
    published_at TEXT,
    rolled_back_at TEXT,
    rollback_reason TEXT
);

CREATE INDEX IF NOT EXISTS idx_overlay_entity_status ON approved_research_overlay(canonical_entity_id, approval_status);

CREATE TABLE IF NOT EXISTS feature_suggestions (
    contribution_id INTEGER PRIMARY KEY REFERENCES contributions(id) ON DELETE CASCADE,
    feature_category TEXT NOT NULL,
    title TEXT NOT NULL,
    usefulness_note TEXT
);

CREATE TABLE IF NOT EXISTS bug_reports (
    contribution_id INTEGER PRIMARY KEY REFERENCES contributions(id) ON DELETE CASCADE,
    problem_category TEXT NOT NULL,
    expected_behavior TEXT,
    actual_behavior TEXT,
    calc_inputs_json TEXT,
    ai_question_text TEXT,
    ai_answer_text TEXT
);

CREATE TABLE IF NOT EXISTS public_recognition_consent (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contributor_id INTEGER NOT NULL REFERENCES contributors(id) ON DELETE CASCADE,
    consented INTEGER NOT NULL CHECK (consented IN (0, 1)),
    source_action TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT,
    details_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_sessions (
    token_hash TEXT PRIMARY KEY,
    admin_label TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS n8n_integration_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    contribution_id INTEGER,
    reference_code TEXT,
    payload_json TEXT,
    processed_flag INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""


def get_contrib_conn() -> sqlite3.Connection:
    p = _db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(SCHEMA_SQL)
    # Safe additive migration for existing DBs created before Google Auth
    cols = {r[1] for r in conn.execute("PRAGMA table_info(contributors)").fetchall()}
    if "google_user_id" not in cols:
        conn.execute("ALTER TABLE contributors ADD COLUMN google_user_id INTEGER REFERENCES google_users(id) ON DELETE SET NULL")
        conn.commit()
    # Safe additive migration for structured published new-facility metadata
    ov_cols = {r[1] for r in conn.execute("PRAGMA table_info(approved_research_overlay)").fetchall()}
    if "metadata_json" not in ov_cols:
        conn.execute("ALTER TABLE approved_research_overlay ADD COLUMN metadata_json TEXT")
        conn.commit()
    return conn


def _google_client_id() -> str:
    return os.getenv("GOOGLE_CLIENT_ID", "").strip()


def _verify_google_id_token(credential: str) -> Dict[str, Any]:
    client_id = _google_client_id()
    if not client_id:
        raise HTTPException(
            status_code=503,
            detail="Google Sign-In is not configured yet. Set GOOGLE_CLIENT_ID in the backend .env file.",
        )
    tok = (credential or "").strip()
    if not tok:
        raise HTTPException(status_code=400, detail="Missing Google credential token.")
    try:
        resp = httpx.get(
            "https://oauth2.googleapis.com/tokeninfo",
            params={"id_token": tok},
            timeout=8.0,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Could not reach Google to verify sign-in. Please retry.") from exc
    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid or expired Google sign-in token.")
    data = resp.json()
    if data.get("aud") != client_id:
        raise HTTPException(status_code=401, detail="Google token audience does not match this application.")
    if data.get("iss") not in ("https://accounts.google.com", "accounts.google.com"):
        raise HTTPException(status_code=401, detail="Invalid Google token issuer.")
    if str(data.get("email_verified", "")).lower() != "true":
        raise HTTPException(status_code=401, detail="Google account email must be verified.")
    try:
        exp = int(data.get("exp", 0))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid Google token expiration.") from exc
    if exp <= int(time.time()):
        raise HTTPException(status_code=401, detail="Google sign-in token has expired.")
    sub = str(data.get("sub") or "").strip()
    email = str(data.get("email") or "").strip()
    if not sub or not email:
        raise HTTPException(status_code=401, detail="Google token missing required account information.")
    return {
        "sub": sub,
        "email": email,
        "name": _sanitize_text(data.get("name") or email.split("@", 1)[0], 120) or "Contributor",
        "picture": str(data.get("picture") or "").strip()[:500] or None,
    }


def _resolve_optional_user(authorization: Optional[str]) -> Optional[Dict[str, Any]]:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    raw = authorization[7:].strip()
    if not raw:
        return None
    tok_hash = _sha256_text(raw)
    conn = get_contrib_conn()
    try:
        row = conn.execute(
            """
            SELECT u.id, u.email_private, u.display_name, u.picture_url, s.expires_at
            FROM user_sessions s
            JOIN google_users u ON u.id = s.google_user_id
            WHERE s.token_hash = ?
            """,
            (tok_hash,),
        ).fetchone()
        if not row:
            return None
        if row["expires_at"] < _now_iso():
            conn.execute("DELETE FROM user_sessions WHERE token_hash = ?", (tok_hash,))
            conn.commit()
            return None
        conn.execute("UPDATE user_sessions SET last_seen_at = ? WHERE token_hash = ?", (_now_iso(), tok_hash))
        conn.commit()
        return {
            "id": row["id"],
            "email": row["email_private"],
            "display_name": row["display_name"],
            "picture_url": row["picture_url"],
        }
    finally:
        conn.close()


def _require_google_user(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    user = _resolve_optional_user(authorization)
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in with Google to view your contributions.")
    return user


def _rows(cur: sqlite3.Cursor) -> List[Dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def _audit(conn: sqlite3.Connection, actor: str, action: str, entity_type: str, entity_id: Optional[str], details: Optional[Dict[str, Any]] = None) -> None:
    conn.execute(
        "INSERT INTO audit_events(actor, action, entity_type, entity_id, details_json, created_at) VALUES (?,?,?,?,?,?)",
        (actor, action, entity_type, str(entity_id) if entity_id is not None else None, json.dumps(details or {}), _now_iso()),
    )


def _emit_event(conn: sqlite3.Connection, event_type: str, contrib_id: Optional[int], ref_code: Optional[str], payload: Dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO n8n_integration_events(event_type, contribution_id, reference_code, payload_json, processed_flag, created_at) VALUES (?,?,?,?,0,?)",
        (event_type, contrib_id, ref_code, json.dumps(payload), _now_iso()),
    )


def _gen_reference_code(conn: sqlite3.Connection) -> str:
    yr = datetime.now(timezone.utc).year
    for _ in range(10):
        code = f"CR-{yr}-{secrets.token_hex(3).upper()}"
        exists = conn.execute("SELECT 1 FROM contributions WHERE reference_code = ?", (code,)).fetchone()
        if not exists:
            return code
    return f"CR-{yr}-{uuid.uuid4().hex[:8].upper()}"


# ---------------------------------------------------------------------------
# Read-only Helpers Against Authoritative V8 DB (ZERO mutations!)
# ---------------------------------------------------------------------------

def _open_v8_ro() -> sqlite3.Connection:
    return v8._open_ro(v8.DEFAULT_V8_DB, v8.EXPECTED_V8_DB_SHA256)


def _snapshot_facility_param(entity_id: str, param_key: Optional[str] = None) -> Dict[str, Any]:
    conn = _open_v8_ro()
    try:
        ent = conn.execute(
            """
            SELECT m.canonical_entity_id, m.historical_facility_id, m.entity_name, m.operator_label,
                   m.state_ut, m.district, m.national_lifecycle, m.precision_class, m.web_url, m.source_url,
                   c.operational_it_mw, c.planned_or_uc_mw, c.capacity_classification
            FROM map_entities m
            LEFT JOIN v8_verified_capacity_inventory c ON c.canonical_entity_id = m.canonical_entity_id
            WHERE m.canonical_entity_id = ? OR m.historical_facility_id = ?
            LIMIT 1
            """,
            (entity_id.strip(), entity_id.strip()),
        ).fetchone()
        if not ent:
            return {"found": False, "canonical_entity_id": entity_id}
        d = dict(ent)
        cid = d["canonical_entity_id"]

        # Map parameter keys to existing reported values cleanly
        param_values: Dict[str, Dict[str, Any]] = {
            "facility_name": {"value": d.get("entity_name"), "unit": None, "source": d.get("web_url") or d.get("source_url"), "boundary": "reported_record"},
            "operator": {"value": d.get("operator_label"), "unit": None, "source": d.get("web_url") or d.get("source_url"), "boundary": "reported_record"},
            "operational_status": {"value": d.get("national_lifecycle"), "unit": None, "source": d.get("web_url") or d.get("source_url"), "boundary": "reported_record"},
            "state_district_city": {"value": f"{d.get('district') or ''}, {d.get('state_ut') or ''}".strip(", "), "unit": None, "source": d.get("source_url"), "boundary": "reported_record"},
            "it_capacity_mw": {"value": str(d["operational_it_mw"]) if d.get("operational_it_mw") is not None else None, "unit": "MW", "source": d.get("web_url") or d.get("source_url"), "boundary": d.get("capacity_classification") or "reported_specification"},
        }
        selected = param_values.get(param_key or "", {"value": None, "unit": None, "source": d.get("web_url") or d.get("source_url"), "boundary": None})
        return {
            "found": True,
            "canonical_entity_id": cid,
            "historical_facility_id": d.get("historical_facility_id"),
            "entity_name": d.get("entity_name"),
            "operator": d.get("operator_label"),
            "state_ut": d.get("state_ut"),
            "district": d.get("district"),
            "operational_status": d.get("national_lifecycle"),
            "parameter_key": param_key,
            "existing_value": selected.get("value"),
            "existing_unit": selected.get("unit"),
            "existing_source": selected.get("source"),
            "existing_boundary": selected.get("boundary"),
            "known_values": param_values,
        }
    finally:
        conn.close()


def _check_duplicate_facility(name: str, operator: str = "", state_ut: str = "", district: str = "") -> List[Dict[str, Any]]:
    q_name = (name or "").strip().lower()
    if len(q_name) < 2:
        return []
    tokens = [t for t in re.split(r"[\s,;/()\-]+", q_name) if len(t) >= 3 and t not in ("data", "center", "centre", "campus", "india", "park", "private", "limited", "ltd", "pvt", "the")]
    conn = _open_v8_ro()
    try:
        rows = _rows(conn.execute("SELECT canonical_entity_id, historical_facility_id, entity_name, operator_label, state_ut, district, national_lifecycle FROM map_entities"))
        matches = []
        op_low = (operator or "").strip().lower()
        st_low = (state_ut or "").strip().lower()
        dist_low = (district or "").strip().lower()
        for r in rows:
            en = (r["entity_name"] or "").lower()
            eo = (r["operator_label"] or "").lower()
            es = (r["state_ut"] or "").lower()
            ed = (r["district"] or "").lower()
            score = 0
            if q_name == en or (len(q_name) >= 5 and (q_name in en or en in q_name)):
                score += 6
            tok_hits = sum(1 for t in tokens if t in en or t in eo)
            score += tok_hits * 2
            if op_low and len(op_low) >= 3 and (op_low in eo or op_low in en):
                score += 3
            if st_low and st_low in es:
                score += 1
            if dist_low and dist_low in ed:
                score += 2
            if score >= 5:
                matches.append({
                    "canonical_entity_id": r["canonical_entity_id"],
                    "entity_name": r["entity_name"],
                    "operator": r["operator_label"],
                    "state_ut": r["state_ut"],
                    "district": r["district"],
                    "status": r["national_lifecycle"],
                    "match_score": score,
                })
        matches.sort(key=lambda x: x["match_score"], reverse=True)
        return matches[:5]
    finally:
        conn.close()


def get_published_overlay_for_facility(canonical_entity_id: str) -> List[Dict[str, Any]]:
    """Safe helper callable from other routers (e.g. Gemini chat) to include published community updates."""
    if not _db_path().exists():
        return []
    conn = get_contrib_conn()
    try:
        return _rows(
            conn.execute(
                """
                SELECT id, reference_code, canonical_entity_id, facility_name, parameter_key,
                       original_value, new_value, new_unit, new_source_url, new_source_label,
                       reporting_period, measurement_boundary, change_type, conflict_flag, published_at
                FROM approved_research_overlay
                WHERE canonical_entity_id = ? AND approval_status = 'published'
                ORDER BY published_at DESC, id DESC
                """,
                (canonical_entity_id.strip(),),
            )
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Auth Dependency for Admin Endpoints
# ---------------------------------------------------------------------------

def _require_admin(
    authorization: Optional[str] = Header(default=None),
    x_admin_session: Optional[str] = Header(default=None),
) -> str:
    raw = ""
    if authorization and authorization.lower().startswith("bearer "):
        raw = authorization[7:].strip()
    elif x_admin_session:
        raw = x_admin_session.strip()
    if not raw:
        raise HTTPException(status_code=401, detail="Administrator authentication required.")
    tok_hash = _sha256_text(raw)
    conn = get_contrib_conn()
    try:
        row = conn.execute("SELECT admin_label, expires_at FROM admin_sessions WHERE token_hash = ?", (tok_hash,)).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="Invalid or expired administrator session.")
        if row["expires_at"] < _now_iso():
            conn.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (tok_hash,))
            conn.commit()
            raise HTTPException(status_code=401, detail="Administrator session expired. Please sign in again.")
        conn.execute("UPDATE admin_sessions SET last_seen_at = ? WHERE token_hash = ?", (_now_iso(), tok_hash))
        conn.commit()
        return row["admin_label"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------

class ContributionSubmitRequest(BaseModel):
    category: str
    canonical_entity_id: Optional[str] = None
    facility_name: Optional[str] = None
    operator: Optional[str] = None
    parent_company: Optional[str] = None
    facility_category: Optional[str] = None
    operational_status: Optional[str] = None
    state_ut: Optional[str] = None
    district: Optional[str] = None
    city: Optional[str] = None
    public_address: Optional[str] = None
    commissioning_info: Optional[str] = None
    parameter_key: Optional[str] = None
    proposed_value: Optional[str] = None
    unit: Optional[str] = None
    reporting_period: Optional[str] = None
    measurement_boundary: Optional[str] = None
    explanation: str
    source_url: Optional[str] = None
    additional_source_urls: List[str] = Field(default_factory=list)
    page_or_section: Optional[str] = None
    page_route: Optional[str] = None
    # Feature suggestion fields
    feature_category: Optional[str] = None
    feature_title: Optional[str] = None
    usefulness_note: Optional[str] = None
    # Problem report fields
    problem_category: Optional[str] = None
    expected_behavior: Optional[str] = None
    actual_behavior: Optional[str] = None
    calc_inputs: Optional[Dict[str, Any]] = None
    ai_question_text: Optional[str] = None
    ai_answer_text: Optional[str] = None
    # Contributor identity (optional, privacy-first)
    is_anonymous: bool = False
    display_name: Optional[str] = None
    organization: Optional[str] = None
    contact_email: Optional[str] = None
    public_profile_url: Optional[str] = None
    recognition_consent: bool = False
    # Anti-spam honeypot (must stay blank!)
    website_hp: Optional[str] = None


class TrackRequest(BaseModel):
    reference_code: str
    tracking_token: str


class AdminLoginRequest(BaseModel):
    password: str


class GoogleAuthRequest(BaseModel):
    credential: str


class ReviewActionRequest(BaseModel):
    action: str  # under_review | needs_evidence | approve | reject | duplicate | implemented | quarantine_conflict
    verification_notes: str
    duplicate_of_ref: Optional[str] = None
    corrected_value: Optional[str] = None
    corrected_unit: Optional[str] = None
    corrected_period: Optional[str] = None
    corrected_boundary: Optional[str] = None
    conflict_flag: bool = False


class RollbackRequest(BaseModel):
    reason: str


class DuplicateCheckRequest(BaseModel):
    facility_name: str
    operator: Optional[str] = ""
    state_ut: Optional[str] = ""
    district: Optional[str] = ""


# ---------------------------------------------------------------------------
# Router & Public Endpoints
# ---------------------------------------------------------------------------

router = APIRouter(
    prefix="/api/v1/contributions",
    tags=["Phase 21 Community Contributions & Contributor Recognition"],
)


@router.get("/facilities/search")
def search_facilities_for_contribution(q: str = Query("", max_length=120), limit: int = Query(15, ge=1, le=50)):
    conn = _open_v8_ro()
    try:
        term = f"%{(q or '').strip().lower()}%"
        if (q or "").strip():
            rows = _rows(conn.execute(
                """
                SELECT canonical_entity_id, entity_name, operator_label, state_ut, district, national_lifecycle
                FROM map_entities
                WHERE lower(entity_name) LIKE ? OR lower(coalesce(operator_label,'')) LIKE ?
                   OR lower(state_ut) LIKE ? OR lower(coalesce(district,'')) LIKE ?
                   OR lower(canonical_entity_id) LIKE ?
                ORDER BY entity_name ASC LIMIT ?
                """,
                (term, term, term, term, term, limit),
            ))
        else:
            rows = _rows(conn.execute(
                """
                SELECT canonical_entity_id, entity_name, operator_label, state_ut, district, national_lifecycle
                FROM map_entities ORDER BY national_proposed_operating DESC, entity_name ASC LIMIT ?
                """,
                (limit,),
            ))
        return {"items": rows}
    finally:
        conn.close()


@router.get("/facilities/{canonical_entity_id}/snapshot")
def get_facility_snapshot(canonical_entity_id: str, param: Optional[str] = Query(None)):
    snap = _snapshot_facility_param(canonical_entity_id, param)
    if not snap.get("found"):
        raise HTTPException(status_code=404, detail="Facility not found.")
    return snap


@router.post("/duplicate-check")
def duplicate_check(req: DuplicateCheckRequest):
    matches = _check_duplicate_facility(req.facility_name, req.operator or "", req.state_ut or "", req.district or "")
    return {"potential_duplicates": matches, "count": len(matches)}


@router.post("/submit")
def submit_contribution(
    req: ContributionSubmitRequest,
    request: Request,
    authorization: Optional[str] = Header(default=None),
):
    ip = request.client.host if request.client else "unknown"
    _rate_check(_submit_hits, ip, SUBMIT_RATE_LIMIT, "submission")
    signed_in_user = _resolve_optional_user(authorization)

    if (req.website_hp or "").strip():
        raise HTTPException(status_code=400, detail="Submission rejected.")

    cat = (req.category or "").strip().lower()
    if cat not in VALID_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid contribution category.")

    explanation = _sanitize_text(req.explanation, 3000)
    if len(explanation) < 10:
        raise HTTPException(status_code=400, detail="Please provide a brief explanation (at least 10 characters).")

    primary_url = _validate_public_url(req.source_url or "")
    extra_urls = [_validate_public_url(u) for u in (req.additional_source_urls or [])[:5] if (u or "").strip()]

    # Evidence requirement for factual research categories
    if cat in ("correction", "missing_data", "new_facility") and not primary_url:
        raise HTTPException(status_code=400, detail="A supporting public source URL (https:// or http://) is required for factual research submissions.")

    param_key = (req.parameter_key or "").strip().lower() or None
    if param_key and param_key not in ALLOWED_PARAMETERS:
        param_key = "other"

    proposed = _sanitize_text(req.proposed_value, 600) or None
    unit = _sanitize_text(req.unit, 40) or None
    period = _sanitize_text(req.reporting_period, 80) or None
    boundary = (req.measurement_boundary or "").strip().lower() or None
    if boundary and boundary not in VALID_BOUNDARIES:
        boundary = "not_applicable"

    # Numeric + unit validation for numeric parameters
    if cat in ("correction", "missing_data") and param_key in NUMERIC_PARAMS:
        if not proposed:
            raise HTTPException(status_code=400, detail="Please enter the proposed numeric value.")
        num_clean = proposed.replace(",", "").strip()
        try:
            float(num_clean)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Proposed value for {param_key.replace('_', ' ')} must be a valid number.") from exc
        if not unit:
            raise HTTPException(status_code=400, detail="Please specify the unit for a numeric value (for example, MW, MWh/year, ML/year, or L/kWh).")

    if cat == "feature" and len(_sanitize_text(req.feature_title, 160)) < 3:
        raise HTTPException(status_code=400, detail="Please include a short title for your feature suggestion.")

    if cat == "new_facility" and len(_sanitize_text(req.facility_name, 180)) < 2:
        raise HTTPException(status_code=400, detail="Please enter the data center name.")

    # Snapshot existing value if referencing an existing facility
    canon_id = None
    fac_name_snap = _sanitize_text(req.facility_name, 200) or None
    existing_val = None
    prelim_flags: List[str] = []

    if req.canonical_entity_id and req.canonical_entity_id.strip():
        snap = _snapshot_facility_param(req.canonical_entity_id.strip(), param_key)
        if not snap.get("found"):
            raise HTTPException(status_code=404, detail="Selected data center could not be found.")
        canon_id = snap["canonical_entity_id"]
        fac_name_snap = snap["entity_name"]
        existing_val = snap.get("existing_value")

    if cat in ("correction", "missing_data") and not canon_id:
        raise HTTPException(status_code=400, detail="Please select an existing data center from the list.")

    # Preliminary duplicate check for new facility suggestions
    dup_matches: List[Dict[str, Any]] = []
    if cat == "new_facility":
        dup_matches = _check_duplicate_facility(fac_name_snap or "", req.operator or "", req.state_ut or "", req.district or "")
        if dup_matches:
            prelim_flags.append(f"potential_duplicate_matches:{len(dup_matches)}")

    # Contributor privacy & explicit opt-in consent (unchecked by default!)
    is_anon = bool(req.is_anonymous) or not _sanitize_text(req.display_name, 120)
    disp_name = "Anonymous Contributor" if is_anon else _sanitize_text(req.display_name, 120)
    org_sr = None if is_anon else (_sanitize_text(req.organization, 160) or None)
    email_priv = _sanitize_text(req.contact_email, 180) or None
    if email_priv and "@" not in email_priv:
        raise HTTPException(status_code=400, detail="Please enter a valid contact email or leave it blank.")
    prof_url = "" if is_anon else (_validate_public_url(req.public_profile_url or "") if (req.public_profile_url or "").strip() else "")
    consent = 0 if is_anon else (1 if req.recognition_consent else 0)

    extra: Dict[str, Any] = {}
    if cat == "new_facility":
        extra = {
            "operator": _sanitize_text(req.operator, 160),
            "parent_company": _sanitize_text(req.parent_company, 160),
            "facility_category": _sanitize_text(req.facility_category, 80),
            "operational_status": _sanitize_text(req.operational_status, 80),
            "state_ut": _sanitize_text(req.state_ut, 80),
            "district": _sanitize_text(req.district, 80),
            "city": _sanitize_text(req.city, 80),
            "public_address": _sanitize_text(req.public_address, 300),
            "commissioning_info": _sanitize_text(req.commissioning_info, 120),
            "potential_duplicates": dup_matches,
        }

    tracking_token = secrets.token_urlsafe(24)
    tracking_hash = _sha256_text(tracking_token)
    now = _now_iso()

    conn = get_contrib_conn()
    try:
        ref_code = _gen_reference_code(conn)
        # Check duplicate pending submission with identical entity+param+proposed value
        if canon_id and param_key and proposed:
            dup_sub = conn.execute(
                "SELECT reference_code FROM contributions WHERE canonical_entity_id=? AND parameter_key=? AND proposed_value_text=? AND status IN ('submitted','under_review') LIMIT 1",
                (canon_id, param_key, proposed),
            ).fetchone()
            if dup_sub:
                prelim_flags.append(f"similar_pending_submission:{dup_sub['reference_code']}")

        # If signed in with Google, link privately so they can track it without a token
        google_uid = signed_in_user["id"] if signed_in_user else None
        if signed_in_user and not email_priv:
            email_priv = signed_in_user["email"]
        cur = conn.execute(
            """
            INSERT INTO contributors(display_name, organization_self_reported, contact_email_private, public_profile_url, google_user_id, is_anonymous, recognition_consent, consent_updated_at, created_at)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (disp_name, org_sr, email_priv, prof_url or None, google_uid, 1 if is_anon else 0, consent, now, now),
        )
        contributor_id = cur.lastrowid

        conn.execute(
            "INSERT INTO public_recognition_consent(contributor_id, consented, source_action, recorded_at) VALUES (?,?,?,?)",
            (contributor_id, consent, "initial_submission", now),
        )

        cur2 = conn.execute(
            """
            INSERT INTO contributions(
                reference_code, tracking_token_hash, category, status, priority,
                contributor_id, canonical_entity_id, facility_name_snapshot,
                parameter_key, existing_value_text, proposed_value_text, unit,
                reporting_period, measurement_boundary, explanation, page_route,
                preliminary_flags_json, extra_json, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                ref_code, tracking_hash, cat, "submitted", "normal",
                contributor_id, canon_id, fac_name_snap,
                param_key, existing_val, proposed, unit,
                period, boundary, explanation, _sanitize_text(req.page_route, 240) or None,
                json.dumps(prelim_flags), json.dumps(extra), now, now,
            ),
        )
        contrib_id = cur2.lastrowid

        if primary_url:
            conn.execute(
                "INSERT INTO contribution_sources(contribution_id, url, label, page_or_section, is_primary, created_at) VALUES (?,?,?,?,1,?)",
                (contrib_id, primary_url, "Primary submitted source", _sanitize_text(req.page_or_section, 160) or None, now),
            )
        for u in extra_urls:
            conn.execute(
                "INSERT INTO contribution_sources(contribution_id, url, label, is_primary, created_at) VALUES (?,?,?,0,?)",
                (contrib_id, u, "Additional source", now),
            )

        if cat == "feature":
            conn.execute(
                "INSERT INTO feature_suggestions(contribution_id, feature_category, title, usefulness_note) VALUES (?,?,?,?)",
                (contrib_id, _sanitize_text(req.feature_category, 80) or "Other", _sanitize_text(req.feature_title, 160), _sanitize_text(req.usefulness_note, 1000) or None),
            )

        if cat == "problem":
            conn.execute(
                "INSERT INTO bug_reports(contribution_id, problem_category, expected_behavior, actual_behavior, calc_inputs_json, ai_question_text, ai_answer_text) VALUES (?,?,?,?,?,?,?)",
                (
                    contrib_id,
                    _sanitize_text(req.problem_category, 80) or "Other",
                    _sanitize_text(req.expected_behavior, 1000) or None,
                    _sanitize_text(req.actual_behavior, 1000) or None,
                    json.dumps(req.calc_inputs) if req.calc_inputs else None,
                    _sanitize_text(req.ai_question_text, 1500) or None,
                    _sanitize_text(req.ai_answer_text, 3000) or None,
                ),
            )

        conn.execute(
            "INSERT INTO status_history(contribution_id, old_status, new_status, actor, reason, changed_at) VALUES (?,NULL,'submitted','system','Received pending administrator review',?)",
            (contrib_id, now),
        )
        _audit(conn, "visitor", "submission_created", "contribution", ref_code, {"category": cat, "has_entity": bool(canon_id), "consent": bool(consent)})
        _emit_event(conn, "contribution.submitted", contrib_id, ref_code, {"category": cat, "canonical_entity_id": canon_id, "preliminary_flags": prelim_flags})
        conn.commit()
        return {
            "reference_code": ref_code,
            "tracking_token": tracking_token,
            "status": "submitted",
            "message": "Thank you for helping improve our research. Your contribution will be reviewed before it is published.",
            "potential_duplicates": dup_matches,
            "preliminary_note": "Preliminary validation passed. Scientific verification requires administrator review.",
        }
    finally:
        conn.close()


@router.post("/{reference_code}/attachment")
async def upload_attachment(
    reference_code: str,
    tracking_token: str = Form(...),
    file: UploadFile = File(...),
):
    conn = get_contrib_conn()
    try:
        row = conn.execute("SELECT id, tracking_token_hash FROM contributions WHERE reference_code = ?", (reference_code.strip().upper(),)).fetchone()
        if not row or not hmac.compare_digest(row["tracking_token_hash"], _sha256_text(tracking_token.strip())):
            raise HTTPException(status_code=403, detail="Invalid reference code or tracking token.")
        orig = _sanitize_text(Path(file.filename or "document").name, 140)
        ext = Path(orig).suffix.lower()
        if ext not in ALLOWED_ATTACHMENT_EXTS:
            raise HTTPException(status_code=400, detail="Only PDF, PNG, JPG, JPEG, or WebP files are allowed.")
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if not data:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=400, detail="File exceeds the 5 MB limit.")
        if not _check_magic_bytes(data, ext):
            raise HTTPException(status_code=400, detail="File contents do not match the declared file type.")

        up_dir = _uploads_dir()
        up_dir.mkdir(parents=True, exist_ok=True)
        stored = f"{uuid.uuid4().hex}{ext}"
        (up_dir / stored).write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()

        conn.execute(
            "INSERT INTO supporting_attachments(contribution_id, original_filename, stored_filename, mime_type, size_bytes, sha256, uploaded_at) VALUES (?,?,?,?,?,?,?)",
            (row["id"], orig, stored, ALLOWED_MIME_TYPES[ext], len(data), digest, _now_iso()),
        )
        _audit(conn, "visitor", "attachment_uploaded", "contribution", reference_code, {"ext": ext, "size_bytes": len(data)})
        conn.commit()
        return {"ok": True, "filename": orig, "size_bytes": len(data)}
    finally:
        conn.close()


@router.post("/track")
def track_submission(req: TrackRequest):
    ref = (req.reference_code or "").strip().upper()
    tok = (req.tracking_token or "").strip()
    if not ref or not tok:
        raise HTTPException(status_code=400, detail="Reference code and tracking token are required.")
    conn = get_contrib_conn()
    try:
        row = conn.execute(
            """
            SELECT c.id, c.reference_code, c.tracking_token_hash, c.category, c.status,
                   c.facility_name_snapshot, c.parameter_key, c.created_at, c.updated_at,
                   ct.recognition_consent, ct.is_anonymous
            FROM contributions c
            JOIN contributors ct ON ct.id = c.contributor_id
            WHERE c.reference_code = ?
            """,
            (ref,),
        ).fetchone()
        if not row or not hmac.compare_digest(row["tracking_token_hash"], _sha256_text(tok)):
            raise HTTPException(status_code=404, detail="No submission found matching that reference code and tracking token.")
        hist = _rows(conn.execute("SELECT new_status, changed_at FROM status_history WHERE contribution_id = ? ORDER BY id ASC", (row["id"],)))
        return {
            "reference_code": row["reference_code"],
            "category": row["category"],
            "status": row["status"],
            "facility_name": row["facility_name_snapshot"],
            "parameter_key": row["parameter_key"],
            "recognition_consent": bool(row["recognition_consent"]),
            "is_anonymous": bool(row["is_anonymous"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "history": hist,
        }
    finally:
        conn.close()


@router.post("/consent/withdraw")
def withdraw_consent(req: TrackRequest):
    ref = (req.reference_code or "").strip().upper()
    tok = (req.tracking_token or "").strip()
    conn = get_contrib_conn()
    try:
        row = conn.execute(
            "SELECT c.id, c.contributor_id, c.tracking_token_hash FROM contributions c WHERE c.reference_code = ?",
            (ref,),
        ).fetchone()
        if not row or not hmac.compare_digest(row["tracking_token_hash"], _sha256_text(tok)):
            raise HTTPException(status_code=404, detail="Invalid reference code or tracking token.")
        now = _now_iso()
        conn.execute("UPDATE contributors SET recognition_consent = 0, consent_updated_at = ? WHERE id = ?", (now, row["contributor_id"]))
        conn.execute("INSERT INTO public_recognition_consent(contributor_id, consented, source_action, recorded_at) VALUES (?,0,'visitor_withdrawal',?)", (row["contributor_id"], now))
        _audit(conn, "visitor", "consent_withdrawn", "contributor", str(row["contributor_id"]), {"reference_code": ref})
        conn.commit()
        return {"ok": True, "recognition_consent": False, "message": "Your public recognition consent has been withdrawn."}
    finally:
        conn.close()


@router.get("/auth/config")
def google_auth_config():
    cid = _google_client_id()
    return {"google_enabled": bool(cid), "google_client_id": cid or None}


@router.post("/auth/google")
def google_auth_login(req: GoogleAuthRequest, request: Request):
    ip = request.client.host if request.client else "unknown"
    _rate_check(_login_hits, ip, LOGIN_RATE_LIMIT * 2, "google login")
    info = _verify_google_id_token(req.credential)
    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    now = now_dt.isoformat()
    expires = (now_dt + timedelta(days=30)).isoformat()
    conn = get_contrib_conn()
    try:
        existing = conn.execute("SELECT id FROM google_users WHERE google_sub = ?", (info["sub"],)).fetchone()
        if existing:
            uid = existing["id"]
            conn.execute(
                "UPDATE google_users SET email_private = ?, display_name = ?, picture_url = ?, last_login_at = ? WHERE id = ?",
                (info["email"], info["name"], info["picture"], now, uid),
            )
        else:
            cur = conn.execute(
                "INSERT INTO google_users(google_sub, email_private, display_name, picture_url, created_at, last_login_at) VALUES (?,?,?,?,?,?)",
                (info["sub"], info["email"], info["name"], info["picture"], now, now),
            )
            uid = cur.lastrowid
        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO user_sessions(token_hash, google_user_id, created_at, expires_at, last_seen_at) VALUES (?,?,?,?,?)",
            (_sha256_text(token), uid, now, expires, now),
        )
        _audit(conn, f"google_user:{uid}", "google_login", "user_session", str(uid), {})
        conn.commit()
        return {
            "token": token,
            "expires_at": expires,
            "user": {
                "id": uid,
                "display_name": info["name"],
                "email": info["email"],
                "picture_url": info["picture"],
            },
        }
    finally:
        conn.close()


@router.get("/auth/me")
def google_auth_me(user: Dict[str, Any] = Depends(_require_google_user)):
    return {"user": user}


@router.post("/auth/logout")
def google_auth_logout(authorization: Optional[str] = Header(default=None)):
    if authorization and authorization.lower().startswith("bearer "):
        raw = authorization[7:].strip()
        if raw:
            conn = get_contrib_conn()
            try:
                conn.execute("DELETE FROM user_sessions WHERE token_hash = ?", (_sha256_text(raw),))
                conn.commit()
            finally:
                conn.close()
    return {"ok": True}


@router.get("/my")
def list_my_contributions(user: Dict[str, Any] = Depends(_require_google_user)):
    conn = get_contrib_conn()
    try:
        rows = _rows(
            conn.execute(
                """
                SELECT c.id, c.reference_code, c.category, c.status, c.facility_name_snapshot AS facility_name,
                       c.canonical_entity_id, c.parameter_key, c.proposed_value_text, c.unit,
                       c.created_at, c.updated_at, ct.recognition_consent, ct.is_anonymous
                FROM contributions c
                JOIN contributors ct ON ct.id = c.contributor_id
                WHERE ct.google_user_id = ?
                ORDER BY c.id DESC
                LIMIT 100
                """,
                (user["id"],),
            )
        )
        items = []
        for r in rows:
            hist = _rows(conn.execute("SELECT new_status, changed_at FROM status_history WHERE contribution_id = ? ORDER BY id ASC", (r["id"],)))
            r["recognition_consent"] = bool(r["recognition_consent"])
            r["is_anonymous"] = bool(r["is_anonymous"])
            r["history"] = hist
            items.append(r)
        return {"items": items, "count": len(items)}
    finally:
        conn.close()


@router.post("/my/{reference_code}/withdraw-consent")
def withdraw_my_consent(reference_code: str, user: Dict[str, Any] = Depends(_require_google_user)):
    ref = (reference_code or "").strip().upper()
    conn = get_contrib_conn()
    try:
        row = conn.execute(
            """
            SELECT c.id, c.contributor_id
            FROM contributions c
            JOIN contributors ct ON ct.id = c.contributor_id
            WHERE c.reference_code = ? AND ct.google_user_id = ?
            """,
            (ref, user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Contribution not found for your account.")
        now = _now_iso()
        conn.execute("UPDATE contributors SET recognition_consent = 0, consent_updated_at = ? WHERE id = ?", (now, row["contributor_id"]))
        conn.execute("INSERT INTO public_recognition_consent(contributor_id, consented, source_action, recorded_at) VALUES (?,0,'google_user_withdrawal',?)", (row["contributor_id"], now))
        _audit(conn, f"google_user:{user['id']}", "consent_withdrawn", "contributor", str(row["contributor_id"]), {"reference_code": ref})
        conn.commit()
        return {"ok": True, "recognition_consent": False, "message": "Your public recognition consent has been withdrawn."}
    finally:
        conn.close()


@router.get("/contributors")
def list_public_contributors():
    """Part E / ISS-06 contributor recognition policy:
      - Factual research contributions (correction, missing_data, new_facility) are
        recognized publicly ONLY AFTER explicit overlay publication (approval_status='published')
        AND explicit opt-in consent.
      - Website suggestions (feature, problem) distinguish 'accepted' vs 'implemented'.
      - Anonymous contributors and withdrawn consent are strictly excluded.
    """
    conn = get_contrib_conn()
    try:
        rows = _rows(
            conn.execute(
                """
                SELECT MAX(ct.display_name) AS display_name,
                       MAX(ct.organization_self_reported) AS organization_self_reported,
                       MAX(ct.public_profile_url) AS public_profile_url,
                       SUM(CASE
                           WHEN c.category IN ('correction','missing_data','new_facility')
                                AND EXISTS (
                                    SELECT 1 FROM approved_research_overlay ov
                                    WHERE ov.contribution_id = c.id AND ov.approval_status = 'published'
                                ) THEN 1
                           ELSE 0
                       END) AS published_research_count,
                       SUM(CASE WHEN c.category IN ('feature','problem') AND c.status = 'accepted' THEN 1 ELSE 0 END) AS accepted_suggestions_count,
                       SUM(CASE WHEN c.category IN ('feature','problem') AND c.status = 'implemented' THEN 1 ELSE 0 END) AS implemented_count,
                       GROUP_CONCAT(DISTINCT c.category) AS categories
                FROM contributors ct
                JOIN contributions c ON c.contributor_id = ct.id
                WHERE ct.recognition_consent = 1
                  AND ct.is_anonymous = 0
                  AND (
                      (c.category IN ('correction','missing_data','new_facility')
                       AND EXISTS (
                           SELECT 1 FROM approved_research_overlay ov
                           WHERE ov.contribution_id = c.id AND ov.approval_status = 'published'
                       ))
                      OR (c.category IN ('feature','problem') AND c.status IN ('accepted','implemented'))
                  )
                GROUP BY COALESCE('g:' || ct.google_user_id, 'c:' || ct.id)
                HAVING (published_research_count + accepted_suggestions_count + implemented_count) > 0
                ORDER BY (published_research_count + implemented_count + accepted_suggestions_count) DESC, display_name ASC
                """
            )
        )
        items = []
        for r in rows:
            cats = set((r.get("categories") or "").split(",")) - {""}
            if "correction" in cats and int(r["published_research_count"] or 0) > 0:
                badge = "Data Accuracy Contributor"
            elif ("missing_data" in cats or "new_facility" in cats) and int(r["published_research_count"] or 0) > 0:
                badge = "Research Data Contributor"
            elif "feature" in cats:
                badge = "Platform Improvement Contributor"
            else:
                badge = "Community Contributor"
            items.append({
                "display_name": r["display_name"],
                "organization": r["organization_self_reported"],
                "organization_note": "Self-reported" if r["organization_self_reported"] else None,
                "public_profile_url": r["public_profile_url"],
                "recognition_category": badge,
                "accepted_contributions": int(r["published_research_count"] or 0),
                "accepted_suggestions": int(r["accepted_suggestions_count"] or 0),
                "implemented_suggestions": int(r["implemented_count"] or 0),
            })
        return {
            "contributors": items,
            "count": len(items),
            "recognition_policy": "Factual research contributors appear only after explicit publication and opt-in consent.",
        }
    finally:
        conn.close()


@router.get("/updates")
def list_public_research_updates():
    conn = get_contrib_conn()
    try:
        published = _rows(
            conn.execute(
                """
                SELECT id, reference_code, canonical_entity_id, facility_name, parameter_key,
                       original_value, new_value, new_unit, new_source_url, new_source_label,
                       reporting_period, measurement_boundary, change_type, conflict_flag, published_at
                FROM approved_research_overlay
                WHERE approval_status = 'published'
                ORDER BY published_at DESC, id DESC
                LIMIT 100
                """
            )
        )
        implemented = _rows(
            conn.execute(
                """
                SELECT c.reference_code, c.category, fs.title, fs.feature_category, c.updated_at
                FROM contributions c
                LEFT JOIN feature_suggestions fs ON fs.contribution_id = c.id
                WHERE c.status = 'implemented' AND c.category = 'feature'
                ORDER BY c.updated_at DESC
                LIMIT 50
                """
            )
        )
        return {"research_updates": published, "implemented_improvements": implemented}
    finally:
        conn.close()


@router.get("/overlay/facility/{canonical_entity_id}")
def get_facility_overlay(canonical_entity_id: str):
    return {"items": get_published_overlay_for_facility(canonical_entity_id)}


# ---------------------------------------------------------------------------
# Private Administrator Endpoints (Server-Side Auth Required on EVERY Route)
# ---------------------------------------------------------------------------

@router.post("/admin/login")
def admin_login(req: AdminLoginRequest, request: Request):
    ip = request.client.host if request.client else "unknown"
    _rate_check(_login_hits, ip, LOGIN_RATE_LIMIT, "admin login")
    if not req.password or not _verify_admin_password(req.password):
        raise HTTPException(status_code=401, detail="Invalid administrator credentials.")
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    expires = (now + timedelta(hours=8)).isoformat()
    conn = get_contrib_conn()
    try:
        conn.execute(
            "INSERT INTO admin_sessions(token_hash, admin_label, created_at, expires_at, last_seen_at) VALUES (?,?,?,?,?)",
            (_sha256_text(token), "admin", now.isoformat(), expires, now.isoformat()),
        )
        _audit(conn, "admin", "admin_login", "session", None, {})
        conn.commit()
        return {"token": token, "expires_at": expires, "admin_label": "admin"}
    finally:
        conn.close()


@router.post("/admin/logout")
def admin_logout(
    authorization: Optional[str] = Header(default=None),
    x_admin_session: Optional[str] = Header(default=None),
    _admin: str = Depends(_require_admin),
):
    raw = authorization[7:].strip() if (authorization and authorization.lower().startswith("bearer ")) else (x_admin_session or "").strip()
    conn = get_contrib_conn()
    try:
        conn.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (_sha256_text(raw),))
        _audit(conn, "admin", "admin_logout", "session", None, {})
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@router.get("/admin/me")
def admin_me(admin_label: str = Depends(_require_admin)):
    return {"authenticated": True, "admin_label": admin_label}


@router.get("/admin/submissions")
def admin_list_submissions(
    status: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    _admin: str = Depends(_require_admin),
):
    conn = get_contrib_conn()
    try:
        clauses, params = [], []
        if status and status != "all":
            clauses.append("c.status = ?")
            params.append(status)
        if category and category != "all":
            clauses.append("c.category = ?")
            params.append(category)
        if priority and priority != "all":
            clauses.append("c.priority = ?")
            params.append(priority)
        if search and search.strip():
            like = f"%{search.strip().lower()}%"
            clauses.append("(lower(c.reference_code) LIKE ? OR lower(coalesce(c.facility_name_snapshot,'')) LIKE ? OR lower(c.explanation) LIKE ?)")
            params.extend([like, like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        items = _rows(
            conn.execute(
                f"""
                SELECT c.id, c.reference_code, c.category, c.status, c.priority,
                       c.canonical_entity_id, c.facility_name_snapshot, c.parameter_key,
                       c.existing_value_text, c.proposed_value_text, c.unit,
                       c.reporting_period, c.measurement_boundary, c.explanation,
                       c.preliminary_flags_json, c.created_at, c.updated_at,
                       ct.display_name, ct.organization_self_reported, ct.is_anonymous, ct.recognition_consent
                FROM contributions c
                JOIN contributors ct ON ct.id = c.contributor_id
                {where}
                ORDER BY c.created_at DESC, c.id DESC
                LIMIT 200
                """,
                params,
            )
        )
        return {"items": items, "count": len(items)}
    finally:
        conn.close()


@router.get("/admin/submissions/{contrib_id}")
def admin_get_submission(contrib_id: int, _admin: str = Depends(_require_admin)):
    conn = get_contrib_conn()
    try:
        row = conn.execute(
            """
            SELECT c.*, ct.display_name, ct.organization_self_reported, ct.contact_email_private,
                   ct.public_profile_url, ct.is_anonymous, ct.recognition_consent
            FROM contributions c
            JOIN contributors ct ON ct.id = c.contributor_id
            WHERE c.id = ?
            """,
            (contrib_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Submission not found.")
        d = dict(row)
        d.pop("tracking_token_hash", None)
        sources = _rows(conn.execute("SELECT id, url, label, page_or_section, is_primary FROM contribution_sources WHERE contribution_id = ?", (contrib_id,)))
        atts = _rows(conn.execute("SELECT id, original_filename, mime_type, size_bytes, sha256, uploaded_at FROM supporting_attachments WHERE contribution_id = ?", (contrib_id,)))
        decisions = _rows(conn.execute("SELECT * FROM review_decisions WHERE contribution_id = ? ORDER BY id DESC", (contrib_id,)))
        history = _rows(conn.execute("SELECT * FROM status_history WHERE contribution_id = ? ORDER BY id ASC", (contrib_id,)))
        feat = conn.execute("SELECT * FROM feature_suggestions WHERE contribution_id = ?", (contrib_id,)).fetchone()
        bug = conn.execute("SELECT * FROM bug_reports WHERE contribution_id = ?", (contrib_id,)).fetchone()
        overlay = _rows(conn.execute("SELECT * FROM approved_research_overlay WHERE contribution_id = ? ORDER BY id DESC", (contrib_id,)))
        live_snap = _snapshot_facility_param(d["canonical_entity_id"], d["parameter_key"]) if d.get("canonical_entity_id") else None
        return {
            "submission": d,
            "sources": sources,
            "attachments": atts,
            "decisions": decisions,
            "history": history,
            "feature_suggestion": dict(feat) if feat else None,
            "bug_report": dict(bug) if bug else None,
            "overlay_entries": overlay,
            "live_v8_snapshot": live_snap,
        }
    finally:
        conn.close()


@router.get("/admin/attachments/{attachment_id}")
def admin_download_attachment(attachment_id: int, _admin: str = Depends(_require_admin)):
    conn = get_contrib_conn()
    try:
        row = conn.execute("SELECT original_filename, stored_filename, mime_type FROM supporting_attachments WHERE id = ?", (attachment_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Attachment not found.")
        fpath = (_uploads_dir() / row["stored_filename"]).resolve()
        if not fpath.exists() or fpath.parent != _uploads_dir().resolve():
            raise HTTPException(status_code=404, detail="Attachment file missing.")
        return FileResponse(str(fpath), media_type=row["mime_type"], filename=row["original_filename"])
    finally:
        conn.close()


@router.post("/admin/submissions/{contrib_id}/review")
def admin_review_submission(contrib_id: int, req: ReviewActionRequest, admin_label: str = Depends(_require_admin)):
    action = (req.action or "").strip().lower()
    notes = _sanitize_text(req.verification_notes, 2000)
    if action in ("approve", "reject", "quarantine_conflict") and len(notes) < 5:
        raise HTTPException(status_code=400, detail="Please record a clear verification reason for this decision.")

    action_to_status = {
        "under_review": "under_review",
        "needs_evidence": "needs_evidence",
        "approve": "accepted",
        "reject": "rejected",
        "duplicate": "duplicate",
        "implemented": "implemented",
        "quarantine_conflict": "under_review",
    }
    if action not in action_to_status:
        raise HTTPException(status_code=400, detail="Invalid review action.")

    now = _now_iso()
    conn = get_contrib_conn()
    try:
        row = conn.execute("SELECT * FROM contributions WHERE id = ?", (contrib_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Submission not found.")
        old_status = row["status"]
        new_status = action_to_status[action]

        prim_src = conn.execute("SELECT url, label FROM contribution_sources WHERE contribution_id = ? AND is_primary = 1 LIMIT 1", (contrib_id,)).fetchone()
        live_snap = _snapshot_facility_param(row["canonical_entity_id"], row["parameter_key"]) if row["canonical_entity_id"] else None

        conn.execute(
            "UPDATE contributions SET status = ?, duplicate_of_ref = COALESCE(?, duplicate_of_ref), updated_at = ? WHERE id = ?",
            (new_status, req.duplicate_of_ref, now, contrib_id),
        )
        conn.execute(
            "INSERT INTO review_decisions(contribution_id, admin_label, decision, verification_notes, existing_snapshot_json, decided_at) VALUES (?,?,?,?,?,?)",
            (contrib_id, admin_label, action, notes, json.dumps(live_snap) if live_snap else None, now),
        )
        conn.execute(
            "INSERT INTO status_history(contribution_id, old_status, new_status, actor, reason, changed_at) VALUES (?,?,?,?,?,?)",
            (contrib_id, old_status, new_status, admin_label, notes, now),
        )

        overlay_id = None
        # Approval creates an 'approved' (NOT yet published!) overlay entry for factual categories
        if action in ("approve", "quarantine_conflict") and row["category"] in ("correction", "missing_data", "new_facility"):
            change_map = {
                "correction": "corrected_value",
                "missing_data": "missing_data_added",
                "new_facility": "new_facility",  # Unified canonical contract with evidence_overlay & automation_router (ISS-01 / Part D1)
            }
            meta_json = None
            if row["category"] == "new_facility":
                try:
                    extra = json.loads(row["extra_json"] or "{}") if row["extra_json"] else {}
                except Exception:
                    extra = {}
                op_mw = None
                pl_mw = None
                pk = (row["parameter_key"] or "").lower()
                pv = _sanitize_text(req.corrected_value, 120) if req.corrected_value is not None else (row["proposed_value_text"] or "")
                try:
                    pv_num = float(str(pv).replace(",", "").strip()) if pv else None
                except ValueError:
                    pv_num = None
                op_status = (extra.get("operational_status") or "announced").strip()
                is_op_status = any(k in op_status.lower() for k in ("operat", "live", "commission", "active"))
                if pv_num is not None and pv_num > 0:
                    if "plan" in (row["measurement_boundary"] or "").lower() or not is_op_status:
                        pl_mw = pv_num
                    else:
                        op_mw = pv_num
                meta_obj = {
                    "facility_name": row["facility_name_snapshot"] or "Published facility",
                    "operator": extra.get("operator") or "Unknown operator",
                    "parent_company": extra.get("parent_company") or None,
                    "state_ut": extra.get("state_ut") or "India",
                    "district": extra.get("district") or None,
                    "city": extra.get("city") or None,
                    "operational_status": op_status,
                    "operational_capacity_mw": op_mw,
                    "planned_capacity_mw": pl_mw,
                    "source_url": prim_src["url"] if prim_src else None,
                    "source_title": prim_src["label"] if prim_src else "Community primary source",
                    # Part D6: Never auto-expose community coordinates without explicit verified authorization
                    "public_location_eligible": False,
                    "precision_class": "None",
                    "location_basis": "Inventory-only (community submission; verified public pin not authorized)",
                    "submission_source": "community_contribution",
                }
                meta_json = json.dumps(meta_obj)
            ov_cur = conn.execute(
                """
                INSERT INTO approved_research_overlay(
                    contribution_id, reference_code, canonical_entity_id, facility_name,
                    parameter_key, original_value, original_source, new_value, new_unit,
                    new_source_url, new_source_label, reporting_period, measurement_boundary,
                    verification_notes, change_type, approval_status, conflict_flag, approved_at, metadata_json
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'approved',?,?,?)
                """,
                (
                    contrib_id,
                    row["reference_code"],
                    row["canonical_entity_id"],
                    row["facility_name_snapshot"],
                    row["parameter_key"] or ("new_facility" if row["category"] == "new_facility" else "general"),
                    row["existing_value_text"],
                    live_snap.get("existing_source") if live_snap else None,
                    _sanitize_text(req.corrected_value, 600) if req.corrected_value is not None else (row["proposed_value_text"] or row["facility_name_snapshot"] or "Approved"),
                    _sanitize_text(req.corrected_unit, 40) if req.corrected_unit is not None else row["unit"],
                    prim_src["url"] if prim_src else None,
                    prim_src["label"] if prim_src else None,
                    _sanitize_text(req.corrected_period, 80) if req.corrected_period is not None else row["reporting_period"],
                    _sanitize_text(req.corrected_boundary, 60) if req.corrected_boundary is not None else row["measurement_boundary"],
                    notes,
                    change_map[row["category"]],
                    1 if (req.conflict_flag or action == "quarantine_conflict") else 0,
                    now,
                    meta_json,
                ),
            )
            overlay_id = ov_cur.lastrowid

        _audit(conn, admin_label, f"review_{action}", "contribution", row["reference_code"], {"old_status": old_status, "new_status": new_status, "overlay_id": overlay_id})
        _emit_event(conn, f"contribution.{action}", contrib_id, row["reference_code"], {"status": new_status, "overlay_id": overlay_id})
        conn.commit()
        return {
            "ok": True,
            "reference_code": row["reference_code"],
            "status": new_status,
            "overlay_id": overlay_id,
            "overlay_status": "approved" if overlay_id else None,
            "note": "Approved updates remain unpublished until explicitly published via the Publish action." if overlay_id else None,
        }
    finally:
        conn.close()


@router.post("/admin/overlay/{overlay_id}/publish")
def admin_publish_overlay(overlay_id: int, admin_label: str = Depends(_require_admin)):
    now = _now_iso()
    conn = get_contrib_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        ov = conn.execute("SELECT * FROM approved_research_overlay WHERE id = ?", (overlay_id,)).fetchone()
        if not ov:
            conn.rollback()
            raise HTTPException(status_code=404, detail="Overlay entry not found.")
        if ov["approval_status"] != "approved":
            conn.rollback()
            raise HTTPException(status_code=400, detail=f"Only 'approved' entries can be published (current: {ov['approval_status']}).")
        # Part D5: Block silent publication of conflicting evidence
        if int(ov["conflict_flag"] or 0) == 1:
            conn.rollback()
            raise HTTPException(status_code=409, detail="Conflicting evidence cannot be silently published. Resolve conflict first.")
        # Part D1/D5: Atomically allocate a canonical PUB-DC-XXXX ID for community new_facility entries lacking one
        assigned_cid = (ov["canonical_entity_id"] or "").strip() or None
        if ov["change_type"] in ("new_facility", "facility_suggested_approved") and not assigned_cid:
            existing_pub = conn.execute("SELECT canonical_entity_id FROM approved_research_overlay WHERE canonical_entity_id LIKE 'PUB-DC-%'").fetchall()
            max_n = 0
            for er in existing_pub:
                m = re.match(r"PUB-DC-(\d+)$", str(er[0] or ""))
                if m:
                    max_n = max(max_n, int(m.group(1)))
            assigned_cid = f"PUB-DC-{max_n + 1:04d}"
            conn.execute("UPDATE approved_research_overlay SET canonical_entity_id = ? WHERE id = ?", (assigned_cid, overlay_id))
            if ov["contribution_id"]:
                conn.execute("UPDATE contributions SET canonical_entity_id = ? WHERE id = ? AND canonical_entity_id IS NULL", (assigned_cid, ov["contribution_id"]))
        # Supersede any prior published entry for the same entity + parameter (preserving history!)
        if assigned_cid and ov["parameter_key"]:
            conn.execute(
                "UPDATE approved_research_overlay SET approval_status = 'superseded', superseded_by_id = ? WHERE canonical_entity_id = ? AND parameter_key = ? AND approval_status = 'published' AND id != ?",
                (overlay_id, assigned_cid, ov["parameter_key"], overlay_id),
            )
        conn.execute(
            "UPDATE approved_research_overlay SET approval_status = 'published', published_at = ? WHERE id = ?",
            (now, overlay_id),
        )
        _audit(conn, admin_label, "overlay_published", "overlay", str(overlay_id), {"reference_code": ov["reference_code"], "canonical_entity_id": assigned_cid})
        _emit_event(conn, "overlay.published", ov["contribution_id"], ov["reference_code"], {"overlay_id": overlay_id, "canonical_entity_id": assigned_cid})
        conn.commit()
        return {"ok": True, "overlay_id": overlay_id, "canonical_entity_id": assigned_cid, "approval_status": "published", "published_at": now}
    except HTTPException:
        raise
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Publication failed atomically: {exc}") from exc
    finally:
        conn.close()


@router.post("/admin/overlay/{overlay_id}/rollback")
def admin_rollback_overlay(overlay_id: int, req: RollbackRequest, admin_label: str = Depends(_require_admin)):
    reason = _sanitize_text(req.reason, 1000)
    if len(reason) < 5:
        raise HTTPException(status_code=400, detail="Please provide a rollback reason.")
    now = _now_iso()
    conn = get_contrib_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        ov = conn.execute("SELECT * FROM approved_research_overlay WHERE id = ?", (overlay_id,)).fetchone()
        if not ov:
            conn.rollback()
            raise HTTPException(status_code=404, detail="Overlay entry not found.")
        if ov["approval_status"] not in ("published", "approved"):
            conn.rollback()
            raise HTTPException(status_code=400, detail=f"Cannot roll back entry with status '{ov['approval_status']}'.")
        conn.execute(
            "UPDATE approved_research_overlay SET approval_status = 'rolled_back', rolled_back_at = ?, rollback_reason = ? WHERE id = ?",
            (now, reason, overlay_id),
        )
        # Part D5: Restore the prior superseded overlay entry if one exists!
        restored_id = None
        if ov["approval_status"] == "published":
            prev_sup = conn.execute(
                "SELECT id FROM approved_research_overlay WHERE superseded_by_id = ? AND approval_status = 'superseded' ORDER BY id DESC LIMIT 1",
                (overlay_id,),
            ).fetchone()
            if prev_sup:
                restored_id = int(prev_sup["id"])
                conn.execute(
                    "UPDATE approved_research_overlay SET approval_status = 'published', superseded_by_id = NULL WHERE id = ?",
                    (restored_id,),
                )
        _audit(conn, admin_label, "overlay_rolled_back", "overlay", str(overlay_id), {"reference_code": ov["reference_code"], "reason": reason, "restored_overlay_id": restored_id})
        _emit_event(conn, "overlay.rolled_back", ov["contribution_id"], ov["reference_code"], {"overlay_id": overlay_id, "restored_overlay_id": restored_id})
        conn.commit()
        return {"ok": True, "overlay_id": overlay_id, "approval_status": "rolled_back", "restored_overlay_id": restored_id}
    finally:
        conn.close()


@router.get("/admin/overlay")
def admin_list_overlay(_admin: str = Depends(_require_admin)):
    conn = get_contrib_conn()
    try:
        return {"items": _rows(conn.execute("SELECT * FROM approved_research_overlay ORDER BY id DESC LIMIT 200"))}
    finally:
        conn.close()


@router.get("/admin/contributors")
def admin_list_contributors(_admin: str = Depends(_require_admin)):
    conn = get_contrib_conn()
    try:
        return {"items": _rows(conn.execute("SELECT * FROM contributors ORDER BY id DESC LIMIT 200"))}
    finally:
        conn.close()


@router.get("/admin/audit")
def admin_list_audit(_admin: str = Depends(_require_admin)):
    conn = get_contrib_conn()
    try:
        return {"items": _rows(conn.execute("SELECT * FROM audit_events ORDER BY id DESC LIMIT 200"))}
    finally:
        conn.close()


@router.get("/integration/events")
def n8n_integration_events(x_webhook_secret: Optional[str] = Header(default=None)):
    """Future n8n read-only event hook. Disabled unless CONTRIB_WEBHOOK_SECRET is configured."""
    secret = os.getenv("CONTRIB_WEBHOOK_SECRET", "").strip()
    if not secret:
        raise HTTPException(status_code=503, detail="Integration webhook secret is not configured.")
    if not x_webhook_secret or not hmac.compare_digest(x_webhook_secret.encode("utf-8"), secret.encode("utf-8")):
        raise HTTPException(status_code=403, detail="Invalid integration secret.")
    conn = get_contrib_conn()
    try:
        return {"events": _rows(conn.execute("SELECT * FROM n8n_integration_events WHERE processed_flag = 0 ORDER BY id ASC LIMIT 100"))}
    finally:
        conn.close()
