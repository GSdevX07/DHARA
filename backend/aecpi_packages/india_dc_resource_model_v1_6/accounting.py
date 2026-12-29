"""
accounting.py — Level A metered accounting (with reporting-period guard),
M5 indirect power-generation water, M6 mainland Scope 2 carbon (with island-grid
exclusion), and M7 CGWB 2025 categorical groundwater stress.
"""

from dataclasses import dataclass
from typing import Optional, Tuple
import math

# CEA CO2 Baseline Database v22.0 (Aug 2026) FY 2025-26 mainland grid factors (tCO2/MWh)
CEA_FY25_26_WEIGHTED_AVG = 0.675
CEA_FY25_26_SIMPLE_OM = 0.963
CEA_FY25_26_BUILD_MARGIN = 0.446

# M5 indirect power-generation water bounds for Indian grid mix (m^3 / MWh)
# Grounded in MoEFCC S.O. 3305(E) (<= 3.0-3.5 m^3/MWh thermal) weighted by ~73% thermal share
# and NREL/TP-6A20-50900 (Macknick et al.) thermal consumption vs withdrawal ranges.
M5_INDIRECT_CONS_LOW_M3_MWH = 0.60
M5_INDIRECT_CONS_MID_M3_MWH = 1.45
M5_INDIRECT_CONS_HIGH_M3_MWH = 2.60
M5_INDIRECT_WITHDR_LOW_M3_MWH = 1.20
M5_INDIRECT_WITHDR_HIGH_M3_MWH = 3.50


@dataclass(frozen=True)
class MeteredAccountingResult:
    pue: float
    wue_cons_l_kwh_it: float
    wue_withdr_l_kwh_it: float
    scope2_carbon_tco2: Optional[float]
    reporting_period: str
    island_grid_excluded: bool


def level_a_metered_accounting(
    it_mwh: float,
    facility_mwh: float,
    water_withdrawal_m3: float,
    water_discharge_m3: float,
    elec_period: str,
    water_period: str,
    is_island_grid: bool = False,
    grid_ef_tco2_mwh: float = CEA_FY25_26_WEIGHTED_AVG,
) -> MeteredAccountingResult:
    """
    Exact Level A direct accounting when facility-level metered electricity and
    water are observed for the SAME reporting period.
    Enforces:
      - Reporting-period compatibility (elec_period == water_period)
      - Energy conservation (facility_mwh >= it_mwh > 0)
      - Water mass balance (water_withdrawal_m3 >= water_discharge_m3 >= 0)
      - Island-grid carbon exclusion (returns None for scope2_carbon_tco2)
    """
    if elec_period.strip() != water_period.strip():
        raise ValueError(
            f"Reporting-period mismatch: electricity='{elec_period}' vs water='{water_period}'."
        )
    if not (math.isfinite(it_mwh) and math.isfinite(facility_mwh) and it_mwh > 0.0):
        raise ValueError("it_mwh must be positive and finite.")
    if facility_mwh < it_mwh:
        raise ValueError("Energy conservation violated: facility_mwh < it_mwh (PUE < 1).")
    if not (math.isfinite(water_withdrawal_m3) and math.isfinite(water_discharge_m3)):
        raise ValueError("Water volumes must be finite.")
    if water_withdrawal_m3 < 0.0 or water_discharge_m3 < 0.0:
        raise ValueError("Water volumes cannot be negative.")
    if water_discharge_m3 > water_withdrawal_m3:
        raise ValueError("Water mass balance violated: discharge > withdrawal.")

    pue = facility_mwh / it_mwh
    cons_m3 = water_withdrawal_m3 - water_discharge_m3
    # 1 m^3 / 1 MWh == 1,000 L / 1,000 kWh == 1.0 L/kWh
    wue_cons = cons_m3 / it_mwh
    wue_withdr = water_withdrawal_m3 / it_mwh
    carbon = None if is_island_grid else (facility_mwh * grid_ef_tco2_mwh)

    return MeteredAccountingResult(
        pue=pue,
        wue_cons_l_kwh_it=wue_cons,
        wue_withdr_l_kwh_it=wue_withdr,
        scope2_carbon_tco2=carbon,
        reporting_period=elec_period.strip(),
        island_grid_excluded=is_island_grid,
    )


def m5_indirect_grid_water_m3(
    elec_low_mwh: float, elec_high_mwh: float
) -> Tuple[float, float, float, float]:
    """
    Indirect (off-site power-generation) water footprint in m^3/yr.
    Returns (cons_low_m3, cons_high_m3, withdr_low_m3, withdr_high_m3).
    Strictly separated from on-site direct cooling water.
    """
    if elec_low_mwh < 0.0 or elec_high_mwh < elec_low_mwh:
        raise ValueError("Invalid electricity bounds for M5 indirect water.")
    return (
        elec_low_mwh * M5_INDIRECT_CONS_LOW_M3_MWH,
        elec_high_mwh * M5_INDIRECT_CONS_HIGH_M3_MWH,
        elec_low_mwh * M5_INDIRECT_WITHDR_LOW_M3_MWH,
        elec_high_mwh * M5_INDIRECT_WITHDR_HIGH_M3_MWH,
    )


def m6_scope2_carbon_tco2(
    elec_low_mwh: float,
    elec_mid_mwh: Optional[float],
    elec_high_mwh: float,
    is_island_grid: bool,
    ef_tco2_mwh: float = CEA_FY25_26_WEIGHTED_AVG,
) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[str]]:
    """
    M6 location-based Scope 2 electricity emissions (tCO2/yr).
    Hard-excludes isolated Indian island grids (Andaman & Nicobar, Lakshadweep).
    """
    if is_island_grid:
        return (
            None,
            None,
            None,
            "ISLAND_GRID_EXCLUDED: Isolated diesel/hybrid island grid; CEA mainland EF (0.675 tCO2/MWh) is inapplicable.",
        )
    if elec_low_mwh < 0.0 or elec_high_mwh < elec_low_mwh or ef_tco2_mwh < 0.0:
        raise ValueError("Invalid non-negative bounds for M6 Scope 2 carbon.")
    return (
        elec_low_mwh * ef_tco2_mwh,
        (elec_mid_mwh * ef_tco2_mwh) if elec_mid_mwh is not None else None,
        elec_high_mwh * ef_tco2_mwh,
        None,
    )


def m7_groundwater_stress_classification(cgwb_category: Optional[str]) -> Tuple[str, str]:
    """
    M7 categorical CGWB 2025 regional groundwater stress classification.
    Never produces numeric aquifer depletion volumes without metered borehole data.
    """
    if not cgwb_category or not cgwb_category.strip():
        return (
            "UNMAPPED_DISTRICT_STRESS",
            "District not linked to CGWB 2025 stress block; numeric groundwater extraction is not estimated.",
        )
    cat = cgwb_category.strip()
    return (
        cat,
        f"CGWB 2025 categorical regional stress='{cat}'. Conditional regional stress context only; does not infer facility borehole usage.",
    )
