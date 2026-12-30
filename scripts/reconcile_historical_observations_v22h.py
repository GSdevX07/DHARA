"""
Phase 22H — Historical Observation-Level Reconciliation Script (READ-ONLY)
Compares actual values, units, reporting periods, sources, and measurement boundaries
from locally available historical research packages against the live DHARA APIs:
  - data/private_research/India_Data_Center_Map_v8.db (v3, v4, v6, v7, v8 tables)
  - data/private_research/scientific_input_recovery_v1.db (ir_v1_* tables)
  - Explicitly records package availability (v4/v5 standalone DBs unavailable; v4 table inside v8.db)
Writes:
  Phase_22H_DHARA_Final_Audit_For_ChatGPT/Historical_Observation_Reconciliation_Register_v22h.xlsx
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

import openpyxl
from openpyxl.styles import Font, PatternFill
from fastapi.testclient import TestClient

from backend.main import app

BASE = Path(__file__).resolve().parent.parent
V8_DB = BASE / "data/private_research/India_Data_Center_Map_v8.db"
REC_DB = BASE / "data/private_research/scientific_input_recovery_v1.db"
OUT_DIR = BASE.parent / "Phase_22H_DHARA_Final_Audit_For_ChatGPT"
OUT_XLSX = OUT_DIR / "Historical_Observation_Reconciliation_Register_v22h.xlsx"


def ro_conn(path: Path) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def norm(v: Any) -> str:
    return " ".join(str(v or "").lower().split())


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    client = TestClient(app)

    # Pre-fetch API responses once per needed facility (cached)
    lit_resp = client.get("/api/v8/literature-coefficients").json()
    lit_text = norm(json.dumps(lit_resp))

    fac_cache: Dict[str, str] = {}
    def get_fac_text(cid: str) -> str:
        if not cid:
            return ""
        if cid not in fac_cache:
            r = client.get(f"/api/v8/india-map/facilities/{cid}")
            fac_cache[cid] = norm(r.text) if r.status_code == 200 else ""
        return fac_cache[cid]

    records: List[Dict[str, Any]] = []
    v8 = ro_conn(V8_DB)

    # 1. v7_new_verified_observations
    for r in v8.execute("SELECT * FROM v7_new_verified_observations"):
        d = dict(r)
        cid = d.get("canonical_entity_id") or ""
        val = str(d.get("value_text") or "").strip()
        avail = (d.get("availability_status") or "").upper()
        api_txt = get_fac_text(cid)
        if avail == "WITHHELD_SENSITIVE":
            status = "withheld"
        elif avail in ("QUARANTINED", "QUARANTINED_CONFLICT"):
            status = "quarantined"
        elif val and norm(val) in api_txt:
            status = "integrated"
        elif not api_txt:
            status = "missing_from_api"
        else:
            status = "missing_from_api"
        records.append({
            "source_package": "V8.db::v7_new_verified_observations",
            "record_id": d.get("granular_param_id") or d.get("obs_id") or "",
            "canonical_entity_id": cid,
            "parameter": d.get("parameter_id") or d.get("parameter_name") or "",
            "value": val[:120],
            "unit": d.get("unit") or "",
            "reporting_period": d.get("reporting_period") or "",
            "boundary": d.get("observation_level") or d.get("measurement_basis") or "",
            "source_url": d.get("source_url") or "",
            "status": status,
            "note": avail,
        })

    # 2. v3_web_verified_observations
    for r in v8.execute("SELECT * FROM v3_web_verified_observations"):
        d = dict(r)
        cid = d.get("canonical_entity_id") or ""
        val = str(d.get("value_text") or "").strip()
        level = (d.get("observation_level") or "").upper()
        avail = (d.get("availability_status") or "").upper()
        api_txt = get_fac_text(cid)
        if avail == "WITHHELD_SENSITIVE":
            status = "withheld"
        elif level in ("CONTEXT_ONLY", "REGIONAL", "STATE", "DISTRICT", "COMPANY"):
            status = "context_only"
        elif val and norm(val) in api_txt:
            status = "integrated"
        else:
            status = "superseded_or_not_verbatim"
        records.append({
            "source_package": "V8.db::v3_web_verified_observations",
            "record_id": d.get("web_obs_id") or "",
            "canonical_entity_id": cid,
            "parameter": d.get("parameter_id") or "",
            "value": val[:120],
            "unit": d.get("unit") or "",
            "reporting_period": d.get("reporting_period") or "",
            "boundary": level,
            "source_url": d.get("source_url") or "",
            "status": status,
            "note": avail,
        })

    # 3. v4_new_verified_facilities
    for r in v8.execute("SELECT * FROM v4_new_verified_facilities"):
        d = dict(r)
        cid = d.get("canonical_entity_id") or ""
        api_txt = get_fac_text(cid)
        status = "integrated" if api_txt else "missing_from_api"
        records.append({
            "source_package": "V8.db::v4_new_verified_facilities",
            "record_id": cid,
            "canonical_entity_id": cid,
            "parameter": "facility_identity",
            "value": str(d.get("facility_name") or d.get("entity_name") or "")[:120],
            "unit": "",
            "reporting_period": str(d.get("verification_date") or ""),
            "boundary": "FACILITY",
            "source_url": d.get("source_url") or "",
            "status": status,
            "note": "Standalone v4.db unavailable; reconciled via v8.db table.",
        })

    # 4. v6_new_verified_facilities
    for r in v8.execute("SELECT * FROM v6_new_verified_facilities"):
        d = dict(r)
        cid = d.get("canonical_entity_id") or ""
        spec = str(d.get("verified_specs_summary") or "").strip()
        api_txt = get_fac_text(cid)
        if spec and norm(spec) in api_txt:
            status = "integrated"
        elif api_txt:
            status = "missing_from_api"
        else:
            status = "missing_from_api"
        records.append({
            "source_package": "V8.db::v6_new_verified_facilities",
            "record_id": cid,
            "canonical_entity_id": cid,
            "parameter": "verified_specs_summary",
            "value": spec[:120],
            "unit": "",
            "reporting_period": str(d.get("verified_date") or ""),
            "boundary": "FACILITY",
            "source_url": d.get("source_url") or "",
            "status": status,
            "note": "Facility present in API; check verbatim spec string." if api_txt else "Facility absent.",
        })

    # 5. v8_indian_measured_resource_register
    meas_resp = norm(client.get("/api/v8/validation/actual-vs-calculated").text)
    for r in v8.execute("SELECT * FROM v8_indian_measured_resource_register"):
        d = dict(r)
        ent = str(d.get("entity_or_company_name") or "")
        val = str(d.get("reported_value") or "")
        elig = str(d.get("facility_meter_eligibility") or "")
        status = "integrated" if (norm(val) in meas_resp or norm(ent[:14]) in meas_resp) else "context_only"
        records.append({
            "source_package": "V8.db::v8_indian_measured_resource_register",
            "record_id": d.get("record_id") or "",
            "canonical_entity_id": "",
            "parameter": d.get("metric_name") or "",
            "value": val[:120],
            "unit": "",
            "reporting_period": d.get("reporting_period") or "",
            "boundary": d.get("entity_boundary_class") or "",
            "source_url": d.get("source_url") or "",
            "status": status,
            "note": f"eligibility={elig}",
        })

    # 6. v8_scientific_literature_coefficients
    for r in v8.execute("SELECT * FROM v8_scientific_literature_coefficients"):
        d = dict(r)
        lid = str(d.get("lit_id") or "")
        status = "integrated" if norm(lid) in lit_text else "missing_from_api"
        records.append({
            "source_package": "V8.db::v8_scientific_literature_coefficients",
            "record_id": lid,
            "canonical_entity_id": "",
            "parameter": d.get("verified_parameter_or_equation") or "",
            "value": str(d.get("coefficient_value") or "")[:120],
            "unit": d.get("unit") or "",
            "reporting_period": "",
            "boundary": "LITERATURE_COEFFICIENT",
            "source_url": d.get("source_url") or "",
            "status": status,
            "note": d.get("target_models") or "",
        })

    # 7. facility_cooling_and_water_sources (keyed on historical facility_id!)
    hist_to_cid = {
        r["historical_facility_id"]: r["canonical_entity_id"]
        for r in v8.execute("SELECT historical_facility_id, canonical_entity_id FROM map_entities WHERE historical_facility_id IS NOT NULL")
    }
    for r in v8.execute("SELECT * FROM facility_cooling_and_water_sources"):
        d = dict(r)
        fid = str(d.get("facility_id") or "")
        cid = hist_to_cid.get(fid, "")
        src = str(d.get("cooling_technology_class") or d.get("primary_water_source") or "")
        if not cid:
            status = "context_only"  # non-India / global dataset row
        elif not src or src.lower() == "unavailable":
            status = "context_only"
        elif norm(src) in get_fac_text(cid):
            status = "integrated"
        else:
            status = "context_only"
        records.append({
            "source_package": "V8.db::facility_cooling_and_water_sources",
            "record_id": d.get("cooling_id") or fid,
            "canonical_entity_id": cid or fid,
            "parameter": "cooling_and_water_source",
            "value": src[:120],
            "unit": "",
            "reporting_period": "",
            "boundary": "INDIA_FACILITY" if cid else "GLOBAL_REFERENCE",
            "source_url": str(d.get("global_source_id") or ""),
            "status": status,
            "note": "India row" if cid else "Global reference table row (not India facility API)",
        })

    # 8. pue_and_carbon_observations (India rows via facility_id -> canonical_entity_id)
    for r in v8.execute("SELECT * FROM pue_and_carbon_observations"):
        d = dict(r)
        fid = str(d.get("facility_id") or "")
        cid = hist_to_cid.get(fid, "")
        if not cid:
            continue
        mv = d.get("metric_value")
        status = "context_only" if mv is None else "quarantined"
        records.append({
            "source_package": "V8.db::pue_and_carbon_observations",
            "record_id": d.get("pue_carb_id") or "",
            "canonical_entity_id": cid,
            "parameter": d.get("metric_class") or "",
            "value": "NULL" if mv is None else str(mv),
            "unit": "",
            "reporting_period": str(d.get("reporting_year") or ""),
            "boundary": d.get("measurement_basis") or "REGIONAL_OR_COMPANY",
            "source_url": str(d.get("global_source_id") or ""),
            "status": status,
            "note": "India row with NULL metric_value" if mv is None else "India row quarantined",
        })
    v8.close()

    # 9. scientific_input_recovery_v1.db overlay tables
    if REC_DB.exists():
        rec = ro_conn(REC_DB)
        for tbl, id_col, val_col, param_label in [
            ("ir_v1_cooling_technology_evidence", "v8_id", "external_heat_rejection_class", "cooling_technology_recovery_v1"),
            ("ir_v1_verified_operational_capacity", "v8_id", "verified_operational_it_mw", "verified_operational_it_mw_recovery_v1"),
            ("ir_v1_measured_electricity_register", "v8_id", "total_electricity_mwh", "measured_electricity_recovery_v1"),
            ("ir_v1_measured_water_register", "v8_id", "water_withdrawal_ml", "measured_water_recovery_v1"),
        ]:
            for r in rec.execute(f"SELECT * FROM {tbl}"):
                d = dict(r)
                cid = str(d.get(id_col) or "")
                val = str(d.get(val_col) or "")
                role = str(d.get("record_role") or "")
                bclass = str(d.get("boundary_class") or "")
                if "QUARANTINE" in role.upper():
                    status = "quarantined"
                elif cid.startswith("FLEET-") or cid.startswith("UNMAPPED") or bclass == "dc_fleet_metered":
                    status = "context_only"
                elif val and norm(val) in get_fac_text(cid):
                    status = "integrated"
                else:
                    status = "missing_from_api"
                records.append({
                    "source_package": f"recovery_v1.db::{tbl}",
                    "record_id": str(d.get("record_id") or d.get("cap_id") or d.get("elec_id") or d.get("wat_id") or ""),
                    "canonical_entity_id": cid,
                    "parameter": param_label,
                    "value": val[:120],
                    "unit": "MW" if "mw" in param_label else ("MWh" if "elec" in param_label else ("ML" if "water" in param_label else "")),
                    "reporting_period": str(d.get("reporting_period") or ""),
                    "boundary": str(d.get("boundary_class") or d.get("record_role") or "FACILITY"),
                    "source_url": str(d.get("source_url") or ""),
                    "status": status,
                    "note": str(d.get("governance_note") or d.get("assurance_status") or "")[:160],
                })
        rec.close()

    # Build Excel workbook
    wb = openpyxl.Workbook()
    ws_sum = wb.active
    ws_sum.title = "Summary"
    hdr_fill = PatternFill("solid", fgColor="1E3A5F")
    hdr_font = Font(bold=True, color="FFFFFF")

    ws_sum.append(["Source Package / Table", "Total Rows", "Integrated", "Context Only", "Quarantined", "Withheld", "Superseded/Not Verbatim", "Missing From API"])
    for c in ws_sum[1]:
        c.fill = hdr_fill
        c.font = hdr_font

    by_pkg: Dict[str, Counter] = {}
    for rec_row in records:
        by_pkg.setdefault(rec_row["source_package"], Counter())[rec_row["status"]] += 1

    totals = Counter()
    for pkg, cnt in sorted(by_pkg.items()):
        row_total = sum(cnt.values())
        totals.update(cnt)
        ws_sum.append([
            pkg, row_total, cnt["integrated"], cnt["context_only"],
            cnt["quarantined"], cnt["withheld"], cnt["superseded_or_not_verbatim"], cnt["missing_from_api"],
        ])
    ws_sum.append([
        "TOTAL", len(records), totals["integrated"], totals["context_only"],
        totals["quarantined"], totals["withheld"], totals["superseded_or_not_verbatim"], totals["missing_from_api"],
    ])
    for c in ws_sum[ws_sum.max_row]:
        c.font = Font(bold=True)

    # Package availability sheet
    ws_avail = wb.create_sheet("Package_Availability")
    ws_avail.append(["Historical Package", "Local Availability", "Location / Note"])
    for c in ws_avail[1]:
        c.fill = hdr_fill
        c.font = hdr_font
    for row in [
        ("India_Data_Center_Map_v1.db", "Available", "data/private_research/India_Data_Center_Map_v1.db"),
        ("India_Data_Center_Map_v2.db", "Available", "data/private_research/India_Data_Center_Map_v2.db"),
        ("India_Data_Center_Map_v3.db", "Available", "data/private_research/India_Data_Center_Map_v3.db"),
        ("India_Data_Center_Map_v4.db (standalone)", "UNAVAILABLE", "Standalone DB missing; v4_new_verified_facilities table reconciled inside v8.db"),
        ("India_Data_Center_Map_v5.db (standalone)", "UNAVAILABLE", "Standalone DB missing from local workspace"),
        ("India_Data_Center_Map_v6.db", "Available", "data/private_research/India_Data_Center_Map_v6.db"),
        ("India_Data_Center_Map_v7.db", "Available", "data/private_research/India_Data_Center_Map_v7.db"),
        ("India_Data_Center_Map_v8.db", "Available", "data/private_research/India_Data_Center_Map_v8.db (protected SHA-256 baseline)"),
        ("scientific_input_recovery_v1.db", "Available", "data/private_research/scientific_input_recovery_v1.db"),
        ("aecpi_v1_8_estimates.db", "Available", "data/private_research/aecpi_v1_8_estimates.db"),
        ("Primary Measurement Acquisition V1", "Available (xlsx)", "phase17_v8_aecpi/primary_meas/actual_vs_calculated*.xlsx"),
    ]:
        ws_avail.append(list(row))

    ws_det = wb.create_sheet("Observation_Register")
    headers = ["source_package", "record_id", "canonical_entity_id", "parameter", "value", "unit", "reporting_period", "boundary", "source_url", "status", "note"]
    ws_det.append(headers)
    for c in ws_det[1]:
        c.fill = hdr_fill
        c.font = hdr_font
    for rec_row in records:
        ws_det.append([rec_row.get(h, "") for h in headers])

    wb.save(OUT_XLSX)
    print(f"SAVED: {OUT_XLSX}")
    print(f"TOTAL_RECORDS={len(records)}")
    print("STATUS_COUNTS=", dict(totals))
    for pkg, cnt in sorted(by_pkg.items()):
        print(f"  {pkg}: {dict(cnt)}")


if __name__ == "__main__":
    main()
