"""
dry_adiabatic_water_v1_7.py — Non-Evaporative (Dry) & Seasonal Adiabatic-Assist Water Models.

Strictly separates:
  1. Non-evaporative cooling (W_cool = 0) from non-cooling facility water (domestic,
     landscaping/ancillary, humidification) — zero cooling water != zero facility water.
  2. Air-cooled chillers with seasonal adiabatic pre-cooling assist (e.g., Yotta NM1/D1),
     where adiabatic pads activate only when T_db > T_act and RH < RH_max.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import List, Tuple


@dataclass(frozen=True)
class DryAdiabaticInputs:
    annual_it_mwh: float
    pue: float
    mode: str                                # "pure_dry_air_cooled" or "adiabatic_assist_air_cooled"
    monthly_t_mean_c: List[float]            # 12 monthly mean temperatures (C)
    monthly_t_max_c: List[float]             # 12 monthly mean-max temperatures (C)
    monthly_rh_pct: List[float]              # 12 monthly mean relative humidity (%)
    t_adiabatic_act_c: float = 31.0          # Dry-bulb threshold for adiabatic pad activation (C)
    rh_adiabatic_cutoff_pct: float = 78.0    # Monsoon/high-RH cutoff where pads turn off
    adiabatic_evap_share: float = 0.25       # Fraction of rejected heat removed by adiabatic pads when active
    non_cooling_base_ml_yr: float = 5.0      # Domestic + ancillary/landscape baseline (ML/yr)
    non_cooling_low_ml_yr: float = 2.0       # Lower bound for small/lean campus (ML/yr)
    non_cooling_high_ml_yr: float = 12.0     # Upper bound for large landscaped campus (ML/yr)


@dataclass(frozen=True)
class DryAdiabaticResult:
    mode: str
    cooling_water_ml_yr: float
    non_cooling_water_ml_yr: float
    total_water_ml_yr: float
    total_water_low_ml_yr: float
    total_water_high_ml_yr: float
    wue_total_site_l_kwh_it: float
    wue_low_l_kwh_it: float
    wue_high_l_kwh_it: float
    adiabatic_active_month_frac: float


def predict_dry_or_adiabatic_water(inp: DryAdiabaticInputs) -> DryAdiabaticResult:
    if inp.annual_it_mwh <= 0 or inp.pue < 1.0:
        raise ValueError("annual_it_mwh must be > 0 and pue >= 1.0")
    if len(inp.monthly_t_max_c) != 12 or len(inp.monthly_rh_pct) != 12:
        raise ValueError("Monthly climate vectors must have length 12.")

    if inp.mode == "pure_dry_air_cooled":
        cool_ml = 0.0
        cool_lo, cool_hi = 0.0, 0.0
        act_frac = 0.0
    elif inp.mode == "adiabatic_assist_air_cooled":
        # Compute monthly active fraction based on T_max > T_act and RH < RH_cutoff
        month_weights = []
        for t_mean, t_max, rh in zip(inp.monthly_t_mean_c, inp.monthly_t_max_c, inp.monthly_rh_pct):
            if rh >= inp.rh_adiabatic_cutoff_pct or t_max <= inp.t_adiabatic_act_c:
                month_weights.append(0.0)
            else:
                # Smooth daytime active fraction: how much of diurnal swing exceeds T_act
                span = max(2.0, t_max - t_mean)
                frac_day = min(0.65, max(0.08, (t_max - inp.t_adiabatic_act_c) / (2.0 * span)))
                # Dryness boost: lower RH increases adiabatic pad effectiveness
                rh_factor = max(0.35, min(1.0, (inp.rh_adiabatic_cutoff_pct - rh) / 45.0))
                month_weights.append(frac_day * rh_factor)
        act_frac = sum(month_weights) / 12.0
        q_rej_mwh = inp.annual_it_mwh * (1.0 + 0.85 * (inp.pue - 1.0))
        # Pure latent evap if 100% evaporative ~ 1.47 L/kWh_th; multiply by act_frac * adiabatic_evap_share * 1.15 (pad flush)
        cool_ml = (q_rej_mwh * 3.6e6 * act_frac * inp.adiabatic_evap_share * 1.15) / (2430.0 * 1.0e6)
        cool_lo = cool_ml * 0.65
        cool_hi = cool_ml * 1.45
    else:
        raise ValueError(f"Unsupported mode: {inp.mode}")

    tot_ml = cool_ml + inp.non_cooling_base_ml_yr
    tot_lo = cool_lo + inp.non_cooling_low_ml_yr
    tot_hi = cool_hi + inp.non_cooling_high_ml_yr

    return DryAdiabaticResult(
        mode=inp.mode,
        cooling_water_ml_yr=round(cool_ml, 4),
        non_cooling_water_ml_yr=round(inp.non_cooling_base_ml_yr, 4),
        total_water_ml_yr=round(tot_ml, 4),
        total_water_low_ml_yr=round(tot_lo, 4),
        total_water_high_ml_yr=round(tot_hi, 4),
        wue_total_site_l_kwh_it=round((tot_ml * 1000.0) / inp.annual_it_mwh, 4),
        wue_low_l_kwh_it=round((tot_lo * 1000.0) / inp.annual_it_mwh, 4),
        wue_high_l_kwh_it=round((tot_hi * 1000.0) / inp.annual_it_mwh, 4),
        adiabatic_active_month_frac=round(act_frac, 4),
    )
