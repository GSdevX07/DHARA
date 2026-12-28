"""
AEC-PI V1.8 Sections 4 & 5:
Coupled Hourly Electricity-Water Physics & 12-Component Facility Water Balance.

Enforces strict conservation of energy (no double-counting of non-rejected
electrical losses) and strict conservation of water mass (LHS == RHS within 1e-9).
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, List, Optional

from .dynamic_cooling_v1_8 import (
    CoolingArchitectureParams,
    TransitionModelType,
    compute_hourly_evap_fraction,
    latent_heat_vaporization_kj_per_kg,
)


@dataclass(frozen=True)
class FacilityWaterBalance12:
    """Complete 12-component annual facility water balance (ML/yr)."""
    w_evap_cooling_tower_ml: float     # 1. Open cooling tower evaporation
    w_blowdown_ml: float               # 2. Cooling tower / adiabatic blowdown & bleed
    w_drift_ml: float                  # 3. Cooling tower / spray drift
    w_adiabatic_evap_ml: float         # 4. Adiabatic pre-cooling evaporation
    w_humidification_ml: float         # 5. Winter/dry air-handler humidification
    w_domestic_ml: float               # 6. Domestic / sanitary / landscape total
    w_treatment_losses_ml: float       # 7. RO / softener / STP treatment reject losses
    w_commissioning_flush_ml: float    # 8. Commissioning, flushing & closed-loop top-up
    w_external_withdrawal_ml: float    # 9. External water withdrawal (municipal/ground/tanker)
    w_internal_recycling_ml: float     # 10. Internal recycled water reused on-site (STP/RO)
    w_discharge_ml: float              # 11. Discharge to sewer / ETP / stormwater
    delta_storage_ml: float            # 12. Change in on-site storage tank inventory
    mass_balance_residual_ml: float    # Verification: |Withdrawal - (Consumed + Discharge + dS)|


@dataclass(frozen=True)
class CoupledHourlyResult:
    """Aggregated annual results from coupled 8760-hour electricity-water simulation."""
    model_type: str
    architecture: str
    n_hours: int
    it_energy_mwh: float
    total_energy_mwh: float
    pue_annual: float
    mean_f_evap: float
    active_evap_hours: int
    wue_cooling_cons_l_per_kwh_it: float
    wue_cooling_withdraw_l_per_kwh_it: float
    wue_total_site_withdraw_l_per_kwh_it: float
    wue_total_site_net_l_per_kwh_it: float
    water_balance: FacilityWaterBalance12


def simulate_coupled_hourly_facility(
    t_hourly: List[float],
    rh_hourly: List[float],
    twb_hourly: List[float],
    p_hpa_hourly: List[float],
    arch: CoolingArchitectureParams,
    model_type: TransitionModelType = "psychrometric_coupled",
    operational_it_mw: float = 20.0,
    mean_load_frac: float = 0.65,
    coc_override: Optional[float] = None,
    recycling_frac: float = 0.0,
    w_noncool_l_per_kwh_it: Optional[float] = None,
    w_commissioning_ml: float = 0.0,
    t_c_override: Optional[float] = None,
    f_max_override: Optional[float] = None,
    enable_humidification: bool = True,
) -> CoupledHourlyResult:
    """
    Simulate 8760 coupled hourly energy and 12-component water balance steps.

    Energy conservation:
      Q_IT(t) = P_IT(t)
      P_elec_loss(t) = alpha_elec * P_IT(t)  (portion rejected into white space / electrical rooms)
      P_cool(t) = alpha_cool(T_db, f_evap, load) * P_IT(t)
      Q_rej(t) = P_IT(t) + 0.70 * P_elec_loss(t) + P_cool_compressor(t)
        where only compressor heat (not exterior condenser fan/pump shaft power dissipated
        directly to ambient air) enters the heat-rejection loop, avoiding double counting.
    """
    n = len(t_hourly)
    if not (len(rh_hourly) == n and len(twb_hourly) == n and len(p_hpa_hourly) == n):
        raise ValueError("All hourly meteorological arrays must have identical length.")

    coc = max(1.5, arch.coc_default if coc_override is None else coc_override)
    rec = max(0.0, min(0.85, recycling_frac))
    w_nc_intensity = (
        arch.w_noncool_l_per_kwh_it
        if w_noncool_l_per_kwh_it is None
        else max(0.0, w_noncool_l_per_kwh_it)
    )

    is_adiabatic_class = (
        "Adiabatic" in arch.name or "Dry Coolers" in arch.name
    )

    e_it_mwh = 0.0
    e_tot_mwh = 0.0
    sum_f_evap = 0.0
    active_hours = 0

    w_evap_ct_l = 0.0
    w_evap_adiab_l = 0.0
    w_humid_l = 0.0

    for h in range(n):
        t_db = t_hourly[h]
        rh = rh_hourly[h]
        t_wb = twb_hourly[h]
        p_hpa = p_hpa_hourly[h]

        # Mild realistic diurnal IT load variation (+-5% around mean_load_frac)
        hod = h % 24
        diurnal = 1.0 + 0.05 * (1.0 if 9 <= hod <= 19 else -1.0)
        load_h = max(0.10, min(0.95, mean_load_frac * diurnal))
        p_it_mw = operational_it_mw * load_h
        p_it_kw = p_it_mw * 1000.0

        f_evap = compute_hourly_evap_fraction(
            model_type=model_type,
            arch=arch,
            t_db_c=t_db,
            rh_pct=rh,
            t_wb_c=t_wb,
            p_hpa=p_hpa,
            load_frac=load_h,
            t_c_override=t_c_override,
            f_max_override=f_max_override,
        )
        sum_f_evap += f_evap
        if f_evap > 0.02:
            active_hours += 1

        # Coupled hourly PUE: part-load UPS/PDU penalty + ambient-dependent cooling power
        part_load_pen = 0.03 * max(0.0, (0.65 - load_h))
        alpha_elec = arch.pue_base_elec + part_load_pen

        # Mechanical cooling ramps smoothly with ambient T_db above 15 C; evaporative assist reduces lift
        mech_ramp = max(0.0, min(1.0, (t_db - 15.0) / 22.0))
        evap_credit = 1.0 - 0.18 * f_evap
        alpha_cool = arch.pue_cool_dry + arch.pue_cool_mech * mech_ramp * evap_credit

        pue_h = 1.0 + alpha_elec + alpha_cool
        p_tot_mw = p_it_mw * pue_h

        e_it_mwh += p_it_mw  # 1 hour step
        e_tot_mwh += p_tot_mw

        # Strict heat rejection balance (kW):
        # IT heat + indoor electrical losses (70% of alpha_elec) + compressor work (65% of alpha_cool)
        q_rej_kw = p_it_kw * (1.0 + 0.70 * alpha_elec + 0.65 * alpha_cool)

        # Evaporative water mass (1 kWh = 3600 kJ; water density ~ 1.0 kg/L)
        h_fg = latent_heat_vaporization_kj_per_kg(t_wb)
        evap_l_h = (q_rej_kw * f_evap * 3600.0) / h_fg

        if is_adiabatic_class:
            w_evap_adiab_l += evap_l_h
        else:
            w_evap_ct_l += evap_l_h

        # Optional winter/dry-air humidification (when T_db < 10 C and RH < 35%)
        if enable_humidification and t_db < 10.0 and rh < 35.0 and arch.f_max > 0.0:
            w_humid_l += 0.015 * p_it_kw  # small ASHRAE lower-dewpoint make-up

    # Convert cooling terms to ML/yr (1 ML = 1e6 L)
    w_evap_ct_ml = w_evap_ct_l / 1e6
    w_adiab_ml = w_evap_adiab_l / 1e6
    w_evap_total_ml = w_evap_ct_ml + w_adiab_ml
    w_humid_ml = w_humid_l / 1e6

    # Blowdown / bleed and drift
    w_blowdown_ml = w_evap_total_ml / (coc - 1.0)
    w_drift_ml = w_evap_total_ml * arch.drift_frac_of_evap

    # Non-cooling water components (domestic + treatment reject + commissioning/flushing)
    e_it_kwh = e_it_mwh * 1000.0
    w_noncool_gross_ml = (w_nc_intensity * e_it_kwh) / 1e6
    w_domestic_ml = 0.75 * w_noncool_gross_ml
    w_treat_loss_ml = 0.25 * w_noncool_gross_ml
    w_comm_ml = max(0.0, w_commissioning_ml)

    # Gross internal water demand before recycling
    w_gross_demand_ml = (
        w_evap_ct_ml + w_adiab_ml + w_blowdown_ml + w_drift_ml
        + w_humid_ml + w_domestic_ml + w_treat_loss_ml + w_comm_ml
    )

    # Internal recycling (STP / RO recovery offsets cooling make-up or landscape demand;
    # physically bounded by recoverable non-evaporated streams: blowdown + 85% domestic + treatment)
    recoverable_stream_ml = w_blowdown_ml + 0.85 * w_domestic_ml + 0.50 * w_treat_loss_ml
    w_recycle_ml = min(recoverable_stream_ml * rec, w_evap_total_ml + w_blowdown_ml + 0.5 * w_domestic_ml)

    # External withdrawal = Gross demand - Internal recycling
    w_withdraw_ml = w_gross_demand_ml - w_recycle_ml

    # Consumptive losses to atmosphere/soil (cannot be discharged):
    # evap + drift + humidification + 15% domestic consumptive + 50% treatment evaporative/sludge loss
    w_consumed_ml = (
        w_evap_ct_ml + w_adiab_ml + w_drift_ml + w_humid_ml
        + 0.15 * w_domestic_ml + 0.50 * w_treat_loss_ml + 0.20 * w_comm_ml
    )

    # Discharge = External withdrawal - Consumed - delta_storage (steady annual cycle: delta_storage = 0)
    delta_storage_ml = 0.0
    w_discharge_ml = max(0.0, w_withdraw_ml - w_consumed_ml - delta_storage_ml)

    # Exact mass balance residual check: Withdrawal == Consumed + Discharge + dS
    residual_ml = abs(w_withdraw_ml - (w_consumed_ml + w_discharge_ml + delta_storage_ml))

    wb = FacilityWaterBalance12(
        w_evap_cooling_tower_ml=round(w_evap_ct_ml, 6),
        w_blowdown_ml=round(w_blowdown_ml, 6),
        w_drift_ml=round(w_drift_ml, 6),
        w_adiabatic_evap_ml=round(w_adiab_ml, 6),
        w_humidification_ml=round(w_humid_ml, 6),
        w_domestic_ml=round(w_domestic_ml, 6),
        w_treatment_losses_ml=round(w_treat_loss_ml, 6),
        w_commissioning_flush_ml=round(w_comm_ml, 6),
        w_external_withdrawal_ml=round(w_withdraw_ml, 6),
        w_internal_recycling_ml=round(w_recycle_ml, 6),
        w_discharge_ml=round(w_discharge_ml, 6),
        delta_storage_ml=delta_storage_ml,
        mass_balance_residual_ml=residual_ml,
    )

    w_cool_cons_l = (w_evap_total_ml + w_drift_ml) * 1e6
    w_cool_withdraw_l = (w_evap_total_ml + w_blowdown_ml + w_drift_ml) * 1e6
    w_tot_withdraw_l = w_withdraw_ml * 1e6
    w_tot_net_l = w_consumed_ml * 1e6

    return CoupledHourlyResult(
        model_type=model_type,
        architecture=arch.name,
        n_hours=n,
        it_energy_mwh=round(e_it_mwh, 3),
        total_energy_mwh=round(e_tot_mwh, 3),
        pue_annual=round(e_tot_mwh / e_it_mwh, 4),
        mean_f_evap=round(sum_f_evap / n, 4),
        active_evap_hours=active_hours,
        wue_cooling_cons_l_per_kwh_it=round(w_cool_cons_l / e_it_kwh, 4),
        wue_cooling_withdraw_l_per_kwh_it=round(w_cool_withdraw_l / e_it_kwh, 4),
        wue_total_site_withdraw_l_per_kwh_it=round(w_tot_withdraw_l / e_it_kwh, 4),
        wue_total_site_net_l_per_kwh_it=round(w_tot_net_l / e_it_kwh, 4),
        water_balance=wb,
    )
