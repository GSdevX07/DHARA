"""
Phase 9 Figures & Excel Workbooks Builder
-----------------------------------------
Generates inside reports/phase9_research/:
  - Research_Figures/ (8 publication-quality 300 DPI PNG figures)
  - Cross_Country_Comparison.xlsx (formula-linked multi-sheet workbook)
  - Data_Center_Environmental_Assessment.xlsx (formula-linked multi-sheet workbook)
"""

from __future__ import annotations

import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Sequence

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import phase9_analysis_engine as p9  # noqa: E402

SEASONS_ORDER = ("January", "Pre-monsoon", "August", "November_Post-monsoon")


def _style_header(ws: Any, row_idx: int, max_col: int) -> None:
    fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    font = Font(color="FFFFFF", bold=True, size=10)
    for c in range(1, max_col + 1):
        cell = ws.cell(row=row_idx, column=c)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)


def _auto_fit(ws: Any, max_w: int = 44) -> None:
    for idx, col in enumerate(ws.columns, start=1):
        best = 12
        for cell in list(col)[:250]:
            v = "" if cell.value is None else str(cell.value)
            if v.startswith("="):
                continue
            best = max(best, min(max_w, len(v) + 3))
        ws.column_dimensions[get_column_letter(idx)].width = best


def _write_sheet(wb: openpyxl.Workbook, title: str, subtitle: str, headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> Any:
    ws = wb.create_sheet(title=title[:31])
    ws.cell(row=1, column=1, value=title).font = Font(bold=True, size=12, color="0F172A")
    ws.cell(row=2, column=1, value=subtitle).font = Font(italic=True, size=9, color="475569")
    for ci, h in enumerate(headers, start=1):
        ws.cell(row=4, column=ci, value=h)
    _style_header(ws, 4, len(headers))
    for ro, rvals in enumerate(rows, start=5):
        for ci, val in enumerate(rvals, start=1):
            ws.cell(row=ro, column=ci, value=val)
    ws.freeze_panes = "A5"
    _auto_fit(ws)
    return ws


def generate_research_figures(cgwb: Dict[str, Any], rain: Dict[str, Any], dc: Dict[str, Any]) -> Dict[str, Path]:
    p9.FIG_DIR.mkdir(parents=True, exist_ok=True)
    figs: Dict[str, Path] = {}

    # Fig 1: District x Season Mean Depth Profiles (showing SW vs NE monsoon & Greater Noida)
    fig, ax = plt.subplots(figsize=(11.2, 5.4), dpi=300)
    ds = cgwb["dist_season_stats"]
    districts = sorted({r["district"] for r in ds})
    x = np.arange(len(districts))
    width = 0.19
    colors = {"January": "#2563eb", "Pre-monsoon": "#dc2626", "August": "#059669", "November_Post-monsoon": "#7c3aed"}
    for i, s in enumerate(SEASONS_ORDER):
        vals = [next((r["mean_2016_2025_m_bgl"] or 0.0 for r in ds if r["district"] == d and r["season"] == s), 0.0) for d in districts]
        ax.bar(x + (i - 1.5) * width, vals, width, label=s, color=colors[s], alpha=0.85)
    ax.set_xticks(x)
    ax.set_xticklabels(districts, rotation=24, ha="right", fontsize=8.5)
    ax.set_ylabel("Mean Depth to Water (m bgl; higher = deeper)")
    ax.set_title("CGWB Seasonal Mean Depth to Water Across 10 Study Districts (2016–2025 / 2023)", fontsize=11, fontweight="bold")
    ax.legend(fontsize=8)
    ax.grid(True, axis="y", linestyle="--", alpha=0.4)
    fig.text(0.01, 0.01, "Source: SQLite groundwater_observations_cgwb (n=5,044 in 2016–2025). Note: TN shallowest in Nov (NE Monsoon); MH/TS shallowest in Aug (SW Monsoon).", fontsize=7, color="#475569")
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    f1 = p9.FIG_DIR / "Fig1_CGWB_District_Seasonal_Profiles.png"
    fig.savefig(f1)
    plt.close(fig)
    figs["fig1"] = f1

    # Fig 2: Candidate-Location Trend Classification by District (2016-2025)
    fig, ax = plt.subplots(figsize=(10.8, 5.2), dpi=300)
    dts = cgwb["district_trend_summary"]
    d_names = [d["district"] for d in dts]
    inc = np.array([d["depth_increasing"] for d in dts])
    dec = np.array([d["depth_decreasing"] for d in dts])
    ns = np.array([d["not_significant"] for d in dts])
    ins = np.array([d["insufficient"] for d in dts])
    x2 = np.arange(len(d_names))
    ax.bar(x2, inc, label="Depth Increasing (Deeper, p<0.05)", color="#dc2626")
    ax.bar(x2, dec, bottom=inc, label="Depth Decreasing (Recovering, p<0.05)", color="#16a34a")
    ax.bar(x2, ns, bottom=inc + dec, label="No Statistically Significant Trend", color="#64748b")
    ax.bar(x2, ins, bottom=inc + dec + ns, label="Insufficient Observations (<5 obs or <4 yrs)", color="#cbd5e1")
    ax.set_xticks(x2)
    ax.set_xticklabels(d_names, rotation=24, ha="right", fontsize=8.5)
    ax.set_ylabel("Candidate Location-Season Series Count")
    ax.set_title("CGWB Candidate Monitoring-Location Trend Classifications by District (2016–2025)", fontsize=11, fontweight="bold")
    ax.legend(fontsize=8, loc="upper left")
    ax.grid(True, axis="y", linestyle="--", alpha=0.4)
    fig.text(0.01, 0.01, "Candidate monitoring-location series only (unconfirmed permanent well IDs). Does NOT prove data-center causation.", fontsize=7, color="#475569")
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    f2 = p9.FIG_DIR / "Fig2_CGWB_Candidate_Location_Trends_By_District.png"
    fig.savefig(f2)
    plt.close(fig)
    figs["fig2"] = f2

    # Fig 3: IMD 2021-2025 Rainfall vs CGWB Seasonal Median Depth across 5 Indian Hubs
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.4, 4.9), dpi=300)
    hub_names = sorted({r["hub_name"] for r in rain["paired_rows"]})
    years = [2021, 2022, 2023, 2024, 2025]
    for hn in hub_names:
        sub = [r for r in rain["paired_rows"] if r["hub_name"] == hn]
        sub.sort(key=lambda r: r["year"])
        ax1.plot([r["year"] for r in sub], [r["imd_annual_rain_mm"] for r in sub], marker="o", label=hn)
        pre_y = [r["year"] for r in sub if r["pre_monsoon_median_m_bgl"] is not None]
        pre_d = [r["pre_monsoon_median_m_bgl"] for r in sub if r["pre_monsoon_median_m_bgl"] is not None]
        ax2.plot(pre_y, pre_d, marker="s", label=hn)
    ax1.set_title("IMD 0.25° Annual Rainfall (2021–2025)", fontsize=10, fontweight="bold")
    ax1.set_xlabel("Year")
    ax1.set_ylabel("Annual Rainfall (mm/yr)")
    ax1.set_xticks(years)
    ax1.grid(True, linestyle="--", alpha=0.4)
    ax1.legend(fontsize=7)

    ax2.set_title("Pre-monsoon Median Groundwater Depth (2021–2025)", fontsize=10, fontweight="bold")
    ax2.set_xlabel("Year")
    ax2.set_ylabel("Median Depth (m bgl; higher = deeper)")
    ax2.set_xticks(years)
    ax2.grid(True, linestyle="--", alpha=0.4)
    ax2.legend(fontsize=7)
    fig.text(0.01, 0.01, "Sources: IMD Pune 0.25° Daily Gridded NetCDF & SQLite groundwater_observations_cgwb. Note: Gridded cell (~28 km) vs point wells; correlation != causation.", fontsize=7, color="#475569")
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    f3 = p9.FIG_DIR / "Fig3_Rainfall_vs_Groundwater_Integration.png"
    fig.savefig(f3)
    plt.close(fig)
    figs["fig3"] = f3

    # Fig 4: Cross-Country Grid Carbon EF & WRI Aqueduct 4.0 Baseline Water Stress (Verified Sites)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 5.0), dpi=300)
    ef_by_region = {}
    for e in dc["entities"]:
        key = f"{e['country']}: {e['state_region']}"
        if e["grid_carbon_ef_kg_per_kwh"] is not None:
            ef_by_region[key] = e["grid_carbon_ef_kg_per_kwh"]
    ef_items = sorted(ef_by_region.items(), key=lambda kv: kv[1], reverse=True)
    ax1.barh([k for k, _ in ef_items], [v for _, v in ef_items], color=["#dc2626" if "India" in k else ("#0d9488" if "Singapore" in k else "#2563eb") for k, _ in ef_items])
    ax1.invert_yaxis()
    ax1.set_xlabel("Grid Carbon Intensity (kgCO2/kWh)")
    ax1.set_title("Official Location-Based Grid Emission Factors", fontsize=10, fontweight="bold")
    ax1.grid(True, axis="x", linestyle="--", alpha=0.4)

    wri_items = []
    for e in dc["entities"]:
        w = dc["wri_map"].get(e["record_id"])
        if w and w["bws_score"] is not None and w["bws_score"] >= 0 and not e["parent_entity_id"]:
            wri_items.append((f"{e['record_id']} ({e['country']})", w["bws_score"], e["country"]))
    wri_items.sort(key=lambda x: x[1], reverse=True)
    ax2.barh([x[0] for x in wri_items], [x[1] for x in wri_items], color=["#dc2626" if x[2] == "India" else ("#0d9488" if x[2] == "Singapore" else "#2563eb") for x in wri_items])
    ax2.invert_yaxis()
    ax2.set_xlabel("WRI Aqueduct 4.0 BWS Score (0–5)")
    ax2.set_title("Modelled Baseline Water Stress (Top-Level Verified Sites)", fontsize=10, fontweight="bold")
    ax2.axvline(4.0, color="#7f1d1d", linestyle="--", linewidth=0.9, label="Extremely High (>4.0)")
    ax2.legend(fontsize=7.5)
    ax2.grid(True, axis="x", linestyle="--", alpha=0.4)
    fig.text(0.01, 0.01, "Sources: CEA India FY25-26, EMA Singapore CY2024, US eGRID 2023; WRI Aqueduct 4.0 (1979-2019 baseline; SG pfaf_id=444055 caveat applies).", fontsize=7, color="#475569")
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    f4 = p9.FIG_DIR / "Fig4_Cross_Country_Grid_Carbon_and_WRI_Stress.png"
    fig.savefig(f4)
    plt.close(fig)
    figs["fig4"] = f4

    # Fig 5: Disclosure Completeness Across 29 Entities + Group A PUE vs Group B Water
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 4.9), dpi=300)
    ents = dc["entities"]
    dims = [
        ("Verified Coords", sum(1 for e in ents if e["nearest_dc_eligible"] == 1)),
        ("WRI Basin (Modelled)", len(dc["wri_map"])),
        ("Grid Carbon EF", sum(1 for e in ents if e["grid_carbon_ef_kg_per_kwh"] is not None)),
        ("TTM PUE (Q2 2026)", sum(1 for e in ents if e["operational_ttm_pue"] is not None)),
        ("Direct Water (CY25)", sum(1 for e in ents if e["annual_water_consumption_mgal"] is not None and "2025" in (e["reporting_period"] or ""))),
        ("Direct Water (CY23)", sum(1 for e in ents if e["annual_water_consumption_mgal"] is not None and "2023" in (e["reporting_period"] or ""))),
        ("Metered MWh", sum(1 for e in ents if e["annual_electricity_mwh"] is not None)),
        ("Server / Chip Count", 0),
    ]
    ax1.barh([d[0] for d in dims], [100.0 * d[1] / len(ents) for d in dims], color="#1e3a8a")
    ax1.invert_yaxis()
    ax1.set_xlim(0, 108)
    ax1.set_xlabel("Completeness (% of 29 Entities)")
    ax1.set_title("Public Disclosure Completeness Audit (n=29)", fontsize=10, fontweight="bold")
    for idx, (_, cnt) in enumerate(dims):
        ax1.text(100.0 * cnt / len(ents) + 1.5, idx, f"{cnt}/29", va="center", fontsize=8)
    ax1.grid(True, axis="x", linestyle="--", alpha=0.4)

    grp_b = [e for e in ents if e["annual_water_consumption_mgal"] is not None and "2025" in (e["reporting_period"] or "")]
    grp_b.sort(key=lambda e: e["annual_water_consumption_mgal"], reverse=True)
    ax2.bar([e["record_id"] for e in grp_b], [e["annual_water_consumption_mgal"] for e in grp_b], color="#0284c7")
    ax2.set_ylabel("Annual Water Consumption (M US gal/yr)")
    ax2.set_title("Group B: CY 2025 Disclosed Campus Water (n=3; India/SG=0)", fontsize=10, fontweight="bold")
    for idx, e in enumerate(grp_b):
        ax2.text(idx, e["annual_water_consumption_mgal"] + 25, f"{e['annual_water_consumption_mgal']}M", ha="center", fontsize=8)
    ax2.grid(True, axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()
    f5 = p9.FIG_DIR / "Fig5_Data_Center_Completeness_and_Boundaries.png"
    fig.savefig(f5)
    plt.close(fig)
    figs["fig5"] = f5

    # Fig 6: Illustrative 10 MW Scenario Comparison (Direct vs Indirect Grid Water & WUE_source)
    fig, ax = plt.subplots(figsize=(10.5, 5.0), dpi=300)
    scens = dc["illustrative_scenarios"]
    s_labels = [s["scenario_label"].split("(")[0].strip() for s in scens]
    direct_m3 = np.array([s["direct_water_m3"] for s in scens])
    indirect_m3 = np.array([s["indirect_water_m3"] for s in scens])
    xs = np.arange(len(scens))
    ax.bar(xs, direct_m3, label="Direct Cooling Water (m³/yr)", color="#0284c7")
    ax.bar(xs, indirect_m3, bottom=direct_m3, label="Indirect Grid Water (m³/yr)", color="#f59e0b")
    ax.set_xticks(xs)
    ax.set_xticklabels(s_labels, rotation=18, ha="right", fontsize=8.5)
    ax.set_ylabel("Annual Water Consumption (m³/yr)")
    ax.set_title("Illustrative 10 MW Scenarios (LF=0.80): Direct vs Indirect Grid Water (calculation_engine_v4)", fontsize=10.5, fontweight="bold")
    for idx, s in enumerate(scens):
        ax.text(idx, s["combined_water_m3"] + 7000, f"WUE_src={s['wue_source_l_per_kwh']:.2f}", ha="center", fontsize=7.8)
    ax.legend(fontsize=8.5)
    ax.grid(True, axis="y", linestyle="--", alpha=0.4)
    fig.text(0.01, 0.01, "ILLUSTRATIVE MODELLED SCENARIOS ONLY (NOT reported facility water). Uses frozen calculation_engine_v4.py; indirect WCF varies 0.00-4.40 L/kWh (Mytton 2021).", fontsize=7, color="#92400e")
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    f6 = p9.FIG_DIR / "Fig6_Illustrative_10MW_WUE_Source_Sensitivity.png"
    fig.savefig(f6)
    plt.close(fig)
    figs["fig6"] = f6

    # Fig 7: Statistical Sensitivity to Data Exclusions & Minimum-Data Rules
    fig, ax = plt.subplots(figsize=(10.5, 4.8), dpi=300)
    sens = cgwb["sensitivity_table"]
    s_names = [s["scenario"].split(":")[0].replace("Baseline 2016–2025 (>=5 obs, >=4 yrs, all flagged rows retained)", "Baseline 2016–25").replace("Full History (1994–2025) cohort (>=5 obs, >=4 yrs)", "Full History 1994–25") for s in sens]
    x7 = np.arange(len(sens))
    w7 = 0.25
    ax.bar(x7 - w7, [s.get("Groundwater depth increasing", 0) for s in sens], w7, label="Depth Increasing (p<0.05)", color="#dc2626")
    ax.bar(x7, [s.get("Groundwater depth decreasing", 0) for s in sens], w7, label="Depth Decreasing (p<0.05)", color="#16a34a")
    ax.bar(x7 + w7, [s.get("No statistically significant trend", 0) for s in sens], w7, label="Not Significant", color="#64748b")
    ax.set_xticks(x7)
    ax.set_xticklabels(s_names, rotation=16, ha="right", fontsize=8.5)
    ax.set_ylabel("Location-Season Series Count")
    ax.set_title("Sensitivity of CGWB Trend Classifications to Data Exclusions & Minimum-Data Rules", fontsize=10.5, fontweight="bold")
    ax.legend(fontsize=8)
    ax.grid(True, axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()
    f7 = p9.FIG_DIR / "Fig7_Statistical_Sensitivity_and_Exclusions.png"
    fig.savefig(f7)
    plt.close(fig)
    figs["fig7"] = f7

    # Fig 8: Singapore PUB Annual Water Sales (2015–2025) Non-Attributed Municipal Context
    fig, ax = plt.subplots(figsize=(9.5, 4.8), dpi=300)
    by_ser: Dict[str, List[tuple]] = defaultdict(list)
    for row in dc["sg_pub"]:
        if "Water Sales" in (row["category"] or "") and row["value"] is not None:
            by_ser[row["series_name"]].append((int(row["reporting_year"]), row["value"]))
    for sname, pts in sorted(by_ser.items()):
        pts.sort()
        ax.plot([p[0] for p in pts], [p[1] for p in pts], marker="o", linewidth=1.8, label=sname)
    ax.set_title("Singapore PUB / SingStat National Water Sales (2015–2025) — Non-Facility-Attributed", fontsize=10.5, fontweight="bold")
    ax.set_xlabel("Year")
    ax.set_ylabel("Annual Sales (Million m³/year)")
    ax.legend(fontsize=7.8, loc="best")
    ax.grid(True, linestyle="--", alpha=0.4)
    fig.text(0.01, 0.01, "Source: data.gov.sg / PUB Singapore (d_9db4902c7a47357441dac7d2806032a5). National aggregates only; NEVER assigned to individual data centers.", fontsize=7, color="#475569")
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    f8 = p9.FIG_DIR / "Fig8_Singapore_PUB_vs_Indian_Regional_Context.png"
    fig.savefig(f8)
    plt.close(fig)
    figs["fig8"] = f8

    return figs


def generate_excel_deliverables(cgwb: Dict[str, Any], rain: Dict[str, Any], dc: Dict[str, Any]) -> Dict[str, Path]:
    p9.OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Cross_Country_Comparison.xlsx
    wb_cc = openpyxl.Workbook()
    wb_cc.remove(wb_cc.active)

    _write_sheet(
        wb_cc, "Read_Me", "Cross-Country Comparative Analysis (India vs Singapore vs Selected US Locations)",
        ["Section", "Methodology & Integrity Rule"],
        [
            ["Generated (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")],
            ["Scope", "India (9 entity rows, 10 CGWB districts, 5 IMD cells), Singapore (6 entity rows, PUB/NEA context), USA (14 entity rows, USGS/WRI/eGRID)"],
            ["Boundary Guard", "Different reporting periods (e.g., India CEA FY25-26 vs SG EMA CY2024 vs US eGRID 2023) and scopes (facility vs campus vs cluster) are kept explicit."],
            ["Non-Causality", "Groundwater levels (CGWB m bgl / USGS ft) and WRI water stress do NOT prove data-center-caused depletion."],
        ],
    )

    # Water_Resource_Comparison
    wr_rows = []
    for e in dc["entities"]:
        w = dc["wri_map"].get(e["record_id"], {})
        wr_rows.append([
            e["record_id"], e["country"], e["facility_name"], e["entity_scope"],
            e["annual_water_consumption_mgal"], e["annual_water_withdrawal_mgal"],
            e["water_source"] or "Unavailable", e["cooling_technology"] or "Unavailable",
            w.get("bws_label", "Excluded (Centroid)"), e["reporting_period"],
        ])
    ws_wr = _write_sheet(
        wb_cc, "Water_Resource_Comparison", "Disclosed Direct Water vs Sources & WRI Water Stress (Unavailable left blank, never 0)",
        ["record_id", "country", "facility_name", "entity_scope", "annual_water_consumption_mgal", "annual_water_withdrawal_mgal", "water_source", "cooling_technology", "wri_bws_label", "reporting_period"],
        wr_rows,
    )
    last_wr = 4 + len(wr_rows)
    ws_wr.cell(row=last_wr + 2, column=1, value="Disclosed US Total (All Reported Vintages Combined Caution)").font = Font(bold=True)
    ws_wr.cell(row=last_wr + 2, column=5, value=f"=SUM(E5:E{last_wr})").font = Font(bold=True)

    # Electricity_and_PUE
    pue_rows = []
    for e in dc["entities"]:
        pue_rows.append([
            e["record_id"], e["country"], e["entity_scope"],
            e["it_power_capacity_mw"], e["annual_electricity_mwh"],
            e["operational_ttm_pue"], e["operational_quarterly_pue"], e["design_pue"],
            e["pue_category"], e["reporting_period"],
        ])
    ws_pue = _write_sheet(
        wb_cc, "Electricity_and_PUE", "Homogeneous TTM PUE (Group A) Separated from Quarterly & Corporate Design PUE",
        ["record_id", "country", "entity_scope", "it_power_capacity_mw", "annual_electricity_mwh", "operational_ttm_pue", "operational_quarterly_pue", "design_pue", "pue_category", "reporting_period"],
        pue_rows,
    )
    last_pue = 4 + len(pue_rows)
    ws_pue.cell(row=last_pue + 2, column=1, value="Homogeneous Q2 2026 TTM PUE Mean").font = Font(bold=True)
    ws_pue.cell(row=last_pue + 2, column=6, value=f"=AVERAGE(F5:F{last_pue})").font = Font(bold=True)

    # WUE_Comparison
    wue_rows = [
        [e["record_id"], e["country"], e["entity_scope"], e["site_wue_l_per_kwh"], e["regional_wue_l_per_kwh"], e["fleet_wue_l_per_kwh"], e["wue_boundary_class"], e["reporting_period"]]
        for e in dc["entities"]
    ]
    _write_sheet(
        wb_cc, "WUE_Comparison", "Site vs Regional Cloud vs Fleet WUE Boundaries (Never Merged)",
        ["record_id", "country", "entity_scope", "site_wue_l_per_kwh", "regional_wue_l_per_kwh", "fleet_wue_l_per_kwh", "wue_boundary_class", "reporting_period"],
        wue_rows,
    )

    # Grid_Carbon_Intensity
    ef_rows = [
        [e["record_id"], e["country"], e["state_region"], e["grid_carbon_ef_kg_per_kwh"], e["reporting_period"], e["original_source_url"]]
        for e in dc["entities"]
    ]
    ws_ef = _write_sheet(
        wb_cc, "Grid_Carbon_Intensity", "Official Location-Based Grid Carbon Intensity (CEA FY25-26, EMA CY24, eGRID 2023)",
        ["record_id", "country", "state_region", "grid_carbon_ef_kg_per_kwh", "reporting_period", "source_url"],
        ef_rows,
    )
    last_ef = 4 + len(ef_rows)
    ws_ef.cell(row=last_ef + 2, column=1, value="India Mean EF").font = Font(bold=True)
    ws_ef.cell(row=last_ef + 2, column=4, value=f'=AVERAGEIF(B5:B{last_ef},"India",D5:D{last_ef})').font = Font(bold=True)
    ws_ef.cell(row=last_ef + 3, column=1, value="Singapore Mean EF").font = Font(bold=True)
    ws_ef.cell(row=last_ef + 3, column=4, value=f'=AVERAGEIF(B5:B{last_ef},"Singapore",D5:D{last_ef})').font = Font(bold=True)
    ws_ef.cell(row=last_ef + 4, column=1, value="USA Mean EF").font = Font(bold=True)
    ws_ef.cell(row=last_ef + 4, column=4, value=f'=AVERAGEIF(B5:B{last_ef},"USA",D5:D{last_ef})').font = Font(bold=True)

    # Groundwater_Context
    gw_ctx_rows = [
        [d["state"], d["district"], d["total_series"], d["sufficient_series"], d["depth_increasing"], d["depth_decreasing"], d["not_significant"], d["insufficient"], d["median_ols_slope_m_yr"]]
        for d in cgwb["district_trend_summary"]
    ]
    _write_sheet(
        wb_cc, "Groundwater_Context", "India CGWB (10 Districts, 2016–2025) Candidate-Location Trends (See USGS/PUB Tabs for US/SG)",
        ["state", "district", "total_series", "sufficient_series", "depth_increasing", "depth_decreasing", "not_significant", "insufficient", "median_ols_slope_m_yr"],
        gw_ctx_rows,
    )

    # Water_Stress_Exposure
    wri_rows = [
        [rid, w["basin_country"], w["basin_admin1"], w["pfaf_id"], w["bws_score"], w["bws_label"], w["bwd_label"], w["gtd_label"], w["observation_period"]]
        for rid, w in sorted(dc["wri_map"].items())
    ]
    _write_sheet(
        wb_cc, "Water_Stress_Exposure", "WRI Aqueduct 4.0 Modelled Baseline Exposure (19/19 Verified Sites; SG pfaf_id=444055 caveat applies)",
        ["record_id", "basin_country", "basin_admin1", "pfaf_id", "bws_score", "bws_label", "bwd_label", "gtd_label", "observation_period"],
        wri_rows,
    )

    # Singapore_PUB_Context
    pub_rows = [
        [r["category"], r["series_name"], r["reporting_year"], r["value"], r["value_text"], r["unit"], r["source_agency"], r["non_attribution_note"]]
        for r in dc["sg_pub"]
    ]
    _write_sheet(
        wb_cc, "Singapore_PUB_Context", "Official Singapore PUB / MSE National Water Context (Strictly Non-Facility-Attributed)",
        ["category", "series_name", "reporting_year", "value", "value_text", "unit", "source_agency", "non_attribution_note"],
        pub_rows,
    )

    # IMD_vs_NASA_Rainfall
    rain_rows = [
        [r["hub_id"], r["hub_name"], r["year"], r["imd_annual_rain_mm"], r["imd_sw_monsoon_jjas_mm"], r["grid_offset_km"], r["january_median_m_bgl"], r["pre_monsoon_median_m_bgl"], r["august_median_m_bgl"], r["november_median_m_bgl"], r["pre_minus_aug_recharge_m"]]
        for r in rain["paired_rows"]
    ]
    _write_sheet(
        wb_cc, "IMD_vs_NASA_Rainfall", "IMD 0.25° Historical Rainfall (2021–2025) Integrated with CGWB Seasonal Medians",
        ["hub_id", "hub_name", "year", "imd_annual_rain_mm", "imd_sw_monsoon_jjas_mm", "grid_offset_km", "january_median_m_bgl", "pre_monsoon_median_m_bgl", "august_median_m_bgl", "november_median_m_bgl", "pre_minus_aug_recharge_m"],
        rain_rows,
    )

    p_cc = p9.OUT_DIR / "Cross_Country_Comparison.xlsx"
    wb_cc.save(str(p_cc))

    # 2. Data_Center_Environmental_Assessment.xlsx
    wb_ea = openpyxl.Workbook()
    wb_ea.remove(wb_ea.active)
    _write_sheet(
        wb_ea, "Read_Me", "Data Center Environmental Assessment (Reported vs Modelled vs Estimated vs Unavailable vs Illustrative)",
        ["Category", "Treatment Rule"],
        [
            ["Reported", "Directly disclosed in operator environmental/efficiency reports or official grid registries (CEA, EMA, EPA eGRID)."],
            ["Modelled", "WRI Aqueduct 4.0 PCR-GLOBWB 2 hydrological baseline (1979–2019) intersected via exact verified coordinates."],
            ["Estimated / Proxy", "Corporate design target PUE (CtrlS 1.35), Cloud Region/Fleet WUE proxies, and NASA POWER 2001–2020 ~55 km climatology."],
            ["Unavailable", "Metered facility MWh (0/29) and server/chip counts (0/29) — preserved as blank/Unavailable, never fabricated."],
            ["Illustrative", "10 MW scenario outputs computed via frozen calculation_engine_v4.py; clearly tagged non-empirical."],
        ],
    )

    ent_rows = [
        [e["record_id"], e["facility_name"], e["operator"], e["entity_scope"], e["country"], e["city"], e["coordinate_classification"], e["nearest_dc_eligible"], e["it_power_capacity_mw"], e["operational_ttm_pue"], e["design_pue"], e["annual_water_consumption_mgal"], e["grid_carbon_ef_kg_per_kwh"], e["evidence_availability_core"]]
        for e in dc["entities"]
    ]
    _write_sheet(
        wb_ea, "Entity_Master_29_Audit", "All 29 Audited Entity Records with Boundary & Coordinate Classifications",
        ["record_id", "facility_name", "operator", "entity_scope", "country", "city", "coordinate_classification", "nearest_dc_eligible", "it_power_capacity_mw", "operational_ttm_pue", "design_pue", "annual_water_consumption_mgal", "grid_carbon_ef_kg_per_kwh", "evidence_availability_core"],
        ent_rows,
    )

    mat_rows = [
        ["Verified Physical Sites (Exact/Campus)", '=COUNTIF(Entity_Master_29_Audit!H5:H33,1)', 29, "=B5/C5", "Reported / Verified"],
        ["Operational TTM PUE (Q2 2026)", "=COUNT(Entity_Master_29_Audit!J5:J33)", 29, "=B6/C6", "Reported"],
        ["Design PUE Target Only", "=COUNT(Entity_Master_29_Audit!K5:K33)", 29, "=B7/C7", "Estimated / Design Target"],
        ["Direct Annual Water Consumption", "=COUNT(Entity_Master_29_Audit!L5:L33)", 29, "=B8/C8", "Reported"],
        ["Official Grid Carbon EF", "=COUNT(Entity_Master_29_Audit!M5:M33)", 29, "=B9/C9", "Reported (Official Registry)"],
        ["WRI Aqueduct 4.0 Intersected Sites", len(dc["wri_map"]), 29, "=B10/C10", "Modelled (1979–2019)"],
        ["Metered Electricity / Server Counts", 0, 29, "=B11/C11", "Unavailable (0/29)"],
    ]
    _write_sheet(
        wb_ea, "Reported_vs_Modelled_Matrix", "Formula-Linked Completeness & Evidence Classification Summary",
        ["Dimension", "Populated Count", "Total Entities", "Completeness Share", "Evidence Classification"],
        mat_rows,
    )

    _write_sheet(
        wb_ea, "WRI_Aqueduct_19_Sites", "Exact WRI Aqueduct 4.0 Point-in-Polygon Results (19/19 Verified Sites)",
        ["record_id", "basin_country", "basin_admin1", "pfaf_id", "bws_score", "bws_label", "bwd_label", "gtd_label", "observation_period"],
        wri_rows,
    )

    cg_rows = [
        [m["record_id"], m["facility_name"], m["candidate_location_id"], m["well_district"], m["well_village"], float(m["distance_km"]), m["screening_band"], m["latest_observation_date"], float(m["latest_depth_m_bgl"]) if m.get("latest_depth_m_bgl") else None, m["trend_classification"], m["ols_slope_m_per_yr"]]
        for m in dc["cgwb_matches"]
    ]
    _write_sheet(
        wb_ea, "CGWB_Spatial_Screening_Matches", "CGWB Candidate Wells Within 50 km of Verified Indian Facilities (<=15 km Screening Band Highlighted)",
        ["record_id", "facility_name", "candidate_location_id", "well_district", "well_village", "distance_km", "screening_band", "latest_observation_date", "latest_depth_m_bgl", "trend_classification", "ols_slope_m_per_yr"],
        cg_rows,
    )

    em_rows = [
        [m["record_id"], m["category"], m["observation_type"], m["source_system"], m["parameter"], m["value"], m["unit"], m["distance_km"], m["spatial_eligibility_status"], m["distance_warning"], m["recency_status"]]
        for m in dc["env_matches"]
    ]
    _write_sheet(
        wb_ea, "USGS_NEA_NASA_Matches", "Phase 6 Classified Environmental Matches (140 Eligible Screening Matches)",
        ["record_id", "category", "observation_type", "source_system", "parameter", "value", "unit", "distance_km", "spatial_eligibility_status", "distance_warning", "recency_status"],
        em_rows,
    )

    sc_rows = [
        [s["scenario_label"], s["annual_it_energy_mwh"], s["annual_facility_electricity_mwh"], s["direct_water_m3"], s["indirect_water_m3"], s["combined_water_m3"], s["wue_source_l_per_kwh"], s["scope2_tonnes_co2"]]
        for s in dc["illustrative_scenarios"]
    ]
    _write_sheet(
        wb_ea, "Illustrative_10MW_Scenarios", "Illustrative 10 MW Modelled Scenarios (calculation_engine_v4.py; NOT Reported Facility Data)",
        ["scenario_label", "annual_it_energy_mwh", "annual_facility_electricity_mwh", "direct_water_m3", "indirect_water_m3", "combined_water_m3", "wue_source_l_per_kwh", "scope2_tonnes_co2"],
        sc_rows,
    )

    cc_rows = [
        [c["concern_id"], c["entity_id"], c["location"], c["state"], c["category"], c["summary"], c["water_context"], c["source_url"]]
        for c in dc["concerns"]
    ]
    _write_sheet(
        wb_ea, "US_Community_Concerns", "Documented US Community Water & Grid Concerns (5 Verified Records)",
        ["concern_id", "entity_id", "location", "state", "category", "summary", "water_context", "source_url"],
        cc_rows,
    )

    sv_rows = [
        [s["scenario"], s.get("total_series", 0), s.get("Groundwater depth increasing", 0), s.get("Groundwater depth decreasing", 0), s.get("No statistically significant trend", 0), s.get("Insufficient observations", 0)]
        for s in cgwb["sensitivity_table"]
    ]
    _write_sheet(
        wb_ea, "Statistical_Validation_Checks", "CGWB Trend Sensitivity to Zero Exclusions, Outlier Exclusions & Stricter Min-Data Rules",
        ["scenario", "total_series", "depth_increasing", "depth_decreasing", "not_significant", "insufficient_observations"],
        sv_rows,
    )

    p_ea = p9.OUT_DIR / "Data_Center_Environmental_Assessment.xlsx"
    wb_ea.save(str(p_ea))
    return {"cross_country_xlsx": p_cc, "assessment_xlsx": p_ea}


def main() -> None:
    cgwb = p9.analyze_cgwb_from_sqlite()
    rain = p9.analyze_rainfall_groundwater()
    dc = p9.analyze_datacenter_assessment()
    figs = generate_research_figures(cgwb, rain, dc)
    xls = generate_excel_deliverables(cgwb, rain, dc)
    print("Generated figures:", len(figs))
    for k, v in figs.items():
        print(" ", k, "->", v.name)
    for k, v in xls.items():
        print(" ", k, "->", v.name)


if __name__ == "__main__":
    main()
