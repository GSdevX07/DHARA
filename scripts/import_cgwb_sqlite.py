"""
Safe Idempotent CGWB SQLite Importer (Phase 7)
---------------------------------------------
Creates a dedicated `groundwater_observations_cgwb` table (kept strictly
isolated from rainfall, stream discharge, climatology, and DC water use).

Safety Rules:
  - Defaults to --dry-run (performs ZERO writes to sustainability_platform.db).
  - Requires explicit --apply to create a timestamped DB backup and execute the
    transactional import.
  - Idempotent via UNIQUE(observation_uid) + INSERT OR IGNORE.
  - Validates every row before insertion and rolls back automatically on error.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "sustainability_platform.db"
DEFAULT_CSV = BASE_DIR / "data" / "processed" / "cgwb" / "cgwb_groundwater_observations.csv"

DDL_GROUNDWATER_CGWB = """
CREATE TABLE IF NOT EXISTS groundwater_observations_cgwb (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    observation_uid TEXT NOT NULL UNIQUE,
    candidate_location_id TEXT,
    source_dataset TEXT NOT NULL,
    original_source_file TEXT NOT NULL,
    source_worksheet TEXT NOT NULL,
    original_row_reference TEXT NOT NULL,
    season TEXT NOT NULL,
    state TEXT NOT NULL,
    district TEXT NOT NULL,
    canonical_district TEXT NOT NULL,
    block TEXT,
    village TEXT,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    observation_date TEXT NOT NULL,
    observation_year INTEGER NOT NULL,
    depth_to_water_m_bgl REAL NOT NULL,
    unit TEXT NOT NULL,
    aquifer_type TEXT NOT NULL,
    data_classification TEXT NOT NULL,
    extraction_status TEXT NOT NULL,
    flag_exact_duplicate INTEGER NOT NULL DEFAULT 0,
    flag_possible_duplicate INTEGER NOT NULL DEFAULT 0,
    flag_different_monitoring_location INTEGER NOT NULL DEFAULT 0,
    flag_same_coord_different_village INTEGER NOT NULL DEFAULT 0,
    flag_suspected_outlier INTEGER NOT NULL DEFAULT 0,
    flag_zero_reading INTEGER NOT NULL DEFAULT 0,
    flag_unverified_station_identity INTEGER NOT NULL DEFAULT 1,
    imported_at TEXT NOT NULL
);
""".strip()

DDL_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_cgwb_district_season ON groundwater_observations_cgwb(canonical_district, season, observation_year);",
    "CREATE INDEX IF NOT EXISTS idx_cgwb_candidate_loc ON groundwater_observations_cgwb(candidate_location_id, season, observation_date);",
]


def _to_bool_int(val: Any) -> int:
    return 1 if str(val).strip().lower() in {"1", "true", "yes"} else 0


def validate_csv_row(row: Dict[str, str]) -> Tuple[bool, str, Tuple[Any, ...]]:
    """Validate required fields, numeric coordinates/depth, ISO date, and m bgl unit."""
    uid = (row.get("observation_uid") or "").strip()
    if not uid:
        return False, "Missing observation_uid", ()
    if (row.get("extraction_status") or "").strip().lower() == "invalid":
        return False, "Row marked invalid during extraction", ()
    if (row.get("unit") or "").strip().lower() != "m bgl":
        return False, f"Unconfirmed unit '{row.get('unit')}'", ()
    dt = (row.get("observation_date") or "").strip()
    try:
        parsed_dt = datetime.strptime(dt, "%Y-%m-%d")
    except ValueError:
        return False, f"Invalid ISO date '{dt}'", ()
    try:
        lat = float(row["latitude"])
        lon = float(row["longitude"])
        depth = float(row["depth_to_water_m_bgl"])
    except (KeyError, TypeError, ValueError):
        return False, "Non-numeric latitude/longitude/depth", ()
    if not (6.0 <= lat <= 38.0 and 68.0 <= lon <= 98.0):
        return False, f"Coordinates outside India bounds ({lat}, {lon})", ()

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    params = (
        uid,
        (row.get("candidate_location_id") or "").strip() or None,
        row["source_dataset"].strip(),
        row["original_source_file"].strip(),
        row["source_worksheet"].strip(),
        row["original_row_reference"].strip(),
        row["season"].strip(),
        row["state"].strip(),
        row["district"].strip(),
        row["canonical_district"].strip(),
        (row.get("block") or "").strip(),
        (row.get("village") or "").strip(),
        lat,
        lon,
        dt,
        parsed_dt.year,
        depth,
        "m bgl",
        (row.get("aquifer_type") or "Undisclosed in CGWB compilation PDF").strip(),
        (row.get("data_classification") or "Historical groundwater level observation").strip(),
        row["extraction_status"].strip(),
        _to_bool_int(row.get("flag_exact_duplicate")),
        _to_bool_int(row.get("flag_possible_duplicate")),
        _to_bool_int(row.get("flag_different_monitoring_location")),
        _to_bool_int(row.get("flag_same_coord_different_village")),
        _to_bool_int(row.get("flag_suspected_outlier")),
        _to_bool_int(row.get("flag_zero_reading")),
        _to_bool_int(row.get("flag_unverified_station_identity", "True")),
        now_iso,
    )
    return True, "", params


def run_import(csv_path: Path, db_path: Path, apply_changes: bool = False) -> Dict[str, Any]:
    if not csv_path.exists():
        raise FileNotFoundError(f"Processed CGWB CSV not found: {csv_path}")
    if not db_path.exists():
        raise FileNotFoundError(f"SQLite database not found: {db_path}")

    with open(csv_path, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    valid_params: List[Tuple[Any, ...]] = []
    invalid_reasons: Dict[str, int] = {}
    for row in rows:
        ok, reason, params = validate_csv_row(row)
        if ok:
            valid_params.append(params)
        else:
            invalid_reasons[reason] = invalid_reasons.get(reason, 0) + 1

    with sqlite3.connect(str(db_path)) as conn:
        table_exists = (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='groundwater_observations_cgwb'"
            ).fetchone()
            is not None
        )
        existing_uids = (
            {r[0] for r in conn.execute("SELECT observation_uid FROM groundwater_observations_cgwb")}
            if table_exists
            else set()
        )
        existing_table_counts = {
            r[0]: conn.execute(f"SELECT COUNT(*) FROM {r[0]}").fetchone()[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        }

    would_insert = sum(1 for p in valid_params if p[0] not in existing_uids)
    would_ignore_dup = len(valid_params) - would_insert

    if not apply_changes:
        return {
            "mode": "DRY_RUN (NO DATABASE WRITES PERFORMED)",
            "db_path": str(db_path),
            "csv_path": str(csv_path),
            "target_table": "groundwater_observations_cgwb",
            "table_currently_exists": table_exists,
            "existing_db_tables_preserved": existing_table_counts,
            "csv_total_rows": len(rows),
            "validated_rows": len(valid_params),
            "invalid_skipped": len(rows) - len(valid_params),
            "invalid_reasons": invalid_reasons,
            "would_insert_new_rows": would_insert,
            "would_ignore_existing_duplicates": would_ignore_dup,
            "backup_command_when_approved": (
                f"Copy-Item \"{db_path}\" \"{db_path.parent / 'backups' / 'sustainability_platform_backup_pre_cgwb.db'}\""
            ),
            "apply_command": (
                f".\\.venv\\Scripts\\python.exe scripts\\import_cgwb_sqlite.py --apply"
            ),
        }

    # Explicit --apply mode: mandatory timestamped backup inside data/backups/ + transactional write
    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"sustainability_platform_backup_pre_cgwb_{ts}.db"
    if backup_path.exists():
        raise FileExistsError(f"Refusing to overwrite existing backup: {backup_path}")
    shutil.copy2(db_path, backup_path)

    inserted = 0
    ignored = 0
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("BEGIN TRANSACTION;")
        conn.execute(DDL_GROUNDWATER_CGWB)
        for idx_sql in DDL_INDEXES:
            conn.execute(idx_sql)

        insert_sql = """
            INSERT OR IGNORE INTO groundwater_observations_cgwb (
                observation_uid, candidate_location_id, source_dataset, original_source_file,
                source_worksheet, original_row_reference, season, state, district,
                canonical_district, block, village, latitude, longitude,
                observation_date, observation_year, depth_to_water_m_bgl, unit,
                aquifer_type, data_classification, extraction_status,
                flag_exact_duplicate, flag_possible_duplicate,
                flag_different_monitoring_location, flag_same_coord_different_village,
                flag_suspected_outlier, flag_zero_reading,
                flag_unverified_station_identity, imported_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """
        cur = conn.cursor()
        for p in valid_params:
            cur.execute(insert_sql, p)
            if cur.rowcount == 1:
                inserted += 1
            else:
                ignored += 1

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
        total_cgwb = (
            conn.execute("SELECT COUNT(*) FROM groundwater_observations_cgwb").fetchone()[0]
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='groundwater_observations_cgwb'").fetchone()
            else 0
        )
        conn.close()

    return {
        "mode": "APPLIED (TRANSACTIONAL IMPORT COMPLETED)",
        "backup_created": str(backup_path),
        "target_table": "groundwater_observations_cgwb",
        "csv_total_rows": len(rows),
        "inserted_rows": inserted,
        "duplicates_ignored": ignored,
        "invalid_skipped": len(rows) - len(valid_params),
        "table_total_rows": total_cgwb,
        "sqlite_integrity_check": integrity,
        "foreign_key_errors": len(fk_errors),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Safe Idempotent CGWB SQLite Importer")
    parser.add_argument("--csv", default=str(DEFAULT_CSV), help="Path to cgwb_groundwater_observations.csv")
    parser.add_argument("--db", default=str(DB_PATH), help="Path to sustainability_platform.db")
    parser.add_argument("--dry-run", action="store_true", help="Validate and preview import without modifying SQLite (default)")
    parser.add_argument("--apply", action="store_true", help="Create timestamped backup and apply transactional import")
    args = parser.parse_args()

    res = run_import(Path(args.csv), Path(args.db), apply_changes=bool(args.apply and not args.dry_run))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
