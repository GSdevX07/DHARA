"""
AEC-PI V1.4 — Nonlinear Coupled Part-Load Commercial Colocation PUE Model (M3_Colocation_V1_4)

Physics grounded in:
  - Schneider Electric / CEC PIER TB-45 / ANSI/ASHRAE 90.4-2022 nonlinear 2N UPS loss curves
  - AHRI 550/590 chiller part-load COP degradation + hourly wet-bulb/dry-bulb condenser lift
  - Hourly air-side / water-side free-cooling economizer switchover
  - Vintage-conditioned fixed parasitic facility overhead (P_fixed / lambda_IT)

Zero tuning on Sify or Singapore target facilities.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class ColoPueV14Result:
    pue_mid: float
    pue_low: float
    pue_high: float
    electrical_overhead_mid: float
    cooling_overhead_mid: float
    fixed_parasitic_mid: float
    economizer_hour_frac: float


def _ups_loss_fraction(lambda_it: float, redundancy: str = "2N", vintage: str = "modern") -> float:
    """
    Nonlinear UPS fractional power loss per unit IT power:
      L_UPS(u) = k0 / u + k1 + k2 * u
    where u = lambda_IT / 2 under 2N redundancy, or u = 0.8 * lambda_IT under N+1.
    Modern static UPS (Schneider Symmetra MW): ~95.0% at 25% load, ~97.4% at 50% load.
    Legacy SCR UPS: ~88% at 25% load, ~92% peak.
    """
    u = max(0.08, (lambda_it / 2.0) if redundancy == "2N" else (0.8 * lambda_it))
    if vintage == "modern":
        k0, k1, k2 = 0.011, 0.014, 0.012
    elif vintage == "standard":
        k0, k1, k2 = 0.020, 0.025, 0.016
    else:  # legacy
        k0, k1, k2 = 0.036, 0.042, 0.022
    return (k0 / u) + k1 + k2 * u


def _hourly_cooling_overhead(
    T_hourly: List[float],
    Twb_hourly: List[float],
    lambda_it: float,
    cooling_type: str = "evaporative_chiller",
    vintage: str = "modern",
) -> tuple[float, float]:
    """
    Hourly chiller + CRAH fan + pump cooling overhead (kW_cooling / kW_IT).
    Includes AHRI 550/590 part-load COP factor PLF(lambda) and free-cooling economizer.
    """
    n = max(1, len(T_hourly))
    # Chiller part-load efficiency factor (peaks near 0.70-0.80, degrades at low load)
    plf = max(0.65, min(1.05, 0.72 + 0.50 * lambda_it - 0.22 * (lambda_it ** 2)))
    vintage_cop_scale = {"modern": 1.05, "standard": 0.92, "legacy": 0.78}[vintage]
    fan_pump_base = {"modern": 0.055, "standard": 0.075, "legacy": 0.095}[vintage]
    # Standby auxiliary pumps/CRAHs scale inversely with partial load
    fan_pump_partload = fan_pump_base * (0.45 + 0.55 / max(0.20, lambda_it))

    cool_sum = 0.0
    econ_hours = 0

    for t_db, t_wb in zip(T_hourly, Twb_hourly):
        if cooling_type == "evaporative_chiller":
            # Water-side economizer when T_wb < 13 C
            if t_wb < 13.0 and vintage != "legacy":
                econ_hours += 1
                chiller_kw_per_kw = 0.035  # pumps + tower fans only
            else:
                # Nominal COP at Twb=24C is ~5.2 (modern), varies inversely with condenser lift
                cop = max(2.6, (5.2 - 0.11 * (t_wb - 24.0)) * vintage_cop_scale * plf)
                chiller_kw_per_kw = 1.0 / cop
        elif cooling_type == "air_cooled_chiller":
            # Air-side / dry-cooler economizer when T_db < 15 C
            if t_db < 15.0 and vintage != "legacy":
                econ_hours += 1
                chiller_kw_per_kw = 0.045
            else:
                # Air-cooled chiller nominal COP at Tdb=30C is ~3.3 (modern)
                cop = max(1.8, (3.3 - 0.075 * (t_db - 30.0)) * vintage_cop_scale * plf)
                chiller_kw_per_kw = 1.0 / cop
        elif cooling_type == "direct_liquid_hpc":
            # Warm-water direct liquid cooling (e.g., Frontier/NREL ESIF): minimal mechanical lift
            econ_hours += 1
            chiller_kw_per_kw = 0.025 + 0.0012 * max(0.0, t_wb - 10.0)
            fan_pump_partload = 0.015
        else:
            raise ValueError(f"Unsupported cooling_type: {cooling_type}")

        cool_sum += chiller_kw_per_kw + fan_pump_partload

    return cool_sum / n, econ_hours / n


def colocation_pue_v1_4(
    T_hourly: List[float],
    Twb_hourly: List[float],
    lambda_it: float = 0.50,
    cooling_type: str = "evaporative_chiller",
    vintage: str = "standard",
    redundancy: str = "2N",
) -> ColoPueV14Result:
    """
    Evaluates midpoint PUE plus physically bounded Low (modern/high-load) and High (legacy/low-load)
    scenario bounds. When lambda_it and vintage are known, interval narrows automatically.
    """
    def _eval(lam: float, vtg: str) -> tuple[float, float, float, float, float]:
        ups_loss = _ups_loss_fraction(lam, redundancy=redundancy, vintage=vtg)
        dist_loss = 0.025 + (0.008 / max(0.20, lam))  # transformer + PDU + cabling
        elec_oh = ups_loss + dist_loss
        cool_oh, econ_frac = _hourly_cooling_overhead(T_hourly, Twb_hourly, lam, cooling_type, vtg)
        # Heat from electrical losses also requires cooling rejection
        cool_oh_coupled = cool_oh * (1.0 + 0.80 * elec_oh)
        fixed_p = {"modern": 0.025, "standard": 0.045, "legacy": 0.070}[vtg] / max(0.20, lam)
        if cooling_type == "direct_liquid_hpc":
            elec_oh *= 0.45
            fixed_p = 0.012 / max(0.25, lam)
        return 1.0 + elec_oh + cool_oh_coupled + fixed_p, elec_oh, cool_oh_coupled, fixed_p, econ_frac

    pue_mid, elec_m, cool_m, fix_m, econ_f = _eval(lambda_it, vintage)
    pue_lo, _, _, _, _ = _eval(min(0.85, lambda_it + 0.20), "modern")
    pue_hi, _, _, _, _ = _eval(max(0.25, lambda_it - 0.20), "legacy" if vintage != "modern" else "standard")

    return ColoPueV14Result(
        pue_mid=round(pue_mid, 4),
        pue_low=round(min(pue_lo, pue_mid), 4),
        pue_high=round(max(pue_hi, pue_mid), 4),
        electrical_overhead_mid=round(elec_m, 4),
        cooling_overhead_mid=round(cool_m, 4),
        fixed_parasitic_mid=round(fix_m, 4),
        economizer_hour_frac=round(econ_f, 4),
    )
