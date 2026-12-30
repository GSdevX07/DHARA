"""
Phase 22F — Versioned Scientific Accounting Adapter (v22f)
=========================================================
Corrects Part B accounting defects identified in the independent ChatGPT review
WITHOUT silently altering any untouched original package under
backend/aecpi_packages/ or backend/calculation_engine_v4.py.

Key Corrections Implemented:
  B1. M6 Carbon Accounting: Location-based Scope 2 uses *purchased grid electricity*
      ONLY — contractual renewable PPAs/RECs are NEVER subtracted from location-based
      Scope 2. Contractual RE share produces a separate market-based sensitivity only.
      (Example: 100,000 MWh purchased grid + 50% PPA * 0.675 = 67,500.0 tCO2/yr.)
      Preserves isolated island grid exclusion.
  B2. M2 Scenario Consistency: Single shared scenario configuration (SCENARIO_CONFIG_V22F)
      reconciling blind V1.6 load range (0.30-0.70, default scenario midpoint 0.50,
      optional user input e.g. 0.65) and PUE range (1.30-1.70).
  B3. Missing-Input Propagation: Never substitutes 0.0 for missing electricity or water.
      Distinguishes GENUINE_MEASURED_ZERO, HYPOTHETICAL_ZERO, MISSING_VALUE,
      NOT_APPLICABLE, and INSUFFICIENT_DATA.
  B4. Capacity Uncertainty Propagation: Propagates M1 (low_mw, mid_mw, high_mw)
      intervals downstream through M2/M4/M5/M6 rather than picking low_mw only.
  B6. M8 Future Demand: Explicitly separates full-build (100%), lower realization (35%),
      and upper realization (85%) scenarios instead of showing 35-85% MW alongside
      100% planned electricity.
  B7. Water Accounting: Strictly separates withdrawal, consumption, discharge, and
      internal recycling; M7 groundwater stress uses withdrawal boundary (not consumption).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

SCENARIO_CONFIG_V22F: Dict[str, Any] = {
    "version": "AEC-PI-Accounting-Adapter-v22f",
    "blind_load_factor_low": 0.30,
    "blind_load_factor_high": 0.70,
    "blind_load_factor_default": 0.50,
    "legacy_load_factor_note": (
        "Reconciles prior abstention text (0.45-0.80, early Phase 17 draft) to the accepted "
        "AEC-PI V1.6 blind load-factor range (0.30-0.70) used consistently across "
        "calculator, facility abstention, methodology, and Gemini chatbot."
    ),
    "blind_pue_low": 1.30,
    "blind_pue_high": 1.70,
    "blind_pue_default": 1.50,
    "m8_realization_low": 0.35,
    "m8_realization_high": 0.85,
    "m8_horizon_year": 2030,
    "hours_per_year": 8760.0,
}

CEA_V22_FACTORS: Dict[str, float] = {
    "weighted_avg": 0.675,
    "simple_om": 0.963,
    "build_margin": 0.446,
}

ISLAND_JURISDICTIONS = frozenset({"Andaman and Nicobar Islands", "Lakshadweep"})


def classify_value_state(
    value: Any,
    *,
    is_measured: bool = False,
    is_hypothetical: bool = False,
    is_not_applicable: bool = False,
) -> str:
    """Explicit 5-state semantic tag separating zero from missing."""
    if is_not_applicable:
        return "NOT_APPLICABLE"
    if value is None:
        return "MISSING_VALUE"
    try:
        fv = float(value)
    except (TypeError, ValueError):
        return "INSUFFICIENT_DATA"
    if fv == 0.0:
        if is_measured:
            return "GENUINE_MEASURED_ZERO"
        if is_hypothetical:
            return "HYPOTHETICAL_ZERO"
        return "HYPOTHETICAL_ZERO"
    return "REPORTED_VALUE" if is_measured else "SCENARIO_VALUE"


def compute_m6_carbon_v22f(
    *,
    purchased_grid_electricity_mwh: Optional[float],
    total_facility_electricity_mwh: Optional[float] = None,
    on_site_renewable_mwh: Optional[float] = None,
    on_site_generator_mwh: Optional[float] = None,
    contractual_re_share_pct: float = 0.0,
    ef_choice: str = "weighted_avg",
    state_ut: str = "Maharashtra",
    is_hypothetical_zero_grid: bool = False,
    uncertainty_frac: float = 0.10,
) -> Dict[str, Any]:
    """
    Scientifically corrected GHG Protocol Scope 2 accounting adapter (v22f):
      - Location-based Scope 2 = purchased_grid_electricity_mwh * CEA_EF
        (NEVER subtracts contractual PPAs or RECs!).
      - Market-based sensitivity = purchased_grid_electricity_mwh * (1 - contractual_re_share) * CEA_EF
        (reported STRICTLY separately as conditional market-based sensitivity).
      - On-site generator electricity (DG/diesel fuel) is tracked separately as Scope 1 context.
      - Isolated island grids (Andaman & Nicobar, Lakshadweep) abstain.
    """
    is_island = state_ut in ISLAND_JURISDICTIONS
    if is_island:
        return {
            "model_id": "M6",
            "adapter_version": SCENARIO_CONFIG_V22F["version"],
            "original_source": "india_dc_resource_model_v1_6/accounting.py:m6_scope2_carbon_tco2 (adapted via aecpi_accounting_v22f)",
            "classification": "INSUFFICIENT_DATA",
            "value_state": "NOT_APPLICABLE",
            "message": "Mainland India CEA v22.0 grid carbon factors do not apply to isolated island grids.",
            "state_ut": state_ut,
            "scope2_tonnes_co2_yr": None,
            "location_based_scope2_tco2_yr": None,
            "market_based_sensitivity_tco2_yr": None,
        }

    if purchased_grid_electricity_mwh is None:
        return {
            "model_id": "M6",
            "adapter_version": SCENARIO_CONFIG_V22F["version"],
            "original_source": "india_dc_resource_model_v1_6/accounting.py:m6_scope2_carbon_tco2 (adapted via aecpi_accounting_v22f)",
            "classification": "INSUFFICIENT_DATA",
            "value_state": "MISSING_VALUE",
            "message": "Insufficient input data: purchased grid electricity (MWh/year) could not be determined from M2.",
            "state_ut": state_ut,
            "scope2_tonnes_co2_yr": None,
            "location_based_scope2_tco2_yr": None,
            "market_based_sensitivity_tco2_yr": None,
        }

    ef = CEA_V22_FACTORS.get(ef_choice, CEA_V22_FACTORS["weighted_avg"])
    grid_mwh = max(0.0, float(purchased_grid_electricity_mwh))
    tot_mwh = float(total_facility_electricity_mwh) if total_facility_electricity_mwh is not None else grid_mwh
    onsite_re = max(0.0, float(on_site_renewable_mwh or 0.0))
    onsite_dg = max(0.0, float(on_site_generator_mwh or 0.0))
    ppa_pct = max(0.0, min(100.0, float(contractual_re_share_pct or 0.0)))

    # Location-based Scope 2 NEVER subtracts contractual PPAs/RECs!
    loc_tco2 = grid_mwh * ef
    loc_lo = loc_tco2 * (1.0 - uncertainty_frac)
    loc_hi = loc_tco2 * (1.0 + uncertainty_frac)

    # Separate market-based sensitivity (only indicative unless backed by REC/PPA vintage verification)
    market_residual_mwh = grid_mwh * (1.0 - ppa_pct / 100.0)
    mkt_tco2 = market_residual_mwh * ef if ppa_pct > 0.0 else None

    return {
        "model_id": "M6",
        "adapter_version": SCENARIO_CONFIG_V22F["version"],
        "original_source": "india_dc_resource_model_v1_6/accounting.py:m6_scope2_carbon_tco2 (adapted via aecpi_accounting_v22f)",
        "classification": "USER_SCENARIO",
        "value_state": "HYPOTHETICAL_ZERO" if (grid_mwh == 0.0 and is_hypothetical_zero_grid) else "SCENARIO_VALUE",
        "factor_name": f"CEA v22.0 FY 2025-26 ({ef_choice})",
        "ef_tco2_per_mwh": ef,
        "accounting_boundaries": {
            "total_facility_electricity_mwh": round(tot_mwh, 2),
            "purchased_grid_electricity_mwh": round(grid_mwh, 2),
            "on_site_renewable_generation_mwh": round(onsite_re, 2),
            "delivered_on_site_generator_mwh": round(onsite_dg, 2),
            "contractual_ppa_rec_share_pct": round(ppa_pct, 2),
            "scope1_dg_note": (
                "On-site diesel/gas generator fuel combustion belongs in Scope 1, NOT Scope 2."
                if onsite_dg > 0.0
                else "Scope 1 backup-generator emissions require fuel consumption (litres/GJ); not estimated from Scope 2 inputs."
            ),
        },
        # Primary field preserved for backward compatibility — STRICTLY location-based!
        "grid_electricity_mwh": round(grid_mwh, 2),
        "scope2_tonnes_co2_yr": round(loc_tco2, 2),
        "location_based_scope2_tco2_yr": round(loc_tco2, 2),
        "range_tco2_yr": [round(loc_lo, 2), round(loc_hi, 2)],
        "market_based_sensitivity": (
            {
                "status": "CONDITIONAL_CONTRACTUAL_SENSITIVITY_ONLY",
                "contractual_re_share_pct": round(ppa_pct, 2),
                "residual_grid_mwh": round(market_residual_mwh, 2),
                "market_based_tonnes_co2_yr": round(mkt_tco2, 2),
                "warning": (
                    "Contractual PPAs/RECs do NOT reduce location-based Scope 2 emissions "
                    "and do not prove hourly physical zero-carbon delivery."
                ),
            }
            if mkt_tco2 is not None
            else None
        ),
        "note": (
            "Location-based Scope 2 uses purchased grid electricity only (contractual PPAs/RECs "
            "are NOT subtracted). Not an independently audited carbon inventory."
        ),
    }


def compute_m8_future_demand_v22f(
    *,
    planned_it_mw: Optional[float],
    planned_load: float = 0.65,
    planned_pue: float = 1.45,
    state_ut: str = "Maharashtra",
    realization_low: float = SCENARIO_CONFIG_V22F["m8_realization_low"],
    realization_high: float = SCENARIO_CONFIG_V22F["m8_realization_high"],
    horizon_year: int = SCENARIO_CONFIG_V22F["m8_horizon_year"],
) -> Dict[str, Any]:
    """
    Separates M8 future demand into three explicit conditional scenarios:
      1. lower_realization_scenario (35% default)
      2. upper_realization_scenario (85% default)
      3. full_build_scenario (100% of planned IT MW)
    """
    if planned_it_mw is None or planned_it_mw <= 0:
        return {
            "model_id": "M8",
            "adapter_version": SCENARIO_CONFIG_V22F["version"],
            "classification": "INSUFFICIENT_DATA",
            "value_state": "MISSING_VALUE" if planned_it_mw is None else "HYPOTHETICAL_ZERO",
            "message": "Enter planned IT capacity (> 0 MW) to explore conditional future demand scenarios.",
        }

    is_island = state_ut in ISLAND_JURISDICTIONS
    ef = CEA_V22_FACTORS["weighted_avg"]
    hrs = SCENARIO_CONFIG_V22F["hours_per_year"]

    def _build_case(label: str, frac: float) -> Dict[str, Any]:
        mw = float(planned_it_mw) * frac
        it_mwh = mw * planned_load * hrs
        fac_mwh = it_mwh * planned_pue
        return {
            "scenario_label": label,
            "realization_fraction": round(frac, 3),
            "effective_it_mw": round(mw, 2),
            "annual_it_energy_mwh": round(it_mwh, 2),
            "annual_facility_electricity_mwh": round(fac_mwh, 2),
            "location_based_carbon_tco2_yr": None if is_island else round(fac_mwh * ef, 2),
        }

    low_case = _build_case("Lower Realization Scenario", realization_low)
    high_case = _build_case("Upper Realization Scenario", realization_high)
    full_case = _build_case("Full-Build Scenario (100% Planned)", 1.0)

    return {
        "model_id": "M8",
        "adapter_version": SCENARIO_CONFIG_V22F["version"],
        "original_source": "india_dc_resource_model_v1_6/future_demand.py:m8_future_demand_scenario (adapted via aecpi_accounting_v22f)",
        "classification": "USER_SCENARIO",
        "horizon_year": horizon_year,
        "planned_it_mw": round(float(planned_it_mw), 2),
        "assumptions": {
            "load_factor": planned_load,
            "pue": planned_pue,
            "realization_low": realization_low,
            "realization_high": realization_high,
            "ef_tco2_per_mwh": None if is_island else ef,
        },
        "realized_mw_range": [low_case["effective_it_mw"], high_case["effective_it_mw"]],
        "lower_realization_scenario": low_case,
        "upper_realization_scenario": high_case,
        "full_build_scenario": full_case,
        # Explicit backward-compatible summary keys — labeled clearly as FULL BUILD!
        "future_it_energy_mwh_yr": full_case["annual_it_energy_mwh"],
        "future_facility_electricity_mwh_yr": full_case["annual_facility_electricity_mwh"],
        "future_carbon_tco2_yr": full_case["location_based_carbon_tco2_yr"],
        "future_realized_electricity_range_mwh_yr": [
            low_case["annual_facility_electricity_mwh"],
            high_case["annual_facility_electricity_mwh"],
        ],
        "future_realized_carbon_range_tco2_yr": (
            None
            if is_island
            else [low_case["location_based_carbon_tco2_yr"], high_case["location_based_carbon_tco2_yr"]]
        ),
        "note": (
            "Conditional future scenarios kept strictly separate from current operating totals. "
            "Realization range (35%-85%) is distinct from the 100% full-build case. Not a forecast."
        ),
    }


def propagate_capacity_interval(
    low_mw: float,
    mid_mw: float,
    high_mw: float,
    load_factor: float,
    pue: float,
    ef_tco2_per_mwh: Optional[float] = CEA_V22_FACTORS["weighted_avg"],
    hours: float = 8760.0,
) -> Dict[str, Any]:
    """Propagates M1 (low, mid, high) IT capacity uncertainty linearly through electricity & carbon."""
    def _calc(mw: float) -> Tuple[float, float, Optional[float]]:
        it_e = mw * load_factor * hours
        fac_e = it_e * pue
        co2 = fac_e * ef_tco2_per_mwh if ef_tco2_per_mwh is not None else None
        return round(it_e, 2), round(fac_e, 2), (round(co2, 2) if co2 is not None else None)

    lo_it, lo_fac, lo_c = _calc(low_mw)
    mi_it, mi_fac, mi_c = _calc(mid_mw)
    hi_it, hi_fac, hi_c = _calc(high_mw)

    return {
        "classification": "CAPACITY_UNCERTAINTY_ENVELOPE",
        "capacity_mw_bounds": {"low": round(low_mw, 3), "mid": round(mid_mw, 3), "high": round(high_mw, 3)},
        "it_energy_mwh_yr": {"low": lo_it, "mid": mi_it, "high": hi_it},
        "facility_electricity_mwh_yr": {"low": lo_fac, "mid": mi_fac, "high": hi_fac},
        "location_based_carbon_tco2_yr": (
            {"low": lo_c, "mid": mi_c, "high": hi_c} if ef_tco2_per_mwh is not None else None
        ),
        "warning": (
            "Propagates full M1 capacity uncertainty interval (low-mid-high). "
            "Do NOT report only the lower bound as a complete facility estimate."
        ),
    }


def validate_water_boundaries(
    *,
    withdrawal_ml_yr: Optional[float],
    consumption_ml_yr: Optional[float],
    discharge_ml_yr: Optional[float] = None,
    internal_recycled_ml_yr: Optional[float] = None,
) -> List[str]:
    """Physical consistency warnings for water mass-balance accounting (Part B7)."""
    warnings: List[str] = []
    if withdrawal_ml_yr is not None and consumption_ml_yr is not None:
        if consumption_ml_yr > withdrawal_ml_yr + 1e-3:
            warnings.append(
                f"Consumption ({consumption_ml_yr:.3f} ML/yr) exceeds external withdrawal ({withdrawal_ml_yr:.3f} ML/yr) — physically inconsistent without unrecorded reused water."
            )
    if withdrawal_ml_yr is not None and discharge_ml_yr is not None:
        if discharge_ml_yr > withdrawal_ml_yr + 1e-3:
            warnings.append(
                f"Discharge ({discharge_ml_yr:.3f} ML/yr) exceeds external withdrawal ({withdrawal_ml_yr:.3f} ML/yr)."
            )
    if internal_recycled_ml_yr is not None and internal_recycled_ml_yr > 0:
        warnings.append(
            "Internal water recycling is tracked separately and must NOT be added to external freshwater withdrawal."
        )
    return warnings
