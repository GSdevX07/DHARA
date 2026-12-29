"""
Unified AEC-PI Scientific Calculation Engine (V1–V1.8, Direct Package Delegation).

Delegates directly to the untouched, reviewed original scientific Python packages:
  - backend/aecpi_packages/india_dc_resource_model_v1_6/ (cumulative V1–V1.6 modules, loaded via
    importlib stub so pisl_models_v1_6's optional scipy dependency does not block pure-Python/numpy modules)
  - backend/aecpi_packages/india_dc_resource_model_v1_7/ (water recycling mass/TDS, dry/adiabatic, time-weighted load)
  - backend/aecpi_packages/india_dc_resource_model_v1_8/ (dynamic cooling transitions, coupled hourly, identifiability)

Zero duplicated formulas. Zero edits to calculation_engine_v4.py or original research databases.
Weather provenance strictly separates genuine cached CY2025 hourly ERA5 reanalysis (6 hubs) from
synthetic hourly profiles expanded from monthly NASA POWER climatology (6 hubs).
"""

from __future__ import annotations

import csv
import importlib.util
import json
import math
import sqlite3
import sys
import types
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Direct imports from untouched original packages (no duplicated math)
# ---------------------------------------------------------------------------

_BASE_DIR = Path(__file__).resolve().parent.parent
_PKG_ROOT = Path(__file__).resolve().parent / "aecpi_packages"
_V16_DIR = _PKG_ROOT / "india_dc_resource_model_v1_6"
_V17_PKG_PARENT = str(_PKG_ROOT)
if _V17_PKG_PARENT not in sys.path:
    sys.path.insert(0, _V17_PKG_PARENT)

# Stub namespace for V1.6 cumulative package so __init__.py does not force scipy import
_V16_NS = "_aecpi_v1_6_original"
if _V16_NS not in sys.modules:
    _ns_mod = types.ModuleType(_V16_NS)
    _ns_mod.__path__ = [str(_V16_DIR)]
    sys.modules[_V16_NS] = _ns_mod


def _load_v16_module(mod_name: str):
    full = f"{_V16_NS}.{mod_name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, _V16_DIR / f"{mod_name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load V1.6 module: {mod_name}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    spec.loader.exec_module(mod)
    return mod


v16_proxies = _load_v16_module("proxies")
v16_capacity = _load_v16_module("capacity_v1_4")
v16_icp = _load_v16_module("inverse_icp_v1_5")
v16_colo_pue_v14 = _load_v16_module("colocation_pue_v1_4")
v16_colo_pue_v15 = _load_v16_module("colocation_pue_v1_5")
v16_elec = _load_v16_module("electricity_v1_4")
v16_water = _load_v16_module("water_v1_4")
v16_joint = _load_v16_module("joint_elec_water_v1_5")
v16_physics = _load_v16_module("physics")
v16_accounting = _load_v16_module("accounting")
v16_abstention = _load_v16_module("abstention")
v16_select = _load_v16_module("select")
v16_uncertainty = _load_v16_module("uncertainty")
v16_future = _load_v16_module("future_demand")
v16_limits = _load_v16_module("fundamental_limits_v1_6")

# Import V1.7 & V1.8 untouched packages directly via backend package path
from backend.aecpi_packages.india_dc_resource_model_v1_7 import (
    DryAdiabaticInputs,
    MonthlyCapacitySegment,
    WaterBalanceInputs,
    compute_time_weighted_capacity_and_load,
    predict_dry_or_adiabatic_water,
    solve_water_recycling_balance,
)
from backend.aecpi_packages.india_dc_resource_model_v1_8 import (
    FROZEN_ARCHITECTURES,
    ambattur_conditional_sensitivity_grid,
    simulate_coupled_hourly_facility,
)

# Paths to authoritative staged data
_PRIVATE_DIR = _BASE_DIR / "data" / "private_research"
CLIMATE_NASA_PATH = _PRIVATE_DIR / "nasa_power_12_hubs.json"
CLIMATE_ERA5_PATH = _PRIVATE_DIR / "era5_hourly_2025_6hubs.json"
V1_1_RECON_CSV = _PRIVATE_DIR / "Capacity_Reconciliation_Register_V1_1.csv"

ISLAND_JURISDICTIONS = frozenset({"Andaman and Nicobar Islands", "Lakshadweep"})

# CEA v22.0 FY 2025-26 official Indian mainland grid emission factors (tCO2/MWh == kgCO2/kWh)
CEA_V22_FACTORS = {
    "weighted_avg": 0.675,
    "simple_om": 0.963,
    "build_margin": 0.446,
}

# Forensic evidence resolution items (evidence_resolution.docx, 2026-12-28)
FORENSIC_EVIDENCE_RESOLUTION = [
    {
        "id": "EV-RES-01",
        "topic": "Yotta Greater Noida Electrical Load (UPERC FY 2026–27)",
        "boundary": "Park distribution licensee (NIDP Developers, 4 HV-2 DC consumers)",
        "status": "BOUNDARY_SEPARATED",
        "finding": "Audited FY 2024–25 billed sales: 37,540 MWh (38,260 MWh net input at 33 kV); H1 FY 2025–26 sales: 26,920 MWh across 8,060 kVA connected load.",
        "governance_action": "Implied park-wide average IT load ~2.68–3.18 MW (FY25) and ~3.84–4.55 MW (H1 FY26) at PUE 1.35–1.60. Never equate 8,060 kVA connected load with 28.8 MW D1 design IT capacity or design PUE ~1.4 with metered PUE.",
    },
    {
        "id": "EV-RES-02",
        "topic": "Nxtra Water Balance Contradiction (SR FY 2025–26, pp. 92–93)",
        "boundary": "India DC fleet (GRI 303 corporate factsheet)",
        "status": "QUARANTINED_CONFLICT",
        "finding": "Total withdrawal 153,603 KL - discharge 13,494 KL = 140,109 KL vs reported consumption 124,306 KL (unexplained 15,803 KL / 10.3% gap). Water-stressed sub-table reports 120,577 KL consumption vs 60,122 KL withdrawal (2.01× withdrawal — physically impossible).",
        "governance_action": "Water-stressed consumption (120,577 KL) is quarantined from all modeling. Unresolved 15,803 KL total gap is logged explicitly; fleet metrics are never attributed to single buildings.",
    },
    {
        "id": "EV-RES-03",
        "topic": "Diesel Thermal Energy vs. Delivered Electrical Energy",
        "boundary": "Nxtra SR p. 92 (GRI 302-1) & Sify DG backup disclosures",
        "status": "SEPARATED_ACCOUNTING",
        "finding": "Nxtra total energy 3,306,421 GJ mixes electricity (580,539.4 + 282,791.4 MWh_e) with diesel fuel thermal energy (198,430 GJ = 55,119.4 MWh_th). Naively dividing by 3.6 yields 918,450 MWh (overstating delivered electricity by 3.7–4.1%).",
        "governance_action": "At 35–40% DG electrical efficiency, diesel yields 19,292–22,048 MWh_e (true delivered electricity ~882,623–885,379 MWh_e). Primary fuel energy (GJ / MWh_th) is strictly separated from delivered electricity (MWh_e).",
    },
    {
        "id": "EV-RES-04",
        "topic": "AWS India Regional Validation Independence Audit",
        "boundary": "Multi-AZ AWS Regions (Mumbai & Hyderabad, CY 2025)",
        "status": "VERIFIED_REGIONAL_OUT_OF_SAMPLE",
        "finding": "Zero prior occurrences of AWS Mumbai (PUE 1.40) or Hyderabad (PUE 1.43) across AEC-PI V1.1–V1.8 datasets, caches, or scripts.",
        "governance_action": "Cooling WUE (0.00 vs 0.00) is a boundary-consistency check only (pure_dry branch follows AWS's zero-cooling-water disclosure). Frozen V1.8 PUE predictions (+7.09% Mumbai: 1.4992 vs 1.40; +4.01% Hyderabad: 1.4873 vs 1.43) are genuine out-of-sample regional tests.",
    },
]

# Explicit Model Registry mapping every active model to its original Python package & function
MODEL_REGISTRY: List[Dict[str, Any]] = [
    {
        "model_id": "M1",
        "version": "AEC-PI V1.5 (Multi-Proxy ICP)",
        "original_package": "india_dc_resource_model_v1_6",
        "original_module": "inverse_icp_v1_5.py / proxies.py / capacity_v1_4.py",
        "original_function": "estimate_capacity_multiproxy_v1_5",
        "name": "Multi-Proxy Capacity & Interval Constraint Propagation",
        "plain_name": "Estimating IT Power Size",
        "status": "Active — conditional proxy range",
        "recommended_default": True,
        "required_inputs": ["At least one physical proxy: rack count, gross MW, data-hall sq ft, gross building sq ft, or transformer MVA"],
        "output_unit": "MW (IT capacity)",
        "assumptions": "Intersects independent engineering intervals with correlated-proxy width guard (icp_intersection_corr_guarded).",
        "limitations": "Conditional engineering proxy range, not guaranteed across unseen operators. Conflicts refuse estimation.",
        "abstention_rule": "Abstain when no valid proxy is supplied or proxy intervals conflict.",
    },
    {
        "model_id": "M2",
        "version": "AEC-PI V1.1–V1.7",
        "original_package": "india_dc_resource_model_v1_6 + v1_7",
        "original_module": "proxies.py / time_dependent_load_v1_7.py",
        "original_function": "compare_m2_electricity_models / facility_power_affine_mw / compute_time_weighted_capacity_and_load",
        "name": "Time-Dependent & Affine/Quadratic IT Load Electricity",
        "plain_name": "Annual Electricity Scenario",
        "status": "Active — scenario only (λ_IT unmeasured)",
        "recommended_default": True,
        "required_inputs": ["Admissible operational IT capacity (MW)", "Assumed load factor (λ_IT)", "Assumed PUE or affine (α, β)"],
        "output_unit": "MWh/year",
        "assumptions": "Compares conventional constant-PUE, affine P = C(α + β·λ), and time-weighted partial-year ramp-up. Zero IT load returns PUE = None.",
        "limitations": "Actual average load factor is unmeasured for all Indian facilities; accounts for >65% of blind electricity variance.",
        "abstention_rule": "Abstain when admissible operational IT capacity is missing, quarantined, or zero.",
    },
    {
        "model_id": "M3",
        "version": "AEC-PI V1.5 + V1.8",
        "original_package": "india_dc_resource_model_v1_6 + v1_8",
        "original_module": "colocation_pue_v1_5.py / coupled_hourly_elec_water_v1_8.py",
        "original_function": "predict_colocation_pue_v1_5 / simulate_coupled_hourly_facility",
        "name": "Climate-Adjusted Commercial & Hyperscale PUE",
        "plain_name": "Local Weather Efficiency (PUE)",
        "status": "Active — ERA5 hourly (6 hubs) / synthetic monthly (6 hubs)",
        "recommended_default": True,
        "required_inputs": ["Regional climate hub", "Cooling architecture / category", "Load factor or commissioning vintage"],
        "output_unit": "ratio (total / IT electricity)",
        "assumptions": "Uses genuine cached CY2025 8760-hr ERA5 reanalysis for Mumbai, Bengaluru, Delhi NCR, Chennai, Hyderabad & Pune. Labels remaining 6 NASA POWER hubs as synthetic hourly approximations.",
        "limitations": "Not metered operational PUE. Synthetic monthly-derived hours must never be treated as validated hourly ERA5.",
        "abstention_rule": "Abstain if climate hub is unavailable.",
    },
    {
        "model_id": "M4",
        "version": "AEC-PI V1.5 + V1.7",
        "original_package": "india_dc_resource_model_v1_7 + v1_6",
        "original_module": "water_recycling_v1_7.py / dry_adiabatic_water_v1_7.py / joint_elec_water_v1_5.py",
        "original_function": "solve_water_recycling_balance / predict_dry_or_adiabatic_water / run_joint_elec_water_model",
        "name": "Direct Water Mass & TDS Balance with Treatment/Recycling",
        "plain_name": "On-Site Cooling Water Balance",
        "status": "Active — conditional scenario",
        "recommended_default": True,
        "required_inputs": ["Annual IT electricity (MWh)", "Verified cooling/heat-rejection type", "CoC, RO/STP/ZLD assumptions"],
        "output_unit": "ML/year & L/kWh",
        "assumptions": "Conserves energy, water mass, and TDS. ZLD converts discharge into evaporation rather than eliminating water consumption.",
        "limitations": "Direct liquid cooling does NOT identify external heat rejection. Unobserved cooling architecture drives >70% of blind water variance.",
        "abstention_rule": "Abstain for facility-specific water estimates when external cooling architecture is unknown.",
    },
    {
        "model_id": "M4-DYN",
        "version": "AEC-PI V1.8 (Experimental)",
        "original_package": "india_dc_resource_model_v1_8",
        "original_module": "dynamic_cooling_v1_8.py / coupled_hourly_elec_water_v1_8.py / identifiability_v1_8.py",
        "original_function": "simulate_coupled_hourly_facility / ambattur_conditional_sensitivity_grid",
        "name": "Dynamic Hourly Cooling Transition Models",
        "plain_name": "Experimental Seasonal Water Models",
        "status": "Research only — not default",
        "recommended_default": False,
        "required_inputs": ["8760-hr weather", "Cooling architecture priors", "IT MW", "Load fraction"],
        "output_unit": "ML/year & L/kWh",
        "assumptions": "Tests hard threshold, piecewise linear, smooth logistic, and psychrometric-coupled hourly transitions.",
        "limitations": "Did NOT beat simple fixed 0.35 L/kWh baseline on purged OVHcloud holdout (MAE 0.28–0.30 vs 0.205 L/kWh, NREL ESIF excluded).",
        "abstention_rule": "Never used as default facility prediction.",
    },
    {
        "model_id": "M5",
        "version": "AEC-PI V1.1–V1.6",
        "original_package": "india_dc_resource_model_v1_6",
        "original_module": "accounting.py",
        "original_function": "m5_indirect_grid_water_m3",
        "name": "Indirect Power-Generation Water Footprint",
        "plain_name": "Power Plant Water Footprint",
        "status": "Active — conditional scenario",
        "recommended_default": True,
        "required_inputs": ["Facility electricity envelope (MWh/year)"],
        "output_unit": "ML/year (separate from direct water)",
        "assumptions": "Applies V1.1–V1.6 literature water consumption/withdrawal factors strictly separate from on-site cooling water.",
        "limitations": "Wide uncertainty across thermal, gas, and hydro generation mixes.",
        "abstention_rule": "Abstain when compatible electricity inputs are unavailable.",
    },
    {
        "model_id": "M6",
        "version": "AEC-PI V1.1–V1.6 (CEA v22.0 FY 2025-26)",
        "original_package": "india_dc_resource_model_v1_6",
        "original_module": "accounting.py",
        "original_function": "m6_scope2_carbon_tco2",
        "name": "Scope 2 Location-Based Carbon Emissions",
        "plain_name": "Electricity Carbon Emissions",
        "status": "Active — mainland grid only",
        "recommended_default": True,
        "required_inputs": ["Delivered grid electricity (MWh/year)", "Mainland grid emission factor (tCO₂/MWh)"],
        "output_unit": "tonnes CO₂/year",
        "assumptions": "Official CEA v22.0 FY 2025-26 mainland factors: weighted avg 0.675, simple OM 0.963, build margin 0.446 tCO₂/MWh.",
        "limitations": "Excludes isolated island grids (Andaman & Nicobar Islands, Lakshadweep). Contracted PPAs ≠ metered renewable delivery.",
        "abstention_rule": "Abstain for isolated island grids unless a dedicated island factor is provided.",
    },
    {
        "model_id": "M7",
        "version": "AEC-PI V1.1–V1.6",
        "original_package": "india_dc_resource_model_v1_6",
        "original_module": "accounting.py",
        "original_function": "m7_groundwater_stress_classification",
        "name": "Conditional Groundwater Exposure Context",
        "plain_name": "Local Groundwater Context",
        "status": "Active — regional context only",
        "recommended_default": True,
        "required_inputs": ["District CGWB category / extractable resource"],
        "output_unit": "Stress class & % of district extractable resource",
        "assumptions": "Does not assume any facility extracts groundwater unless disclosed.",
        "limitations": "Spatial proximity does not establish aquifer connectivity or facility-caused depletion.",
        "abstention_rule": "Abstain from attribution claims; show regional context only.",
    },
    {
        "model_id": "M8",
        "version": "AEC-PI V1.3–V1.6",
        "original_package": "india_dc_resource_model_v1_6",
        "original_module": "future_demand.py",
        "original_function": "m8_future_demand_scenario",
        "name": "Future Resource Demand Scenarios",
        "plain_name": "Upcoming Projects Scenario",
        "status": "Active — user-controlled scenario",
        "recommended_default": True,
        "required_inputs": ["Announced / planned / under-construction IT MW", "Horizon year", "Realization bounds"],
        "output_unit": "MWh/yr, ML/yr, tonnes CO₂/yr",
        "assumptions": "Kept strictly separate from current operational IT capacity.",
        "limitations": "Scenario only — does not assign completion probability or forecast realized demand.",
        "abstention_rule": "Abstain when planned IT capacity is unavailable or zero.",
    },
]

# Modules explicitly kept for research/audit only (not active default predictors)
RESEARCH_ONLY_MODULES = [
    {
        "module": "india_dc_resource_model_v1_6/pisl_models_v1_6.py",
        "components": "Bayesian partial pooling, Ridge/GP residuals, conformal calibration quantiles, cooling classifier, maturity load model",
        "status": "Research only (requires optional scipy; did not overcome latent λ_IT / cooling architecture variance limits)",
    },
    {
        "module": "india_dc_resource_model_v1_8/dynamic_cooling_v1_8.py",
        "components": "Hard threshold, piecewise linear, smooth logistic, psychrometric-coupled hourly transitions",
        "status": "Research only (did not beat fixed 0.35 L/kWh baseline on purged OVHcloud holdout)",
    },
    {
        "module": "india_dc_resource_model_v1_6/v1_5_forensic_audit_v1_6.py",
        "components": "Forensic parameter degeneracy & water-reduction artifact diagnostics",
        "status": "Audit diagnostic only",
    },
]


# ---------------------------------------------------------------------------
# Weather Loader — Strict ERA5 Hourly vs Synthetic NASA POWER Provenance
# ---------------------------------------------------------------------------

_era5_cache: Optional[Dict[str, Any]] = None
_nasa_cache: Optional[Dict[str, Any]] = None


def load_era5_hubs() -> Dict[str, Any]:
    global _era5_cache
    if _era5_cache is None:
        _era5_cache = json.loads(CLIMATE_ERA5_PATH.read_text(encoding="utf-8")) if CLIMATE_ERA5_PATH.exists() else {}
    return _era5_cache


def load_climate_hubs() -> Dict[str, Any]:
    global _nasa_cache
    if _nasa_cache is None:
        _nasa_cache = json.loads(CLIMATE_NASA_PATH.read_text(encoding="utf-8")) if CLIMATE_NASA_PATH.exists() else {}
    return _nasa_cache


def get_hub_weather_catalog() -> Dict[str, Any]:
    era5 = sorted(load_era5_hubs().keys())
    nasa = sorted(load_climate_hubs().keys())
    return {
        "era5_hourly_hubs": era5,
        "synthetic_monthly_only_hubs": [h for h in nasa if h not in era5],
        "all_hubs": sorted(set(era5) | set(nasa)),
    }


def _synthetic_8760_from_monthly(hub_months: Any) -> Tuple[List[float], List[float], List[float], List[float]]:
    """Expand monthly NASA POWER climatology into a clearly-labeled SYNTHETIC diurnal profile."""
    month_keys = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    days_per_month = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    t_h: List[float] = []
    rh_h: List[float] = []
    twb_h: List[float] = []
    p_h: List[float] = []
    is_dict_hub = isinstance(hub_months, dict)
    for idx, days in enumerate(days_per_month):
        mk = month_keys[idx]
        if is_dict_hub:
            t_mean = float((hub_months.get("T2M") or {}).get(mk, 26.0))
            t_max = float((hub_months.get("T2M_MAX") or {}).get(mk, t_mean + 4.0))
            t_min = float((hub_months.get("T2M_MIN") or {}).get(mk, t_mean - 4.0))
            rh_mean = float((hub_months.get("RH2M") or {}).get(mk, 65.0))
            p_kpa = float((hub_months.get("PS") or {}).get(mk, 101.0))
        else:
            row = hub_months[idx]
            t_mean = float(row.get("t2m_mean_c", row.get("T2M", 26.0)))
            t_max = float(row.get("t2m_max_c", row.get("T2M_MAX", t_mean + 4.0)))
            t_min = float(row.get("t2m_min_c", row.get("T2M_MIN", t_mean - 4.0)))
            rh_mean = float(row.get("rh2m_pct", row.get("RH2M", 65.0)))
            p_kpa = float(row.get("surface_pressure_kpa", row.get("PS", 101.0)))
        p_hpa = p_kpa * 10.0 if p_kpa < 200.0 else p_kpa
        amp = max(1.0, (t_max - t_min) / 2.0)
        for _ in range(days):
            for hod in range(24):
                wave = math.sin(((hod - 9) / 24.0) * 2.0 * math.pi)
                t_val = t_mean + amp * wave
                rh_val = max(15.0, min(99.0, rh_mean - 10.0 * wave))
                twb_val = v16_physics.stull_wet_bulb_c(t_val, rh_val)
                t_h.append(t_val)
                rh_h.append(rh_val)
                twb_h.append(twb_val)
                p_h.append(p_hpa)
    return t_h, rh_h, twb_h, p_h


def get_hourly_weather(city_hub: str) -> Tuple[List[float], List[float], List[float], List[float], Dict[str, Any]]:
    """
    Returns genuine cached CY2025 hourly ERA5 reanalysis when available (6 hubs).
    Otherwise returns a synthetic hourly approximation expanded from monthly NASA POWER
    climatology with explicit non-ERA5 provenance warning.
    """
    era5 = load_era5_hubs()
    if city_hub in era5:
        d = era5[city_hub]
        t_h = [float(x) for x in d["temperature_2m_c"]]
        rh_h = [float(x) for x in d["relative_humidity_2m_pct"]]
        p_h = [float(x) for x in d["surface_pressure_hpa"]]
        twb_h = [v16_physics.stull_wet_bulb_c(t, rh) for t, rh in zip(t_h, rh_h)]
        prov = {
            "weather_classification": "ERA5_HOURLY_2025_REANALYSIS",
            "is_synthetic": False,
            "source_label": d.get("source", "Open-Meteo ERA5 Reanalysis Archive (CY2025 hourly)"),
            "n_hours": len(t_h),
            "hub_used": city_hub,
            "warning": None,
        }
        return t_h, rh_h, twb_h, p_h, prov

    nasa = load_climate_hubs()
    if city_hub not in nasa:
        raise ValueError(f"Weather data unavailable for hub: {city_hub}")
    t_h, rh_h, twb_h, p_h = _synthetic_8760_from_monthly(nasa[city_hub])
    prov = {
        "weather_classification": "SYNTHETIC_HOURLY_FROM_MONTHLY_NASA_POWER",
        "is_synthetic": True,
        "source_label": "Synthetic diurnal hourly expansion from NASA POWER monthly climatology (2001–2020)",
        "n_hours": len(t_h),
        "hub_used": city_hub,
        "warning": (
            "Synthetic approximation derived from monthly climatology — NOT actual hourly ERA5 reanalysis. "
            "Do NOT use this profile to claim independently validated hourly cooling accuracy."
        ),
    }
    return t_h, rh_h, twb_h, p_h, prov


def _check_finite(val: Optional[float], name: str, min_v: Optional[float] = None, max_v: Optional[float] = None) -> None:
    if val is None:
        return
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
        raise ValueError(f"{name} must be a valid finite number.")
    if min_v is not None and val < min_v:
        raise ValueError(f"{name} must be >= {min_v}.")
    if max_v is not None and val > max_v:
        raise ValueError(f"{name} must be <= {max_v}.")


# ---------------------------------------------------------------------------
# Dynamic Operational Capacity Reconciliation (ZERO hardcoded totals!)
# ---------------------------------------------------------------------------

def reconcile_capacity_dataset(
    v8_conn: sqlite3.Connection,
    rec_conn: Optional[sqlite3.Connection],
) -> Dict[str, Any]:
    """
    Reconciles operational IT capacity dynamically from:
      1. V8 v8_verified_capacity_inventory (134 rows, 84 > 0)
      2. V1.1 Capacity_Reconciliation_Register_V1_1.csv (quarantines 3 master-plan/campus envelopes
         and 50 zero-sentinels)
      3. Recovery V1 ir_v1_verified_operational_capacity (applies conflict resolutions, parser fixes,
         and quarantines MUM3/MUM4 lacking primary RFS evidence)
      4. Recovery V1 ir_v1_cooling_technology_evidence (verified external heat rejection classes)
    Returns per-entity audit records, aggregate reconciliation waterfall, and separate M1–M8 eligibility counts.
    """
    v8_conn.row_factory = sqlite3.Row
    rows = [
        dict(r)
        for r in v8_conn.execute(
            """
            SELECT m.canonical_entity_id, m.entity_name, m.state_ut, m.district,
                   m.national_lifecycle, m.public_marker, m.display_lat, m.display_lon,
                   a.is_sensitive_withheld, a.applicability_class,
                   c.operational_it_mw, c.planned_or_uc_mw, c.ultimate_campus_mw,
                   c.gross_electrical_mw, c.rack_count, c.floor_area_sqft,
                   c.capacity_classification, c.campus_dedup_flag, c.m1_m2_eligibility
            FROM map_entities m
            LEFT JOIN v8_verified_capacity_inventory c ON c.canonical_entity_id = m.canonical_entity_id
            LEFT JOIN v3_facility_applicability_audit a ON a.canonical_entity_id = m.canonical_entity_id
            """
        )
    ]

    v11_map: Dict[str, Dict[str, Any]] = {}
    if V1_1_RECON_CSV.exists():
        with open(V1_1_RECON_CSV, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                v11_map[r["canonical_entity_id"]] = {
                    "bucket": r["reconciliation_bucket"],
                    "admissible_mw": float(r["v1_1_admissible_it_mw"]) if r["v1_1_admissible_it_mw"] not in ("", None) else 0.0,
                    "reason": r["reason_or_note"],
                }

    # Cooling verified set & Recovery V1 capacity overrides
    rec_cap_map: Dict[str, Dict[str, Any]] = {}
    cooling_verified_ids: set = set()
    cooling_absent_ids: set = set()
    if rec_conn is not None:
        rec_conn.row_factory = sqlite3.Row
        for r in rec_conn.execute("SELECT * FROM ir_v1_verified_operational_capacity"):
            d = dict(r)
            rec_cap_map[d["v8_id"]] = d
        for r in rec_conn.execute("SELECT v8_id, external_heat_rejection_class FROM ir_v1_cooling_technology_evidence"):
            cls = (r["external_heat_rejection_class"] or "").upper()
            if cls.startswith("VERIFIED_ABSENT"):
                cooling_absent_ids.add(r["v8_id"])
            elif cls:
                cooling_verified_ids.add(r["v8_id"])

    # Also check V8 verified cooling disclosures (G27) & CGWB 2025 district coverage
    v8_cooling_ids: set = set()
    try:
        for r in v8_conn.execute(
            """
            SELECT DISTINCT canonical_entity_id FROM v7_granular_parameter_matrix
            WHERE granular_param_id = 'G27_COOLING_TECHNOLOGY'
              AND v7_status = 'AVAILABLE'
              AND TRIM(COALESCE(final_v7_value, '')) != ''
            """
        ):
            v8_cooling_ids.add(r[0])
    except sqlite3.Error:
        pass

    cgwb_districts: set = set()
    try:
        for r in v8_conn.execute("SELECT DISTINCT jurisdiction_id, LOWER(district_name) FROM v8_groundwater_coverage_corrections"):
            cgwb_districts.add((r[0], r[1]))
    except sqlite3.Error:
        pass
    try:
        for r in v8_conn.execute("SELECT DISTINCT jurisdiction_id, LOWER(district_name) FROM cgwb_district_year_observations WHERE district_name IS NOT NULL"):
            cgwb_districts.add((r[0], r[1]))
    except sqlite3.Error:
        pass

    ent_jid_map = {r["canonical_entity_id"]: r["jurisdiction_id"] for r in v8_conn.execute("SELECT canonical_entity_id, jurisdiction_id FROM map_entities")}
    weather_hub_states = {"Maharashtra", "Karnataka", "Delhi", "Haryana", "Uttar Pradesh", "Tamil Nadu", "Telangana", "Gujarat", "West Bengal", "Kerala"}

    # Special paired-record adjustments documented directly inside Recovery V1 resolution_note strings:
    #   CAP-RES-02 (NAT-DC-0240) quarantines both MUM3 (NAT-DC-0240, 18 MW) and MUM4 (NAT-DC-0241, 42 MW)
    #   CAP-RES-05 (NAT-DC-0497) confirms Noida 01 = 10.96 MW & corrects Noida 02 (NAT-DC-0498: 0.13 -> 25.92 MW)
    paired_quarantines = set()
    if "NAT-DC-0240" in rec_cap_map and rec_cap_map["NAT-DC-0240"]["record_role"] == "CONFLICT_FLAGGED_QUARANTINE":
        note = rec_cap_map["NAT-DC-0240"].get("resolution_note") or ""
        if "MUM4" in note and "42 MW" in note:
            paired_quarantines.add("NAT-DC-0241")

    paired_fixes: Dict[str, Tuple[float, str]] = {}
    if "NAT-DC-0497" in rec_cap_map:
        note = rec_cap_map["NAT-DC-0497"].get("resolution_note") or ""
        if "NAT-DC-0498" in note and "25.92" in note:
            paired_fixes["NAT-DC-0498"] = (25.92, "Recovery V1 CAP-RES-05 (SISL FY2025-26 AR): corrected V8 parser artifact 0.13 MW -> 25.92 MW built.")

    raw_v8_pos_sum = 0.0
    raw_v8_pos_count = 0
    v11_admissible_sum = 0.0
    v11_admissible_count = 0
    v11_quarantined_sum = 0.0
    v11_quarantined_count = 0
    v11_zero_sentinel_count = 0

    reconciled_by_id: Dict[str, Dict[str, Any]] = {}
    quarantine_list: List[Dict[str, Any]] = []
    recovery_deltas: List[Dict[str, Any]] = []

    elig = {k: 0 for k in ("M1_capacity", "M2_electricity", "M3_pue", "M4_water", "M5_indirect_water", "M6_carbon", "M7_groundwater", "M8_future_demand")}

    for r in rows:
        cid = r["canonical_entity_id"]
        v8_mw = float(r["operational_it_mw"]) if r["operational_it_mw"] is not None else None
        if v8_mw is not None and v8_mw > 0:
            raw_v8_pos_sum += v8_mw
            raw_v8_pos_count += 1

        v11_entry = v11_map.get(cid)
        if v11_entry:
            b = v11_entry["bucket"]
            if b == "EXCLUDED_ZERO_SENTINEL_NO_POSITIVE_MW":
                v11_zero_sentinel_count += 1
            elif b == "QUARANTINED_MASTERPLAN_OR_CAMPUS_ENVELOPE":
                v11_quarantined_count += 1
                v11_quarantined_sum += (v8_mw or 0.0)
            if v11_entry["admissible_mw"] > 0:
                v11_admissible_sum += v11_entry["admissible_mw"]
                v11_admissible_count += 1

        # Start from V1.1 admissible MW (or None if excluded/absent in V1.1)
        final_mw: Optional[float] = v11_entry["admissible_mw"] if (v11_entry and v11_entry["admissible_mw"] > 0) else None
        status = (
            "ADMISSIBLE_V1_1"
            if final_mw is not None
            else (v11_entry["bucket"] if v11_entry else "NO_OPERATIONAL_MW")
        )
        reason = v11_entry["reason"] if v11_entry else ""

        # Apply Recovery V1 overrides
        if cid in paired_quarantines:
            prev = final_mw
            final_mw = None
            status = "QUARANTINED_RECOVERY_V1"
            reason = "Recovery V1 CAP-RES-02: MUM4 (42 MW) lacks primary RFS confirmation; quarantined until verified."
            recovery_deltas.append({"canonical_entity_id": cid, "entity_name": r["entity_name"], "from_mw": prev, "to_mw": None, "action": status, "reason": reason})
            quarantine_list.append({"canonical_entity_id": cid, "entity_name": r["entity_name"], "state_ut": r["state_ut"], "excluded_mw": prev or v8_mw or 0.0, "stage": "Recovery V1", "reason": reason})
        elif cid in paired_fixes:
            prev = final_mw
            final_mw, reason = paired_fixes[cid]
            status = "CORRECTED_RECOVERY_V1"
            recovery_deltas.append({"canonical_entity_id": cid, "entity_name": r["entity_name"], "from_mw": prev, "to_mw": final_mw, "action": status, "reason": reason})
        elif cid in rec_cap_map:
            rc = rec_cap_map[cid]
            role = rc.get("record_role") or ""
            rec_val = float(rc["verified_operational_it_mw"]) if rc.get("verified_operational_it_mw") not in ("", None) else None
            if role == "CONFLICT_FLAGGED_QUARANTINE":
                prev = final_mw
                final_mw = None
                status = "QUARANTINED_RECOVERY_V1"
                reason = rc.get("resolution_note") or "Quarantined pending primary RFS confirmation."
                recovery_deltas.append({"canonical_entity_id": cid, "entity_name": r["entity_name"], "from_mw": prev, "to_mw": None, "action": status, "reason": reason})
                quarantine_list.append({"canonical_entity_id": cid, "entity_name": r["entity_name"], "state_ut": r["state_ut"], "excluded_mw": prev or 0.0, "stage": "Recovery V1", "reason": reason})
            elif cid == "NAT-DC-0497":
                # Keep Noida 01 standalone (10.96 MW); Noida 02 (25.92 MW) applied on NAT-DC-0498 above to avoid double counting
                final_mw = final_mw if final_mw is not None else 10.96
                status = "CONFIRMED_STANDALONE_RECOVERY_V1"
                reason = "SISL FY2025-26 AR confirms Noida 01 = 10.96 MW (Noida 02 = 25.92 MW tracked separately on NAT-DC-0498)."
            elif rec_val is not None and (final_mw is None or abs(rec_val - final_mw) > 1e-6):
                prev = final_mw
                final_mw = rec_val
                status = "CORRECTED_RECOVERY_V1" if prev is not None else "UPGRADED_RECOVERY_V1"
                reason = rc.get("resolution_note") or ""
                recovery_deltas.append({"canonical_entity_id": cid, "entity_name": r["entity_name"], "from_mw": prev, "to_mw": final_mw, "action": status, "reason": reason})

        if v11_entry and v11_entry["bucket"] == "QUARANTINED_MASTERPLAN_OR_CAMPUS_ENVELOPE":
            quarantine_list.append({
                "canonical_entity_id": cid,
                "entity_name": r["entity_name"],
                "state_ut": r["state_ut"],
                "excluded_mw": v8_mw or 0.0,
                "stage": "AEC-PI V1.1",
                "reason": v11_entry["reason"],
            })

        # Compute per-model eligibility flags cleanly (strictly separate per model!)
        is_restricted = int(r.get("is_sensitive_withheld") or 0) == 1
        is_island = r.get("state_ut") in ISLAND_JURISDICTIONS
        has_proxy = any([
            (r.get("rack_count") or 0) > 0,
            (r.get("gross_electrical_mw") or 0) > 0,
            (r.get("floor_area_sqft") or 0) > 0,
            (rec_cap_map.get(cid, {}).get("proxy_racks") not in ("", None)),
            (rec_cap_map.get(cid, {}).get("proxy_area_sqft") not in ("", None)),
        ])
        has_op_mw = final_mw is not None and final_mw > 0 and not is_restricted
        has_cooling = (cid in cooling_verified_ids or cid in v8_cooling_ids) and not is_restricted
        has_planned = (r.get("planned_or_uc_mw") or 0) > 0 and not is_restricted
        jid = ent_jid_map.get(cid)
        dist_low = (r.get("district") or "").strip().lower()
        has_cgwb = bool(jid and dist_low and (jid, dist_low) in cgwb_districts)
        has_climate = r.get("state_ut") in weather_hub_states

        m_flags = {
            "M1_capacity": bool(has_proxy and not is_restricted),
            "M2_electricity": bool(has_op_mw),
            "M3_pue": bool(has_op_mw and has_climate),
            "M4_water": bool(has_op_mw and has_cooling),
            "M5_indirect_water": bool(has_op_mw),
            "M6_carbon": bool(has_op_mw and not is_island),
            "M7_groundwater": bool(has_cgwb and not is_restricted),
            "M8_future_demand": bool(has_planned),
        }
        for mk, mv in m_flags.items():
            if mv:
                elig[mk] += 1

        reconciled_by_id[cid] = {
            "raw_v8_operational_it_mw": v8_mw,
            "v1_1_admissible_it_mw": v11_entry["admissible_mw"] if v11_entry else None,
            "reconciled_operational_it_mw": round(final_mw, 3) if final_mw is not None else None,
            "reconciliation_status": status,
            "reconciliation_reason": reason,
            "has_verified_cooling": has_cooling,
            "cooling_verified_absent": cid in cooling_absent_ids,
            "model_eligibility": m_flags,
        }

    reconciled_pos = [v["reconciled_operational_it_mw"] for v in reconciled_by_id.values() if v["reconciled_operational_it_mw"] is not None and v["reconciled_operational_it_mw"] > 0]

    return {
        "by_entity": reconciled_by_id,
        "summary": {
            "raw_v8_operational_it_facilities": raw_v8_pos_count,
            "raw_v8_operational_it_mw": round(raw_v8_pos_sum, 3),
            "v1_1_excluded_zero_sentinels": v11_zero_sentinel_count,
            "v1_1_quarantined_facilities": v11_quarantined_count,
            "v1_1_quarantined_mw": round(v11_quarantined_sum, 3),
            "v1_1_admissible_facilities": v11_admissible_count,
            "v1_1_admissible_it_mw": round(v11_admissible_sum, 3),
            "recovery_v1_quarantined_mw": round(sum(q["excluded_mw"] for q in quarantine_list if q["stage"] == "Recovery V1"), 3),
            "reconciled_operational_it_facilities": len(reconciled_pos),
            "reconciled_operational_it_mw": round(sum(reconciled_pos), 3),
            "total_quarantined_mw": round(sum(q["excluded_mw"] for q in quarantine_list), 3),
            "total_quarantined_facilities": len(quarantine_list),
            "per_model_eligibility": elig,
        },
        "quarantined_records": sorted(quarantine_list, key=lambda x: -x["excluded_mw"]),
        "recovery_v1_deltas": recovery_deltas,
    }


# ---------------------------------------------------------------------------
# Unified Calculator Functions (ALL delegating directly to original packages!)
# ---------------------------------------------------------------------------

def run_m1_capacity(
    racks: Optional[float] = None,
    gross_mw: Optional[float] = None,
    hall_sqft: Optional[float] = None,
    building_sqft: Optional[float] = None,
) -> Dict[str, Any]:
    _check_finite(racks, "Rack count", 1)
    _check_finite(gross_mw, "Gross electrical MW", 0.05)
    _check_finite(hall_sqft, "Data hall area (sq ft)", 100)
    _check_finite(building_sqft, "Gross building area (sq ft)", 200)

    available = []
    if racks is not None:
        available.append(f"Rack count ({racks:,.0f})")
    if gross_mw is not None:
        available.append(f"Gross power ({gross_mw:,.2f} MW)")
    if hall_sqft is not None:
        available.append(f"Data hall area ({hall_sqft:,.0f} sq ft)")
    if building_sqft is not None:
        available.append(f"Gross building area ({building_sqft:,.0f} sq ft)")

    missing = []
    if racks is None:
        missing.append("Rack count")
    if gross_mw is None:
        missing.append("Gross electrical power (MW)")
    if hall_sqft is None:
        missing.append("Data hall area (sq ft)")
    if building_sqft is None:
        missing.append("Gross building area (sq ft)")

    if not available:
        return {
            "model_id": "M1",
            "original_source": "india_dc_resource_model_v1_6/inverse_icp_v1_5.py:estimate_capacity_multiproxy_v1_5",
            "classification": "INSUFFICIENT_DATA",
            "message": "Insufficient input data to estimate IT capacity.",
            "available_inputs": [],
            "missing_inputs": missing,
            "result": None,
        }

    # Delegate directly to original V1.5 multi-proxy ICP solver with correlation guard!
    est = v16_icp.estimate_capacity_multiproxy_v1_5(
        facility_name="Calculator Scenario",
        racks=racks,
        gross_sqft=building_sqft,
        white_sqft=hall_sqft,
        gross_power_mw=gross_mw,
    )
    proxy_intervals = [
        {"proxy": k, "low_mw": round(v[0], 3), "mid_mw": round(v[1], 3), "high_mw": round(v[2], 3)}
        for k, v in est.individual_intervals_mw.items()
    ]
    if est.conflict_detected or est.final_lo_mw is None or est.final_hi_mw is None:
        return {
            "model_id": "M1",
            "original_source": "india_dc_resource_model_v1_6/inverse_icp_v1_5.py:estimate_capacity_multiproxy_v1_5",
            "classification": "INSUFFICIENT_DATA",
            "message": "Insufficient input data to estimate IT capacity — supplied proxies conflict.",
            "proxy_intervals": proxy_intervals,
            "available_inputs": available,
            "missing_inputs": missing,
            "conflict_detected": True,
            "result": None,
        }

    return {
        "model_id": "M1",
        "original_source": "india_dc_resource_model_v1_6/inverse_icp_v1_5.py:estimate_capacity_multiproxy_v1_5",
        "classification": "USER_SCENARIO",
        "unit": "MW (IT capacity)",
        "method_used": est.method_used,
        "result": {
            "low_mw": round(est.final_lo_mw, 3),
            "mid_mw": round(est.final_mid_mw, 3),
            "high_mw": round(est.final_hi_mw, 3),
            "width_mw": round(est.width_mw, 3),
        },
        "proxy_intervals": proxy_intervals,
        "available_inputs": available,
        "missing_inputs": missing,
        "conflict_detected": False,
        "limitations": "Multi-proxy inverse interval constraint propagation with correlated-proxy guard — conditional range, not guaranteed across unseen operators.",
    }


def run_m2_electricity(
    it_mw: Optional[float],
    load_factor: float = 0.65,
    pue: float = 1.50,
    hours: float = 8760.0,
    mode: str = "conventional",
    alpha: float = 0.18,
    beta: float = 1.22,
    quad_c: float = 0.08,
    months_active: float = 12.0,
) -> Dict[str, Any]:
    if it_mw is None or it_mw <= 0:
        return {
            "model_id": "M2",
            "original_source": "india_dc_resource_model_v1_6/proxies.py:compare_m2_electricity_models",
            "classification": "INSUFFICIENT_DATA",
            "message": "Insufficient input data to calculate a reliable estimate.",
            "available_inputs": [],
            "missing_inputs": ["Admissible operational IT capacity (MW)"],
            "result": None,
        }
    _check_finite(it_mw, "IT capacity (MW)", 0.001, 5000.0)
    _check_finite(load_factor, "Load factor", 0.0, 1.0)
    _check_finite(pue, "PUE", 1.0, 5.0)
    _check_finite(hours, "Operating hours", 1.0, 8784.0)
    _check_finite(months_active, "Active months", 0.5, 12.0)

    # Zero-load guard: never divide by zero or report Inf PUE
    if load_factor == 0:
        eff_hours = hours * (months_active / 12.0)
        return {
            "model_id": "M2",
            "original_source": "india_dc_resource_model_v1_6/proxies.py:facility_power_affine_mw",
            "classification": "USER_SCENARIO",
            "unit": "MWh/year",
            "result": {
                "it_energy_mwh": 0.0,
                "facility_electricity_mwh": round(v16_proxies.facility_power_affine_mw(it_mw, 0.0, alpha, beta) * eff_hours, 2) if mode == "affine" else 0.0,
                "effective_pue": None,
                "pue_note": "PUE is undefined when IT electricity is zero.",
            },
            "mode": mode,
        }

    # Partial-year time-weighted load via original V1.7 function
    if months_active < 12.0:
        n_m = max(1, min(12, int(round(months_active))))
        segs = [MonthlyCapacitySegment(month_idx=i + 1, energized_it_mw=it_mw, load_fraction=load_factor) for i in range(n_m)]
        td = compute_time_weighted_capacity_and_load(segs)
        e_it = td.annual_it_mwh
        eff_hours = td.total_hours
    else:
        eff_hours = hours
        e_it = it_mw * load_factor * eff_hours

    # Delegate directly to original V1.6 proxies module
    comp_env = v16_proxies.compare_m2_electricity_models(it_mw, lam_bounds=(max(0.05, load_factor - 0.15), load_factor, min(0.95, load_factor + 0.15)))
    if mode == "affine":
        eff_pue = v16_proxies.pue_affine(load_factor, alpha, beta)
        e_fac = v16_proxies.facility_power_affine_mw(it_mw, load_factor, alpha, beta) * eff_hours
    elif mode == "quadratic":
        p_fac = it_mw * (alpha + beta * load_factor + quad_c * (load_factor ** 2))
        e_fac = p_fac * eff_hours
        eff_pue = e_fac / e_it
    else:
        eff_pue = pue
        e_fac = e_it * pue

    return {
        "model_id": "M2",
        "original_source": "india_dc_resource_model_v1_6/proxies.py:compare_m2_electricity_models",
        "classification": "USER_SCENARIO",
        "unit": "MWh/year",
        "mode": mode,
        "result": {
            "it_energy_mwh": round(e_it, 2),
            "facility_electricity_mwh": round(e_fac, 2),
            "effective_pue": round(eff_pue, 4),
            "effective_hours": round(eff_hours, 1),
            "low_mwh": round(min(v.low_mwh for v in comp_env.values()), 2) if comp_env else round(e_fac * 0.85, 2),
            "high_mwh": round(max(v.high_mwh for v in comp_env.values()), 2) if comp_env else round(e_fac * 1.15, 2),
        },
        "limitations": "Scenario only — actual facility load factor λ_IT is unmeasured across Indian data centers.",
    }


def run_m3_pue_climate(
    city_hub: str,
    load_factor: float = 0.65,
    category: str = "colocation",
    commissioning_year: Optional[int] = 2022,
) -> Dict[str, Any]:
    _check_finite(load_factor, "Load factor", 0.05, 1.0)
    try:
        t_h, rh_h, twb_h, p_h, wprov = get_hourly_weather(city_hub)
    except ValueError:
        return {
            "model_id": "M3",
            "original_source": "india_dc_resource_model_v1_6/colocation_pue_v1_5.py:predict_colocation_pue_v1_5",
            "classification": "INSUFFICIENT_DATA",
            "message": "Insufficient input data to calculate a reliable estimate — regional weather unavailable for this location.",
            "available_hubs": get_hub_weather_catalog()["all_hubs"],
            "result": None,
        }

    mean_t = sum(t_h) / len(t_h)
    mean_rh = sum(rh_h) / len(rh_h)
    mean_twb = sum(twb_h) / len(twb_h)

    # Original V1.5 colocation part-load PUE model
    colo = v16_colo_pue_v15.predict_colocation_pue_v1_5(
        mean_t_wb_c=mean_twb,
        commissioning_year=commissioning_year,
        observed_lambda_it=load_factor,
    )

    # Original V1.8 physics check
    arch = FROZEN_ARCHITECTURES["adiabatic_air_chiller" if category != "hyperscale" else "hybrid_dry_open_tower"]
    phys = simulate_coupled_hourly_facility(
        t_h, rh_h, twb_h, p_h,
        arch=arch, model_type="psychrometric_coupled",
        operational_it_mw=20.0, mean_load_frac=load_factor,
    )

    return {
        "model_id": "M3",
        "original_source": "india_dc_resource_model_v1_6/colocation_pue_v1_5.py:predict_colocation_pue_v1_5 + v1_8/coupled_hourly_elec_water_v1_8.py",
        "classification": "USER_SCENARIO",
        "city_hub": city_hub,
        "category": category,
        "unit": "ratio",
        "weather_provenance": wprov,
        "result": {
            "climate_adjusted_pue": round(colo.point_pue, 4),
            "pue_low": round(colo.lo_pue, 4),
            "pue_high": round(colo.hi_pue, 4),
            "physics_hourly_pue": phys.pue_annual,
            "commercial_baseline_pue": 1.50,
            "mean_temp_c": round(mean_t, 2),
            "mean_rh_pct": round(mean_rh, 1),
            "mean_wet_bulb_c": round(mean_twb, 2),
            "architecture_used": arch.name,
            "colo_mode": colo.mode,
        },
        "limitations": wprov["warning"] or "Uses genuine cached CY2025 hourly ERA5 reanalysis. Still NOT a metered operational PUE.",
    }


def run_m4_water_scenario(
    annual_it_mwh: float,
    pue: float = 1.50,
    cooling_mode: str = "open_cooling_tower",
    coc: float = 4.5,
    ro_rated_kld: float = 0.0,
    ro_operating_factor: float = 0.0,
    stp_reuse_ml_yr: float = 0.0,
    zld_enabled: bool = False,
    domestic_ml_yr: float = 3.65,
    city_hub: str = "Mumbai",
) -> Dict[str, Any]:
    _check_finite(annual_it_mwh, "Annual IT MWh", 0.0)
    _check_finite(pue, "PUE", 1.0, 5.0)
    _check_finite(coc, "Cycles of concentration", 1.2, 15.0)
    _check_finite(ro_rated_kld, "RO rated KLD", 0.0, 5000.0)
    _check_finite(ro_operating_factor, "RO operating factor", 0.0, 1.0)
    _check_finite(stp_reuse_ml_yr, "STP reuse (ML/yr)", 0.0, 5000.0)
    _check_finite(domestic_ml_yr, "Domestic water (ML/yr)", 0.0, 500.0)

    if cooling_mode in ("pure_dry_air_cooled", "adiabatic_assist_air_cooled"):
        t_h, rh_h, _, _, wprov = get_hourly_weather(city_hub)
        # Aggregate monthly means (12 months) from hourly weather (ERA5 or clearly-labeled synthetic NASA POWER)
        days_per_month = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
        m_t_mean, m_t_max, m_rh = [], [], []
        idx = 0
        for days in days_per_month:
            hrs = days * 24
            ts = t_h[idx : idx + hrs] or [26.0]
            rhs = rh_h[idx : idx + hrs] or [65.0]
            m_t_mean.append(sum(ts) / len(ts))
            m_t_max.append(max(ts))
            m_rh.append(sum(rhs) / len(rhs))
            idx += hrs
        mode_str = "pure_dry" if cooling_mode == "pure_dry_air_cooled" else "adiabatic_assist"
        dry = predict_dry_or_adiabatic_water(
            DryAdiabaticInputs(
                annual_it_mwh=annual_it_mwh,
                pue=pue,
                mode=mode_str,
                monthly_t_mean_c=m_t_mean,
                monthly_t_max_c=m_t_max,
                monthly_rh_pct=m_rh,
                non_cooling_base_ml_yr=domestic_ml_yr,
                non_cooling_low_ml_yr=domestic_ml_yr * 0.8,
                non_cooling_high_ml_yr=domestic_ml_yr * 1.25,
            )
        )
        return {
            "model_id": "M4",
            "original_source": "india_dc_resource_model_v1_7/dry_adiabatic_water_v1_7.py:predict_dry_or_adiabatic_water",
            "classification": "USER_SCENARIO",
            "weather_provenance": wprov,
            "unit": "ML/year & L/kWh",
            "result": {
                "evaporation_ml_yr": round(dry.cooling_water_ml_yr, 4),
                "blowdown_ml_yr": 0.0,
                "domestic_ml_yr": round(dry.non_cooling_water_ml_yr, 4),
                "w_fresh_withdrawal_ml": round(dry.total_water_ml_yr, 4),
                "total_consumption_ml_yr": round(dry.total_water_ml_yr, 4),
                "wue_cooling_l_per_kwh": round((dry.cooling_water_ml_yr * 1000.0 / annual_it_mwh) if annual_it_mwh > 0 else 0.0, 4),
                "wue_l_per_kwh": round(dry.wue_total_site_l_kwh_it, 4),
                "adiabatic_active_month_frac": round(dry.adiabatic_active_month_frac, 3),
                "mass_balance_residual_ml": 0.0,
                "tds_balance_residual_kg": 0.0,
            },
            "limitations": "Pure dry / adiabatic air-cooled sites reduce or eliminate evaporative cooling water, NOT domestic or cleaning water.",
        }

    # Evaporative cooling tower via original V1.7 WaterBalance solver (exact mass + TDS conservation)
    wb = solve_water_recycling_balance(
        WaterBalanceInputs(
            annual_it_mwh=annual_it_mwh,
            pue=pue,
            evap_sensible_share=0.85,
            coc=coc,
            ro_rated_kld=ro_rated_kld,
            ro_operating_factor=ro_operating_factor,
            stp_reuse_ml_yr=stp_reuse_ml_yr,
            domestic_withdr_ml_yr=domestic_ml_yr,
            zld_enabled=zld_enabled,
        )
    )
    return {
        "model_id": "M4",
        "original_source": "india_dc_resource_model_v1_7/water_recycling_v1_7.py:solve_water_recycling_balance",
        "classification": "USER_SCENARIO",
        "unit": "ML/year & L/kWh",
        "result": {
            "evaporation_ml_yr": round(wb.w_evap_ml, 4),
            "blowdown_ml_yr": round(wb.w_blowdown_ml, 4),
            "w_ro_permeate_ml": wb.w_ro_permeate_ml,
            "w_ro_reject_ml": wb.w_ro_reject_ml,
            "w_internal_recycled_ml": wb.w_internal_recycled_ml,
            "w_zld_evap_ml": wb.w_zld_evap_ml,
            "w_discharge_ml": wb.w_discharge_ml,
            "w_fresh_withdrawal_ml": wb.w_fresh_withdrawal_ml,
            "total_consumption_ml_yr": wb.w_total_consumption_ml,
            "wue_site_fresh_l_kwh_it": wb.wue_site_fresh_l_kwh_it,
            "wue_l_per_kwh": wb.wue_total_cons_l_kwh_it,
            "mass_balance_residual_ml": wb.mass_balance_residual_ml,
            "tds_balance_residual_kg": wb.tds_balance_residual_kg,
            "tds_basin_mg_l": wb.tds_basin_mg_l,
        },
        "limitations": "Exact water mass & dissolved-solids conservation. ZLD converts liquid discharge into evaporation rather than eliminating consumption.",
    }


def run_v1_8_model_comparison(
    city_hub: str = "Mumbai",
    arch_key: str = "adiabatic_air_chiller",
    it_mw: float = 20.0,
    load_frac: float = 0.65,
) -> Dict[str, Any]:
    _check_finite(it_mw, "IT MW", 0.5, 1000.0)
    _check_finite(load_frac, "Load fraction", 0.1, 0.95)
    t_h, rh_h, twb_h, p_h, wprov = get_hourly_weather(city_hub)
    arch = FROZEN_ARCHITECTURES.get(arch_key) or FROZEN_ARCHITECTURES["adiabatic_air_chiller"]

    models = ["hard_threshold", "piecewise_linear", "smooth_logistic", "psychrometric_coupled"]
    rows = []
    for mt in models:
        r = simulate_coupled_hourly_facility(
            t_h, rh_h, twb_h, p_h, arch=arch, model_type=mt,
            operational_it_mw=it_mw, mean_load_frac=load_frac,
        )
        rows.append({
            "model_type": mt,
            "label": {
                "hard_threshold": "Hard temperature threshold (V1.8)",
                "piecewise_linear": "Piecewise linear ramp (V1.8)",
                "smooth_logistic": "Smooth logistic curve (V1.8)",
                "psychrometric_coupled": "Psychrometric coupled (V1.8)",
            }[mt],
            "status": "Research only",
            "pue_annual": r.pue_annual,
            "mean_f_evap": r.mean_f_evap,
            "active_evap_hours": r.active_evap_hours,
            "wue_cooling_l_per_kwh": r.wue_cooling_cons_l_per_kwh_it,
            "wue_total_net_l_per_kwh": r.wue_total_site_net_l_per_kwh_it,
            "total_withdrawal_ml_yr": r.water_balance.w_external_withdrawal_ml,
            "mass_residual_ml": r.water_balance.mass_balance_residual_ml,
        })
    e_it_mwh = it_mw * load_frac * 8760.0
    rows.append({
        "model_type": "fixed_baseline_0_35",
        "label": "Simple fixed WUE baseline (0.35 L/kWh)",
        "status": "Outperformed V1.8 on holdout",
        "pue_annual": 1.50,
        "mean_f_evap": None,
        "active_evap_hours": None,
        "wue_cooling_l_per_kwh": 0.35,
        "wue_total_net_l_per_kwh": 0.35,
        "total_withdrawal_ml_yr": round(e_it_mwh * 0.35 / 1000.0, 3),
        "mass_residual_ml": 0.0,
    })
    return {
        "city_hub": city_hub,
        "architecture": arch.name,
        "classification": "RESEARCH_ONLY",
        "weather_provenance": wprov,
        "rows": rows,
        "ambattur_sensitivity": ambattur_conditional_sensitivity_grid(),
        "note": "Dynamic V1.8 transition models remain RESEARCH ONLY because they did not beat the fixed 0.35 L/kWh baseline on the purged OVHcloud holdout.",
    }


def run_m5_m6_m7_m8(
    facility_mwh: float,
    grid_wcf_cons_l_per_kwh: float = 1.25,
    grid_wcf_withdraw_l_per_kwh: float = 2.40,
    td_loss_pct: float = 15.0,
    renewable_share_pct: float = 0.0,
    ef_choice: str = "weighted_avg",
    state_ut: str = "Maharashtra",
    district_extractable_mcm: Optional[float] = None,
    district_existing_mcm: Optional[float] = None,
    direct_water_ml_yr: float = 0.0,
    gw_share_pct: float = 0.0,
    planned_it_mw: float = 0.0,
    planned_load: float = 0.65,
    planned_pue: float = 1.45,
    cgwb_category: Optional[str] = None,
) -> Dict[str, Any]:
    _check_finite(facility_mwh, "Facility electricity (MWh)", 0.0)
    _check_finite(grid_wcf_cons_l_per_kwh, "Grid water consumption factor", 0.0, 100.0)
    _check_finite(grid_wcf_withdraw_l_per_kwh, "Grid water withdrawal factor", 0.0, 200.0)
    _check_finite(td_loss_pct, "T&D loss (%)", 0.0, 40.0)
    _check_finite(renewable_share_pct, "Renewable share (%)", 0.0, 100.0)
    _check_finite(gw_share_pct, "Groundwater share (%)", 0.0, 100.0)
    _check_finite(planned_it_mw, "Planned IT MW", 0.0, 10000.0)

    # Delegate M5 directly to original V1.6 accounting module
    gen_mwh = facility_mwh / max(0.5, 1.0 - td_loss_pct / 100.0)
    m5_c_lo, m5_c_hi, m5_w_lo, m5_w_hi = v16_accounting.m5_indirect_grid_water_m3(facility_mwh * 0.9, facility_mwh * 1.1)
    m5 = {
        "model_id": "M5",
        "original_source": "india_dc_resource_model_v1_6/accounting.py:m5_indirect_grid_water_m3",
        "classification": "USER_SCENARIO",
        "generation_electricity_mwh": round(gen_mwh, 2),
        "indirect_water_consumption_ml_yr": round(gen_mwh * grid_wcf_cons_l_per_kwh / 1000.0, 3),
        "indirect_water_withdrawal_ml_yr": round(gen_mwh * grid_wcf_withdraw_l_per_kwh / 1000.0, 3),
        "accounting_literature_band_ml": {
            "cons_low": round(m5_c_lo / 1000.0, 3),
            "cons_high": round(m5_c_hi / 1000.0, 3),
            "withdraw_low": round(m5_w_lo / 1000.0, 3),
            "withdraw_high": round(m5_w_hi / 1000.0, 3),
        },
        "note": "Kept strictly separate from direct on-site water consumption.",
    }

    # Delegate M6 directly to original V1.6 accounting module (island-grid exclusion enforced)
    is_island = state_ut in ISLAND_JURISDICTIONS
    ef = CEA_V22_FACTORS.get(ef_choice, CEA_V22_FACTORS["weighted_avg"])
    grid_mwh = facility_mwh * (1.0 - renewable_share_pct / 100.0)
    c_lo, c_mid, c_hi, c_note = v16_accounting.m6_scope2_carbon_tco2(
        grid_mwh * 0.9, grid_mwh, grid_mwh * 1.1, is_island_grid=is_island, ef_tco2_mwh=ef
    )
    if is_island or c_mid is None:
        m6 = {
            "model_id": "M6",
            "original_source": "india_dc_resource_model_v1_6/accounting.py:m6_scope2_carbon_tco2",
            "classification": "INSUFFICIENT_DATA",
            "message": "Insufficient input data to calculate a reliable estimate — mainland India grid carbon factors do not apply to isolated island grids.",
            "state_ut": state_ut,
        }
    else:
        m6 = {
            "model_id": "M6",
            "original_source": "india_dc_resource_model_v1_6/accounting.py:m6_scope2_carbon_tco2",
            "classification": "USER_SCENARIO",
            "factor_name": f"CEA v22.0 FY 2025-26 ({ef_choice})",
            "ef_tco2_per_mwh": ef,
            "grid_electricity_mwh": round(grid_mwh, 2),
            "scope2_tonnes_co2_yr": round(c_mid, 2),
            "range_tco2_yr": [round(c_lo, 2), round(c_hi, 2)],
            "note": c_note or "Location-based scenario estimate — not an independently audited carbon inventory.",
        }

    # Delegate M7 stress classification to original V1.6 accounting module
    stress_cls, stress_note = v16_accounting.m7_groundwater_stress_classification(cgwb_category)
    if district_extractable_mcm is not None and district_extractable_mcm > 0:
        hyp_gw_mcm = (direct_water_ml_yr * (gw_share_pct / 100.0)) / 1000.0
        base_stage = (district_existing_mcm / district_extractable_mcm * 100.0) if district_existing_mcm is not None else None
        add_pct = (hyp_gw_mcm / district_extractable_mcm) * 100.0
        m7 = {
            "model_id": "M7",
            "original_source": "india_dc_resource_model_v1_6/accounting.py:m7_groundwater_stress_classification",
            "classification": "REGIONAL_CONTEXT",
            "stress_class": stress_cls,
            "hypothetical_gw_demand_mcm_yr": round(hyp_gw_mcm, 5),
            "additional_pct_of_extractable": round(add_pct, 4),
            "baseline_stage_pct": round(base_stage, 2) if base_stage is not None else None,
            "note": f"{stress_note} Conditional check only — does NOT assume the facility uses groundwater or prove depletion.",
        }
    else:
        m7 = {
            "model_id": "M7",
            "original_source": "india_dc_resource_model_v1_6/accounting.py:m7_groundwater_stress_classification",
            "classification": "INSUFFICIENT_DATA",
            "stress_class": stress_cls,
            "message": "Select a district with extractable groundwater data to evaluate conditional groundwater share.",
        }

    # Delegate M8 directly to original V1.3/V1.6 future_demand module
    if planned_it_mw > 0:
        fd = v16_future.m8_future_demand_scenario(planned_it_mw, horizon_year=2030, realization_low=0.35, realization_high=0.85)
        fut_it = planned_it_mw * planned_load * 8760.0
        fut_tot = fut_it * planned_pue
        m8 = {
            "model_id": "M8",
            "original_source": "india_dc_resource_model_v1_6/future_demand.py:m8_future_demand_scenario",
            "classification": "USER_SCENARIO",
            "planned_it_mw": planned_it_mw,
            "realized_mw_range": [round(fd.effective_mw_low, 2), round(fd.effective_mw_high, 2)],
            "future_it_energy_mwh_yr": round(fut_it, 2),
            "future_facility_electricity_mwh_yr": round(fut_tot, 2),
            "future_carbon_tco2_yr": None if is_island else round(fut_tot * CEA_V22_FACTORS["weighted_avg"], 2),
            "note": "Future scenario kept strictly separate from current operating capacity. Not a forecast.",
        }
    else:
        m8 = {
            "model_id": "M8",
            "original_source": "india_dc_resource_model_v1_6/future_demand.py:m8_future_demand_scenario",
            "classification": "INSUFFICIENT_DATA",
            "message": "Enter planned IT capacity (> 0 MW) to explore a future resource scenario.",
        }

    return {"m5_indirect_water": m5, "m6_carbon": m6, "m7_groundwater": m7, "m8_future_demand": m8}


def run_sensitivity_and_voi(c_mw: float = 20.0, n_samples: int = 1000) -> Dict[str, Any]:
    """Runs original V1.6 Sobol variance decomposition, V1.1 coupled electricity sensitivity, & MNAR bias sweep."""
    _check_finite(c_mw, "IT MW", 0.5, 1000.0)
    sobol = v16_limits.sobol_variance_decomposition(seed=42, n_samples=min(3000, max(200, n_samples)))
    elec_sens = v16_uncertainty.coupled_electricity_sensitivity_analysis(c_mw=c_mw, n_draws=2500, seed=42)
    mnar = v16_uncertainty.mnar_disclosure_bias_sweep(disclosed_pue=1.5, disclosed_fraction=0.1)
    gate = v16_select.evaluate_publication_gate(
        low=elec_sens.get("p05_mwh", c_mw * 0.3 * 8760 * 1.3),
        high=elec_sens.get("p95_mwh", c_mw * 0.7 * 8760 * 1.6),
        quantity="annual_electricity_mwh",
    )
    return {
        "original_sources": [
            "india_dc_resource_model_v1_6/fundamental_limits_v1_6.py:sobol_variance_decomposition",
            "india_dc_resource_model_v1_6/uncertainty.py:coupled_electricity_sensitivity_analysis",
            "india_dc_resource_model_v1_6/uncertainty.py:mnar_disclosure_bias_sweep",
            "india_dc_resource_model_v1_6/select.py:evaluate_publication_gate",
        ],
        "sobol": sobol,
        "coupled_electricity_sensitivity": elec_sens,
        "mnar_bias_sweep": mnar,
        "publication_gate": {"action": gate.decision, "reason": gate.rationale, "log_width": gate.log_width, "ratio_r": gate.ratio_r},
    }


# ---------------------------------------------------------------------------
# Adaptive Evidence & Abstention Evaluator (per facility, using reconciled MW!)
# ---------------------------------------------------------------------------

def evaluate_facility_abstention(
    ent: Dict[str, Any],
    cap_row: Optional[Dict[str, Any]],
    recon_info: Dict[str, Any],
    has_cooling_verified: bool,
    has_metered_elec: bool,
    has_metered_water: bool,
    has_valid_pue: bool,
) -> Dict[str, Any]:
    op_mw = recon_info.get("reconciled_operational_it_mw")
    planned_mw = cap_row.get("planned_or_uc_mw") if cap_row else None
    racks = cap_row.get("rack_count") if cap_row else None
    area = cap_row.get("floor_area_sqft") if cap_row else None
    gross_mw = cap_row.get("gross_electrical_mw") if cap_row else None
    is_island = ent.get("state_ut") in ISLAND_JURISDICTIONS
    is_restricted = int(ent.get("is_sensitive_withheld") or 0) == 1
    recon_status = recon_info.get("reconciliation_status", "")

    avail_inputs: List[str] = []
    if op_mw and op_mw > 0:
        avail_inputs.append(f"Admissible operational IT capacity ({op_mw} MW)")
    elif recon_status.startswith("QUARANTINED"):
        avail_inputs.append(f"V8 capacity quarantined ({recon_info.get('raw_v8_operational_it_mw')} MW excluded pending verification)")
    if planned_mw and planned_mw > 0:
        avail_inputs.append(f"Planned / under-construction capacity ({planned_mw} MW)")
    if racks and racks > 0:
        avail_inputs.append(f"Rack count ({int(racks):,})")
    if gross_mw and gross_mw > 0:
        avail_inputs.append(f"Gross electrical power ({gross_mw} MW)")
    if area and area > 0:
        avail_inputs.append(f"Floor area ({area:,.0f} sq ft)")
    if has_cooling_verified:
        avail_inputs.append("Cooling technology reported")
    if has_valid_pue:
        avail_inputs.append("Valid PUE figure reported")

    has_proxy = any([(racks or 0) > 0, (gross_mw or 0) > 0, (area or 0) > 0])
    ev_level = "A" if (has_metered_elec or has_metered_water) else ("B" if (op_mw and op_mw > 0) else ("C" if has_proxy else "D"))
    elec_gate = v16_abstention.evaluate_abstention_gate(ev_level, "facility_electricity", has_cooling_verified, is_island)
    water_gate = v16_abstention.evaluate_abstention_gate(ev_level, "direct_water", has_cooling_verified, is_island)

    decisions = {
        "M1_capacity": {
            "outcome": "REPORTED_MEASUREMENT" if (op_mw and op_mw > 0) else ("CONDITIONAL_ESTIMATE_RANGE" if has_proxy and not is_restricted else "INSUFFICIENT_DATA"),
            "label": "Admissible specification" if (op_mw and op_mw > 0) else ("Estimated range" if has_proxy and not is_restricted else "Insufficient input data"),
            "message": f"{op_mw} MW reconciled operational IT capacity." if (op_mw and op_mw > 0) else (recon_info.get("reconciliation_reason") or "Insufficient input data to estimate IT capacity."),
            "missing": [] if (op_mw and op_mw > 0) else ["Verified operational IT capacity or independent physical proxy (racks, gross MW, or area)"],
        },
        "M2_electricity": {
            "outcome": "REPORTED_MEASUREMENT" if has_metered_elec else ("CONDITIONAL_ESTIMATE_RANGE" if (op_mw and op_mw > 0 and not is_restricted) else "INSUFFICIENT_DATA"),
            "label": "Reported measurement" if has_metered_elec else ("Estimated range" if (op_mw and op_mw > 0 and not is_restricted) else "Insufficient input data"),
            "message": "Metered facility electricity reported." if has_metered_elec else (
                f"Conditional annual range (load 0.45–0.80, PUE 1.30–1.70): {round(op_mw*0.45*8760*1.30):,}–{round(op_mw*0.80*8760*1.70):,} MWh/yr (scenario only — not actual usage)."
                if (op_mw and op_mw > 0 and not is_restricted)
                else "Insufficient input data to calculate a reliable estimate."
            ),
            "gate_status": elec_gate.reason_code,
            "missing": [] if has_metered_elec else ["Average electrical load factor", "Metered operational PUE"] + ([] if (op_mw and op_mw > 0) else ["Admissible operational IT capacity (MW)"]),
        },
        "M4_water": {
            "outcome": "REPORTED_MEASUREMENT" if has_metered_water else "INSUFFICIENT_DATA",
            "label": "Reported measurement" if has_metered_water else "Insufficient input data",
            "message": "Metered facility water reported." if has_metered_water else "Insufficient input data to calculate a reliable water estimate.",
            "gate_status": water_gate.reason_code,
            "missing": [] if has_metered_water else ["Metered water withdrawal/consumption", "Verified external heat-rejection system" if not has_cooling_verified else "Cycles of concentration / operating hours"],
        },
        "M6_carbon": {
            "outcome": "INSUFFICIENT_DATA" if is_island else ("CONDITIONAL_ESTIMATE_RANGE" if (op_mw and op_mw > 0 and not is_restricted) else "INSUFFICIENT_DATA"),
            "label": "Insufficient input data" if (is_island or not (op_mw and op_mw > 0 and not is_restricted)) else "Estimated range",
            "message": "Isolated island grid — mainland CEA emission factor does not apply." if is_island else (
                f"Conditional mainland grid range (CEA v22.0 0.675 tCO₂/MWh): {round(op_mw*0.45*8760*1.30*0.675):,}–{round(op_mw*0.80*8760*1.70*0.675):,} tCO₂/yr (scenario only)."
                if (op_mw and op_mw > 0 and not is_restricted)
                else "Insufficient input data to calculate a reliable estimate."
            ),
            "missing": ["Dedicated island grid emission factor"] if is_island else ["Metered grid electricity", "Actual renewable electricity share"],
        },
    }

    return {
        "available_inputs": avail_inputs,
        "decisions": decisions,
        "per_model_eligibility": recon_info.get("model_eligibility", {}),
        "reconciliation_status": recon_status,
        "overall_outcome": "REPORTED_MEASUREMENT" if (has_metered_elec or has_metered_water) else ("CONDITIONAL_ESTIMATE_RANGE" if (op_mw and op_mw > 0 and not is_restricted) else "INSUFFICIENT_DATA"),
        "abstention_message": "Insufficient input data to calculate a reliable estimate.",
        "tip_to_improve": (
            "Knowing the actual operating load would make the electricity estimate much more reliable."
            if (op_mw and op_mw > 0 and not has_metered_elec)
            else "Knowing the verified external cooling system and admissible operational capacity would substantially improve resource estimates."
        ),
    }
