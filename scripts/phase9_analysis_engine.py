"""
Phase 9 Scientific Research Analysis Engine (Read-Only)
-----------------------------------------------------
Performs reproducible statistical, hydrogeological, rainfall-groundwater,
cross-country data-center environmental, and sensitivity analyses strictly from:
  - data/sustainability_platform.db (READ-ONLY)
  - data/phase6_datasets/imd_rf25_india_study_locations_2021_2025.json
  - data/processed/cgwb/cgwb_groundwater_trends.csv & spatial matches
  - backend/calculation_engine_v4.py (Frozen Baseline)

Never writes to SQLite, .env, n8n workflows, or original source files.
"""

from __future__ import annotations

import csv
import json
import math
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "sustainability_platform.db"
IMD_JSON = BASE_DIR / "data" / "phase6_datasets" / "imd_rf25_india_study_locations_2021_2025.json"
CGWB_DIR = BASE_DIR / "data" / "processed" / "cgwb"
OUT_DIR = BASE_DIR / "reports" / "phase9_research"
FIG_DIR = OUT_DIR / "Research_Figures"

BACKEND_DIR = BASE_DIR / "backend"
SCRIPTS_DIR = BASE_DIR / "scripts"
for p in (str(BASE_DIR), str(BACKEND_DIR), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import calculation_engine_v4 as ce  # noqa: E402
import process_cgwb_groundwater as cgwb_proc  # noqa: E402

SEASONS_ORDER = ("January", "Pre-monsoon", "August", "November_Post-monsoon")

DISTRICT_HUB_MAP = {
    "Hyderabad": "IMD-HYD",
    "Ranga Reddy": "IMD-HYD",
    "Mumbai": "IMD-MUM",
    "Mumbai Suburban": "IMD-MUM",
    "Thane": "IMD-MUM",
    "Raigad": "IMD-NMUM",
    "Chennai": "IMD-CHN",
    "Kancheepuram": "IMD-CHN",
    "Chengalpattu": "IMD-CHN",
    "Gautam Buddha Nagar": "IMD-GNOIDA",
}


def _pearson_r_and_p(x: Sequence[float], y: Sequence[float]) -> Tuple[Optional[float], Optional[float]]:
    n = len(x)
    if n < 3:
        return None, None
    xa = np.array(x, dtype=float)
    ya = np.array(y, dtype=float)
    dx = xa - np.mean(xa)
    dy = ya - np.mean(ya)
    denom = float(np.sqrt(np.sum(dx * dx) * np.sum(dy * dy)))
    if denom == 0.0:
        return None, None
    r = float(np.sum(dx * dy) / denom)
    r = max(-1.0, min(1.0, r))
    if abs(r) >= 1.0:
        return r, 0.0
    t_abs = abs(r) * math.sqrt((n - 2) / (1.0 - r * r))
    p = cgwb_proc.student_t_two_sided_p(t_abs, n - 2)
    return r, p


def _ro_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def analyze_cgwb_from_sqlite() -> Dict[str, Any]:
    """Compute district-season summaries (2016-2025 & all-history), trends, and exclusion sensitivity."""
    with _ro_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM groundwater_observations_cgwb").fetchall()]

    # District x Season summary (2016-2025 and all history)
    dist_season_stats: List[Dict[str, Any]] = []
    grouped_win: Dict[Tuple[str, str], List[float]] = defaultdict(list)
    grouped_all: Dict[Tuple[str, str], List[float]] = defaultdict(list)
    state_by_dist: Dict[str, str] = {}
    flags_by_ds: Dict[Tuple[str, str], Counter] = defaultdict(Counter)

    for r in rows:
        key = (r["canonical_district"], r["season"])
        state_by_dist[r["canonical_district"]] = r["state"]
        grouped_all[key].append(r["depth_to_water_m_bgl"])
        if 2016 <= r["observation_year"] <= 2025:
            grouped_win[key].append(r["depth_to_water_m_bgl"])
            for fk in ("flag_exact_duplicate", "flag_possible_duplicate", "flag_zero_reading", "flag_suspected_outlier"):
                if r[fk]:
                    flags_by_ds[key][fk] += 1

    for dist in sorted(state_by_dist.keys()):
        for s in SEASONS_ORDER:
            vals_all = grouped_all[(dist, s)]
            vals_win = grouped_win[(dist, s)]
            arr = np.array(vals_win, dtype=float) if vals_win else np.array([], dtype=float)
            dist_season_stats.append({
                "state": state_by_dist[dist],
                "district": dist,
                "season": s,
                "n_all_history": len(vals_all),
                "n_2016_2025": len(vals_win),
                "mean_2016_2025_m_bgl": round(float(np.mean(arr)), 3) if len(arr) else None,
                "median_2016_2025_m_bgl": round(float(np.median(arr)), 3) if len(arr) else None,
                "iqr_2016_2025_m_bgl": round(float(np.percentile(arr, 75) - np.percentile(arr, 25)), 3) if len(arr) else None,
                "min_2016_2025_m_bgl": round(float(np.min(arr)), 3) if len(arr) else None,
                "max_2016_2025_m_bgl": round(float(np.max(arr)), 3) if len(arr) else None,
                "zeros_2016_2025": flags_by_ds[(dist, s)]["flag_zero_reading"],
                "outliers_2016_2025": flags_by_ds[(dist, s)]["flag_suspected_outlier"],
                "exact_dups_2016_2025": flags_by_ds[(dist, s)]["flag_exact_duplicate"],
            })

    # Recompute location-season trends directly from SQLite for both 2016-2025 and Full History
    # AND run sensitivity checks under 4 exclusion rules
    def _run_trend_cohort(filter_fn, min_obs: int = 5, min_yrs: int = 4) -> Dict[str, Any]:
        pts_map: Dict[Tuple[str, str, str], List[Tuple[str, float]]] = defaultdict(list)
        meta_map: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            if not filter_fn(r) or not r["candidate_location_id"]:
                continue
            cid = r["candidate_location_id"]
            pts_map[(cid, r["canonical_district"], r["season"])].append((r["observation_date"], float(r["depth_to_water_m_bgl"])))
            meta_map[cid] = r

        results = []
        counts = Counter()
        for (cid, dist, season), pts in sorted(pts_map.items()):
            m = cgwb_proc.compute_trend_metrics(pts)
            # Re-evaluate stricter rule if min_obs > 5
            meets = m["meets_min_data_rule"] and m["observation_count"] >= min_obs and m["unique_years_count"] >= min_yrs
            cls = m["trend_classification"] if meets else "Insufficient observations"
            counts[cls] += 1
            results.append({
                "candidate_location_id": cid,
                "district": dist,
                "state": meta_map[cid]["state"],
                "village": meta_map[cid]["village"],
                "season": season,
                **m,
                "meets_min_data_rule": meets,
                "trend_classification": cls,
            })
        return {"counts": dict(counts), "rows": results}

    base_2016_2025 = _run_trend_cohort(lambda r: 2016 <= r["observation_year"] <= 2025)
    no_zeros_2016_2025 = _run_trend_cohort(lambda r: 2016 <= r["observation_year"] <= 2025 and not r["flag_zero_reading"])
    no_outliers_2016_2025 = _run_trend_cohort(lambda r: 2016 <= r["observation_year"] <= 2025 and not r["flag_suspected_outlier"])
    strict_7obs_2016_2025 = _run_trend_cohort(lambda r: 2016 <= r["observation_year"] <= 2025, min_obs=7, min_yrs=5)
    full_history_trends = _run_trend_cohort(lambda r: True)

    sensitivity_table = [
        {"scenario": "Baseline 2016–2025 (>=5 obs, >=4 yrs, all flagged rows retained)", **base_2016_2025["counts"], "total_series": len(base_2016_2025["rows"])},
        {"scenario": "Sensitivity A: Exclude zero readings (0.0 m bgl)", **no_zeros_2016_2025["counts"], "total_series": len(no_zeros_2016_2025["rows"])},
        {"scenario": "Sensitivity B: Exclude statistical high-depth outliers", **no_outliers_2016_2025["counts"], "total_series": len(no_outliers_2016_2025["rows"])},
        {"scenario": "Sensitivity C: Stricter minimum rule (>=7 obs, >=5 unique yrs)", **strict_7obs_2016_2025["counts"], "total_series": len(strict_7obs_2016_2025["rows"])},
        {"scenario": "Full History (1994–2025) cohort (>=5 obs, >=4 yrs)", **full_history_trends["counts"], "total_series": len(full_history_trends["rows"])},
    ]

    # District-by-district trend breakdown (2016-2025)
    dist_trend_counts: Dict[str, Counter] = defaultdict(Counter)
    dist_slopes: Dict[str, List[float]] = defaultdict(list)
    for t in base_2016_2025["rows"]:
        dist_trend_counts[t["district"]][t["trend_classification"]] += 1
        if t["meets_min_data_rule"] and t["ols_slope_m_per_yr"] is not None:
            dist_slopes[t["district"]].append(t["ols_slope_m_per_yr"])

    district_trend_summary = []
    for dist in sorted(state_by_dist.keys()):
        c = dist_trend_counts[dist]
        sl = dist_slopes[dist]
        district_trend_summary.append({
            "state": state_by_dist[dist],
            "district": dist,
            "total_series": sum(c.values()),
            "sufficient_series": sum(v for k, v in c.items() if k != "Insufficient observations"),
            "depth_increasing": c["Groundwater depth increasing"],
            "depth_decreasing": c["Groundwater depth decreasing"],
            "not_significant": c["No statistically significant trend"],
            "insufficient": c["Insufficient observations"],
            "median_ols_slope_m_yr": round(float(np.median(sl)), 4) if sl else None,
            "mean_ols_slope_m_yr": round(float(np.mean(sl)), 4) if sl else None,
        })

    return {
        "total_rows": len(rows),
        "dist_season_stats": dist_season_stats,
        "base_trends_2016_2025": base_2016_2025,
        "full_history_trends": full_history_trends,
        "district_trend_summary": district_trend_summary,
        "sensitivity_table": sensitivity_table,
    }


def analyze_rainfall_groundwater() -> Dict[str, Any]:
    """Integrate IMD 2021-2025 gridded rainfall, NASA POWER 2001-2020 climatology, SG NEA, and CGWB groundwater."""
    with open(IMD_JSON, encoding="utf-8") as f:
        imd = json.load(f)

    imd_annual = imd["annual_summary"]
    imd_by_hub_year = {(r["station_id"], int(r["year"])): r for r in imd_annual}

    with _ro_conn() as conn:
        cgwb_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT canonical_district, season, observation_year, depth_to_water_m_bgl, candidate_location_id "
                "FROM groundwater_observations_cgwb WHERE observation_year BETWEEN 2021 AND 2025"
            ).fetchall()
        ]
        nasa_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT station_id, station_name, country, parameter, value, unit, observation_period "
                "FROM environmental_observations_v4 WHERE source_system LIKE 'NASA POWER%'"
            ).fetchall()
        ]
        nea_rain = [
            dict(r)
            for r in conn.execute(
                "SELECT station_id, station_name, value, unit, observed_at "
                "FROM environmental_observations_v4 WHERE source_system LIKE 'Singapore NEA%' AND category = 'Rainfall'"
            ).fetchall()
        ]

    # Paired hub-year analysis: IMD annual & JJAS rainfall vs district median groundwater depth (August & Pre-monsoon)
    hub_meta = {}
    for r in imd_annual:
        hub_meta[r["station_id"]] = r["location_name"]

    gw_by_hub_season_yr: Dict[Tuple[str, str, int], List[float]] = defaultdict(list)
    for r in cgwb_rows:
        hub = DISTRICT_HUB_MAP.get(r["canonical_district"])
        if hub:
            gw_by_hub_season_yr[(hub, r["season"], r["observation_year"])].append(r["depth_to_water_m_bgl"])

    paired_rows = []
    hub_correlations = []
    for hub_id, hub_name in sorted(hub_meta.items()):
        jjas_vals, aug_meds = [], []
        prev_ann_vals, jan_meds = [], []
        for yr in range(2021, 2026):
            ir = imd_by_hub_year.get((hub_id, yr))
            if not ir:
                continue
            aug_list = gw_by_hub_season_yr[(hub_id, "August", yr)]
            pre_list = gw_by_hub_season_yr[(hub_id, "Pre-monsoon", yr)]
            jan_list = gw_by_hub_season_yr[(hub_id, "January", yr)]
            nov_list = gw_by_hub_season_yr[(hub_id, "November_Post-monsoon", yr)]
            aug_med = round(float(np.median(aug_list)), 3) if aug_list else None
            pre_med = round(float(np.median(pre_list)), 3) if pre_list else None
            jan_med = round(float(np.median(jan_list)), 3) if jan_list else None
            nov_med = round(float(np.median(nov_list)), 3) if nov_list else None
            paired_rows.append({
                "hub_id": hub_id,
                "hub_name": hub_name,
                "year": yr,
                "imd_annual_rain_mm": ir["annual_rainfall_mm"],
                "imd_sw_monsoon_jjas_mm": ir["sw_monsoon_jj_as_mm"],
                "grid_offset_km": ir["grid_offset_km"],
                "january_median_m_bgl": jan_med,
                "pre_monsoon_median_m_bgl": pre_med,
                "august_median_m_bgl": aug_med,
                "november_median_m_bgl": nov_med,
                "pre_minus_aug_recharge_m": round(pre_med - aug_med, 3) if (pre_med is not None and aug_med is not None) else None,
            })
            if aug_med is not None:
                jjas_vals.append(ir["sw_monsoon_jj_as_mm"])
                aug_meds.append(aug_med)
            ir_prev = imd_by_hub_year.get((hub_id, yr - 1))
            if ir_prev and jan_med is not None:
                prev_ann_vals.append(ir_prev["annual_rainfall_mm"])
                jan_meds.append(jan_med)

        r_jjas_aug, p_jjas_aug = _pearson_r_and_p(jjas_vals, aug_meds)
        r_prev_jan, p_prev_jan = _pearson_r_and_p(prev_ann_vals, jan_meds)
        hub_correlations.append({
            "hub_id": hub_id,
            "hub_name": hub_name,
            "n_aug_overlap": len(jjas_vals),
            "pearson_r_jjas_vs_aug_depth": round(float(r_jjas_aug), 4) if r_jjas_aug is not None and math.isfinite(r_jjas_aug) else None,
            "p_jjas_vs_aug": round(float(p_jjas_aug), 4) if p_jjas_aug is not None and math.isfinite(p_jjas_aug) else None,
            "n_prev_rain_vs_jan": len(prev_ann_vals),
            "pearson_r_prev_annual_vs_jan_depth": round(float(r_prev_jan), 4) if r_prev_jan is not None and math.isfinite(r_prev_jan) else None,
            "p_prev_vs_jan": round(float(p_prev_jan), 4) if p_prev_jan is not None and math.isfinite(p_prev_jan) else None,
            "limitation": "Tiny temporal overlap (n=3–4 yrs) and 0.25° gridded rainfall vs point wells; exploratory screening only.",
        })

    return {
        "imd_annual": imd_annual,
        "paired_rows": paired_rows,
        "hub_correlations": hub_correlations,
        "nasa_rows": nasa_rows,
        "nea_rain_count": len(nea_rain),
        "nea_nonzero_count": sum(1 for r in nea_rain if r["value"] and r["value"] > 0),
    }


def analyze_datacenter_assessment() -> Dict[str, Any]:
    """Assemble full 29-entity assessment, cross-country comparison, WRI stress, and 10 MW illustrative models."""
    with _ro_conn() as conn:
        entities = [dict(r) for r in conn.execute("SELECT * FROM entities ORDER BY country, record_id").fetchall()]
        wri_map = {
            r["record_id"]: dict(r)
            for r in conn.execute("SELECT * FROM wri_aqueduct_site_indicators").fetchall()
        }
        concerns = [dict(r) for r in conn.execute("SELECT * FROM community_concerns ORDER BY concern_id").fetchall()]
        sg_pub = [dict(r) for r in conn.execute("SELECT * FROM regional_water_context ORDER BY category, series_name, reporting_year").fetchall()]
        usgs_ts = [dict(r) for r in conn.execute("SELECT * FROM groundwater_timeseries ORDER BY well_id, observed_date").fetchall()]
        env_matches = [
            dict(r)
            for r in conn.execute(
                "SELECT m.*, e.source_system, e.parameter, e.value, e.unit, e.observed_at, e.observation_period, e.spatial_resolution, e.source_url "
                "FROM facility_environmental_matches m JOIN environmental_observations_v4 e ON m.observation_id = e.id "
                "ORDER BY m.record_id, m.category"
            ).fetchall()
        ]

    with open(CGWB_DIR / "cgwb_datacenter_spatial_matches.csv", encoding="utf-8") as f:
        cgwb_matches = list(csv.DictReader(f))

    # Reproducible 10 MW scenarios using frozen calculation_engine_v4.py
    illustrative_scenarios = []
    scenario_specs = [
        ("US Average / Reference (10 MW, LF=0.80, PUE=1.10, WUE_site=0.50, WCF=1.25, EF=0.38)", 10.0, 0.80, 1.10, 0.50, 1.25, 0.380),
        ("Singapore Tropical Reference (10 MW, LF=0.80, PUE=1.135, WUE_site=0.50, WCF=0.10, EF=0.402)", 10.0, 0.80, 1.135, 0.50, 0.10, 0.402),
        ("India Design-Target Reference (10 MW, LF=0.80, PUE=1.35, WUE_site=0.80, WCF=1.80, EF=0.675)", 10.0, 0.80, 1.35, 0.80, 1.80, 0.675),
        ("India High-Thermoelectric Sensitivity (10 MW, LF=0.80, PUE=1.35, WUE_site=0.80, WCF=4.40, EF=0.675)", 10.0, 0.80, 1.35, 0.80, 4.40, 0.675),
        ("Dry/Air-Cooled Low-WCF Scenario (10 MW, LF=0.80, PUE=1.25, WUE_site=0.05, WCF=0.02, EF=0.400)", 10.0, 0.80, 1.25, 0.05, 0.02, 0.400),
    ]
    for label, mw, lf, pue, wue_s, wcf, ef in scenario_specs:
        inp = ce.FacilityModelInputs(
            rated_it_power_mw=mw,
            load_factor=lf,
            pue=pue,
            wue_site_l_per_kwh=wue_s,
            grid_wcf_l_per_kwh=wcf,
            grid_ef_kg_co2_per_kwh=ef,
            hours_per_year=ce.HOURS_PER_YEAR_STANDARD,
        )
        res = ce.evaluate_facility(inp)
        illustrative_scenarios.append({"scenario_label": label, **res})

    return {
        "entities": entities,
        "wri_map": wri_map,
        "concerns": concerns,
        "sg_pub": sg_pub,
        "usgs_ts": usgs_ts,
        "env_matches": env_matches,
        "cgwb_matches": cgwb_matches,
        "illustrative_scenarios": illustrative_scenarios,
    }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    FIG_DIR.mkdir(parents=True, exist_ok=True)

    cgwb = analyze_cgwb_from_sqlite()
    rain = analyze_rainfall_groundwater()
    dc = analyze_datacenter_assessment()

    summary = {
        "cgwb_total_rows": cgwb["total_rows"],
        "cgwb_sensitivity": cgwb["sensitivity_table"],
        "cgwb_district_trends": cgwb["district_trend_summary"],
        "rainfall_correlations": rain["hub_correlations"],
        "entities_count": len(dc["entities"]),
        "wri_sites_count": len(dc["wri_map"]),
        "illustrative_scenarios": dc["illustrative_scenarios"],
    }
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
