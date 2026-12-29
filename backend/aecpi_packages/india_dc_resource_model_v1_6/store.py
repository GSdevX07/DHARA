"""
store.py — Isolated SQLite schema & writer for experimental_estimates_v1_1.db.
Strictly separate from India_Data_Center_Map_v8.db; never modifies V8 tables.
Website-ready normalized schema linked by canonical_entity_id.
"""

import sqlite3
import json
from typing import Dict, List


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS model_run (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    framework_name TEXT NOT NULL,
    framework_version TEXT NOT NULL,
    v8_source_sha256 TEXT NOT NULL,
    weather_source TEXT NOT NULL,
    assumption_json TEXT NOT NULL,
    seed INTEGER NOT NULL,
    started_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS capacity_reconciliation_134 (
    recon_id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_entity_id TEXT NOT NULL,
    entity_name TEXT NOT NULL,
    state_ut TEXT NOT NULL,
    applicability_class TEXT NOT NULL,
    capacity_classification TEXT NOT NULL,
    campus_dedup_flag TEXT NOT NULL,
    v8_operational_it_mw REAL NOT NULL,
    v8_ultimate_campus_mw REAL NOT NULL,
    v1_1_evidence_level TEXT NOT NULL,
    v1_1_admissible_it_mw REAL NOT NULL,
    reconciliation_bucket TEXT NOT NULL,
    reason_or_note TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS facility_scenarios (
    scenario_row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    canonical_entity_id TEXT NOT NULL,
    entity_name TEXT NOT NULL,
    state_ut TEXT NOT NULL,
    city_hub TEXT NOT NULL,
    evidence_level TEXT NOT NULL,
    lifecycle_scope TEXT NOT NULL,
    quantity TEXT NOT NULL,
    cooling_or_model_scenario TEXT NOT NULL,
    decision TEXT NOT NULL,
    interval_type TEXT NOT NULL,
    low_value REAL,
    central_value REAL,
    high_value REAL,
    unit TEXT NOT NULL,
    log_width REAL,
    ratio_r REAL,
    categorical_value TEXT,
    assumption_summary TEXT NOT NULL,
    abstain_or_caveat_reason TEXT,
    FOREIGN KEY (run_id) REFERENCES model_run(run_id)
);

CREATE TABLE IF NOT EXISTS climate_era5_hourly_vs_monthly (
    climate_row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    city_hub TEXT NOT NULL,
    cooling_type TEXT NOT NULL,
    data_basis TEXT NOT NULL,
    hours_evaluated INTEGER NOT NULL,
    elevation_m REAL,
    mean_pressure_kpa REAL NOT NULL,
    hourly_annual_pue REAL NOT NULL,
    monthly_mean_pue REAL NOT NULL,
    empirical_jensen_pue_bias REAL NOT NULL,
    hourly_annual_wue_cons_l_kwh REAL NOT NULL,
    monthly_mean_wue_cons_l_kwh REAL NOT NULL,
    empirical_jensen_wue_cons_bias REAL NOT NULL,
    hourly_annual_wue_withdr_l_kwh REAL NOT NULL,
    stull_vs_exact_twb_mean_diff_c REAL NOT NULL,
    stull_vs_exact_twb_max_diff_c REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS validation_and_portfolio_checks (
    check_id INTEGER PRIMARY KEY AUTOINCREMENT,
    check_name TEXT NOT NULL,
    scope_type TEXT NOT NULL,
    entity_or_dataset TEXT NOT NULL,
    observed_metric TEXT NOT NULL,
    modeled_or_pred_metric TEXT NOT NULL,
    status_or_finding TEXT NOT NULL,
    non_transferability_note TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_fs_entity ON facility_scenarios(canonical_entity_id);
CREATE INDEX IF NOT EXISTS idx_fs_level_qty ON facility_scenarios(evidence_level, quantity);
CREATE INDEX IF NOT EXISTS idx_recon_entity ON capacity_reconciliation_134(canonical_entity_id);
"""


def init_experimental_db(db_path: str) -> sqlite3.Connection:
    con = sqlite3.connect(db_path)
    con.executescript(SCHEMA_SQL)
    con.commit()
    return con


def insert_model_run(
    con: sqlite3.Connection,
    framework_name: str,
    framework_version: str,
    v8_source_sha256: str,
    weather_source: str,
    assumptions: Dict,
    seed: int,
    started_utc: str,
) -> int:
    cur = con.cursor()
    cur.execute(
        """
        INSERT INTO model_run (
            framework_name, framework_version, v8_source_sha256,
            weather_source, assumption_json, seed, started_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            framework_name,
            framework_version,
            v8_source_sha256,
            weather_source,
            json.dumps(assumptions),
            seed,
            started_utc,
        ),
    )
    con.commit()
    return int(cur.lastrowid)


def insert_reconciliation_rows(con: sqlite3.Connection, rows: List[Dict]) -> None:
    con.executemany(
        """
        INSERT INTO capacity_reconciliation_134 (
            canonical_entity_id, entity_name, state_ut, applicability_class,
            capacity_classification, campus_dedup_flag, v8_operational_it_mw,
            v8_ultimate_campus_mw, v1_1_evidence_level, v1_1_admissible_it_mw,
            reconciliation_bucket, reason_or_note
        ) VALUES (
            :canonical_entity_id, :entity_name, :state_ut, :applicability_class,
            :capacity_classification, :campus_dedup_flag, :v8_operational_it_mw,
            :v8_ultimate_campus_mw, :v1_1_evidence_level, :v1_1_admissible_it_mw,
            :reconciliation_bucket, :reason_or_note
        )
        """,
        rows,
    )
    con.commit()


def insert_facility_scenarios(con: sqlite3.Connection, rows: List[Dict]) -> None:
    con.executemany(
        """
        INSERT INTO facility_scenarios (
            run_id, canonical_entity_id, entity_name, state_ut, city_hub,
            evidence_level, lifecycle_scope, quantity, cooling_or_model_scenario,
            decision, interval_type, low_value, central_value, high_value, unit,
            log_width, ratio_r, categorical_value, assumption_summary,
            abstain_or_caveat_reason
        ) VALUES (
            :run_id, :canonical_entity_id, :entity_name, :state_ut, :city_hub,
            :evidence_level, :lifecycle_scope, :quantity, :cooling_or_model_scenario,
            :decision, :interval_type, :low_value, :central_value, :high_value, :unit,
            :log_width, :ratio_r, :categorical_value, :assumption_summary,
            :abstain_or_caveat_reason
        )
        """,
        rows,
    )
    con.commit()


def insert_climate_rows(con: sqlite3.Connection, rows: List[Dict]) -> None:
    con.executemany(
        """
        INSERT INTO climate_era5_hourly_vs_monthly (
            city_hub, cooling_type, data_basis, hours_evaluated, elevation_m,
            mean_pressure_kpa, hourly_annual_pue, monthly_mean_pue,
            empirical_jensen_pue_bias, hourly_annual_wue_cons_l_kwh,
            monthly_mean_wue_cons_l_kwh, empirical_jensen_wue_cons_bias,
            hourly_annual_wue_withdr_l_kwh, stull_vs_exact_twb_mean_diff_c,
            stull_vs_exact_twb_max_diff_c
        ) VALUES (
            :city_hub, :cooling_type, :data_basis, :hours_evaluated, :elevation_m,
            :mean_pressure_kpa, :hourly_annual_pue, :monthly_mean_pue,
            :empirical_jensen_pue_bias, :hourly_annual_wue_cons_l_kwh,
            :monthly_mean_wue_cons_l_kwh, :empirical_jensen_wue_cons_bias,
            :hourly_annual_wue_withdr_l_kwh, :stull_vs_exact_twb_mean_diff_c,
            :stull_vs_exact_twb_max_diff_c
        )
        """,
        rows,
    )
    con.commit()


def insert_validation_rows(con: sqlite3.Connection, rows: List[Dict]) -> None:
    con.executemany(
        """
        INSERT INTO validation_and_portfolio_checks (
            check_name, scope_type, entity_or_dataset, observed_metric,
            modeled_or_pred_metric, status_or_finding, non_transferability_note
        ) VALUES (
            :check_name, :scope_type, :entity_or_dataset, :observed_metric,
            :modeled_or_pred_metric, :status_or_finding, :non_transferability_note
        )
        """,
        rows,
    )
    con.commit()
