"""
AEC-PI V1.4 — Multi-Component Psychrometric & Mass-Balance Direct Water Model (M4_V1_4)

Strictly separates four incompatible water boundaries:
  1. Cooling-only evaporative consumption (W_cool_cons, L/kWh_IT)
  2. Humidification consumption (W_humid_cons, L/kWh_IT, active when T_dp < 5.5 C)
  3. Non-cooling facility consumption (W_noncool_cons = Q_fixed_ML / E_MWh, capturing
     scale-dependent domestic/sanitary/landscaping/commissioning overhead)
  4. Total facility withdrawal (W_withdr = (W_cool_cons + W_humid_cons)/R_cw + W_noncool_withdr)
     and water discharge (W_disch = W_withdr - W_cons).

All physical constants are literature-grounded BEFORE out-of-sample testing (zero target fitting).
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import math


def latent_heat_vaporization_kj_per_kg(t_wb_c: float) -> float:
    """Water latent heat of vaporization h_fg(T) in kJ/kg (ASHRAE Fundamentals)."""
    return max(2250.0, 2500.8 - 2.36 * t_wb_c)


@dataclass(frozen=True)
class WaterV14Result:
    cooling_architecture: str
    cooling_cons_l_per_kwh_it: float
    humid_cons_l_per_kwh_it: float
    noncool_cons_l_per_kwh_total: float
    total_cons_l_per_kwh_total: float
    total_cons_low: float
    total_cons_high: float
    total_withdr_l_per_kwh_total: float
    total_withdr_low: float
    total_withdr_high: float
    implied_cw_ratio: float
    evap_active_hour_frac: float
    humid_active_hour_frac: float


def direct_water_v1_4(
    T_hourly: List[float],
    Twb_hourly: List[float],
    Tdp_hourly: List[float],
    cooling_architecture: str = "direct_evap_adiabatic",
    pue_assumed: float = 1.10,
    annual_elec_mwh: Optional[float] = None,
    t_act_c: float = 24.0,
    eta_evap: float = 0.85,
    delta_t_rack_c: float = 12.0,
    phi_pad_share: float = 0.55,
    coc: float = 4.5,
    ro_recovery: float = 0.72,
    q_fixed_cons_ml_yr: float = 15.0,
    q_fixed_withdr_ml_yr: float = 25.0,
) -> WaterV14Result:
    """
    Hourly psychrometric + mass-balance direct water model (M4_V1_4).
    Outputs BOTH total-electricity-basis consumption and withdrawal (L/kWh_total)
    for exact boundary alignment with Meta CY2025, Microsoft FY2025, and Google CY2025.
    """
    n = max(1, len(T_hourly))
    # Default mature hyperscale energy scale if annual_elec_mwh is omitted
    e_mwh = max(10_000.0, float(annual_elec_mwh)) if annual_elec_mwh is not None else 1_000_000.0

    # 1. Hourly cooling evaporative consumption (L/kWh_IT) & humidification
    cool_sum = 0.0
    cool_low_sum = 0.0
    cool_high_sum = 0.0
    humid_sum = 0.0
    evap_hours = 0
    humid_hours = 0

    for t_db, t_wb, t_dp in zip(T_hourly, Twb_hourly, Tdp_hourly):
        h_fg = latent_heat_vaporization_kj_per_kg(t_wb)
        full_latent_l_kwh = 3600.0 / h_fg  # ~1.48 L/kWh_IT

        if cooling_architecture == "direct_evap_adiabatic":
            # Midpoint (T_act = 24 C), Low (T_act = 26 C, phi=0.40), High (T_act = 21 C, phi=0.70)
            def _adiab(t_a: float, phi: float) -> float:
                if t_db <= t_a:
                    return 0.0
                dt_evap = eta_evap * max(0.0, min(t_db - t_wb, t_db - t_a))
                f_lat = min(1.0, dt_evap / delta_t_rack_c)
                return full_latent_l_kwh * f_lat * phi

            w_mid = _adiab(t_act_c, phi_pad_share)
            w_lo = _adiab(t_act_c + 2.0, max(0.35, phi_pad_share - 0.15))
            w_hi = _adiab(t_act_c - 3.0, min(0.75, phi_pad_share + 0.15))
            if w_mid > 0:
                evap_hours += 1
            cool_sum += w_mid
            cool_low_sum += w_lo
            cool_high_sum += w_hi

        elif cooling_architecture == "evaporative_cooling_tower":
            # Wet-tower latent share rises smoothly with wet-bulb temperature (ASHRAE / DOE FEMP)
            # f_evap ~ 0.65 at cool Twb (5 C) to 0.88 at tropical Twb (27 C)
            f_evap = max(0.60, min(0.90, 0.62 + 0.010 * max(0.0, t_wb)))
            heat_mult = 1.0 + max(0.05, pue_assumed - 1.0) * 0.65
            w_mid = full_latent_l_kwh * f_evap * heat_mult
            cool_sum += w_mid
            cool_low_sum += w_mid * 0.85
            cool_high_sum += w_mid * 1.15
            evap_hours += 1

        elif cooling_architecture == "air_cooled_dry":
            # Closed-loop / dry air-cooled chillers: zero evaporative cooling water
            pass
        else:
            raise ValueError(f"Unsupported cooling_architecture: {cooling_architecture}")

        # Winter/dry-air intake humidification when T_dp < 5.5 C (ASHRAE lower dew point)
        if t_dp < 5.5 and cooling_architecture != "evaporative_cooling_tower":
            humid_hours += 1
            humid_sum += 0.035 * min(1.0, (5.5 - t_dp) / 15.0)

    w_cool_it = cool_sum / n
    w_cool_lo_it = cool_low_sum / n
    w_cool_hi_it = cool_high_sum / n
    w_humid_it = humid_sum / n

    # Convert IT-basis cooling/humidification to Total-Electricity-basis (divide by PUE)
    w_cool_tot = w_cool_it / pue_assumed
    w_cool_lo_tot = w_cool_lo_it / pue_assumed
    w_cool_hi_tot = w_cool_hi_it / pue_assumed
    w_humid_tot = w_humid_it / pue_assumed

    # 3. Scale-dependent non-cooling domestic/sanitary/commissioning overhead
    # L/kWh = ML * 1000 / MWh
    w_noncool_cons = (q_fixed_cons_ml_yr * 1000.0) / e_mwh
    w_noncool_cons_lo = (q_fixed_cons_ml_yr * 0.40 * 1000.0) / e_mwh
    w_noncool_cons_hi = (q_fixed_cons_ml_yr * 2.00 * 1000.0) / e_mwh

    # Cap extreme commissioning ratio cleanly at 1.5 L/kWh non-cooling to prevent 1/0 blowup
    w_noncool_cons = min(1.50, w_noncool_cons)
    w_noncool_cons_lo = min(0.80, w_noncool_cons_lo)
    w_noncool_cons_hi = min(2.50, w_noncool_cons_hi)

    if cooling_architecture == "air_cooled_dry":
        # Air-cooled facilities have minimal domestic/sanitary consumption (~0.005-0.025 L/kWh)
        w_noncool_cons = min(0.04, (5.0 * 1000.0) / e_mwh)
        w_noncool_cons_lo = min(0.02, (2.0 * 1000.0) / e_mwh)
        w_noncool_cons_hi = min(0.08, (12.0 * 1000.0) / e_mwh)
        w_humid_tot *= 0.25

    total_cons = w_cool_tot + w_humid_tot + w_noncool_cons
    total_cons_lo = w_cool_lo_tot + 0.5 * w_humid_tot + w_noncool_cons_lo
    total_cons_hi = w_cool_hi_tot + 1.5 * w_humid_tot + w_noncool_cons_hi

    # 4. Withdrawal boundary (adding blowdown / RO reject / non-cooling sewer discharge)
    if cooling_architecture == "evaporative_cooling_tower":
        # Exact CoC solids conservation: W_withdr / W_cons = CoC / (CoC - 1) + drift (~0.005)
        withdr_mult = coc / (coc - 1.0) + 0.005
        withdr_mult_lo = 6.0 / 5.0 + 0.005   # High CoC = 6
        withdr_mult_hi = 3.0 / 2.0 + 0.010   # Low CoC = 3 (hard water)
        w_noncool_withdr = (q_fixed_withdr_ml_yr * 1000.0) / e_mwh
        total_withdr = (w_cool_tot + w_humid_tot) * withdr_mult + w_noncool_withdr
        total_withdr_lo = (w_cool_lo_tot + 0.5 * w_humid_tot) * withdr_mult_lo + 0.4 * w_noncool_withdr
        total_withdr_hi = (w_cool_hi_tot + 1.5 * w_humid_tot) * withdr_mult_hi + 2.0 * w_noncool_withdr
    elif cooling_architecture == "direct_evap_adiabatic":
        # Direct-evap pads + RO feedwater treatment + flush/bleed: R_RO ~ 0.72 [0.55, 0.85]
        w_noncool_withdr = min(2.0, (q_fixed_withdr_ml_yr * 1000.0) / e_mwh)
        total_withdr = (w_cool_tot + w_humid_tot) / ro_recovery + w_noncool_withdr
        total_withdr_lo = (w_cool_lo_tot + 0.5 * w_humid_tot) / 0.85 + 0.4 * w_noncool_withdr
        total_withdr_hi = (w_cool_hi_tot + 1.5 * w_humid_tot) / 0.50 + 2.5 * w_noncool_withdr
    else:
        # Air-cooled dry: withdrawal is domestic + minor RO/sanitary (~0.015-0.06 L/kWh)
        w_noncool_withdr = min(0.08, (15.0 * 1000.0) / e_mwh)
        total_withdr = w_humid_tot / 0.75 + w_noncool_withdr
        total_withdr_lo = 0.008
        total_withdr_hi = max(0.060, total_withdr * 2.0)

    cw_ratio = (total_cons / total_withdr) if total_withdr > 1e-9 else 0.0

    return WaterV14Result(
        cooling_architecture=cooling_architecture,
        cooling_cons_l_per_kwh_it=round(w_cool_it, 4),
        humid_cons_l_per_kwh_it=round(w_humid_it, 4),
        noncool_cons_l_per_kwh_total=round(w_noncool_cons, 4),
        total_cons_l_per_kwh_total=round(total_cons, 4),
        total_cons_low=round(total_cons_lo, 4),
        total_cons_high=round(total_cons_hi, 4),
        total_withdr_l_per_kwh_total=round(total_withdr, 4),
        total_withdr_low=round(total_withdr_lo, 4),
        total_withdr_high=round(total_withdr_hi, 4),
        implied_cw_ratio=round(cw_ratio, 4),
        evap_active_hour_frac=round(evap_hours / n, 4),
        humid_active_hour_frac=round(humid_hours / n, 4),
    )
