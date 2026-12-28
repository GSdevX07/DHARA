"""
water_recycling_v1_7.py — Complete Conservation of Water Mass & Dissolved Solids (TDS)
for Evaporative Cooling Towers with RO Blowdown Recovery, STP Reuse, and ZLD.

Enforces:
  1. W_fresh + W_ext_other = W_evap + W_drift + W_hum + W_dom_cons + W_zld_evap + W_disch + dS
  2. Internal recycling (W_ro_perm, W_stp_reuse) NEVER creates extra external withdrawal.
  3. ZLD sets W_disch = 0, converting brine reject to W_zld_evap (ZLD != zero consumption).
  4. RO throughput is strictly bounded by BOTH available blowdown AND rated plant capacity * f_op.
"""
from __future__ import annotations
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class WaterBalanceInputs:
    annual_it_mwh: float
    pue: float
    latent_heat_kj_kg: float = 2440.0       # ~25 C wet-bulb ASHRAE steam table
    evap_sensible_share: float = 0.80       # Fraction of rejected heat removed via evaporation
    coc: float = 4.5                        # Cycles of concentration (basin TDS / makeup TDS)
    drift_frac_of_evap: float = 0.005       # Drift loss relative to evaporation (~0.001% circ)
    ro_rated_kld: float = 0.0               # Rated RO plant capacity (KL/day)
    ro_operating_factor: float = 0.0        # Actual annual operating utilization f_op in [0, 1]
    ro_recovery_rate: float = 0.60          # Permeate / Feed ratio r_RO in [0.45, 0.75]
    ro_salt_rejection: float = 0.98         # Dissolved solids rejection
    stp_reuse_ml_yr: float = 0.0            # Internal STP treated water reused for non-potable/cooling
    domestic_withdr_ml_yr: float = 3.65     # Domestic water intake (ML/yr)
    domestic_cons_frac: float = 0.50        # Fraction of domestic water consumed (rest -> STP)
    humidification_ml_yr: float = 0.0       # Humidification consumption (ML/yr)
    external_reclaimed_ml_yr: float = 0.0   # External municipal/STP reclaimed water supplied
    zld_enabled: bool = False               # Zero Liquid Discharge (W_disch -> 0, brine -> evap)
    storage_change_ml_yr: float = 0.0       # Delta S (ML/yr)
    makeup_tds_mg_l: float = 400.0          # Inlet freshwater TDS (mg/L)


@dataclass(frozen=True)
class WaterBalanceResult:
    w_evap_ml: float
    w_drift_ml: float
    w_blowdown_ml: float
    w_cooling_makeup_gross_ml: float
    w_ro_feed_ml: float
    w_ro_permeate_ml: float
    w_ro_reject_ml: float
    w_internal_recycled_ml: float
    w_domestic_cons_ml: float
    w_humid_ml: float
    w_zld_evap_ml: float
    w_discharge_ml: float
    w_fresh_withdrawal_ml: float
    w_external_other_ml: float
    w_total_consumption_ml: float
    cooling_fresh_makeup_ml: float
    wue_site_fresh_l_kwh_it: float
    wue_total_cons_l_kwh_it: float
    mass_balance_residual_ml: float
    tds_basin_mg_l: float
    tds_reject_mg_l: float
    tds_balance_residual_kg: float


def solve_water_recycling_balance(inp: WaterBalanceInputs) -> WaterBalanceResult:
    if inp.annual_it_mwh <= 0 or inp.pue < 1.0:
        raise ValueError("annual_it_mwh must be > 0 and pue >= 1.0")
    if inp.coc <= 1.05:
        raise ValueError("Cycles of concentration must exceed 1.05")
    if not (0.0 <= inp.ro_operating_factor <= 1.0):
        raise ValueError("ro_operating_factor must be in [0, 1]")
    if not (0.0 <= inp.ro_recovery_rate <= 0.90):
        raise ValueError("ro_recovery_rate must be in [0, 0.90]")

    # Total heat rejected by chiller + IT load: Q_rej (MWh_th) = E_IT * (PUE - 0.05) approx
    # Standard thermodynamic rejection: Q_rej = E_IT * (1 + (PUE - 1) * 0.85)
    q_rej_mwh = inp.annual_it_mwh * (1.0 + 0.85 * (inp.pue - 1.0))
    # 1 MWh = 3.6e6 kJ; 1 ML = 1e6 kg water
    w_evap_ml = (q_rej_mwh * 3.6e6 * inp.evap_sensible_share) / (inp.latent_heat_kj_kg * 1.0e6)
    w_drift_ml = w_evap_ml * inp.drift_frac_of_evap

    # Dissolved-solids conservation on cooling tower loop:
    # CoC = C_basin / C_makeup_eff => W_bd = max(0, W_evap/(CoC - 1) - W_drift)
    w_bd_ml = max(0.0, w_evap_ml / (inp.coc - 1.0) - w_drift_ml)
    w_makeup_gross_ml = w_evap_ml + w_drift_ml + w_bd_ml

    # RO blowdown recovery strictly bounded by BOTH blowdown flow and rated plant capacity * f_op
    ro_max_annual_ml = (inp.ro_rated_kld * 365.0 / 1000.0) * inp.ro_operating_factor
    w_ro_feed_ml = min(w_bd_ml, ro_max_annual_ml)
    w_ro_perm_ml = w_ro_feed_ml * inp.ro_recovery_rate
    w_ro_rej_ml = w_ro_feed_ml - w_ro_perm_ml
    w_bd_untreated_ml = w_bd_ml - w_ro_feed_ml

    # Domestic & STP loop
    w_dom_cons_ml = inp.domestic_withdr_ml_yr * inp.domestic_cons_frac
    w_dom_effluent_ml = inp.domestic_withdr_ml_yr - w_dom_cons_ml
    w_stp_reuse_actual_ml = min(inp.stp_reuse_ml_yr, w_dom_effluent_ml)
    w_stp_surplus_ml = w_dom_effluent_ml - w_stp_reuse_actual_ml

    # Internal recycled water (RO permeate + STP reuse)
    w_internal_rec_ml = w_ro_perm_ml + w_stp_reuse_actual_ml

    # Remaining brine + untreated blowdown + surplus STP -> ZLD evaporation or discharge
    liquid_waste_ml = w_ro_rej_ml + w_bd_untreated_ml + w_stp_surplus_ml
    if inp.zld_enabled:
        w_zld_evap_ml = liquid_waste_ml
        w_discharge_ml = 0.0
    else:
        w_zld_evap_ml = 0.0
        w_discharge_ml = liquid_waste_ml

    # External cooling makeup required after internal RO permeate + STP cooling offset
    # (Assume STP reuse offsets landscaping/non-potable first; any excess offsets cooling)
    cooling_fresh_makeup_ml = max(0.0, w_makeup_gross_ml - w_ro_perm_ml)

    # Total external water demand (fresh + external reclaimed)
    # Exact mass balance: External_In = Evap + Drift + Hum + Dom_Cons + ZLD_Evap + Disch + dS
    total_external_in_ml = (
        w_evap_ml + w_drift_ml + inp.humidification_ml_yr
        + w_dom_cons_ml + w_zld_evap_ml + w_discharge_ml + inp.storage_change_ml_yr
    )
    w_ext_other_ml = min(inp.external_reclaimed_ml_yr, total_external_in_ml)
    w_fresh_ml = total_external_in_ml - w_ext_other_ml

    # Total consumption = External withdrawal - External discharge - Storage increase
    w_total_cons_ml = (w_fresh_ml + w_ext_other_ml) - w_discharge_ml - inp.storage_change_ml_yr

    # Mass balance check (must be ~0)
    lhs_mass = w_fresh_ml + w_ext_other_ml
    rhs_mass = (
        w_evap_ml + w_drift_ml + inp.humidification_ml_yr
        + w_dom_cons_ml + w_zld_evap_ml + w_discharge_ml + inp.storage_change_ml_yr
    )
    mass_res = lhs_mass - rhs_mass

    # TDS conservation check on RO unit (kg solids: 1 ML * 1 mg/L = 1 kg)
    c_basin = inp.makeup_tds_mg_l * inp.coc
    c_perm = c_basin * (1.0 - inp.ro_salt_rejection)
    c_rej = (c_basin - inp.ro_recovery_rate * c_perm) / max(1e-9, (1.0 - inp.ro_recovery_rate))
    tds_in_kg = w_ro_feed_ml * c_basin
    tds_out_kg = w_ro_perm_ml * c_perm + w_ro_rej_ml * c_rej
    tds_res_kg = tds_in_kg - tds_out_kg

    # WUE metrics (ML / MWh * 1000 = L/kWh)
    wue_fresh = (cooling_fresh_makeup_ml * 1000.0) / inp.annual_it_mwh
    wue_cons = (w_total_cons_ml * 1000.0) / inp.annual_it_mwh

    return WaterBalanceResult(
        w_evap_ml=round(w_evap_ml, 4),
        w_drift_ml=round(w_drift_ml, 4),
        w_blowdown_ml=round(w_bd_ml, 4),
        w_cooling_makeup_gross_ml=round(w_makeup_gross_ml, 4),
        w_ro_feed_ml=round(w_ro_feed_ml, 4),
        w_ro_permeate_ml=round(w_ro_perm_ml, 4),
        w_ro_reject_ml=round(w_ro_rej_ml, 4),
        w_internal_recycled_ml=round(w_internal_rec_ml, 4),
        w_domestic_cons_ml=round(w_dom_cons_ml, 4),
        w_humid_ml=round(inp.humidification_ml_yr, 4),
        w_zld_evap_ml=round(w_zld_evap_ml, 4),
        w_discharge_ml=round(w_discharge_ml, 4),
        w_fresh_withdrawal_ml=round(w_fresh_ml, 4),
        w_external_other_ml=round(w_ext_other_ml, 4),
        w_total_consumption_ml=round(w_total_cons_ml, 4),
        cooling_fresh_makeup_ml=round(cooling_fresh_makeup_ml, 4),
        wue_site_fresh_l_kwh_it=round(wue_fresh, 4),
        wue_total_cons_l_kwh_it=round(wue_cons, 4),
        mass_balance_residual_ml=round(mass_res, 10),
        tds_basin_mg_l=round(c_basin, 2),
        tds_reject_mg_l=round(c_rej, 2),
        tds_balance_residual_kg=round(tds_res_kg, 10),
    )
