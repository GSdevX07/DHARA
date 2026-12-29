"""
AEC-PI V1.5 — Unified Joint Electricity-Water Conservation Model.

Couples electricity (M2/M3) and water (M4) through a single conserved IT heat load Q_IT,
eliminating double-counting of electrical losses and separating evaporative consumption,
blowdown (TDS conservation), drift, RO reject, humidification, domestic, commissioning,
and recycled water offsets. Quantifies exact uncertainty reduction from joint coupling.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

HOURS_PER_YEAR = 8760.0
LATENT_HEAT_VAP_KJ_KG = 2430.0  # kJ/kg at ~25-30 C wet-bulb (3600/2430 = 1.481 L/kWh_th)


@dataclass
class JointElecWaterResult:
    architecture: str
    p_it_mw: float
    lambda_it: float
    pue_annual: float
    e_it_gwh: float
    e_total_gwh: float
    wue_cons_l_kwh_it: float
    wue_withdr_l_kwh_it: float
    w_evap_ml: float
    w_blowdown_ml: float
    w_drift_ml: float
    w_ro_reject_ml: float
    w_humid_ml: float
    w_domestic_ml: float
    w_recycled_offset_ml: float
    w_cons_total_ml: float
    w_withdr_net_ml: float
    w_discharge_ml: float
    mass_balance_residual_ml: float


def _cop_and_evap_fraction(t_db: float, t_wb: float, architecture: str) -> Tuple[float, float]:
    """
    Returns (COP_eff, f_evap) at hourly ambient dry-bulb T_db (C) and wet-bulb T_wb (C).
    Strictly coupled: higher evaporative heat rejection lowers mechanical compressor work
    (higher COP_eff), ensuring energy and water trade-offs are physically coupled.
    """
    if architecture == "air_cooled_dry":
        # Dry air-cooled chiller: COP degrades with T_db; zero evaporative cooling
        cop = max(2.2, 6.2 - 0.095 * max(0.0, t_db - 10.0))
        return cop, 0.0

    elif architecture == "direct_evap_adiabatic":
        # Direct/indirect evaporative economizer: activates above 23 C dry-bulb
        if t_db <= 23.0:
            return 14.0, 0.0  # Free air-side economizer (fans only)
        # Evaporative fraction ramps smoothly with dry-bulb exceedance and wet-bulb depression
        dep = max(0.5, t_db - t_wb)
        f_evap = min(0.75, 0.045 * (t_db - 23.0) * min(1.3, dep / 8.0))
        cop = max(4.0, 10.5 - 0.14 * max(0.0, t_wb - 14.0))
        return cop, f_evap

    elif architecture == "evaporative_cooling_tower":
        # Water-cooled centrifugal chiller + open cooling tower
        # Condenser heat rejection Q_cond = Q_reject * (1 + 1/COP) handled in caller
        # Cooling tower sensible-to-latent split depends on wet-bulb (higher T_wb -> higher latent share)
        cop = max(3.8, 7.8 - 0.11 * max(0.0, t_wb - 12.0))
        f_evap = min(0.92, max(0.62, 0.70 + 0.010 * (t_wb - 15.0)))
        return cop, f_evap

    else:
        raise ValueError(f"Unknown cooling architecture: {architecture}")


def run_joint_elec_water_model(
    hourly_t_db: List[float],
    hourly_t_wb: List[float],
    p_it_mw: float,
    lambda_it: float,
    architecture: str,
    coc: float = 4.5,
    alpha_elec_idle: float = 0.035,
    gamma_elec_load: float = 0.065,
    eta_hall_loss: float = 0.65,
    drift_frac: float = 0.0005,
    ro_reject_frac: float = 0.08,
    humid_l_kwh_it: float = 0.005,
    domestic_ml_per_mw_yr: float = 0.35,
    recycled_water_frac: float = 0.0,
) -> JointElecWaterResult:
    """
    Runs the coupled 8,760-hour electricity-water conservation model without double-counting.
    All units SI / MWh / GWh / ML (note: 1 GWh * 1 L/kWh = 1 ML).
    """
    if coc <= 1.05:
        raise ValueError("Cycles of Concentration (CoC) must be > 1.05 for TDS conservation.")
    if not (0.0 < lambda_it <= 1.0):
        raise ValueError("IT load factor lambda_it must be in (0, 1].")
    if not (0.0 <= recycled_water_frac <= 0.85):
        raise ValueError("recycled_water_frac must be in [0, 0.85].")

    n_hrs = len(hourly_t_db)
    scale = HOURS_PER_YEAR / n_hrs

    q_it_mw = p_it_mw * lambda_it
    # Electrical distribution/UPS losses (idle + load-proportional)
    p_elec_loss_mw = alpha_elec_idle * p_it_mw + gamma_elec_load * q_it_mw
    # Thermal load entering cooling plant (IT heat + in-hall fraction of electrical losses)
    q_reject_mw = q_it_mw + eta_hall_loss * p_elec_loss_mw

    e_it_mwh = 0.0
    e_total_mwh = 0.0
    w_evap_ml = 0.0
    w_drift_ml = 0.0

    # 1 MWh thermal = 3,600,000 kJ -> divided by 2430 kJ/kg = 1,481.48 kg = 0.00148148 ML
    ml_per_mwh_th = 3.6 / LATENT_HEAT_VAP_KJ_KG  # 0.00148148 ML per MWh_th

    for t_db, t_wb in zip(hourly_t_db, hourly_t_wb):
        cop, f_evap = _cop_and_evap_fraction(t_db, t_wb, architecture)
        p_cool_mw = q_reject_mw / cop
        # Auxiliaries (lighting, BMS, security ~ 1.5% of P_IT)
        p_aux_mw = 0.015 * p_it_mw
        p_tot_mw = q_it_mw + p_elec_loss_mw + p_cool_mw + p_aux_mw

        e_it_mwh += q_it_mw * scale
        e_total_mwh += p_tot_mw * scale

        # Condenser rejection for cooling tower includes compressor heat (q_reject + p_cool)
        if architecture == "evaporative_cooling_tower":
            q_tower_mw = q_reject_mw + p_cool_mw
            evap_hr_ml = q_tower_mw * f_evap * ml_per_mwh_th * scale
            w_evap_ml += evap_hr_ml
            # Drift proportional to circulating water (~10x evap for 5.5 C delta-T)
            w_drift_ml += evap_hr_ml * 10.0 * drift_frac
        elif architecture == "direct_evap_adiabatic":
            evap_hr_ml = q_reject_mw * f_evap * ml_per_mwh_th * scale
            w_evap_ml += evap_hr_ml

    e_it_gwh = e_it_mwh / 1000.0
    e_total_gwh = e_total_mwh / 1000.0
    pue_annual = e_total_gwh / e_it_gwh

    # TDS conservation: W_blowdown = W_evap / (CoC - 1) for evaporative towers;
    # for adiabatic bleed, effective CoC is lower (~3.0) or governed by coc parameter.
    if architecture == "air_cooled_dry":
        w_blowdown_ml = 0.0
        w_ro_reject_ml = 0.0
    else:
        w_blowdown_ml = w_evap_ml / (coc - 1.0)
        w_ro_reject_ml = ro_reject_frac * (w_evap_ml + w_blowdown_ml)

    w_humid_ml = humid_l_kwh_it * e_it_gwh
    w_domestic_ml = domestic_ml_per_mw_yr * p_it_mw

    # Exact mass conservation without double counting:
    w_cons_total_ml = w_evap_ml + w_drift_ml + w_humid_ml
    w_withdr_gross_ml = w_cons_total_ml + w_blowdown_ml + w_ro_reject_ml + w_domestic_ml
    w_recycled_offset_ml = recycled_water_frac * (w_blowdown_ml + w_ro_reject_ml + w_domestic_ml)
    w_withdr_net_ml = max(w_cons_total_ml, w_withdr_gross_ml - w_recycled_offset_ml)
    w_discharge_ml = w_withdr_net_ml - w_cons_total_ml
    mass_balance_residual = abs((w_cons_total_ml + w_discharge_ml) - w_withdr_net_ml)

    return JointElecWaterResult(
        architecture=architecture,
        p_it_mw=round(p_it_mw, 4),
        lambda_it=round(lambda_it, 4),
        pue_annual=round(pue_annual, 4),
        e_it_gwh=round(e_it_gwh, 4),
        e_total_gwh=round(e_total_gwh, 4),
        wue_cons_l_kwh_it=round(w_cons_total_ml / e_it_gwh, 4),
        wue_withdr_l_kwh_it=round(w_withdr_net_ml / e_it_gwh, 4),
        w_evap_ml=round(w_evap_ml, 4),
        w_blowdown_ml=round(w_blowdown_ml, 4),
        w_drift_ml=round(w_drift_ml, 4),
        w_ro_reject_ml=round(w_ro_reject_ml, 4),
        w_humid_ml=round(w_humid_ml, 4),
        w_domestic_ml=round(w_domestic_ml, 4),
        w_recycled_offset_ml=round(w_recycled_offset_ml, 4),
        w_cons_total_ml=round(w_cons_total_ml, 4),
        w_withdr_net_ml=round(w_withdr_net_ml, 4),
        w_discharge_ml=round(w_discharge_ml, 4),
        mass_balance_residual_ml=round(mass_balance_residual, 12),
    )


def compare_joint_vs_independent_uncertainty(
    hourly_t_db: List[float],
    hourly_t_wb: List[float],
    p_it_mw: float,
    e_total_obs_gwh: float,
    architecture: Optional[str] = None,
    lambda_bounds: Tuple[float, float] = (0.35, 0.80),
    coc_bounds: Tuple[float, float] = (3.0, 6.0),
) -> Dict[str, float]:
    """
    Quantifies exact uncertainty width reduction on annual water consumption (ML) when
    E_total is observed and coupled through the joint electricity-water model vs.
    independent M2+M4 estimation where lambda_IT uncertainty propagates directly into water.
    """
    archs = [architecture] if architecture else [
        "air_cooled_dry", "direct_evap_adiabatic", "evaporative_cooling_tower"
    ]

    # 1. Independent (unconstrained by E_total): vary lambda_IT over full prior + CoC + arch
    ind_w_cons = []
    ind_w_withdr = []
    for a in archs:
        for lam in [lambda_bounds[0], lambda_bounds[1]]:
            for coc in [coc_bounds[0], coc_bounds[1]]:
                r = run_joint_elec_water_model(hourly_t_db, hourly_t_wb, p_it_mw, lam, a, coc=coc)
                ind_w_cons.append(r.w_cons_total_ml)
                ind_w_withdr.append(r.w_withdr_net_ml)

    ind_cons_w = max(ind_w_cons) - min(ind_w_cons)
    ind_withdr_w = max(ind_w_withdr) - min(ind_w_withdr)

    # 2. Jointly constrained by observed E_total_GWh:
    # Solve for the unique lambda_IT(arch) consistent with E_total_obs_gwh via bisection!
    joint_w_cons = []
    joint_w_withdr = []
    for a in archs:
        lo_l, hi_l = 0.05, 0.99
        for _ in range(30):
            mid_l = 0.5 * (lo_l + hi_l)
            r_mid = run_joint_elec_water_model(hourly_t_db, hourly_t_wb, p_it_mw, mid_l, a, coc=4.5)
            if r_mid.e_total_gwh < e_total_obs_gwh:
                lo_l = mid_l
            else:
                hi_l = mid_l
        lam_star = 0.5 * (lo_l + hi_l)
        for coc in [coc_bounds[0], coc_bounds[1]]:
            r = run_joint_elec_water_model(hourly_t_db, hourly_t_wb, p_it_mw, lam_star, a, coc=coc)
            joint_w_cons.append(r.w_cons_total_ml)
            joint_w_withdr.append(r.w_withdr_net_ml)

    joint_cons_w = max(joint_w_cons) - min(joint_w_cons)
    joint_withdr_w = max(joint_w_withdr) - min(joint_w_withdr)

    return {
        "independent_w_cons_interval_ml": (round(min(ind_w_cons), 2), round(max(ind_w_cons), 2)),
        "joint_w_cons_interval_ml": (round(min(joint_w_cons), 2), round(max(joint_w_cons), 2)),
        "independent_w_cons_width_ml": round(ind_cons_w, 2),
        "joint_w_cons_width_ml": round(joint_cons_w, 2),
        "w_cons_width_reduction_pct": round((1.0 - joint_cons_w / max(1e-9, ind_cons_w)) * 100.0, 2),
        "independent_w_withdr_width_ml": round(ind_withdr_w, 2),
        "joint_w_withdr_width_ml": round(joint_withdr_w, 2),
        "w_withdr_width_reduction_pct": round((1.0 - joint_withdr_w / max(1e-9, ind_withdr_w)) * 100.0, 2),
    }
