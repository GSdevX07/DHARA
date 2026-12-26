"""
CGWB Reporting & Visualization Generator (Phase 7)
--------------------------------------------------
Generates:
  - 8 matplotlib PNG charts under reports/cgwb_groundwater/charts/
  - CGWB_Data_Quality_Report.xlsx (13 sheets with dynamic Excel formulas)
  - CGWB_Groundwater_Analysis_Report.docx (tables + embedded charts)
  - CGWB_Data_Coverage_Report.md
  - CGWB_Methodology_and_Limitations.md
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from docx import Document
from docx.shared import Inches

SEASONS_ORDER = ("January", "Pre-monsoon", "August", "November_Post-monsoon")
SEASON_COLORS = {
    "January": "#2563eb",
    "Pre-monsoon": "#dc2626",
    "August": "#059669",
    "November_Post-monsoon": "#7c3aed",
}


def _style_header_row(ws: Any, row_idx: int = 1, max_col: int = 1) -> None:
    fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    font = Font(color="FFFFFF", bold=True, size=10)
    for col in range(1, max_col + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)


def _auto_fit_columns(ws: Any, max_width: int = 42) -> None:
    for col_idx, col_cells in enumerate(ws.columns, start=1):
        best = 12
        for cell in list(col_cells)[:250]:
            val = "" if cell.value is None else str(cell.value)
            if val.startswith("="):
                continue
            best = max(best, min(max_width, len(val) + 3))
        ws.column_dimensions[get_column_letter(col_idx)].width = best


def _write_table_sheet(
    wb: openpyxl.Workbook,
    title: str,
    subtitle: str,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
) -> Any:
    ws = wb.create_sheet(title=title[:31])
    ws.cell(row=1, column=1, value=title).font = Font(bold=True, size=12, color="0F172A")
    ws.cell(row=2, column=1, value=subtitle).font = Font(italic=True, size=9, color="475569")
    for c_idx, h in enumerate(headers, start=1):
        ws.cell(row=4, column=c_idx, value=h)
    _style_header_row(ws, row_idx=4, max_col=len(headers))
    for r_offset, row_vals in enumerate(rows, start=5):
        for c_idx, val in enumerate(row_vals, start=1):
            ws.cell(row=r_offset, column=c_idx, value=val)
    ws.freeze_panes = "A5"
    _auto_fit_columns(ws)
    return ws


def generate_charts(
    records: List[Dict[str, Any]],
    coverage: Dict[str, Any],
    trends: List[Dict[str, Any]],
    spatial_matches: List[Dict[str, Any]],
    study_years: Tuple[int, int],
    out_chart_dir: Path,
    logger: logging.Logger,
) -> Dict[str, Path]:
    """Task 7: Generate all 8 publication-quality PNG charts."""
    out_chart_dir.mkdir(parents=True, exist_ok=True)
    y0, y1 = study_years
    valid = [r for r in records if r["extraction_status"] != "invalid" and r["depth_to_water_m_bgl"] is not None]
    win = [r for r in valid if r["observation_year"] is not None and y0 <= r["observation_year"] <= y1]

    charts: Dict[str, Path] = {}

    # 1. Groundwater depth vs year line chart (top multi-year Telangana & Maharashtra sites, Pre-monsoon)
    fig, ax = plt.subplots(figsize=(9.5, 5.0), dpi=220)
    pre_by_loc: Dict[str, List[Tuple[int, float, str]]] = defaultdict(list)
    for r in win:
        if r["season"] == "Pre-monsoon" and r["candidate_location_id"]:
            pre_by_loc[r["candidate_location_id"]].append(
                (r["observation_year"], r["depth_to_water_m_bgl"], f"{r['village']} ({r['canonical_district']})")
            )
    top_locs = sorted(pre_by_loc.items(), key=lambda kv: (len({x[0] for x in kv[1]}), kv[0]), reverse=True)[:6]
    for cid, pts in top_locs:
        pts_sorted = sorted(pts, key=lambda x: x[0])
        yrs = [p[0] for p in pts_sorted]
        vals = [p[1] for p in pts_sorted]
        label = f"{pts_sorted[0][2]} [{cid}]"
        ax.plot(yrs, vals, marker="o", linewidth=1.8, label=label)
    ax.set_title(f"Pre-monsoon Groundwater Depth vs Year ({y0}–{y1}) — Top Repeated Locations", fontsize=11, fontweight="bold")
    ax.set_xlabel("Observation Year")
    ax.set_ylabel("Depth to Water Level (m bgl; higher = deeper)")
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.legend(fontsize=7.5, loc="best")
    fig.text(0.01, 0.01, "Source: CGWB Pre-monsoon_WL_1994-2025.pdf | Regional well observations only; not data-center water use.", fontsize=7, color="#475569")
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    p1 = out_chart_dir / "01_depth_vs_year_line_chart.png"
    fig.savefig(p1)
    plt.close(fig)
    charts["depth_vs_year"] = p1

    # 2. Seasonal groundwater comparison (2016–2025 / 2023)
    fig, ax = plt.subplots(figsize=(8.8, 4.8), dpi=220)
    season_vals = [[r["depth_to_water_m_bgl"] for r in win if r["season"] == s] for s in SEASONS_ORDER]
    bp = ax.boxplot(season_vals, tick_labels=SEASONS_ORDER, patch_artist=True, showfliers=False)
    for patch, s in zip(bp["boxes"], SEASONS_ORDER):
        patch.set_facecolor(SEASON_COLORS[s])
        patch.set_alpha(0.55)
    ax.set_title(f"Seasonal Groundwater Depth Distribution ({y0}–{y1}; Aug/Nov End 2023)", fontsize=11, fontweight="bold")
    ax.set_ylabel("Depth to Water Level (m bgl)")
    ax.grid(True, axis="y", linestyle="--", alpha=0.4)
    fig.text(0.01, 0.01, "Source: 4 CGWB PDFs | Outliers hidden on box whiskers for readability (retained in audit tables).", fontsize=7, color="#475569")
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    p2 = out_chart_dir / "02_seasonal_groundwater_comparison.png"
    fig.savefig(p2)
    plt.close(fig)
    charts["seasonal_comparison"] = p2

    # 3. District-wise comparison (median & IQR)
    fig, ax = plt.subplots(figsize=(10.0, 5.2), dpi=220)
    by_dist: Dict[str, List[float]] = defaultdict(list)
    for r in win:
        by_dist[r["canonical_district"]].append(r["depth_to_water_m_bgl"])
    dists_sorted = sorted(by_dist.keys(), key=lambda d: np.median(by_dist[d]), reverse=True)
    bp2 = ax.boxplot([by_dist[d] for d in dists_sorted], tick_labels=dists_sorted, patch_artist=True, showfliers=False)
    for patch in bp2["boxes"]:
        patch.set_facecolor("#0284c7")
        patch.set_alpha(0.55)
    ax.set_title(f"Study District Groundwater Depth Comparison ({y0}–{y1})", fontsize=11, fontweight="bold")
    ax.set_ylabel("Depth to Water Level (m bgl)")
    plt.xticks(rotation=25, ha="right", fontsize=8.5)
    ax.grid(True, axis="y", linestyle="--", alpha=0.4)
    fig.text(0.01, 0.01, "Source: CGWB Study Districts Extract | Uneven seasonal coverage across districts; see Coverage_By_District.", fontsize=7, color="#475569")
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    p3 = out_chart_dir / "03_district_wise_comparison.png"
    fig.savefig(p3)
    plt.close(fig)
    charts["district_comparison"] = p3

    # 4 & 5. Hyderabad and Ranga Reddy observation maps
    for dist_name, fname, key in [
        ("Hyderabad", "04_hyderabad_observation_map.png", "hyderabad_map"),
        ("Ranga Reddy", "05_ranga_reddy_observation_map.png", "ranga_reddy_map"),
    ]:
        fig, ax = plt.subplots(figsize=(8.2, 5.6), dpi=220)
        d_rows = [r for r in win if r["canonical_district"] == dist_name and r["latitude"] and r["longitude"]]
        by_pt: Dict[Tuple[float, float, str], List[float]] = defaultdict(list)
        for r in d_rows:
            by_pt[(r["longitude"], r["latitude"], r["village"])].append(r["depth_to_water_m_bgl"])
        if by_pt:
            lons = [k[0] for k in by_pt]
            lats = [k[1] for k in by_pt]
            means = [sum(v) / len(v) for v in by_pt.values()]
            sc = ax.scatter(lons, lats, c=means, cmap="YlOrRd", s=55, edgecolors="#0f172a", linewidths=0.6)
            cb = fig.colorbar(sc, ax=ax)
            cb.set_label("Mean Depth to Water (m bgl)")
            for (lo, la, vill), vals in list(by_pt.items())[:12]:
                ax.annotate(vill[:16], (lo, la), fontsize=6.5, xytext=(3, 3), textcoords="offset points")
        ax.set_title(f"{dist_name} CGWB Monitoring Locations ({y0}–{y1}, n={len(d_rows)} obs)", fontsize=11, fontweight="bold")
        ax.set_xlabel("Longitude (°E)")
        ax.set_ylabel("Latitude (°N)")
        ax.grid(True, linestyle="--", alpha=0.4)
        fig.text(0.01, 0.01, f"Source: CGWB PDFs | Note: AWS Hyderabad (IN-TG-02) excluded from point matching (Regional Centroid only).", fontsize=7, color="#475569")
        fig.tight_layout(rect=[0, 0.03, 1, 1])
        out_p = out_chart_dir / fname
        fig.savefig(out_p)
        plt.close(fig)
        charts[key] = out_p

    # 6. Nearby monitoring locations around verified Indian data centers
    fig, ax = plt.subplots(figsize=(8.6, 5.6), dpi=220)
    dc_pts = {}
    for m in spatial_matches:
        dc_pts[m["record_id"]] = (m["facility_longitude"], m["facility_latitude"], m["facility_name"])
    local_m = [m for m in spatial_matches if not m["is_distant_flag"]]
    dist_m = [m for m in spatial_matches if m["is_distant_flag"]]
    if dist_m:
        ax.scatter([m["well_longitude"] for m in dist_m], [m["well_latitude"] for m in dist_m], c="#94a3b8", s=28, alpha=0.7, label="CGWB Wells (15–50 km Distant Screening)")
    if local_m:
        ax.scatter([m["well_longitude"] for m in local_m], [m["well_latitude"] for m in local_m], c="#2563eb", s=45, edgecolors="#1e3a8a", label="CGWB Wells (<=15 km Preliminary Screening)")
    for rid, (dlon, dlat, dname) in dc_pts.items():
        ax.scatter([dlon], [dlat], c="#16a34a", marker="^", s=140, edgecolors="#052e16", zorder=5, label=f"Verified DC: {rid}")
        ax.annotate(rid, (dlon, dlat), fontsize=8, fontweight="bold", xytext=(5, 5), textcoords="offset points")
        # Draw approximate 15 km radius circle in degrees (~0.135 deg)
        circ = plt.Circle((dlon, dlat), 15.0 / 111.0, color="#16a34a", fill=False, linestyle="--", linewidth=1.1)
        ax.add_patch(circ)
    ax.set_title("CGWB Screening Locations Around Verified Indian Data Centers (<=50 km)", fontsize=10.5, fontweight="bold")
    ax.set_xlabel("Longitude (°E)")
    ax.set_ylabel("Latitude (°N)")
    ax.legend(fontsize=7.5, loc="best")
    ax.grid(True, linestyle="--", alpha=0.4)
    fig.text(0.01, 0.01, "15 km ring is a preliminary screening threshold only; NOT proof of shared aquifer or data-center-caused depletion.", fontsize=7, color="#92400e")
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    p6 = out_chart_dir / "06_datacenter_nearby_monitoring_map.png"
    fig.savefig(p6)
    plt.close(fig)
    charts["datacenter_nearby_map"] = p6

    # 7. Missing-data coverage heatmap (District x Season aggregated count across 2016–2025, plus Year x Season)
    fig, ax = plt.subplots(figsize=(10.5, 6.2), dpi=220)
    years = list(range(y0, y1 + 1))
    col_labels = [f"{s[:3]}-{str(y)[2:]}" for y in years for s in SEASONS_ORDER]
    districts = sorted({r["canonical_district"] for r in valid})
    cell_map = Counter((r["canonical_district"], r["season"], r["observation_year"]) for r in win)
    mat = np.zeros((len(districts), len(years) * len(SEASONS_ORDER)))
    for i, d in enumerate(districts):
        c_idx = 0
        for y in years:
            for s in SEASONS_ORDER:
                mat[i, c_idx] = cell_map[(d, s, y)]
                c_idx += 1
    im = ax.imshow(mat, aspect="auto", cmap="YlGnBu")
    ax.set_yticks(range(len(districts)))
    ax.set_yticklabels(districts, fontsize=8.5)
    ax.set_xticks(range(0, len(col_labels), 4))
    ax.set_xticklabels([str(y) for y in years], fontsize=8.5)
    ax.set_title(f"CGWB Coverage & Missing-Data Heatmap ({y0}–{y1}: Jan / Pre / Aug / Nov per Year)", fontsize=10.5, fontweight="bold")
    cb = fig.colorbar(im, ax=ax)
    cb.set_label("Observation Count (0 = Missing in Source)")
    fig.text(0.01, 0.01, "Note: August & November compilations end in 2023 (0s in 2024–2025 reflect source file cutoff, never interpolated).", fontsize=7, color="#475569")
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    p7 = out_chart_dir / "07_missing_data_coverage_heatmap.png"
    fig.savefig(p7)
    plt.close(fig)
    charts["missing_heatmap"] = p7

    # 8. Groundwater trend summary
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.5, 4.6), dpi=220)
    class_counts = Counter(t["trend_classification"] for t in trends)
    labels = ["Groundwater depth increasing", "Groundwater depth decreasing", "No statistically significant trend", "Insufficient observations"]
    vals = [class_counts.get(l, 0) for l in labels]
    short_labels = ["Increasing\n(Deeper)", "Decreasing\n(Shallower)", "Not Stat.\nSignificant", "Insufficient\nObs."]
    colors = ["#dc2626", "#16a34a", "#64748b", "#cbd5e1"]
    ax1.bar(short_labels, vals, color=colors)
    ax1.set_title("Trend Classification Counts (Location-Season)", fontsize=10, fontweight="bold")
    ax1.set_ylabel("Series Count")
    for idx, v in enumerate(vals):
        ax1.text(idx, v + max(vals) * 0.02, str(v), ha="center", fontsize=8)

    suff = [t for t in trends if t["meets_min_data_rule"] and t["ols_slope_m_per_yr"] is not None]
    if suff:
        ax2.scatter([t["ols_slope_m_per_yr"] for t in suff], [t["theil_sen_slope_m_per_yr"] for t in suff], alpha=0.65, c="#2563eb", s=24)
        lims = [
            min(t["ols_slope_m_per_yr"] for t in suff) - 0.1,
            max(t["ols_slope_m_per_yr"] for t in suff) + 0.1,
        ]
        ax2.plot(lims, lims, "k--", linewidth=1, label="1:1 OLS = Theil-Sen")
        ax2.axhline(0, color="#94a3b8", linewidth=0.8)
        ax2.axvline(0, color="#94a3b8", linewidth=0.8)
        ax2.legend(fontsize=7.5)
    ax2.set_title("OLS vs Theil-Sen Slope (Sufficient Series)", fontsize=10, fontweight="bold")
    ax2.set_xlabel("OLS Slope (m/yr; + = deeper)")
    ax2.set_ylabel("Theil-Sen Slope (m/yr)")
    ax2.grid(True, linestyle="--", alpha=0.4)
    fig.text(0.01, 0.01, "Minimum rule: >=5 obs across >=4 unique years and >=3 yr span. Trends do not imply data-center causation.", fontsize=7, color="#475569")
    fig.tight_layout(rect=[0, 0.03, 1, 1])
    p8 = out_chart_dir / "08_groundwater_trend_summary.png"
    fig.savefig(p8)
    plt.close(fig)
    charts["trend_summary"] = p8

    logger.info("Generated %d PNG charts under %s", len(charts), out_chart_dir)
    return charts


def generate_excel_workbook(
    sources: Dict[str, Any],
    records: List[Dict[str, Any]],
    validation: Dict[str, Any],
    loc_info: Dict[str, Any],
    coverage: Dict[str, Any],
    trends: List[Dict[str, Any]],
    spatial_matches: List[Dict[str, Any]],
    study_years: Tuple[int, int],
    out_xlsx: Path,
) -> Path:
    """Task 8 (Part 2): Create CGWB_Data_Quality_Report.xlsx with all 13 required sheets & live formulas."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    y0, y1 = study_years
    win_rows = [r for r in records if r["observation_year"] is not None and y0 <= r["observation_year"] <= y1]
    hyd_rr = [r for r in records if r["canonical_district"] in ("Hyderabad", "Ranga Reddy")]

    # 1. Read_Me
    readme_rows = [
        ["Project", "Data Center Water & Natural Resource Sustainability Research — Phase 7 CGWB Automation"],
        ["Generated At (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")],
        ["Study Window", f"{y0}–{y1} (all historical records 1994–2025 preserved in Observation_Data)"],
        ["Units", "Depth to water level in metres below ground level (m bgl). Higher values = deeper water table."],
        ["Missing Data Rule", "Missing observations are NEVER replaced with zero. Zero readings (0.0 m bgl) are retained & flagged."],
        ["Duplicate Rule", "Exact and possible duplicates are NEVER deleted silently; flagged in Duplicate_Audit."],
        ["Station Identity Rule", "CGWB PDFs lack persistent well IDs; candidate locations require manual confirmation."],
        ["Causality Rule", "Proximity (<=15 km screening) or regional groundwater trends do NOT prove data-center causation."],
    ]
    _write_table_sheet(wb, "Read_Me", "Documentation and Scientific Integrity Guardrails", ["Section", "Details"], readme_rows)

    # 2. Source_File_Inventory
    inv_rows = [
        [i["file_name"], i["file_type"], i["relative_path"], i["size_bytes"], i["readable"]]
        for i in sources["inventory"]
    ]
    _write_table_sheet(wb, "Source_File_Inventory", "Detected CGWB PDFs and Intermediate Workbooks", ["File Name", "Type", "Relative Path", "Size (Bytes)", "Readable"], inv_rows)

    # 3. Observation_Data
    obs_headers = [
        "observation_uid", "candidate_location_id", "source_dataset", "original_source_file",
        "season", "state", "district", "canonical_district", "block", "village",
        "latitude", "longitude", "observation_date", "observation_year",
        "depth_to_water_m_bgl", "unit", "extraction_status", "flag_exact_duplicate",
        "flag_possible_duplicate", "flag_zero_reading", "flag_suspected_outlier",
    ]
    obs_rows = [[r.get(h) for h in obs_headers] for r in records]
    _write_table_sheet(wb, "Observation_Data", f"Full Standardized Long-Format Table ({len(records)} rows)", obs_headers, obs_rows)

    # 4. Telangana_Hyderabad_RR
    hyd_rows = [[r.get(h) for h in obs_headers] for r in hyd_rr]
    _write_table_sheet(wb, "Telangana_Hyderabad_RR", f"Hyderabad & Ranga Reddy Focus ({len(hyd_rr)} total; {sum(1 for r in hyd_rr if r['observation_year'] and y0 <= r['observation_year'] <= y1)} in {y0}–{y1})", obs_headers, hyd_rows)

    # 5. Study_Districts
    win_sheet_rows = [[r.get(h) for h in obs_headers] for r in win_rows]
    _write_table_sheet(wb, "Study_Districts", f"Filtered Study-Window Observations ({y0}–{y1}: {len(win_rows)} rows)", obs_headers, win_sheet_rows)

    # 6. Coverage_By_Year (with live SUM formula)
    cy_headers = ["year", "season", "record_count", "distinct_candidate_locations", "source_note"]
    cy_rows = [[c[h] for h in cy_headers] for c in coverage["coverage_by_year"]]
    ws_cy = _write_table_sheet(wb, "Coverage_By_Year", "Season-by-Year Observation Counts", cy_headers, cy_rows)
    tot_r = 5 + len(cy_rows)
    ws_cy.cell(row=tot_r, column=1, value="TOTAL").font = Font(bold=True)
    ws_cy.cell(row=tot_r, column=3, value=f"=SUM(C5:C{tot_r-1})").font = Font(bold=True)

    # 7. Coverage_By_District (with live SUM formulas)
    cd_headers = [
        "state", "canonical_district", "records_all_history", "records_2016_2025",
        "distinct_locations_2016_2025", "january_2016_2025", "pre_monsoon_2016_2025",
        "august_2016_2025", "november_2016_2025", "first_year_all", "last_year_all",
    ]
    cd_rows = [[c[h] for h in cd_headers] for c in coverage["coverage_by_district"]]
    ws_cd = _write_table_sheet(wb, "Coverage_By_District", "District-Level Seasonal & Historical Coverage", cd_headers, cd_rows)
    tot_cd = 5 + len(cd_rows)
    ws_cd.cell(row=tot_cd, column=1, value="TOTAL").font = Font(bold=True)
    for col_i in range(3, 10):
        col_l = get_column_letter(col_i)
        ws_cd.cell(row=tot_cd, column=col_i, value=f"=SUM({col_l}5:{col_l}{tot_cd-1})").font = Font(bold=True)

    # 8. Coverage_By_Season
    cs_headers = ["season", "records_all_history", "records_2016_2025", "distinct_locations_2016_2025", "first_year", "last_year"]
    cs_rows = [[c[h] for h in cs_headers] for c in coverage["coverage_by_season"]]
    ws_cs = _write_table_sheet(wb, "Coverage_By_Season", "Season-Level Coverage Limits", cs_headers, cs_rows)
    tot_cs = 5 + len(cs_rows)
    ws_cs.cell(row=tot_cs, column=1, value="TOTAL").font = Font(bold=True)
    ws_cs.cell(row=tot_cs, column=2, value=f"=SUM(B5:B{tot_cs-1})").font = Font(bold=True)
    ws_cs.cell(row=tot_cs, column=3, value=f"=SUM(C5:C{tot_cs-1})").font = Font(bold=True)

    # 9. Duplicate_Audit
    dup_headers = [
        "observation_uid", "season", "state", "canonical_district", "block", "village",
        "latitude", "longitude", "observation_date", "depth_to_water_m_bgl",
        "audit_flags", "action_taken", "original_row_reference",
    ]
    dup_rows = [[d.get(h) for h in dup_headers] for d in validation["duplicate_audit_rows"]]
    _write_table_sheet(wb, "Duplicate_Audit", "Retained Flagged Duplicates, Coordinate Collisions, Zeros, and Outliers", dup_headers, dup_rows)

    # 10. Location_Matching
    loc_headers = [
        "candidate_location_id", "state", "canonical_district", "block", "village",
        "latitude", "longitude", "observation_count", "unique_years_count",
        "seasons_available", "matching_confidence", "coordinate_difference_m",
        "name_similarity", "requires_manual_confirmation", "candidate_pair_matches",
    ]
    loc_rows = [[c.get(h) for h in loc_headers] for c in loc_info["candidates"]]
    _write_table_sheet(wb, "Location_Matching", "Candidate Monitoring Locations (Manual Confirmation Required)", loc_headers, loc_rows)

    # 11. Groundwater_Trends
    tr_headers = [
        "candidate_location_id", "state", "canonical_district", "block", "village",
        "season", "observation_count", "unique_years_count",
        "first_observation_date", "last_observation_date", "mean_depth_m_bgl",
        "min_depth_m_bgl", "max_depth_m_bgl", "ols_slope_m_per_yr",
        "theil_sen_slope_m_per_yr", "r_squared", "ols_p_value",
        "ols_ci_95_low", "ols_ci_95_high", "meets_min_data_rule", "trend_classification",
    ]
    tr_rows = [[t.get(h) for h in tr_headers] for t in trends]
    _write_table_sheet(wb, "Groundwater_Trends", "Location-Season OLS & Theil-Sen Trends (Min Rule: >=5 obs, >=4 yrs, >=3 yr span)", tr_headers, tr_rows)

    # 12. Spatial_Matches
    sp_headers = [
        "record_id", "facility_name", "facility_city", "candidate_location_id",
        "well_district", "well_village", "well_latitude", "well_longitude",
        "distance_km", "screening_band", "is_distant_flag",
        "latest_observation_date", "latest_depth_m_bgl", "location_matching_confidence",
        "ols_slope_m_per_yr", "trend_classification",
    ]
    sp_rows = [[m.get(h) for h in sp_headers] for m in spatial_matches]
    _write_table_sheet(wb, "Spatial_Matches", "Verified Indian Data Centers vs CGWB Screening Locations (<=50 km; 15 km local screen)", sp_headers, sp_rows)

    # 13. Data_Quality_Summary (formula-driven summary linking to Observation_Data & Groundwater_Trends!)
    obs_last_row = 4 + len(records)
    tr_last_row = 4 + len(trends)
    dq_rows = [
        ["Total Standardized Observations", f"=COUNTA(Observation_Data!A5:A{obs_last_row})", "All historical records preserved"],
        ["Valid (No Flags)", f'=COUNTIF(Observation_Data!Q5:Q{obs_last_row},"valid")', "Clean records passing all 10 validation checks"],
        ["Valid With Flags", f'=COUNTIF(Observation_Data!Q5:Q{obs_last_row},"valid_with_flags")', "Retained with audit flags (duplicates, zeros, outliers, coord collisions)"],
        ["Invalid Records", f'=COUNTIF(Observation_Data!Q5:Q{obs_last_row},"invalid")', "Missing/invalid coordinates, date, or non-numeric depth"],
        ["Exact Duplicates (Retained)", f"=COUNTIF(Observation_Data!R5:R{obs_last_row},TRUE)", "Never auto-deleted"],
        ["Possible Duplicates / Same-Date Multi-Obs", f"=COUNTIF(Observation_Data!S5:S{obs_last_row},TRUE)", "Same coordinate & date with differing values"],
        ["Zero Readings (0.0 m bgl, Retained)", f"=COUNTIF(Observation_Data!T5:T{obs_last_row},TRUE)", "Investigate & verify in original PDF"],
        ["Suspected Outliers", f"=COUNTIF(Observation_Data!U5:U{obs_last_row},TRUE)", "High-depth readings (>max(35, Q3+3*IQR) m bgl)"],
        ["Mean Depth All Observations (m bgl)", f"=AVERAGE(Observation_Data!O5:O{obs_last_row})", "Calculated directly from Observation_Data"],
        ["Minimum Observed Depth (m bgl)", f"=MIN(Observation_Data!O5:O{obs_last_row})", "Minimum m bgl reading"],
        ["Maximum Observed Depth (m bgl)", f"=MAX(Observation_Data!O5:O{obs_last_row})", "Maximum m bgl reading"],
        ["Trends: Depth Increasing (p<0.05)", f'=COUNTIF(Groundwater_Trends!U5:U{tr_last_row},"Groundwater depth increasing")', "Deepening water level"],
        ["Trends: Depth Decreasing (p<0.05)", f'=COUNTIF(Groundwater_Trends!U5:U{tr_last_row},"Groundwater depth decreasing")', "Shallower / recovering water level"],
        ["Trends: No Significant Trend", f'=COUNTIF(Groundwater_Trends!U5:U{tr_last_row},"No statistically significant trend")', "Sufficient data; not statistically significant"],
        ["Trends: Insufficient Observations", f'=COUNTIF(Groundwater_Trends!U5:U{tr_last_row},"Insufficient observations")', "Below >=5 obs / >=4 yrs minimum rule"],
    ]
    _write_table_sheet(wb, "Data_Quality_Summary", "Formula-Linked Quality & Trend Audit Summary", ["Metric", "Formula / Value", "Interpretation"], dq_rows)

    out_xlsx.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out_xlsx))
    return out_xlsx


def generate_markdown_and_docx_reports(
    sources: Dict[str, Any],
    audit_info: Dict[str, Any],
    records: List[Dict[str, Any]],
    validation: Dict[str, Any],
    loc_info: Dict[str, Any],
    coverage: Dict[str, Any],
    trends: List[Dict[str, Any]],
    spatial_matches: List[Dict[str, Any]],
    charts: Dict[str, Path],
    study_years: Tuple[int, int],
    out_report_dir: Path,
) -> Dict[str, Path]:
    """Generate Markdown reports and CGWB_Groundwater_Analysis_Report.docx."""
    y0, y1 = study_years
    win_count = sum(1 for r in records if r["observation_year"] is not None and y0 <= r["observation_year"] <= y1)
    hyd_all = sum(1 for r in records if r["canonical_district"] in ("Hyderabad", "Ranga Reddy"))
    hyd_win = sum(1 for r in records if r["canonical_district"] in ("Hyderabad", "Ranga Reddy") and r["observation_year"] is not None and y0 <= r["observation_year"] <= y1)
    val_sum = validation["summary"]
    tr_counts = Counter(t["trend_classification"] for t in trends)
    local_matches = sum(1 for m in spatial_matches if not m["is_distant_flag"])

    # 1. CGWB_Data_Coverage_Report.md
    cov_md = [
        "# CGWB Data Coverage & Audit Report (Phase 7)",
        "",
        f"**Study Window:** `{y0}–{y1}` (Full history `1994–2025` preserved)  ",
        f"**Total Standardized Records:** `{len(records)}` (`{win_count}` in `{y0}–{y1}`)  ",
        f"**Telangana (Hyderabad & Ranga Reddy):** `{hyd_all}` all-history (`{hyd_win}` in `{y0}–{y1}`)  ",
        f"**Candidate Monitoring Locations:** `{len(loc_info['candidates'])}` (`{loc_info['repeated_count']}` repeated with >1 observation)  ",
        "",
        "## 1. Source File Reporting Limits",
        "- **Pre-monsoon (`Pre-monsoon_WL_1994-2025.pdf`):** Covers 1994–2025 (`3,405` all-history; `1,432` in 2016–2025).",
        "- **January (`January_WL_1994-2025.pdf`):** Covers 1994–2025 (`3,618` all-history; `1,672` in 2016–2025). January 2026 not present unless supplied separately.",
        "- **August (`august_wl_1994-2023_compressed.pdf`):** Ends in **August 2023** (`3,232` all-history; `1,252` in 2016–2023; 2024–2025 absent in source PDF).",
        "- **November / Post-monsoon (`post-monsoon_wl_1994-2023_compressed.pdf`):** Study districts yielded **2020–2023 only** (`688` rows).",
        "",
        "## 2. District Coverage (All History vs 2016–2025)",
        "| State | District | All History | 2016–2025 | Distinct Locations (2016–2025) | Jan | Pre-monsoon | Aug | Nov |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for d in coverage["coverage_by_district"]:
        cov_md.append(
            f"| {d['state']} | {d['canonical_district']} | {d['records_all_history']} | {d['records_2016_2025']} | "
            f"{d['distinct_locations_2016_2025']} | {d['january_2016_2025']} | {d['pre_monsoon_2016_2025']} | "
            f"{d['august_2016_2025']} | {d['november_2016_2025']} |"
        )
    cov_md.extend([
        "",
        "## 3. Data Quality Audit Summary",
        f"- Valid (unflagged): `{val_sum.get('status_valid', 0)}`",
        f"- Valid with audit flags (retained): `{val_sum.get('status_valid_with_flags', 0)}`",
        f"- Invalid rows: `{val_sum.get('status_invalid', 0)}`",
        f"- Exact duplicates (retained): `{val_sum.get('flag_exact_duplicate', 0)}`",
        f"- Possible duplicates / same coord+date multi-reading: `{val_sum.get('flag_possible_duplicate', 0)}`",
        f"- Identical coordinates with different village/block names: `{val_sum.get('flag_same_coord_different_village', 0)}`",
        f"- Repeated village names with different coordinates: `{val_sum.get('flag_different_monitoring_location', 0)}`",
        f"- Zero readings (`0.0 m bgl`, retained & flagged): `{val_sum.get('flag_zero_reading', 0)}`",
        f"- Suspected high-depth outliers: `{val_sum.get('flag_suspected_outlier', 0)}`",
    ])
    p_cov_md = out_report_dir / "CGWB_Data_Coverage_Report.md"
    p_cov_md.write_text("\n".join(cov_md) + "\n", encoding="utf-8")

    # 2. CGWB_Methodology_and_Limitations.md
    meth_md = [
        "# CGWB Groundwater Methodology, Trend Rules & Limitations (Phase 7)",
        "",
        "## 1. Units, Dates & Missing Data Handling",
        "- All source PDFs declare water levels in **metres below ground level (`m bgl`)** (`WL(mbgl)` / `WL (in mbgl)`). Larger values mean groundwater is deeper below the surface.",
        "- All dates are standardized to ISO `YYYY-MM-DD`. Missing readings are never coerced to zero and missing years are never interpolated.",
        "- Zero readings (`0.0 m bgl`, e.g., waterlogged / artesian / transcription edge cases) are preserved and flagged (`flag_zero_reading`).",
        "",
        "## 2. District Alias Mapping (No Improper Merging)",
        "- Original district names are preserved in `district`; known spelling variants map to `canonical_district` without merging distinct administrative units (e.g., `Mumbai` and `Mumbai Suburban` remain separate; `Chennai`, `Kancheepuram`, and `Chengalpattu` remain separate).",
        "",
        "## 3. Station Identity & Candidate Matching",
        "- CGWB PDF compilations do not expose persistent well IDs (`flag_unverified_station_identity = True` across all rows).",
        "- Distinct coordinate points are preserved as separate candidate monitoring locations (`CGWB-LOC-XXXX`) and are never merged into one trend.",
        "",
        "## 4. Trend Estimation Rules",
        "- Trends are computed strictly per `(candidate_location_id, season)` using **Ordinary Least Squares (OLS)** with two-sided Student's t p-value, R², 95% confidence interval, and **Theil-Sen robust median slope**.",
        "- **Minimum-Data Rule:** At least `5` observations across `>= 4` unique years spanning `>= 3.0` years.",
        "- **Classification:** `Groundwater depth increasing` (slope `>= +0.05 m/yr`, `p < 0.05`), `Groundwater depth decreasing` (slope `<= -0.05 m/yr`, `p < 0.05`), `No statistically significant trend`, or `Insufficient observations`.",
        "",
        "## 5. Data-Center Proximity Screening & Non-Causal Rule",
        "- Spatial matching uses ONLY verified physical Indian facilities (`IN-MH-01` CtrlS Mumbai Mahape and `IN-MH-02` Yotta NM1 Panvel; `nearest_dc_eligible = 1`).",
        "- Approximate city/region centroids (`IN-MH-03`, `IN-MH-04`, `IN-TG-02`, `IN-TN-01`, `IN-UP-01`) are excluded from facility proximity matching.",
        "- `15 km` is strictly a **preliminary local-screening threshold**, NOT proof of shared aquifer continuity or data-center-caused groundwater depletion.",
    ]
    p_meth_md = out_report_dir / "CGWB_Methodology_and_Limitations.md"
    p_meth_md.write_text("\n".join(meth_md) + "\n", encoding="utf-8")

    # 3. CGWB_Groundwater_Analysis_Report.docx
    doc = Document()
    doc.add_heading("CGWB Groundwater Research Automation — Phase 7 Analysis Report", level=0)
    doc.add_paragraph(
        f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} | Study Window: {y0}–{y1} (1994–2025 full history preserved)"
    )

    doc.add_heading("1. Executive Summary & Audit Counts", level=1)
    summary_items = [
        f"Source files inspected: {len(sources['inventory'])} (4 CGWB PDFs + intermediate extract workbook)",
        f"Total standardized records extracted: {len(records)} ({win_count} in {y0}–{y1})",
        f"Telangana (Hyderabad & Ranga Reddy): {hyd_all} all-history records ({hyd_win} in {y0}–{y1})",
        f"Candidate monitoring locations: {len(loc_info['candidates'])} ({loc_info['repeated_count']} repeated >1 observation)",
        f"Exact duplicates (retained): {val_sum.get('flag_exact_duplicate', 0)} | Zero readings (retained): {val_sum.get('flag_zero_reading', 0)}",
        f"Location-season trend series ({y0}–{y1}): {len(trends)} total; Increasing={tr_counts.get('Groundwater depth increasing', 0)}, Decreasing={tr_counts.get('Groundwater depth decreasing', 0)}, Not Significant={tr_counts.get('No statistically significant trend', 0)}, Insufficient={tr_counts.get('Insufficient observations', 0)}",
        f"Verified Indian Data Center spatial matches (<=50 km): {len(spatial_matches)} ({local_matches} within <=15 km preliminary screening)",
    ]
    for item in summary_items:
        doc.add_paragraph(item, style="List Bullet")

    if audit_info.get("pdf_checks"):
        doc.add_heading("2. Original PDF Verification", level=1)
        tbl = doc.add_table(rows=1, cols=4)
        hdr = tbl.rows[0].cells
        hdr[0].text, hdr[1].text, hdr[2].text, hdr[3].text = "PDF File", "Pages", "Unit Confirmed", "Header"
        for pc in audit_info["pdf_checks"]:
            row_c = tbl.add_row().cells
            row_c[0].text = str(pc.get("file_name", ""))
            row_c[1].text = str(pc.get("pages", 0))
            row_c[2].text = str(pc.get("unit_confirmed_mbgl", False))
            row_c[3].text = str(pc.get("header_line", ""))[:80]

    doc.add_heading("3. District Coverage (2016–2025 & Full History)", level=1)
    dtbl = doc.add_table(rows=1, cols=6)
    dh = dtbl.rows[0].cells
    dh[0].text, dh[1].text, dh[2].text, dh[3].text, dh[4].text, dh[5].text = "State", "District", "All History", "2016–2025", "Locations", "Year Span"
    for d in coverage["coverage_by_district"]:
        rc = dtbl.add_row().cells
        rc[0].text = d["state"]
        rc[1].text = d["canonical_district"]
        rc[2].text = str(d["records_all_history"])
        rc[3].text = str(d["records_2016_2025"])
        rc[4].text = str(d["distinct_locations_2016_2025"])
        rc[5].text = f"{d['first_year_all']}–{d['last_year_all']}"

    doc.add_heading("4. Visualizations & Spatial Screening", level=1)
    doc.add_paragraph(
        "Important Scientific Caution: Higher m bgl readings indicate deeper water levels below ground surface. "
        "Geographic proximity (<=15 km preliminary screening) and regional monitoring trends do NOT establish aquifer connectivity or prove data-center-caused groundwater depletion."
    )
    chart_titles = [
        ("depth_vs_year", "Figure 1: Pre-monsoon Groundwater Depth vs Year"),
        ("seasonal_comparison", "Figure 2: Seasonal Groundwater Depth Distribution"),
        ("district_comparison", "Figure 3: District-Wise Groundwater Depth Comparison"),
        ("hyderabad_map", "Figure 4: Hyderabad CGWB Observation Map"),
        ("ranga_reddy_map", "Figure 5: Ranga Reddy CGWB Observation Map"),
        ("datacenter_nearby_map", "Figure 6: Nearby CGWB Screening Locations Around Verified Indian Data Centers"),
        ("missing_heatmap", "Figure 7: Missing-Data Coverage Heatmap (2016–2025)"),
        ("trend_summary", "Figure 8: Groundwater Trend Classification & OLS vs Theil-Sen Summary"),
    ]
    for ck, title in chart_titles:
        if ck in charts and charts[ck].exists():
            doc.add_heading(title, level=2)
            doc.add_picture(str(charts[ck]), width=Inches(6.2))

    p_docx = out_report_dir / "CGWB_Groundwater_Analysis_Report.docx"
    doc.save(str(p_docx))

    return {
        "coverage_md": p_cov_md,
        "methodology_md": p_meth_md,
        "analysis_docx": p_docx,
    }


def generate_all_reports_and_charts(
    sources: Dict[str, Any],
    audit_info: Dict[str, Any],
    records: List[Dict[str, Any]],
    validation: Dict[str, Any],
    loc_info: Dict[str, Any],
    coverage: Dict[str, Any],
    trends: List[Dict[str, Any]],
    spatial_matches: List[Dict[str, Any]],
    study_years: Tuple[int, int],
    out_report_dir: Path,
    out_chart_dir: Path,
    logger: logging.Logger,
) -> Dict[str, Any]:
    charts = generate_charts(records, coverage, trends, spatial_matches, study_years, out_chart_dir, logger)
    xlsx_path = generate_excel_workbook(
        sources, records, validation, loc_info, coverage, trends, spatial_matches, study_years,
        out_report_dir / "CGWB_Data_Quality_Report.xlsx",
    )
    docs = generate_markdown_and_docx_reports(
        sources, audit_info, records, validation, loc_info, coverage, trends, spatial_matches, charts, study_years, out_report_dir
    )
    logger.info("Generated Excel workbook %s and DOCX/MD reports under %s", xlsx_path.name, out_report_dir)
    return {
        "excel_report": str(xlsx_path),
        "docx_report": str(docs["analysis_docx"]),
        "coverage_md": str(docs["coverage_md"]),
        "methodology_md": str(docs["methodology_md"]),
        "charts": {k: str(v) for k, v in charts.items()},
    }
