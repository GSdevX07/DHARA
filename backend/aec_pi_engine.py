"""
Unified Adaptive Evidence-Constrained Partial Identification (AEC-PI) Engine
Reuses the exact reviewed Python packages from AEC-PI V1.7 and V1.8 WITHOUT
modifying calculation_engine_v4.py or any original research database.

Preserves all 8 models (M1–M8), model registry, adaptive evidence/abstention
decisions, mass + dissolved-solids conservation, island-grid carbon exclusions,
and research-only warnings for experimental dynamic cooling transitions.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .aecpi_packages.india_dc_resource_model_v1_7.dry_adiabatic_water_v1_7 import (
    DryAdiabaticInputs,
    predict_dry_or_adiabatic_water,
)
from .aecpi_packages.india_dc_resource_model_v1_7.time_dependent_load_v1_7 import (
    MonthlyCapacitySegment,
    compute_time_weighted_capacity_and_load,
)
from .aecpi_packages.india_dc_resource_model_v1_7.water_recycling_v1_7 import (
    WaterBalanceInputs,
    solve_water_recycling_balance,
)
from .aecpi_packages.india_dc_resource_model_v1_8.coupled_hourly_elec_water_v1_8 import (
    simulate_coupled_hourly_facility,
)
from .aecpi_packages.india_dc_resource_model_v1_8.dynamic_cooling_v1_8 import (
    FROZEN_ARCHITECTURES,
    TransitionModelType,
    latent_heat_vaporization_kj_per_kg,
)
from .aecpi_packages.india_dc_resource_model_v1_8.identifiability_v1_8 import (
    ambattur_conditional_sensitivity_grid,
)

BASE_DIR = Path(__file__).resolve().parent.parent
CLIMATE_PATH = BASE_DIR / "data" / "private_research" / "nasa_power_12_hubs.json"

ISLAND_JURISDICTIONS = frozenset({"Andaman and Nicobar Islands", "Lakshadweep"})

# CEA v22.0 FY 2025-26 official Indian mainland grid emission factors (tCO2/MWh == kgCO2/kWh)
CEA_V22_FACTORS = {
    "weighted_avg": 0.675,
    "simple_om": 0.963,
    "build_margin": 0.446,
}

# Literature-based proxy density ranges for M1 (rack count, gross MW, hall sqft, gross building sqft)
# Strictly conditional ranges, NOT universal guarantees across unseen operators.
M1_PROXY_RULES = {
    "racks": {"label": "Rack count", "low_mw_per_unit": 0.004, "high_mw_per_unit": 0.012, "unit": "racks"},
    "gross_mw": {"label": "Gross electrical capacity (MW)", "low_ratio": 0.58, "high_ratio": 0.78, "unit": "MW"},
    "hall_sqft": {"label": "Data hall area (sq ft)", "low_w_per_sqft": 120.0, "high_w_per_sqft": 260.0, "unit": "sq ft"},
    "building_sqft": {"label": "Gross building area (sq ft)", "low_w_per_sqft": 55.0, "high_w_per_sqft": 135.0, "unit": "sq ft"},
}


def load_climate_hubs() -> Dict[str, Any]:
    if not CLIMATE_PATH.exists():
        return {}
    return json.loads(CLIMATE_PATH.read_text(encoding="utf-8"))


def _stull_wet_bulb_c(t_c: float, rh_pct: float) -> float:
    """Stull (2011) empirical wet-bulb temperature approximation (°C)."""
    rh = max(5.0, min(99.0, rh_pct))
    return (
        t_c * math.atan(0.151977 * math.sqrt(rh + 8.313659))
        + math.atan(t_c + rh)
        - math.atan(rh - 1.676331)
        + 0.00391838 * (rh ** 1.5) * math.atan(0.023101 * rh)
        - 4.686035
    )


def _synthetic_8760_from_monthly(hub_months: Any) -> Tuple[List[float], List[float], List[float], List[float]]:
    """Expand 12 monthly NASA POWER hub climatology rows (dict or list) into an 8760-hour diurnal profile."""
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
            twb_mean = _stull_wet_bulb_c(t_mean, rh_mean)
        else:
            row = hub_months[idx]
            t_mean = float(row.get("t2m_mean_c", row.get("T2M", 26.0)))
            t_max = float(row.get("t2m_max_c", row.get("T2M_MAX", t_mean + 4.0)))
            t_min = float(row.get("t2m_min_c", row.get("T2M_MIN", t_mean - 4.0)))
            rh_mean = float(row.get("rh2m_pct", row.get("RH2M", 65.0)))
            twb_mean = float(row.get("wet_bulb_stull_c", _stull_wet_bulb_c(t_mean, rh_mean)))
            p_kpa = float(row.get("surface_pressure_kpa", row.get("PS", 101.0)))
        p_hpa = p_kpa * 10.0 if p_kpa < 200.0 else p_kpa
        amp = max(1.0, (t_max - t_min) / 2.0)
        for _ in range(days):
            for hod in range(24):
                wave = math.sin(((hod - 9) / 24.0) * 2.0 * math.pi)
                t_val = t_mean + amp * wave
                rh_val = max(15.0, min(99.0, rh_mean - 10.0 * wave))
                twb_val = _stull_wet_bulb_c(t_val, rh_val)
                t_h.append(t_val)
                rh_h.append(rh_val)
                twb_h.append(twb_val)
                p_h.append(p_hpa)
    return t_h, rh_h, twb_h, p_h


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
# Authoritative Model Registry (M1–M8 + Research-Only Experimental Models)
# ---------------------------------------------------------------------------

MODEL_REGISTRY: List[Dict[str, Any]] = [
    {
        "model_id": "M1",
        "version": "AEC-PI V1.0–V1.6",
        "name": "IT Capacity Estimation",
        "plain_name": "Size / IT Power Range",
        "status": "Conditional use",
        "recommended_default": True,
        "required_inputs": ["At least one independent physical proxy (rack count, gross power MW, data hall area, or building area)"],
        "optional_inputs": ["Facility category", "Commissioned phases"],
        "applicable_categories": ["Operating commercial data center", "Under construction"],
        "output_unit": "MW (IT power)",
        "assumptions": "Compatible evidence intersection across physical proxy bounds; rejects conflicting proxy bounds instead of averaging them.",
        "limitations": "Does not infer IT capacity from operator name or location alone. Ranges are conditional and not universal guarantees across unseen operators.",
        "abstention_rule": "Abstain when no independent physical proxy is available or when proxies conflict.",
    },
    {
        "model_id": "M2",
        "version": "AEC-PI V1.0–V1.7",
        "name": "Electricity Consumption",
        "plain_name": "Annual Electricity Use",
        "status": "Conditional use",
        "recommended_default": True,
        "required_inputs": ["Operational IT capacity (MW)", "Average electrical load fraction (0–1)", "Operating hours"],
        "optional_inputs": ["PUE", "Monthly commissioning phases", "Affine fixed/variable coefficients"],
        "applicable_categories": ["Operating commercial data center"],
        "output_unit": "MWh/year",
        "assumptions": "Supports conventional E_IT = C_IT × load × hours, affine part-load, quadratic overhead, and monthly time-weighted commissioning integration.",
        "limitations": "Contracted occupancy and CPU utilization are NOT electrical load. Diesel thermal fuel energy is kept separate from delivered electricity.",
        "abstention_rule": "Abstain when operational IT capacity is missing or zero.",
    },
    {
        "model_id": "M3",
        "version": "AEC-PI V1.0–V1.8",
        "name": "Power Usage Effectiveness (PUE)",
        "plain_name": "Cooling & Power Efficiency",
        "status": "Conditional use",
        "recommended_default": True,
        "required_inputs": ["Facility category", "Regional climate (wet/dry-bulb, humidity, pressure) OR explicit assumed PUE"],
        "optional_inputs": ["Electrical load fraction", "Facility maturity", "Fixed electrical overhead"],
        "applicable_categories": ["Hyperscale (climate model)", "Commercial colocation (scenario baseline 1.50)"],
        "output_unit": "ratio (dimensionless)",
        "assumptions": "Preserves climate-dependent psychrometric PUE model; offers fixed 1.50 commercial PUE strictly as an assumed scenario, never a measurement.",
        "limitations": "PUE is undefined when IT electricity is zero. Do not apply hyperscale free-cooling curves blindly to legacy Indian colocation.",
        "abstention_rule": "Abstain when IT electricity is zero or regional weather is missing for climate-adjusted mode.",
    },
    {
        "model_id": "M4",
        "version": "AEC-PI V1.7 (recommended) / V1.8 (research-only)",
        "name": "Direct Water Requirements & Recycling",
        "plain_name": "On-Site Cooling & Facility Water",
        "status": "Conditional use (if cooling type known)",
        "recommended_default": True,
        "required_inputs": ["Annual IT electricity (MWh)", "PUE", "Verified or user-selected external heat-rejection system"],
        "optional_inputs": ["Cycles of concentration", "RO plant capacity & utilization", "STP reuse", "ZLD flag", "Domestic water"],
        "applicable_categories": ["Dry air-cooled", "Evaporative tower", "Adiabatic assist", "Hybrid", "Liquid cooling (with external heat rejection specified)"],
        "output_unit": "ML/year & L/kWh",
        "assumptions": "Enforces conservation of energy, water mass, and dissolved solids (TDS). ZLD converts liquid discharge into evaporation; never assumes zero water use.",
        "limitations": "Direct liquid cooling does NOT identify external heat rejection. V1.8 dynamic transitions remain research-only because they did not beat a fixed 0.35 WUE baseline on purged holdout data.",
        "abstention_rule": "Abstain for facility-specific water estimates when external cooling architecture is unknown.",
    },
    {
        "model_id": "M4-DYN",
        "version": "AEC-PI V1.8 (Experimental)",
        "name": "Dynamic Cooling Transition Models",
        "plain_name": "Experimental Seasonal Water Models",
        "status": "Research only — not default",
        "recommended_default": False,
        "required_inputs": ["Hourly weather (8760 hrs)", "Cooling architecture priors", "IT MW", "Load fraction"],
        "optional_inputs": ["Custom activation temperature T_c", "Maximum evaporative share f_max"],
        "applicable_categories": ["Model comparison and academic research only"],
        "output_unit": "ML/year & L/kWh",
        "assumptions": "Tests hard threshold, piecewise linear, smooth logistic, and psychrometric-coupled hourly transitions.",
        "limitations": "Did NOT outperform the simple fixed 0.35 L/kWh baseline on the purged OVHcloud holdout (MAE 0.28–0.34 vs 0.205 L/kWh). Single annual WUE is structurally non-identifiable (rank 1 < 3).",
        "abstention_rule": "Never used as a default actual facility prediction.",
    },
    {
        "model_id": "M5",
        "version": "AEC-PI V1.0–V1.7",
        "name": "Indirect Power-Generation Water",
        "plain_name": "Power Plant Water Footprint",
        "status": "Conditional scenario",
        "recommended_default": True,
        "required_inputs": ["Total facility electricity (MWh/year)", "Grid water withdrawal & consumption intensity (L/kWh)"],
        "optional_inputs": ["Transmission & distribution loss %"],
        "applicable_categories": ["Grid-powered facilities"],
        "output_unit": "ML/year (separate from direct water)",
        "assumptions": "Tracks power-plant water separately from on-site cooling water to prevent double counting.",
        "limitations": "Wide literature uncertainty across coal, gas, and hydro plants. Regulatory water limits are NOT measured plant performance.",
        "abstention_rule": "Abstain if compatible electricity consumption or intensity assumptions are missing.",
    },
    {
        "model_id": "M6",
        "version": "AEC-PI V1.0–V1.8 (CEA v22.0 FY 2025-26)",
        "name": "Scope 2 Carbon Emissions",
        "plain_name": "Electricity Carbon Emissions",
        "status": "Conditional use (mainland grid)",
        "recommended_default": True,
        "required_inputs": ["Delivered grid electricity (MWh/year)", "Compatible emission factor (tCO2/MWh)"],
        "optional_inputs": ["Verified renewable share", "Market-based vs location-based choice"],
        "applicable_categories": ["Mainland Indian grid facilities"],
        "output_unit": "tonnes CO₂/year",
        "assumptions": "Uses official CEA v22.0 FY 2025-26 factors: weighted avg 0.675, simple OM 0.963, build margin 0.446 tCO2/MWh.",
        "limitations": "Does NOT apply mainland grid factors to isolated island grids (Andaman & Nicobar, Lakshadweep). Contracted PPAs ≠ actual renewable consumption.",
        "abstention_rule": "Abstain for isolated island grids unless a dedicated island factor is provided.",
    },
    {
        "model_id": "M7",
        "version": "AEC-PI V1.0–V1.8",
        "name": "Conditional Groundwater Exposure",
        "plain_name": "Local Groundwater Context",
        "status": "Regional context only",
        "recommended_default": True,
        "required_inputs": ["District CGWB extractable resource & extraction", "Hypothetical groundwater share"],
        "optional_inputs": ["Historical depth-to-water trend"],
        "applicable_categories": ["Mainland Indian districts with CGWB records"],
        "output_unit": "% of district extractable resource",
        "assumptions": "Evaluates conditional extra demand strictly without assuming any facility actually uses groundwater.",
        "limitations": "Spatial proximity does NOT prove aquifer connectivity or facility-caused groundwater depletion.",
        "abstention_rule": "Abstain from attribution claims; show regional context only.",
    },
    {
        "model_id": "M8",
        "version": "AEC-PI V1.0–V1.8",
        "name": "Future Resource Demand Scenarios",
        "plain_name": "Upcoming Projects Scenario",
        "status": "User-controlled scenario",
        "recommended_default": True,
        "required_inputs": ["Planned/under-construction IT capacity (MW)", "Assumed load factor", "Assumed PUE"],
        "optional_inputs": ["Assumed cooling scenario", "Commissioning year", "Grid emission factor"],
        "applicable_categories": ["Under construction", "Announced / planned projects"],
        "output_unit": "MWh/yr, ML/yr, tonnes CO₂/yr",
        "assumptions": "Models conditional demand strictly separate from current operating capacity.",
        "limitations": "Does not assign project completion probabilities or claim to be a validated forecast.",
        "abstention_rule": "Abstain when planned IT capacity is unavailable or zero.",
    },
]


# ---------------------------------------------------------------------------
# Unified Calculator Functions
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

    intervals: List[Dict[str, Any]] = []
    available: List[str] = []
    if racks is not None:
        available.append(f"Rack count ({racks:,.0f} racks)")
        intervals.append({"proxy": "Rack count", "low_mw": round(racks * 0.004, 3), "high_mw": round(racks * 0.012, 3)})
    if gross_mw is not None:
        available.append(f"Gross power ({gross_mw:,.2f} MW)")
        intervals.append({"proxy": "Gross electrical capacity", "low_mw": round(gross_mw * 0.58, 3), "high_mw": round(gross_mw * 0.78, 3)})
    if hall_sqft is not None:
        available.append(f"Data hall area ({hall_sqft:,.0f} sq ft)")
        intervals.append({"proxy": "Data hall area", "low_mw": round(hall_sqft * 120.0 / 1e6, 3), "high_mw": round(hall_sqft * 260.0 / 1e6, 3)})
    if building_sqft is not None:
        available.append(f"Building area ({building_sqft:,.0f} sq ft)")
        intervals.append({"proxy": "Gross building area", "low_mw": round(building_sqft * 55.0 / 1e6, 3), "high_mw": round(building_sqft * 135.0 / 1e6, 3)})

    missing = []
    if racks is None:
        missing.append("Rack count")
    if gross_mw is None:
        missing.append("Gross electrical capacity (MW)")
    if hall_sqft is None:
        missing.append("Data hall area (sq ft)")
    if building_sqft is None:
        missing.append("Gross building area (sq ft)")

    if not intervals:
        return {
            "model_id": "M1",
            "version": "AEC-PI V1.6",
            "classification": "INSUFFICIENT_DATA",
            "message": "Insufficient input data to estimate IT capacity.",
            "available_inputs": [],
            "missing_inputs": missing,
            "result": None,
        }

    lo = max(x["low_mw"] for x in intervals)
    hi = min(x["high_mw"] for x in intervals)
    if lo > hi:
        return {
            "model_id": "M1",
            "version": "AEC-PI V1.6",
            "classification": "INSUFFICIENT_DATA",
            "message": "Insufficient input data to estimate IT capacity — supplied proxies conflict.",
            "proxy_intervals": intervals,
            "available_inputs": available,
            "missing_inputs": missing,
            "conflict_detected": True,
            "result": None,
        }

    return {
        "model_id": "M1",
        "version": "AEC-PI V1.6",
        "classification": "USER_SCENARIO",
        "unit": "MW (IT capacity)",
        "result": {"low_mw": round(lo, 3), "high_mw": round(hi, 3), "width_mw": round(hi - lo, 3)},
        "proxy_intervals": intervals,
        "available_inputs": available,
        "missing_inputs": missing,
        "conflict_detected": False,
        "limitations": "Conditional engineering proxy range — not a guaranteed interval across unseen operators.",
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
            "version": "AEC-PI V1.7",
            "classification": "INSUFFICIENT_DATA",
            "message": "Insufficient input data to calculate a reliable estimate.",
            "available_inputs": [],
            "missing_inputs": ["Operational IT capacity (MW)"],
            "result": None,
        }
    _check_finite(it_mw, "IT capacity (MW)", 0.001, 5000.0)
    _check_finite(load_factor, "Load factor", 0.0, 1.0)
    _check_finite(pue, "PUE", 1.0, 5.0)
    _check_finite(hours, "Operating hours", 1.0, 8784.0)
    _check_finite(months_active, "Active months", 0.5, 12.0)

    eff_hours = hours * (months_active / 12.0)
    if load_factor == 0:
        return {
            "model_id": "M2",
            "version": "AEC-PI V1.7",
            "classification": "USER_SCENARIO",
            "unit": "MWh/year",
            "result": {
                "it_energy_mwh": 0.0,
                "facility_electricity_mwh": round(it_mw * alpha * eff_hours, 2) if mode == "affine" else 0.0,
                "effective_pue": None,
                "pue_note": "PUE is undefined when IT electricity is zero.",
            },
            "mode": mode,
        }

    e_it = it_mw * load_factor * eff_hours
    if mode == "affine":
        p_fac = it_mw * (alpha + beta * load_factor)
        e_fac = p_fac * eff_hours
        eff_pue = beta + (alpha / load_factor)
    elif mode == "quadratic":
        p_fac = it_mw * (alpha + beta * load_factor + quad_c * (load_factor ** 2))
        e_fac = p_fac * eff_hours
        eff_pue = p_fac / (it_mw * load_factor)
    else:
        e_fac = e_it * pue
        eff_pue = pue

    # Conditional time-weighted check (reusing V1.7 module)
    seg = MonthlyCapacitySegment(
        name="Scenario segment",
        operational_it_mw=it_mw,
        start_month_1_to_12=max(1, 13 - int(round(months_active))),
        end_month_1_to_12=12,
    )
    tw = compute_time_weighted_capacity_and_load([seg])

    return {
        "model_id": "M2",
        "version": "AEC-PI V1.7",
        "classification": "USER_SCENARIO",
        "mode": mode,
        "unit": "MWh/year",
        "result": {
            "it_energy_mwh": round(e_it, 2),
            "facility_electricity_mwh": round(e_fac, 2),
            "effective_pue": round(eff_pue, 4),
            "effective_hours": round(eff_hours, 1),
            "time_weighted_mw": tw.time_weighted_operational_mw,
            "overhead_mwh": round(e_fac - e_it, 2),
        },
        "limitations": "Calculated scenario based on your inputs — NOT a metered facility electricity bill.",
    }


def run_m3_pue_climate(
    city_hub: str = "Mumbai",
    load_factor: float = 0.65,
    category: str = "colocation",
) -> Dict[str, Any]:
    _check_finite(load_factor, "Load factor", 0.05, 1.0)
    hubs = load_climate_hubs()
    if city_hub not in hubs:
        return {
            "model_id": "M3",
            "version": "AEC-PI V1.8",
            "classification": "INSUFFICIENT_DATA",
            "message": "Insufficient input data to calculate a reliable estimate — regional weather unavailable for this location.",
            "available_hubs": sorted(hubs.keys()),
            "result": None,
        }
    months = hubs[city_hub]
    t_h, rh_h, twb_h, p_h = _synthetic_8760_from_monthly(months)
    arch = FROZEN_ARCHITECTURES["adiabatic_air_chiller" if category != "hyperscale" else "hybrid_dry_open_tower"]
    res = simulate_coupled_hourly_facility(
        t_h, rh_h, twb_h, p_h,
        arch=arch, model_type="psychrometric_coupled",
        operational_it_mw=20.0, mean_load_frac=load_factor,
    )
    return {
        "model_id": "M3",
        "version": "AEC-PI V1.8",
        "classification": "USER_SCENARIO",
        "city_hub": city_hub,
        "category": category,
        "unit": "ratio",
        "result": {
            "climate_adjusted_pue": res.pue_annual,
            "commercial_baseline_pue": 1.50,
            "mean_temp_c": round(sum(t_h) / len(t_h), 2),
            "mean_rh_pct": round(sum(rh_h) / len(rh_h), 1),
            "mean_wet_bulb_c": round(sum(twb_h) / len(twb_h), 2),
            "architecture_used": arch.name,
        },
        "limitations": "Uses regional NASA POWER monthly climatology expanded to diurnal hours. Not a metered operational PUE.",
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
    _check_finite(annual_it_mwh, "Annual IT electricity (MWh)", 1.0)
    _check_finite(pue, "PUE", 1.0, 5.0)
    _check_finite(coc, "Cycles of concentration", 1.5, 15.0)
    _check_finite(ro_rated_kld, "RO rated capacity (KLD)", 0.0, 50000.0)
    _check_finite(ro_operating_factor, "RO operating factor", 0.0, 1.0)
    _check_finite(stp_reuse_ml_yr, "STP reuse (ML/yr)", 0.0, 5000.0)
    _check_finite(domestic_ml_yr, "Domestic water (ML/yr)", 0.0, 1000.0)

    if cooling_mode in ("pure_dry_air_cooled", "adiabatic_assist_air_cooled"):
        hubs = load_climate_hubs()
        months = hubs.get(city_hub) or hubs.get("Mumbai") or []
        if len(months) != 12:
            raise ValueError("Regional climate data unavailable.")
        inp = DryAdiabaticInputs(
            annual_it_mwh=annual_it_mwh,
            pue=pue,
            mode=cooling_mode,
            monthly_t_mean_c=[float(m.get("t2m_mean_c", m.get("T2M", 26.0))) for m in months],
            monthly_t_max_c=[float(m.get("t2m_max_c", m.get("T2M_MAX", 31.0))) for m in months],
            monthly_rh_pct=[float(m.get("rh2m_pct", m.get("RH2M", 65.0))) for m in months],
            non_cooling_base_ml_yr=domestic_ml_yr,
            non_cooling_low_ml_yr=domestic_ml_yr * 0.5,
            non_cooling_high_ml_yr=domestic_ml_yr * 1.8,
        )
        res = predict_dry_or_adiabatic_water(inp)
        return {
            "model_id": "M4",
            "version": "AEC-PI V1.7",
            "classification": "USER_SCENARIO",
            "cooling_mode": cooling_mode,
            "city_hub": city_hub,
            "unit": "ML/year",
            "result": {
                "cooling_water_ml_yr": res.cooling_water_ml_yr,
                "non_cooling_water_ml_yr": res.non_cooling_water_ml_yr,
                "total_consumption_ml_yr": res.total_water_ml_yr,
                "low_ml_yr": res.total_water_low_ml_yr,
                "high_ml_yr": res.total_water_high_ml_yr,
                "wue_l_per_kwh": res.wue_total_site_l_kwh_it,
                "adiabatic_active_month_frac": res.adiabatic_active_month_frac,
                "mass_balance_residual_ml": 0.0,
            },
            "limitations": "Zero cooling water does NOT mean zero total facility water (domestic/ancillary water still applies).",
        }

    # Evaporative cooling tower with exact water mass & TDS conservation (V1.7)
    wb = solve_water_recycling_balance(
        WaterBalanceInputs(
            annual_it_mwh=annual_it_mwh,
            pue=pue,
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
        "version": "AEC-PI V1.7",
        "classification": "USER_SCENARIO",
        "cooling_mode": cooling_mode,
        "unit": "ML/year",
        "result": {
            "w_evap_ml": wb.w_evap_ml,
            "w_drift_ml": wb.w_drift_ml,
            "w_blowdown_ml": wb.w_blowdown_ml,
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
        "limitations": "Enforces water mass & dissolved-solids conservation. ZLD turns liquid discharge into evaporation rather than eliminating consumption.",
    }


def run_v1_8_model_comparison(
    city_hub: str = "Navi Mumbai",
    arch_key: str = "adiabatic_air_chiller",
    it_mw: float = 20.0,
    load_frac: float = 0.65,
) -> Dict[str, Any]:
    _check_finite(it_mw, "IT MW", 0.5, 1000.0)
    _check_finite(load_frac, "Load fraction", 0.1, 0.95)
    hubs = load_climate_hubs()
    months = hubs.get(city_hub) or hubs.get("Mumbai") or []
    t_h, rh_h, twb_h, p_h = _synthetic_8760_from_monthly(months)
    arch = FROZEN_ARCHITECTURES.get(arch_key) or FROZEN_ARCHITECTURES["adiabatic_air_chiller"]

    models: List[TransitionModelType] = ["hard_threshold", "piecewise_linear", "smooth_logistic", "psychrometric_coupled"]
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
    # Add simple fixed 0.35 L/kWh reference baseline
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
) -> Dict[str, Any]:
    _check_finite(facility_mwh, "Facility electricity (MWh)", 0.0)
    _check_finite(grid_wcf_cons_l_per_kwh, "Grid water consumption factor", 0.0, 100.0)
    _check_finite(grid_wcf_withdraw_l_per_kwh, "Grid water withdrawal factor", 0.0, 200.0)
    _check_finite(td_loss_pct, "T&D loss (%)", 0.0, 40.0)
    _check_finite(renewable_share_pct, "Renewable share (%)", 0.0, 100.0)
    _check_finite(gw_share_pct, "Groundwater share (%)", 0.0, 100.0)
    _check_finite(planned_it_mw, "Planned IT MW", 0.0, 10000.0)

    gen_mwh = facility_mwh / max(0.5, 1.0 - td_loss_pct / 100.0)
    m5 = {
        "model_id": "M5",
        "classification": "USER_SCENARIO",
        "generation_electricity_mwh": round(gen_mwh, 2),
        "indirect_water_consumption_ml_yr": round(gen_mwh * grid_wcf_cons_l_per_kwh / 1000.0, 3),
        "indirect_water_withdrawal_ml_yr": round(gen_mwh * grid_wcf_withdraw_l_per_kwh / 1000.0, 3),
        "note": "Kept strictly separate from direct on-site water consumption.",
    }

    is_island = state_ut in ISLAND_JURISDICTIONS
    if is_island:
        m6 = {
            "model_id": "M6",
            "classification": "INSUFFICIENT_DATA",
            "message": "Insufficient input data to calculate a reliable estimate — mainland India grid carbon factors do not apply to isolated island grids.",
            "state_ut": state_ut,
        }
    else:
        ef = CEA_V22_FACTORS.get(ef_choice, CEA_V22_FACTORS["weighted_avg"])
        grid_mwh = facility_mwh * (1.0 - renewable_share_pct / 100.0)
        m6 = {
            "model_id": "M6",
            "classification": "USER_SCENARIO",
            "factor_name": f"CEA v22.0 FY 2025-26 ({ef_choice})",
            "ef_tco2_per_mwh": ef,
            "grid_electricity_mwh": round(grid_mwh, 2),
            "scope2_tonnes_co2_yr": round(grid_mwh * ef, 2),
            "note": "Location-based scenario estimate — not an independently audited carbon inventory.",
        }

    if district_extractable_mcm is not None and district_extractable_mcm > 0:
        hyp_gw_mcm = (direct_water_ml_yr * (gw_share_pct / 100.0)) / 1000.0
        base_stage = (district_existing_mcm / district_extractable_mcm * 100.0) if district_existing_mcm is not None else None
        add_pct = (hyp_gw_mcm / district_extractable_mcm) * 100.0
        m7 = {
            "model_id": "M7",
            "classification": "REGIONAL_CONTEXT",
            "hypothetical_gw_demand_mcm_yr": round(hyp_gw_mcm, 5),
            "additional_pct_of_extractable": round(add_pct, 4),
            "baseline_stage_pct": round(base_stage, 2) if base_stage is not None else None,
            "note": "Conditional check only — does NOT assume the facility uses groundwater or prove depletion.",
        }
    else:
        m7 = {
            "model_id": "M7",
            "classification": "INSUFFICIENT_DATA",
            "message": "Select a district with extractable groundwater data to evaluate conditional groundwater share.",
        }

    if planned_it_mw > 0:
        fut_it = planned_it_mw * planned_load * 8760.0
        fut_tot = fut_it * planned_pue
        m8 = {
            "model_id": "M8",
            "classification": "USER_SCENARIO",
            "planned_it_mw": planned_it_mw,
            "future_it_energy_mwh_yr": round(fut_it, 2),
            "future_facility_electricity_mwh_yr": round(fut_tot, 2),
            "future_carbon_tco2_yr": None if is_island else round(fut_tot * CEA_V22_FACTORS["weighted_avg"], 2),
            "note": "Future scenario kept strictly separate from current operating capacity. Not a forecast.",
        }
    else:
        m8 = {
            "model_id": "M8",
            "classification": "INSUFFICIENT_DATA",
            "message": "Enter planned IT capacity (> 0 MW) to explore a future resource scenario.",
        }

    return {"m5_indirect_water": m5, "m6_carbon": m6, "m7_groundwater": m7, "m8_future_demand": m8}


# ---------------------------------------------------------------------------
# Adaptive Evidence & Abstention Evaluator (per facility!)
# ---------------------------------------------------------------------------

def evaluate_facility_abstention(
    ent: Dict[str, Any],
    cap_row: Optional[Dict[str, Any]],
    has_cooling_verified: bool,
    has_metered_elec: bool,
    has_metered_water: bool,
    has_valid_pue: bool,
) -> Dict[str, Any]:
    op_mw = cap_row.get("operational_it_mw") if cap_row else None
    planned_mw = cap_row.get("planned_or_uc_mw") if cap_row else None
    racks = cap_row.get("rack_count") if cap_row else None
    area = cap_row.get("floor_area_sqft") if cap_row else None
    gross_mw = cap_row.get("gross_electrical_mw") if cap_row else None
    is_island = ent.get("state_ut") in ISLAND_JURISDICTIONS
    is_restricted = int(ent.get("is_sensitive_withheld") or 0) == 1

    avail_inputs: List[str] = []
    if op_mw and op_mw > 0:
        avail_inputs.append(f"Operational IT capacity ({op_mw} MW)")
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

    decisions = {
        "M1_capacity": {
            "outcome": "REPORTED_MEASUREMENT" if (op_mw and op_mw > 0) else ("CONDITIONAL_ESTIMATE_RANGE" if has_proxy and not is_restricted else "INSUFFICIENT_DATA"),
            "label": "Reported specification" if (op_mw and op_mw > 0) else ("Estimated range" if has_proxy and not is_restricted else "Insufficient input data"),
            "message": f"{op_mw} MW operational IT capacity reported." if (op_mw and op_mw > 0) else ("Conditional range possible from available proxies." if has_proxy and not is_restricted else "Insufficient input data to estimate IT capacity."),
            "missing": [] if (op_mw and op_mw > 0) else ["Operational IT capacity or independent physical proxy (racks, gross MW, or area)"],
        },
        "M2_electricity": {
            "outcome": "REPORTED_MEASUREMENT" if has_metered_elec else ("CONDITIONAL_ESTIMATE_RANGE" if (op_mw and op_mw > 0 and not is_restricted) else "INSUFFICIENT_DATA"),
            "label": "Reported measurement" if has_metered_elec else ("Estimated range" if (op_mw and op_mw > 0 and not is_restricted) else "Insufficient input data"),
            "message": "Metered facility electricity reported." if has_metered_elec else (
                f"Conditional annual range (load 0.45–0.80, PUE 1.30–1.70): {round(op_mw*0.45*8760*1.30):,}–{round(op_mw*0.80*8760*1.70):,} MWh/yr (scenario only — not actual usage)."
                if (op_mw and op_mw > 0 and not is_restricted)
                else "Insufficient input data to calculate a reliable estimate."
            ),
            "missing": [] if has_metered_elec else ["Average electrical load factor", "Metered operational PUE"] + ([] if (op_mw and op_mw > 0) else ["Operational IT capacity (MW)"]),
        },
        "M4_water": {
            "outcome": "REPORTED_MEASUREMENT" if has_metered_water else "INSUFFICIENT_DATA",
            "label": "Reported measurement" if has_metered_water else "Insufficient input data",
            "message": "Metered facility water reported." if has_metered_water else "Insufficient input data to calculate a reliable water estimate.",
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
        "overall_outcome": "REPORTED_MEASUREMENT" if (has_metered_elec or has_metered_water) else ("CONDITIONAL_ESTIMATE_RANGE" if (op_mw and op_mw > 0 and not is_restricted) else "INSUFFICIENT_DATA"),
        "abstention_message": "Insufficient input data to calculate a reliable estimate.",
        "tip_to_improve": (
            "Knowing the actual operating load would make the electricity estimate much more reliable."
            if (op_mw and op_mw > 0 and not has_metered_elec)
            else "Knowing the verified external cooling system and operating load would substantially improve resource estimates."
        ),
    }
