"""
future_demand.py — M8: Future Resource Demand (Unvalidated Conditional Scenario Model).
Strictly separated from the Adaptive Abstention Governance Component (abstention.py).
"""
from dataclasses import dataclass
from typing import Dict
from .proxies import compare_m2_electricity_models
from .accounting import m6_scope2_carbon_tco2, m5_indirect_grid_water_m3


@dataclass(frozen=True)
class FutureDemandScenario:
    horizon_year: int
    announced_mw: float
    realization_fraction_low: float
    realization_fraction_high: float
    effective_mw_low: float
    effective_mw_high: float
    electricity_gwh_low: float
    electricity_gwh_high: float
    scope2_mtco2_low: float
    scope2_mtco2_high: float
    validation_status: str


def m8_future_demand_scenario(
    announced_mw: float,
    horizon_year: int = 2030,
    realization_low: float = 0.35,
    realization_high: float = 0.85,
) -> FutureDemandScenario:
    """
    M8 conditional future electricity and carbon scenario for announced/under-construction
    capacity. Explicitly marked UNVALIDATED_CONDITIONAL_SCENARIO_MODEL because historical
    multi-year Indian commissioning realization curves are not empirically observed.
    """
    if announced_mw <= 0.0 or not (0.0 < realization_low <= realization_high <= 1.0):
        raise ValueError("Invalid future capacity or realization bounds.")
    mw_lo = announced_mw * realization_low
    mw_hi = announced_mw * realization_high
    e_lo = compare_m2_electricity_models(mw_lo)["coupled_affine_legacy_inclusive"].low_mwh / 1e3
    e_hi = compare_m2_electricity_models(mw_hi)["coupled_affine_legacy_inclusive"].high_mwh / 1e3
    c_lo, _, c_hi, _ = m6_scope2_carbon_tco2(e_lo * 1e3, None, e_hi * 1e3, is_island_grid=False)
    return FutureDemandScenario(
        horizon_year=horizon_year,
        announced_mw=announced_mw,
        realization_fraction_low=realization_low,
        realization_fraction_high=realization_high,
        effective_mw_low=round(mw_lo, 2),
        effective_mw_high=round(mw_hi, 2),
        electricity_gwh_low=round(e_lo, 2),
        electricity_gwh_high=round(e_hi, 2),
        scope2_mtco2_low=round(c_lo / 1e6, 3),
        scope2_mtco2_high=round(c_hi / 1e6, 3),
        validation_status="UNVALIDATED_CONDITIONAL_SCENARIO_MODEL_INSUFFICIENT_HISTORICAL_DATA",
    )
