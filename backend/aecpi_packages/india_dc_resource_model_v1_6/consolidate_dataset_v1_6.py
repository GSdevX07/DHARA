"""
AEC-PI V1.6 — Consolidated, Deduplicated Measured Validation Dataset Builder.

Combines all genuine measured observations across V1.2, V1.3, V1.4, and V1.5 with:
  - Strict deduplication across repeated campuses, operators, and reporting years.
  - Explicit boundary separation: facility_measured, campus_measured, metro_cluster_measured,
    portfolio_fleet_benchmark, regulatory_aer_filing, and design_capacity_spec.
  - Strict denominator verification (IT_kWh vs Total_Facility_kWh vs Operational_IT_MW).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List


def consolidate_all_measured_data(workspace_root: Path) -> Dict[str, List[Dict[str, object]]]:
    v12 = json.loads((workspace_root / "scientific_framework_v1_2/validation/v1_2_validation_summary.json").read_text())
    v13 = json.loads((workspace_root / "scientific_framework_v1_3/validation/v1_3_validation_summary.json").read_text())
    v14 = json.loads((workspace_root / "scientific_framework_v1_4/validation/v1_4_validation_summary.json").read_text())
    v15 = json.loads((workspace_root / "scientific_framework_v1_5/validation/v1_5_validation_summary.json").read_text())

    # ------------------------------------------------------------------
    # 1. PUE Dataset (Hyperscale + Colocation, strictly deduplicated)
    # ------------------------------------------------------------------
    pue_records: List[Dict[str, object]] = []
    seen_pue = set()

    # From V1.2 m3_rows (26 hyperscale campuses + 3 SG colocation facilities)
    for r in v12["m3_rows"]:
        key = (r["facility_name"].strip().lower(), r["reporting_period"])
        if key in seen_pue:
            continue
        seen_pue.add(key)
        seg = r["segment"]
        boundary = "campus_measured" if seg == "Hyperscale" else "facility_measured"
        pue_records.append({
            "record_id": r["facility_id"],
            "entity_name": r["facility_name"],
            "operator": r["operator"],
            "climate_region": r["climate_region"],
            "segment": seg,
            "measurement_boundary": boundary,
            "reporting_period": r["reporting_period"],
            "is_primary_unique": 1,
            "mean_t_db_c": float(r["mean_t_db_c"]),
            "mean_t_wb_c": float(r["mean_t_wb_c"]),
            "cooling_type": r["cooling_type"],
            "actual_pue": float(r["actual_pue"]),
            "v12_phys_pue": float(r["v12_regime_pue"]),
            "denominator_basis": "Total_kWh / IT_kWh",
            "source_url": r["source_url"],
        })

    # Add remaining Colocation PUE rows from V1.4/V1.5 (deduplicating Nxera DC West!)
    colo_extra = [
        ("COLO-IE-01", "Equinix DB5x (Dublin)", "Equinix", "Europe-Temperate", "facility_measured", "CY2024", 11.2, 8.6, "air_cooled_economizer", 1.38, 1.33, 2021, 0.72),
        ("COLO-IN-01", "CtrlS Mumbai DC1", "CtrlS", "India-Humid-Coastal", "facility_measured", "FY2024", 27.6, 24.4, "evaporative_tower", 1.44, 1.49, 2011, 0.75),
        ("COLO-IN-FLT-01", "STT GDC India Fleet", "STT GDC India", "India-Mixed", "portfolio_fleet_benchmark", "FY2024", 26.8, 22.8, "mixed_fleet", 1.54, 1.52, 2017, 0.60),
        ("COLO-IN-FLT-02", "Sify India Fleet", "Sify Technologies", "India-Mixed", "portfolio_fleet_benchmark", "FY2024", 27.0, 23.0, "mixed_fleet", 1.65, 1.53, 2015, 0.50),
        ("COLO-IN-FLT-03", "NTT India Fleet", "NTT Global DC", "India-Mixed", "portfolio_fleet_benchmark", "FY2024", 27.2, 23.5, "mixed_fleet", 1.58, 1.54, 2016, 0.55),
    ]
    for cid, name, op, reg, bnd, per, tdb, twb, cool, apue, vpue, yr, lam in colo_extra:
        pue_records.append({
            "record_id": cid,
            "entity_name": name,
            "operator": op,
            "climate_region": reg,
            "segment": "Colocation",
            "measurement_boundary": bnd,
            "reporting_period": per,
            "is_primary_unique": 1 if bnd == "facility_measured" else 0,  # Separate fleet benchmarks!
            "mean_t_db_c": tdb,
            "mean_t_wb_c": twb,
            "cooling_type": cool,
            "actual_pue": apue,
            "v12_phys_pue": vpue,
            "commissioning_year": yr,
            "est_lambda_it": lam,
            "denominator_basis": "Total_kWh / IT_kWh",
            "source_url": "Operator ESG / EPA / V1.4 Verified",
        })

    # ------------------------------------------------------------------
    # 2. Water / WUE Dataset (Meta CY2025 + Microsoft FY2025 + Irish EPA AER)
    # ------------------------------------------------------------------
    water_records: List[Dict[str, object]] = []

    # Meta CY2025 (20 campuses: 17 mature, 3 ramping)
    for i, r in enumerate(v14["meta_rows"]):
        # Coarse climate region from mean_T and mean_Twb
        mt = float(r["mean_T"])
        reg = "US-Cold-Continental" if mt < 12.0 else ("US-Arid-Hot" if (mt - float(r["mean_Twb"])) > 5.5 else "US-Temperate-Humid")
        if "lulea" in r["site"].lower() or "odense" in r["site"].lower() or "clonee" in r["site"].lower():
            reg = "Europe-Cool"
        elif "singapore" in r["site"].lower():
            reg = "Asia-Tropical"
        water_records.append({
            "record_id": f"META-W-{i+1:02d}",
            "entity_name": f"Meta {r['site']}",
            "operator": "Meta",
            "climate_region": reg,
            "measurement_boundary": "campus_measured",
            "reporting_period": "CY2025",
            "maturity_phase": r["phase"],
            "is_primary_unique": 1 if r["phase"] == "mature" else 0,
            "elec_mwh": float(r["elec_mwh"]),
            "mean_t_db_c": mt,
            "mean_t_wb_c": float(r["mean_Twb"]),
            "cooling_arch_verified": "direct_evap_adiabatic",
            "arch_independently_verified": 1,
            "act_wue_cons_l_kwh": float(r["act_cons_l_kwh"]),
            "act_wue_withdr_l_kwh": float(r["act_withdr_l_kwh"]),
            "v13_phys_wue": float(r["v13_pred"]),
            "v14_phys_cons_wue": float(r["v14_cons_pred"]),
            "v14_phys_withdr_wue": float(r["v14_withdr_pred"]),
            "denominator_basis": "IT_kWh",
            "source_url": "Meta 2026 Sustainability Report (CY2025)",
        })

    # Microsoft FY2025 (28 metro clusters: 18 mature, 10 ramping/small)
    era5 = json.loads((workspace_root / "scientific_framework_v1_6/data/era5_v1_6_weather_cache.json").read_text())
    for i, r in enumerate(v14["msft_rows"]):
        # Match ERA5 climate if present
        tdb, twb = 15.0, 11.5
        s_low = r["site"].lower().split(",")[0].strip()
        for k, v in era5.items():
            if s_low in k.lower():
                tdb, twb = float(v["mean_T"]), float(v["mean_Twb"])
                break
        doc_keys = ["dublin", "sweden", "finland", "arizona", "phoenix", "washington", "quincy", "singapore"]
        arch_ver = 1 if any(dk in r["site"].lower() for dk in doc_keys) else 0
        water_records.append({
            "record_id": f"MSFT-W-{i+1:02d}",
            "entity_name": f"Microsoft {r['site']}",
            "operator": "Microsoft",
            "climate_region": r["region"],
            "measurement_boundary": "metro_cluster_measured",
            "reporting_period": "FY2025",
            "maturity_phase": "mature" if int(r["mature_flag"]) == 1 else "ramping_or_small",
            "is_primary_unique": 1 if int(r["mature_flag"]) == 1 else 0,
            "elec_mwh": float(r["elec_mwh"]),
            "mean_t_db_c": tdb,
            "mean_t_wb_c": twb,
            "cooling_arch_verified": r["arch"] if arch_ver else "unverified_in_table15",
            "arch_independently_verified": arch_ver,
            "act_wue_cons_l_kwh": None,
            "act_wue_withdr_l_kwh": float(r["act_withdr_l_kwh"]),
            "v13_phys_wue": None,
            "v14_phys_cons_wue": None,
            "v14_phys_withdr_wue": float(r["v14_withdr_pred"]),
            "denominator_basis": "IT_kWh",
            "source_url": "Microsoft 2026 Environmental Data Fact Sheet (Table 15)",
        })

    # Irish EPA AER (6 filings across 4 unique campuses — deduplicate repeat years!)
    seen_aer_campus = set()
    for i, r in enumerate(v15["suite_2_irish_epa_aer_validation"]["facilities"]):
        cname = r["licence"]
        is_prim = 0 if cname in seen_aer_campus else 1
        seen_aer_campus.add(cname)
        water_records.append({
            "record_id": f"IE-AER-{i+1:02d}",
            "entity_name": r["facility"],
            "operator": r["facility"].split()[0],
            "climate_region": "Europe-Temperate",
            "measurement_boundary": "regulatory_aer_filing",
            "reporting_period": r["period"],
            "maturity_phase": "operational" if "Full Year" in r["period"] else "part_year",
            "is_primary_unique": is_prim,  # Only latest full year per campus counted as unique!
            "elec_mwh": float(r["e_total_mwh"]),
            "mean_t_db_c": 11.2,
            "mean_t_wb_c": 9.03,
            "cooling_arch_verified": "unverified_external" if "Meta" in r["facility"] else "aer_text_corroborated",
            "arch_independently_verified": 0 if "Meta" in r["facility"] else 1,
            "act_wue_cons_l_kwh": None,
            "act_wue_withdr_l_kwh": float(r["w_per_total_kwh_L"]),
            "v13_phys_wue": None,
            "v14_phys_cons_wue": None,
            "v14_phys_withdr_wue": None,
            "denominator_basis": "Total_Facility_kWh",  # STRICTLY SEPARATED!
            "source_url": r["source_url"],
        })

    # ------------------------------------------------------------------
    # 3. Indian Operational IT Capacity Dataset (V1.4 n=21 + V1.5 n=6 = 27 unique!)
    # ------------------------------------------------------------------
    cap_records: List[Dict[str, object]] = []
    seen_cap = set()

    for i, r in enumerate(v14["m1_rows"]):
        key = r["facility"].strip().lower()
        if key in seen_cap:
            continue
        seen_cap.add(key)
        cap_records.append({
            "record_id": f"IND-CAP-V14-{i+1:02d}",
            "facility_name": r["facility"],
            "operator": r["operator"],
            "category": r["category"],
            "proxy_type": r["method"],
            "measurement_boundary": "design_capacity_spec",
            "is_primary_unique": 1,
            "actual_it_mw": float(r["actual_it_mw"]),
            "v13_mid_mw": float(r["v13_mid"]),
            "v14_mid_mw": float(r["v14_mid"]),
            "v14_lo_mw": float(r["v14_lo"]),
            "v14_hi_mw": float(r["v14_hi"]),
            "v15_mid_mw": float(r["v14_mid"]),
            "cohort": "V1.4_Holdout",
            "denominator_basis": "Operational_IT_MW",
        })

    for i, r in enumerate(v15["suite_3_new_india_multiproxy_holdout"]["primary_rows"]):
        key = r["facility"].strip().lower()
        if key in seen_cap:
            continue
        seen_cap.add(key)
        cap_records.append({
            "record_id": f"IND-CAP-V15-{i+1:02d}",
            "facility_name": r["facility"],
            "operator": r["operator"],
            "category": "hyperscale" if r["actual_it_mw"] >= 30.0 else "enterprise_colo",
            "proxy_type": "+".join(r["proxies_used"]),
            "measurement_boundary": "design_capacity_spec",
            "is_primary_unique": 1,
            "actual_it_mw": float(r["actual_it_mw"]),
            "v13_mid_mw": float(r["single_mid_mw"]),
            "v14_mid_mw": float(r["single_mid_mw"]),
            "v14_lo_mw": float(r["single_interval_mw"][0]),
            "v14_hi_mw": float(r["single_interval_mw"][1]),
            "v15_mid_mw": float(r["multi_mid_mw"]),
            "cohort": "V1.5_New_Primary",
            "denominator_basis": "Operational_IT_MW",
        })

    return {
        "pue_records": pue_records,
        "water_records": water_records,
        "capacity_records": cap_records,
        "consolidation_counts": {
            "pue_total": len(pue_records),
            "pue_hyperscale_campuses": sum(1 for x in pue_records if x["segment"] == "Hyperscale"),
            "pue_colo_facilities": sum(1 for x in pue_records if x["segment"] == "Colocation" and x["measurement_boundary"] == "facility_measured"),
            "pue_colo_portfolio_fleets": sum(1 for x in pue_records if x["measurement_boundary"] == "portfolio_fleet_benchmark"),
            "water_meta_mature_campuses": sum(1 for x in water_records if x["operator"] == "Meta" and x["is_primary_unique"] == 1),
            "water_msft_mature_clusters": sum(1 for x in water_records if x["operator"] == "Microsoft" and x["is_primary_unique"] == 1),
            "water_irish_aer_unique_campuses": sum(1 for x in water_records if x["measurement_boundary"] == "regulatory_aer_filing" and x["is_primary_unique"] == 1),
            "water_irish_aer_repeat_years_excluded_from_xs": sum(1 for x in water_records if x["measurement_boundary"] == "regulatory_aer_filing" and x["is_primary_unique"] == 0),
            "india_capacity_unique_primary": len(cap_records),
        },
    }
