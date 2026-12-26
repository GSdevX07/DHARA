"""
Phase 9 Research Reports & Literature Analysis Generator
------------------------------------------------------
Generates inside reports/phase9_research/:
  - Research_Findings_Report.docx
  - Groundwater_Analysis_Report.docx
  - Research_Methodology_Validation.md
  - Research_Gaps_and_Originality.md
  - Limitations_and_Uncertainty.md
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from docx import Document
from docx.shared import Inches

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import phase9_analysis_engine as p9  # noqa: E402


def _add_table(doc: Document, headers: List[str], rows: List[List[Any]]) -> None:
    tbl = doc.add_table(rows=1, cols=len(headers))
    tbl.style = "Table Grid"
    for idx, h in enumerate(headers):
        tbl.rows[0].cells[idx].text = str(h)
    for r in rows:
        cells = tbl.add_row().cells
        for idx, val in enumerate(r):
            cells[idx].text = "" if val is None else str(val)


def build_groundwater_report_docx(cgwb: Dict[str, Any], rain: Dict[str, Any]) -> Path:
    doc = Document()
    doc.add_heading("CGWB Groundwater & Rainfall Integration Analysis Report (Phase 9)", level=0)
    doc.add_paragraph(
        f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} | "
        f"Source: SQLite table groundwater_observations_cgwb (n={cgwb['total_rows']:,} observations; 1994–2025 full history, 5,044 in 2016–2025)"
    )

    doc.add_heading("1. Study Scope & Candidate Monitoring-Location Caution", level=1)
    doc.add_paragraph(
        "This report analyzes Central Ground Water Board (CGWB) groundwater depth-to-water observations (m bgl) "
        "across 10 Indian data-center study districts: Telangana (Hyderabad, Ranga Reddy), Maharashtra (Mumbai, Mumbai Suburban, "
        "Thane, Raigad including Panvel), Tamil Nadu (Chennai, Kancheepuram, Chengalpattu), and Uttar Pradesh (Gautam Buddha Nagar / Greater Noida). "
        "Higher m bgl values indicate deeper water levels below ground surface. Because source CGWB PDFs do not supply persistent station IDs, "
        "all 358 grouped points are treated strictly as candidate monitoring locations requiring manual confirmation, and distinct wells/seasons are never merged into one trend."
    )

    doc.add_heading("2. District-by-District Seasonal Behavior (2016–2025)", level=1)
    doc.add_paragraph(
        "Empirical results reveal three distinct regional hydrogeological regimes across the 10 study districts: "
        "(a) Coastal Maharashtra (Mumbai, Mumbai Suburban, Thane, Raigad) exhibits shallow water tables (0.89–4.79 m bgl seasonal means) "
        "and strong Southwest Monsoon recharge in August (Raigad mean drops from 3.674 m bgl Pre-monsoon to 0.890 m bgl in August, with 51 zero-depth readings); "
        "(b) Telangana (Hyderabad and Ranga Reddy) exhibits deeper hard-rock seasonal swings (Ranga Reddy Pre-monsoon 10.214 m bgl vs November 5.032 m bgl); "
        "(c) Tamil Nadu (Chennai, Kancheepuram, Chengalpattu) exhibits a bimodal Northeast Monsoon signature where November_Post-monsoon (2.511–3.288 m bgl) is shallower than August (4.443–5.846 m bgl); and "
        "(d) Greater Noida (Gautam Buddha Nagar) shows markedly deeper alluvial levels (18.098–23.054 m bgl seasonal means, reaching 45.2 m bgl)."
    )

    ds_rows = [
        [r["state"], r["district"], r["season"], r["n_all_history"], r["n_2016_2025"], r["mean_2016_2025_m_bgl"], r["median_2016_2025_m_bgl"], r["iqr_2016_2025_m_bgl"], r["zeros_2016_2025"]]
        for r in cgwb["dist_season_stats"]
    ]
    _add_table(doc, ["State", "District", "Season", "All History n", "2016–25 n", "Mean (m bgl)", "Median (m bgl)", "IQR", "Zeros"], ds_rows)

    fig1 = p9.FIG_DIR / "Fig1_CGWB_District_Seasonal_Profiles.png"
    if fig1.exists():
        doc.add_paragraph("")
        doc.add_picture(str(fig1), width=Inches(6.3))

    doc.add_heading("3. Candidate Monitoring-Location Trends (OLS & Theil-Sen)", level=1)
    doc.add_paragraph(
        "Applying the minimum-data rule (>=5 observations, >=4 unique years, >=3 yr span) across 1,020 candidate location-season series in 2016–2025 yields 493 sufficient series: "
        "16 (1.6%) show statistically significant groundwater depth increasing (deepening, p < 0.05, slope >= +0.05 m/yr), "
        "74 (7.3%) show groundwater depth decreasing (shallower/recovering), 403 (39.5%) show no statistically significant trend, and 527 (51.7%) have insufficient observations. "
        "Deepening hotspots include Gautam Buddha Nagar (Sector Seventy Two: +2.37 m/yr Pre-monsoon, +1.87 m/yr Jan/Aug; Sector Sixty Two A: +1.46 m/yr Pre-monsoon) "
        "and urban Telangana IT-corridor/central sites (Serlingampally CGWB-LOC-0298: +1.05 m/yr Pre-monsoon, 3.78 km from CtrlS Hyderabad; Rajendranagar +0.25 m/yr; DD Colony +0.31 m/yr Aug), "
        "contrasting sharply with recovering outer Ranga Reddy/Chennai locations (e.g., Marripally -1.62 m/yr; Janawada -1.30 m/yr; Potheri -1.96 m/yr)."
    )
    dt_rows = [
        [d["state"], d["district"], d["total_series"], d["sufficient_series"], d["depth_increasing"], d["depth_decreasing"], d["not_significant"], d["insufficient"], d["median_ols_slope_m_yr"]]
        for d in cgwb["district_trend_summary"]
    ]
    _add_table(doc, ["State", "District", "Total Series", "Sufficient", "Increasing", "Decreasing", "Not Sig.", "Insufficient", "Median OLS (m/yr)"], dt_rows)

    fig2 = p9.FIG_DIR / "Fig2_CGWB_Candidate_Location_Trends_By_District.png"
    if fig2.exists():
        doc.add_paragraph("")
        doc.add_picture(str(fig2), width=Inches(6.3))

    doc.add_heading("4. Rainfall–Groundwater Integration & Statistical Sensitivity", level=1)
    doc.add_paragraph(
        "Integrating IMD 0.25° gridded rainfall (2021–2025) with CGWB district medians shows strong negative exploratory correlations between SW Monsoon rainfall and August depth in Chennai (r=-1.000, n=3), "
        "Navi Mumbai/Raigad (r=-0.954, n=3), and Hyderabad/Rangareddy (r=-0.942, n=3), whereas Greater Noida exhibits near-zero monsoon coupling (r=-0.019 Aug; r=+0.498 Jan vs prior-year rainfall), "
        "consistent with deeper pumping-dominated dynamics. However, because overlapping annual windows are tiny (n=3–4 years) and IMD grids (~27.8 km) are coarser than point wells, correlation does not establish causation. "
        "Sensitivity tests confirm trend counts remain stable when excluding 0.0 m bgl readings (16 increasing vs 16 baseline) or outliers (14 increasing)."
    )
    corr_rows = [
        [c["hub_id"], c["hub_name"], c["n_aug_overlap"], c["pearson_r_jjas_vs_aug_depth"], c["p_jjas_vs_aug"], c["n_prev_rain_vs_jan"], c["pearson_r_prev_annual_vs_jan_depth"], c["p_prev_vs_jan"]]
        for c in rain["hub_correlations"]
    ]
    _add_table(doc, ["Hub ID", "Location", "Aug n", "r (JJAS vs Aug)", "p (Aug)", "Jan n", "r (PrevYr vs Jan)", "p (Jan)"], corr_rows)

    for fn in ("Fig3_Rainfall_vs_Groundwater_Integration.png", "Fig7_Statistical_Sensitivity_and_Exclusions.png"):
        fp = p9.FIG_DIR / fn
        if fp.exists():
            doc.add_paragraph("")
            doc.add_picture(str(fp), width=Inches(6.3))

    out_p = p9.OUT_DIR / "Groundwater_Analysis_Report.docx"
    doc.save(str(out_p))
    return out_p


def build_research_findings_docx(cgwb: Dict[str, Any], rain: Dict[str, Any], dc: Dict[str, Any]) -> Path:
    doc = Document()
    doc.add_heading("Phase 9 Comprehensive Scientific Research Findings Report", level=0)
    doc.add_paragraph(
        f"Data Center Water & Natural Resource Sustainability Platform | Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"
    )

    doc.add_heading("1. Executive Synthesis (Verified vs. Modelled vs. Unavailable)", level=1)
    doc.add_paragraph(
        "Across 29 audited data-center entity records (24 unique physical/regional entities) spanning India (9), Singapore (6), and selected US hubs (14), "
        "verified public disclosures expose a stark transparency asymmetry: 9/29 entities (USA and Singapore Google campuses) disclose homogeneous Q2 2026 trailing-12-month (TTM) PUE (mean 1.100, range 1.06–1.15), "
        "3/29 US campuses disclose CY 2025 direct water consumption (totalling 2,209.3 M US gal/yr = 8.36 million m³/yr), and 4/29 US campuses disclose CY 2023 water (1,722.0 M US gal/yr), "
        "whereas 0/29 entities disclose site-level metered electricity (MWh) or server/chip counts, and 0/9 Indian entities disclose operational TTM PUE or site water volumes."
    )
    doc.add_paragraph(
        "Strict separation of evidence tiers is maintained throughout: Reported (operator disclosures and CEA/EMA/EPA eGRID factors), Modelled (WRI Aqueduct 4.0 HydroBASINS Level 6 across 19/19 verified sites), "
        "Estimated/Proxy (corporate design PUE 1.35 in India, Cloud Region WUE 0.008 L/kWh, Fleet WUE 0.30 L/kWh, NASA POWER 2001–2020 ~55 km climatology), Unavailable (0/29 metered MWh and server counts), "
        "and Illustrative (10 MW scenario evaluations computed via frozen calculation_engine_v4.py)."
    )

    fig5 = p9.FIG_DIR / "Fig5_Data_Center_Completeness_and_Boundaries.png"
    if fig5.exists():
        doc.add_picture(str(fig5), width=Inches(6.3))

    doc.add_heading("2. Cross-Country Environmental & Water-Stress Comparison", level=1)
    doc.add_paragraph(
        "1) Grid Carbon Intensity: Official location-based factors highlight a steep regional gradient: India (0.675 kgCO2/kWh, CEA FY 2025-26) is 1.68x Singapore (0.402 kgCO2/kWh, EMA CY 2024) and 1.53x–2.71x US eGRID 2023 subregions (0.249 NWPP to 0.440 MROW). "
        "2) Modelled Baseline Water Stress (WRI Aqueduct 4.0): All 3 verified Indian facilities (IN-MH-01, IN-MH-02, IN-TG-01) sit in Extremely High (>80%, score 5.0/5) baseline water-stress basins, whereas US sites range from Low (<10%, 0.68–0.77/5 in Iowa) to Extremely High (4.41/5 in Arizona). "
        "Singapore scores Low (0.85/5) in WRI pfaf_id=444055 solely because coarse basin modelling aggregates Singapore with southern Johor, masking island-level municipal reliance on the Four National Taps (515.5 M m³/yr potable sales and 153.8 M m³/yr NEWater sales in 2025). "
        "3) Illustrative 10 MW Indirect-Water Sensitivity: Under identical 10 MW IT load (LF=0.80, 70,080 MWh/yr IT), varying grid WCF across literature thermoelectric ranges (0.10 to 4.40 L/kWh) shifts combined water from 42,994 m³/yr (Singapore low-WCF, WUE_source=0.61 L/kWh) to 226,358–472,339 m³/yr (India, WUE_source=3.23–6.74 L/kWh), showing indirect power-sector water can exceed on-site cooling water by 3x–7x."
    )

    sc_rows = [
        [s["scenario_label"].split("(")[0].strip(), round(s["annual_facility_electricity_mwh"], 1), round(s["direct_water_m3"], 1), round(s["indirect_water_m3"], 1), round(s["combined_water_m3"], 1), round(s["wue_source_l_per_kwh"], 3), round(s["scope2_tonnes_co2"], 1)]
        for s in dc["illustrative_scenarios"]
    ]
    _add_table(doc, ["Illustrative 10 MW Scenario", "Facility MWh", "Direct (m³)", "Indirect (m³)", "Combined (m³)", "WUE_source (L/kWh)", "Scope 2 (tCO2)"], sc_rows)

    for fn in ("Fig4_Cross_Country_Grid_Carbon_and_WRI_Stress.png", "Fig6_Illustrative_10MW_WUE_Source_Sensitivity.png", "Fig8_Singapore_PUB_vs_Indian_Regional_Context.png"):
        fp = p9.FIG_DIR / fn
        if fp.exists():
            doc.add_paragraph("")
            doc.add_picture(str(fp), width=Inches(6.3))

    doc.add_heading("3. Summary of Literature Comparison & Working Hypothesis on Originality", level=1)
    doc.add_paragraph(
        "Compared against seven shortlisted peer-reviewed studies (Mytton 2021; Siddik et al. 2021; Lei et al. 2025; Masanet et al. 2020; Lei & Masanet 2022; Rosa et al. 2026; Li et al. 2025), "
        "existing literature provides foundational global/US energy recalibration, thermodynamic cooling models, AI workload water multipliers, and global basin stress overlays, "
        "but exhibits limited empirical integration of multi-decadal Indian CGWB observation-well tables (10,943 observations), 0.25° gridded IMD rainfall, and strict six-field reporting-boundary enforcement. "
        "Our working hypothesis — that coupling boundary-enforced corporate disclosures with local CGWB hydrogeology and Singapore PUB municipal context prevents misleading cross-region attribution — is supported by the empirical sensitivity and boundary-audit results documented in Research_Gaps_and_Originality.md."
    )

    doc.add_heading("4. Recommended Structure for the Final Research Paper", level=1)
    outline = [
        "1. Title & Abstract: Boundary-Aware Water, Energy, and Groundwater Context Assessment of Data Centers Across India, Singapore, and the United States.",
        "2. Introduction: AI/cloud expansion, corporate transparency asymmetry, and the necessity of separating direct/indirect water from local aquifer context.",
        "3. Literature Review & Research Gaps: Synthesis of the 7 peer-reviewed benchmarks (Masanet 2020; Mytton 2021; Siddik 2021; Lei & Masanet 2022; Lei 2025; Li 2025; Rosa 2026).",
        "4. Data & Methodology: Frozen 6-field reporting-boundary validation, CGWB candidate-location OLS/Theil-Sen pipeline (n=10,943), IMD 0.25° rainfall, WRI Aqueduct 4.0 spatial joins, and 15 km non-causal screening.",
        "5. Results — Cross-Country Data-Center Disclosure & Efficiency Comparison: PUE, direct campus water, Grid EF, and 10 MW WUE_source sensitivity.",
        "6. Results — Indian Regional Groundwater & Monsoon Rainfall Integration: District/seasonal contrasts (MH/TS SW monsoon vs TN NE monsoon vs Greater Noida deepening) and sensitivity to exclusions.",
        "7. Discussion — Aquifer Context, Municipal Constraints (Singapore PUB vs US Community Concerns), and Policy Implications.",
        "8. Limitations, Uncertainty & Conclusion: Missing persistent CGWB well IDs, 2023 Aug/Nov cutoffs, centroid exclusions, and transparent reporting recommendations.",
    ]
    for item in outline:
        doc.add_paragraph(item, style="List Bullet")

    out_p = p9.OUT_DIR / "Research_Findings_Report.docx"
    doc.save(str(out_p))
    return out_p


def build_markdown_reports(cgwb: Dict[str, Any], rain: Dict[str, Any], dc: Dict[str, Any]) -> Dict[str, Path]:
    # 1. Research_Methodology_Validation.md
    meth_md = [
        "# Research Methodology & Statistical Validation (Phase 9)",
        "",
        "## 1. Frozen Core Calculation & Boundary Rules (`calculation_engine_v4.py`)",
        "- **6-Field Reporting-Boundary Validation:** Prohibits merging or comparing metrics across mismatched `entity_id`, `entity_scope` (`Individual Facility` vs `Multi-Building Campus` vs `Facility Cluster` vs `Cloud Region`), `metric_definition` (Operational TTM vs Quarterly vs Design PUE), `reporting_period`, `units`, or `accounting_boundary` (Consumption vs Withdrawal).",
        "- **Parent–Child Anti-Double-Counting:** Child PUE rows (`US-IA-01A/B`, `US-OR-01A/B/C`) are never summed with campus water parents (`US-IA-01C`, `US-OR-01D`).",
        "- **Coordinate Precision Guard:** Proximity screening (`haversine_distance_km(..., require_verified_site=True)`) permits only `Exact Facility` and `Verified Campus` coordinates (`19/29` entities), excluding `10` `Approximate City` / `Regional Centroid` entries.",
        "",
        "## 2. CGWB Groundwater & Trend Validation (`groundwater_observations_cgwb`, n=10,943)",
        "- **Preservation of Anomalies:** Zero readings (`161` across all history, `72` in 2016–2025), exact duplicates (`24`), and statistical outliers (`28`) are retained and flagged rather than silently deleted.",
        "- **Minimum-Data Rule:** Requires `>= 5` observations across `>= 4` unique years spanning `>= 3.0` years within a single `(candidate_location_id, season)` series (`493/1,020` series qualify in 2016–2025).",
        "- **Dual Estimators:** Reports both OLS (`ols_slope_m_per_yr`, R², two-sided Student's t p-value, 95% CI) and non-parametric Theil-Sen median slope (`theil_sen_slope_m_per_yr`).",
        "",
        "## 3. Sensitivity to Data Exclusions (2016–2025 Cohort)",
        "| Scenario | Total Series | Depth Increasing | Depth Decreasing | Not Significant | Insufficient |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for s in cgwb["sensitivity_table"]:
        meth_md.append(
            f"| {s['scenario']} | {s.get('total_series', 0)} | {s.get('Groundwater depth increasing', 0)} | "
            f"{s.get('Groundwater depth decreasing', 0)} | {s.get('No statistically significant trend', 0)} | {s.get('Insufficient observations', 0)} |"
        )
    p_meth = p9.OUT_DIR / "Research_Methodology_Validation.md"
    p_meth.write_text("\n".join(meth_md) + "\n", encoding="utf-8")

    # 2. Research_Gaps_and_Originality.md (7 shortlisted peer-reviewed papers)
    gaps_md = [
        "# Literature Comparison, Research Gaps & Defensible Originality (Phase 9)",
        "",
        "> **Methodological Framing:** Proposed originality is treated strictly as an evidence-tested working hypothesis. Note that local full-text PDFs in `02_Literature_Review/Research_Papers/` cover 3 core papers (Mytton 2021; Siddik et al. 2021; Lei et al. 2025), while the remaining 4 shortlisted papers (Masanet et al. 2020; Lei & Masanet 2022; Li et al. 2025; Rosa et al. 2026) are verified via `calculation_engine_v4.py` citations, in-PDF references, and bibliographic metadata (`02_Literature_Review/Paper_Analysis/Literature_Review_Tracker.xlsx` was an empty template).",
        "",
        "## 1. Comparison Against Seven Shortlisted Peer-Reviewed Papers",
        "| # | Citation & DOI | Datasets & Methods | Key Established Findings | Limitations / Unaddressed Questions |",
        "|---|---|---|---|---|",
        "| 1 | **Masanet et al. (2020)**, *Science* 367:984–986 (`10.1126/science.aba3758`) | Bottom-up global server stock, utilization, and PUE energy-use recalibration | Showed global data center electricity (~205 TWh in 2018) grew slowly due to efficiency gains, refuting alarmist extrapolations | Focused on global electricity; did not model site/indirect water, Indian aquifers, or post-2020 AI cooling clusters |",
        "| 2 | **Mytton (2021)**, *npj Clean Water* 4:11 (`10.1038/s41545-021-00101-w`) **[Local PDF]** | Synthesis of US thermoelectric/hydro WCF, operator disclosures, and municipal records | Highlighted <1/3 operator water transparency, 57% potable share in cases, and huge grid WCF span (`0.00–4.4 L/kWh` thermoelectric; `16.8 L/kWh` hydro) | Conceptual/US-focused synthesis; lacks sub-national Indian groundwater monitoring or automated GIS screening |",
        "| 3 | **Siddik, Shehabi & Marston (2021)**, *Environ. Res. Lett.* 16:064017 (`10.1088/1748-9326/abfba1`) **[Local PDF]** | Bottom-up spatial US server-to-watershed model + eGRID + AWARE water scarcity | First spatially detailed US direct + indirect water & carbon footprint (~1.8% US electricity; high western/grid-linked footprints) | Restricted to United States; relies on modelled server distributions rather than verified facility-vs-campus disclosure boundaries |",
        "| 4 | **Lei & Masanet (2022)**, *Resour. Conserv. Recycl.* (`10.1016/j.resconrec.2022.106323`) | Hybrid statistical & thermodynamic PUE/WUE model across US climate zones & cooling systems | Quantified climate-zone and economizer trade-offs between PUE and site WUE | US climate-zone simulation; lacks empirical Indian CGWB well time series or corporate boundary audits |",
        "| 5 | **Lei, Lu, Shehabi & Masanet (2025)**, *Resour. Conserv. Recycl.* (`10.1016/j.resconrec.2025.108310`) **[Local PDF]** | Parametric workload-level water footprint (`L/workload`) combining PUE, WUE-site, grid WCF, and server efficiency | Demonstrated >10,000-fold variation in water per workload driven by WCF (>1,000x) and server efficiency (~10x) | Parametric sensitivity study; does not couple local groundwater monitoring wells or Singapore/India municipal context |",
        "| 6 | **Li, Yang, Islam & Ren (2025)**, *Commun. ACM* (`10.1145/3724499`; arXiv 2023) | Operational AI training/inference water estimation using region-specific WUE & grid WCF | Exposed hidden direct + indirect water footprint of large AI models and spatial/temporal scheduling opportunities | Focuses on AI model workloads; does not audit Indian groundwater monitoring networks or boundary-checked corporate inventories |",
        "| 7 | **Rosa et al. (2026)**, *Environ. Sci. Technol.* (`10.1021/acs.est.6c08088`) | Global spatial overlay of 9,347 data centers vs monthly hydrological water scarcity & 3 °C climate scenarios | Found ~25% of global data centers face seasonal water stress (rising to ~33% under 3 °C warming), competing with cities (41%) & farms (28%) | Global basin-scale exposure screening; does not enforce facility-vs-centroid coordinate guards or integrate multi-decadal observation well series |",
        "",
        "## 2. Defensible Working Hypotheses & Contributions",
        "1. **Coupling Boundary-Enforced Audits with Local Observation-Well Hydrology (India vs. SG vs. US):** Rather than claiming to be 'first of its kind', our platform tests the hypothesis that combining a 6-field reporting-boundary engine with verified physical coordinate guards (`19/29` sites) and `10,943` empirical CGWB observations exposes critical blind spots missed by global basin scores alone (e.g., WRI `pfaf_id=444055` rating Singapore `Low` while Singapore relies on imported/reclaimed Four National Taps; or Indian hubs sitting in `5.0/5` Extremely High WRI basins with zero public site water disclosure).",
        "2. **Empirical Separation of Bimodal Monsoon Hydrology from Urban/Pumping Signals:** Integrating `2021–2025` IMD `0.25°` rainfall with `10,943` CGWB seasonal rows distinguishes SW-monsoon recharge (Raigad/Telangana) and NE-monsoon recharge (Chennai/Chengalpattu) from persistent multi-season deepening in Greater Noida (`+1.46` to `+2.37 m/yr`) and urban Telangana (`Serlingampally +1.05 m/yr`) — while rigorously prohibiting false causal attribution to nearby data centers.",
        "3. **Reproducible Provenance Architecture:** Unlike static one-off spreadsheets, the SQLite + FastAPI + React/Leaflet pipeline preserves full row-level lineage (`observation_uid`, source PDF page/line references, audit flags, and non-causal guardrails).",
    ]
    p_gaps = p9.OUT_DIR / "Research_Gaps_and_Originality.md"
    p_gaps.write_text("\n".join(gaps_md) + "\n", encoding="utf-8")

    # 3. Limitations_and_Uncertainty.md
    lim_md = [
        "# Limitations, Statistical Uncertainty & Methodological Guardrails (Phase 9)",
        "",
        "1. **Corporate Data Opacity (Sample Completeness):** `0/29` records disclose metered MWh or server/chip counts; `0/9` Indian entities disclose operational TTM PUE or site water volumes; `9/29` (Google USA/SG) disclose homogeneous Q2 2026 TTM PUE; `3/29` disclose CY 2025 direct water (`4/29` CY 2023).",
        "2. **Missing Persistent Well Identifiers in CGWB Compilations:** Source PDFs lack permanent piezometer/dug-well IDs (`flag_unverified_station_identity = 1` across all `10,943` rows). Candidate matching yielded `358` distinct coordinate-village clusters (`64` village names appear at multiple coordinates; `6` coordinate points carry multiple village/block spellings).",
        "3. **Seasonal & Temporal Coverage Limits:** `august_wl_1994-2023_compressed.pdf` ends in **2023**; `post-monsoon_wl_1994-2023_compressed.pdf` covers **2020–2023 only** for study districts; `527/1,020` (`51.7%`) candidate location-season series in 2016–2025 lack `>=5` observations across `>=4` unique years and are strictly classified `Insufficient observations`.",
        "4. **Short Rainfall–Groundwater Overlap & Scale Mismatch:** IMD `0.25°` gridded rainfall (`~27.8 km` cell; Chennai snapped `26.5 km` inland from offshore `-999.0` cell) overlaps CGWB August readings for only `n=3` years (`2021–2023`) and January readings for `n=4` lag years (`2022–2025`), yielding high sampling uncertainty.",
        "5. **Indirect Grid WCF Uncertainty:** Official site-specific power-plant WCFs are unavailable for most grids; `calculation_engine_v4.py` scenarios explicitly document the `0.00–4.4 L/kWh` thermoelectric range (Mytton 2021) rather than asserting one true regional factor.",
        "6. **Spatial Proximity Is Not Aquifer Connectivity or Causation:** `15 km` (CGWB / USGS groundwater) and `25 km` (USGS streamgage) are preliminary screening criteria only. Hydrogeological aquifer continuity has not been independently verified, and `10` approximate city/region centroids (`IN-MH-03`, `IN-MH-04`, `IN-TG-02`, `IN-TN-01`, `IN-UP-01`, `US-VA-01`, `US-AZ-03`, `SG-03/04/06`) are excluded from point-level proximity matching.",
        "7. **WRI Aqueduct 4.0 Basin Resolution:** HydroBASINS Level 6 reflects `1979–2019` modelled baseline runoff vs withdrawals and misrepresents island-state infrastructure in Singapore (`pfaf_id=444055`).",
    ]
    p_lim = p9.OUT_DIR / "Limitations_and_Uncertainty.md"
    p_lim.write_text("\n".join(lim_md) + "\n", encoding="utf-8")

    return {"methodology_md": p_meth, "gaps_md": p_gaps, "limitations_md": p_lim}


def main() -> None:
    cgwb = p9.analyze_cgwb_from_sqlite()
    rain = p9.analyze_rainfall_groundwater()
    dc = p9.analyze_datacenter_assessment()
    gw_docx = build_groundwater_report_docx(cgwb, rain)
    rf_docx = build_research_findings_docx(cgwb, rain, dc)
    mds = build_markdown_reports(cgwb, rain, dc)
    print("Generated:", gw_docx.name, rf_docx.name, *[p.name for p in mds.values()])


if __name__ == "__main__":
    main()
