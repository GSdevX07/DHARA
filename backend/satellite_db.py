"""
Phase 23 — Separate Versioned Satellite & Environmental Intelligence Database
=============================================================================
Database file: data/satellite/dhara_satellite_environment_v1.db
NEVER modifies authoritative India_Data_Center_Map_v8.db or AEC-PI engines.
Uses UTC internally; displayed in IST (Asia/Kolkata) in the admin dashboard.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import satellite_license_registry as lic

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SAT_DB = BASE_DIR / "data" / "satellite" / "dhara_satellite_environment_v1.db"


def _db_path() -> Path:
    override = os.getenv("SATELLITE_DB_PATH", "").strip()
    return Path(override) if override else DEFAULT_SAT_DB


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def build_scientific_identity_key(
    dataset_id: str,
    parameter: str,
    geographic_boundary: str,
    unit: str,
    observation_period: str,
    dataset_version: str,
    value_or_revision: Any,
) -> str:
    canonical = {
        "dataset_id": str(dataset_id or "").strip(),
        "parameter": str(parameter or "").strip(),
        "geographic_boundary": str(geographic_boundary or "").strip(),
        "unit": str(unit or "").strip(),
        "observation_period": str(observation_period or "").strip(),
        "dataset_version": str(dataset_version or "").strip(),
        "value_or_revision": value_or_revision,
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS provider_registry (
    provider_id TEXT PRIMARY KEY,
    provider_name TEXT NOT NULL,
    auth_mode TEXT NOT NULL,
    free_only_status TEXT NOT NULL,
    service_status TEXT NOT NULL,
    credential_configured INTEGER NOT NULL DEFAULT 0,
    last_checked_at TEXT,
    last_result_note TEXT
);

CREATE TABLE IF NOT EXISTS dataset_registry (
    dataset_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    dataset_name TEXT NOT NULL,
    dataset_version TEXT,
    data_origin TEXT NOT NULL,
    official_source TEXT NOT NULL,
    license TEXT,
    free_access_status TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS licensing_permissions (
    dataset_id TEXT PRIMARY KEY,
    states_json TEXT NOT NULL,
    local_research_permission INTEGER NOT NULL DEFAULT 0,
    numerical_analysis_permission INTEGER NOT NULL DEFAULT 0,
    public_visualization_permission INTEGER NOT NULL DEFAULT 0,
    proxy_permission INTEGER NOT NULL DEFAULT 0,
    caching_permission INTEGER NOT NULL DEFAULT 0,
    raw_redistribution_permission INTEGER NOT NULL DEFAULT 0,
    derived_stats_redistribution_permission INTEGER NOT NULL DEFAULT 0,
    export_permission INTEGER NOT NULL DEFAULT 0,
    verification_date TEXT NOT NULL,
    supporting_evidence TEXT
);

CREATE TABLE IF NOT EXISTS retrieval_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    dataset_id TEXT,
    operation TEXT NOT NULL,
    http_status INTEGER,
    ok INTEGER NOT NULL DEFAULT 0,
    items_count INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    retrieved_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS satellite_catalogue_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT UNIQUE NOT NULL,
    provider_id TEXT NOT NULL,
    collection_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    acquisition_date TEXT,
    bbox_json TEXT,
    online_flag TEXT,
    is_free INTEGER NOT NULL DEFAULT 0,
    resolution_m TEXT,
    crs TEXT,
    metadata_json TEXT,
    discovered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS downloaded_products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT UNIQUE NOT NULL,
    collection_id TEXT NOT NULL,
    local_rel_path TEXT,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT,
    license_state TEXT NOT NULL,
    downloaded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS regional_environmental_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT UNIQUE NOT NULL,
    dataset_id TEXT NOT NULL,
    hub_name TEXT,
    state_ut TEXT,
    district TEXT,
    station_or_cell TEXT,
    parameter TEXT NOT NULL,
    original_value_text TEXT,
    normalized_value REAL,
    unit TEXT NOT NULL,
    observation_period TEXT NOT NULL,
    dataset_version TEXT,
    data_origin TEXT NOT NULL,
    measurement_boundary TEXT NOT NULL,
    lat REAL,
    lon REAL,
    coord_corrected INTEGER NOT NULL DEFAULT 0,
    raw_sign_preserved TEXT,
    license_state TEXT NOT NULL,
    publication_status TEXT NOT NULL DEFAULT 'staged',
    source_url TEXT,
    quality_flags_json TEXT,
    retrieved_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raster_processing_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT UNIQUE NOT NULL,
    dataset_id TEXT NOT NULL,
    hub_name TEXT,
    metric TEXT NOT NULL,
    value REAL,
    unit TEXT,
    native_crs TEXT,
    spatial_resolution TEXT,
    valid_pixel_fraction REAL,
    cloud_cover_pct REAL,
    nodata_value TEXT,
    acquisition_date TEXT,
    processing_level TEXT,
    sensor_identity TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS geographic_buffer_assessments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hub_name TEXT NOT NULL,
    buffer_km REAL NOT NULL,
    center_lat REAL NOT NULL,
    center_lon REAL NOT NULL,
    crs_projected TEXT NOT NULL,
    area_sq_km REAL NOT NULL,
    dataset_id TEXT NOT NULL,
    metric TEXT NOT NULL,
    regional_value REAL,
    unit TEXT,
    resolution_warning TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quality_findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id TEXT,
    severity TEXT NOT NULL,
    finding_type TEXT NOT NULL,
    message TEXT NOT NULL,
    details_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS staged_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT UNIQUE NOT NULL,
    dataset_id TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    hub_name TEXT,
    parameter TEXT NOT NULL,
    proposed_value_text TEXT,
    normalized_value REAL,
    unit TEXT,
    observation_period TEXT,
    dataset_version TEXT,
    geographic_boundary TEXT,
    existing_value_text TEXT,
    scientific_classification TEXT NOT NULL,
    quality_status TEXT NOT NULL,
    license_status TEXT NOT NULL,
    reason_proposed TEXT,
    source_url TEXT,
    review_status TEXT NOT NULL DEFAULT 'pending',
    details_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approved_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    staged_id INTEGER NOT NULL,
    dedup_key TEXT UNIQUE NOT NULL,
    dataset_id TEXT NOT NULL,
    hub_name TEXT,
    parameter TEXT NOT NULL,
    value_text TEXT,
    normalized_value REAL,
    unit TEXT,
    observation_period TEXT,
    approved_by TEXT NOT NULL,
    approved_at TEXT NOT NULL,
    publication_state TEXT NOT NULL DEFAULT 'approved_not_published'
);

CREATE TABLE IF NOT EXISTS publication_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    approved_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT,
    acted_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS superseded_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    original_dedup_key TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    parameter TEXT NOT NULL,
    old_value_text TEXT,
    reason TEXT,
    superseded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS retrieval_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    dataset_id TEXT,
    http_status INTEGER,
    error_type TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quota_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    service_id TEXT NOT NULL,
    request_count INTEGER NOT NULL DEFAULT 0,
    quota_limit_reported INTEGER,
    cooldown_until TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE(provider_id, service_id)
);

CREATE TABLE IF NOT EXISTS dataset_freshness (
    dataset_id TEXT PRIMARY KEY,
    last_successful_fetch_at TEXT,
    latest_observation_period TEXT,
    freshness_status TEXT NOT NULL DEFAULT 'unknown'
);

CREATE TABLE IF NOT EXISTS cpcb_aqi_cache (
    cache_key TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    fetched_at_epoch REAL NOT NULL,
    fetched_at_iso TEXT NOT NULL
);
"""


def get_sat_conn() -> sqlite3.Connection:
    p = _db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    _seed_registries(conn)
    return conn


def _seed_registries(conn: sqlite3.Connection) -> None:
    now = now_utc_iso()
    # Seed datasets & permissions idempotently
    for d in lic.DATASET_PERMISSION_REGISTER:
        conn.execute(
            """
            INSERT OR IGNORE INTO dataset_registry(
                dataset_id, provider, dataset_name, dataset_version, data_origin,
                official_source, license, free_access_status, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (d["dataset_id"], d["provider"], d["dataset_name"], d["dataset_version"], d["data_origin"], d["official_source"], d["license"], d["free_access_status"], now),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO licensing_permissions(
                dataset_id, states_json, local_research_permission, numerical_analysis_permission,
                public_visualization_permission, proxy_permission, caching_permission,
                raw_redistribution_permission, derived_stats_redistribution_permission,
                export_permission, verification_date, supporting_evidence
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                d["dataset_id"], json.dumps(d["states"]),
                int(d["local_research_permission"]), int(d["numerical_analysis_permission"]),
                int(d["public_visualization_permission"]), int(d["proxy_permission"]),
                int(d["caching_permission"]), int(d["raw_redistribution_permission"]),
                int(d["derived_stats_redistribution_permission"]), int(d["export_permission"]),
                d["verification_date"], d["supporting_evidence"],
            ),
        )
        conn.execute(
            "INSERT OR IGNORE INTO dataset_freshness(dataset_id, freshness_status) VALUES (?, 'pending_fetch')",
            (d["dataset_id"],),
        )

    # Seed providers (credential presence checked from env without storing ANY secret value!)
    providers = [
        ("bhoonidhi", "ISRO NRSC Bhoonidhi STAC API", "bearer_password_refresh", "CONFIRMED_FREE_OPEN_COLLECTIONS_ONLY", "implemented_and_live_verified", int(bool(os.getenv("BHOONIDHI_USER_ID") and os.getenv("BHOONIDHI_PASSWORD")))),
        ("vedas", "ISRO SAC VEDAS API Console", "x_api_key", "PRICING_UNCONFIRMED", "externally_restricted", int(bool(os.getenv("VEDAS_API_KEY")))),
        ("data_gov_in", "data.gov.in (CPCB Real-Time AQI)", "query_api_key", "CONFIRMED_FREE", "implemented_and_live_verified", int(bool(os.getenv("DATA_GOV_IN_API_KEY")))),
        ("nwdp", "NWIC National Water Data Portal (CKAN)", "public_keyless", "CONFIRMED_FREE", "implemented_and_live_verified", 1),
        ("mosdac", "ISRO SAC MOSDAC", "pending_approval", "PRICING_UNCONFIRMED", "awaiting_administrator_approval", 0),
        ("imd_pune", "IMD Pune 0.25° Daily Rainfall NetCDF", "public_batch", "CONFIRMED_FREE", "local_research_only", 1),
    ]
    for pid, pname, amode, fstat, sstat, cred in providers:
        conn.execute(
            """
            INSERT OR IGNORE INTO provider_registry(provider_id, provider_name, auth_mode, free_only_status, service_status, credential_configured)
            VALUES (?,?,?,?,?,?)
            """,
            (pid, pname, amode, fstat, sstat, cred),
        )
    conn.commit()


def record_quota_hit(conn: sqlite3.Connection, provider_id: str, service_id: str, limit_reported: Optional[int] = None, cooldown_until: Optional[str] = None) -> None:
    conn.execute(
        """
        INSERT INTO quota_usage(provider_id, service_id, request_count, quota_limit_reported, cooldown_until, updated_at)
        VALUES (?, ?, 1, ?, ?, ?)
        ON CONFLICT(provider_id, service_id) DO UPDATE SET
            request_count = request_count + 1,
            quota_limit_reported = COALESCE(excluded.quota_limit_reported, quota_usage.quota_limit_reported),
            cooldown_until = COALESCE(excluded.cooldown_until, quota_usage.cooldown_until),
            updated_at = excluded.updated_at
        """,
        (provider_id, service_id, limit_reported, cooldown_until, now_utc_iso()),
    )


def backup_and_verify_sat_db(dest_dir: Path) -> Dict[str, Any]:
    src = _db_path()
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / f"dhara_satellite_backup_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.db"
    sconn = sqlite3.connect(str(src))
    dconn = sqlite3.connect(str(target))
    try:
        sconn.backup(dconn)
    finally:
        dconn.close()
        sconn.close()
    # Isolated integrity verification
    vconn = sqlite3.connect(str(target))
    try:
        res = vconn.execute("PRAGMA integrity_check;").fetchone()[0]
    finally:
        vconn.close()
    return {
        "backup_path": target.name,
        "size_bytes": target.stat().st_size,
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "restore_verified": res == "ok",
    }
