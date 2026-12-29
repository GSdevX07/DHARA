"""
physics.py — Exact barometric psychrometric wet-bulb solver, altitude air-density
fan correction, bounded Carnot chiller COP, coupled M3-M4 heat rejection,
strict water + dissolved-solids mass balance, and empirical ERA5 hourly vs.
monthly-average climate analysis.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import math

CP_AIR_KJ_KG_K = 1.005       # Specific heat of dry air at constant pressure
EPSILON_WATER_AIR = 0.62198  # Molecular weight ratio M_w / M_a
P_STD_KPA = 101.325          # Standard sea-level atmospheric pressure (kPa)
R_DRY_AIR_KJ_KG_K = 0.28705  # Specific gas constant for dry air
RHO_STD_KG_M3 = 1.204        # Dry air density at 20 C, 101.325 kPa
RHO_WATER_KG_M3 = 1000.0     # Liquid water density (kg/m^3)
DELTA_T_MIN_K = 8.0          # Minimum physical chiller condenser lift (K)


def latent_heat_vaporization_kj_kg(t_c: float) -> float:
    """Latent heat of vaporization h_fg(T) in kJ/kg (linearized steam tables, 0-50 C)."""
    if not math.isfinite(t_c):
        raise ValueError("Temperature must be finite.")
    return 2501.0 - 2.361 * t_c


def saturation_vapor_pressure_kpa(t_c: float) -> float:
    """Tetens / Buck saturation vapor pressure e_s(T) in kPa over liquid water."""
    if not math.isfinite(t_c):
        raise ValueError("Temperature must be finite.")
    return 0.61078 * math.exp((17.27 * t_c) / (t_c + 237.3))


def d_es_dt_kpa_c(t_c: float) -> float:
    """Analytical derivative de_s/dT in kPa/C."""
    es = saturation_vapor_pressure_kpa(t_c)
    return es * (17.27 * 237.3) / ((t_c + 237.3) ** 2)


def psychrometric_constant_kpa_c(pressure_kpa: float, t_c: float) -> float:
    """Exact barometric psychrometric constant gamma(P, T) = (c_p * P) / (eps * h_fg(T))."""
    if not (math.isfinite(pressure_kpa) and pressure_kpa > 0.0):
        raise ValueError("Atmospheric pressure must be positive and finite.")
    h_fg = latent_heat_vaporization_kj_kg(t_c)
    return (CP_AIR_KJ_KG_K * pressure_kpa) / (EPSILON_WATER_AIR * h_fg)


def stull_wet_bulb_c(t_db_c: float, rh_pct: float) -> float:
    """
    Stull (2011) sea-level (101.325 kPa) empirical wet-bulb approximation.
    DOI: 10.1175/JAMC-D-11-0143.1. Retained strictly for benchmark comparison.
    """
    if not (math.isfinite(t_db_c) and math.isfinite(rh_pct)):
        raise ValueError("Inputs must be finite.")
    if not (0.0 <= rh_pct <= 100.0):
        raise ValueError("Relative humidity must be in [0, 100]%.")
    return (
        t_db_c * math.atan(0.151977 * math.sqrt(rh_pct + 8.313659))
        + math.atan(t_db_c + rh_pct)
        - math.atan(rh_pct - 1.676331)
        + 0.00391838 * (rh_pct ** 1.5) * math.atan(0.023101 * rh_pct)
        - 4.686035
    )


def exact_wet_bulb_c(
    t_db_c: float,
    rh_pct: float,
    pressure_kpa: float = P_STD_KPA,
    tol: float = 1e-7,
    max_iter: int = 50,
) -> float:
    """
    Exact barometric psychrometric wet-bulb solver via Newton-Raphson iteration on:
      f(T_wb) = e_s(T_wb) - e_a - gamma(P, T_wb) * (T_db - T_wb) = 0
    where e_a = (RH / 100) * e_s(T_db).
    """
    if not (math.isfinite(t_db_c) and math.isfinite(rh_pct) and math.isfinite(pressure_kpa)):
        raise ValueError("All psychrometric inputs must be finite.")
    if not (0.0 <= rh_pct <= 100.0):
        raise ValueError("Relative humidity must be in [0, 100]%.")
    if pressure_kpa <= 0.0:
        raise ValueError("Pressure must be strictly positive.")

    if rh_pct >= 99.9999:
        return t_db_c

    e_a = (rh_pct / 100.0) * saturation_vapor_pressure_kpa(t_db_c)
    t_wb = min(t_db_c, stull_wet_bulb_c(t_db_c, max(rh_pct, 1.0)))

    for _ in range(max_iter):
        es_wb = saturation_vapor_pressure_kpa(t_wb)
        gamma = psychrometric_constant_kpa_c(pressure_kpa, t_wb)
        f_val = es_wb - e_a - gamma * (t_db_c - t_wb)
        if abs(f_val) < tol:
            return t_wb
        df_dt = d_es_dt_kpa_c(t_wb) + gamma
        step = f_val / df_dt
        t_wb -= step
        if t_wb > t_db_c:
            t_wb = t_db_c
        if abs(step) < tol:
            return t_wb
    return t_wb


def air_density_kg_m3(t_db_c: float, pressure_kpa: float = P_STD_KPA) -> float:
    """Ideal-gas dry-air density rho(P, T) = P / (R_d * T_K)."""
    t_k = t_db_c + 273.15
    if t_k <= 0.0 or pressure_kpa <= 0.0:
        raise ValueError("Invalid thermodynamic state for air density.")
    return pressure_kpa / (R_DRY_AIR_KJ_KG_K * t_k)


def altitude_fan_power_multiplier(
    t_db_c: float,
    pressure_kpa: float = P_STD_KPA,
    mass_flow_exponent: float = 2.0,
) -> float:
    """
    Air-side fan power multiplier to preserve constant heat-removal mass flow
    m_dot = rho * V_dot at elevated altitude / low air density:
      V_dot_alt / V_dot_std = rho_std / rho_alt
      W_fan ~ rho * V_dot^3 => W_fan_alt / W_fan_std = (rho_std / rho_alt)^2
    Setting mass_flow_exponent=2.0 reflects exact affinity-law constant mass-flow
    compensation; mass_flow_exponent=1.0 reflects partial VFD / delta-T relaxation.
    """
    if mass_flow_exponent < 0.0:
        raise ValueError("mass_flow_exponent must be non-negative.")
    rho = air_density_kg_m3(t_db_c, pressure_kpa)
    return (RHO_STD_KG_M3 / rho) ** mass_flow_exponent


@dataclass(frozen=True)
class CoolingMassBalanceResult:
    pue: float
    cop: float
    economizer_fraction: float
    q_rej_kw_per_kw_it: float
    evap_l_per_kwh_it: float
    drift_l_per_kwh_it: float
    blowdown_l_per_kwh_it: float
    withdrawal_l_per_kwh_it: float
    consumption_l_per_kwh_it: float
    discharge_l_per_kwh_it: float
    effective_coc: Optional[float]
    water_mass_balance_residual: float
    solids_mass_balance_residual: float


def solve_cooling_water_mass_balance(
    q_rej_kw_per_kw_it: float,
    evap_fraction: float,
    t_wb_c: float,
    target_coc: float = 4.0,
    drift_fraction_of_evap: float = 0.002,
) -> Tuple[float, float, float, float, float, float, Optional[float], float, float]:
    """
    Exact steady-state water & dissolved-solids mass balance for an evaporative
    cooling loop rejecting q_rej_kw_per_kw_it (kW_th / kW_IT).

    Governing conservation equations:
      1. Water mass balance:
           V_withdr = V_ev + V_bd + V_drift
           V_cons   = V_ev + V_drift        (water lost to atmosphere)
           V_disch  = V_bd                  (liquid blowdown returned/discharged)
           V_withdr - (V_cons + V_disch) == 0
      2. Dissolved-solids mass balance (steady-state CoC = C_basin / C_makeup):
           V_withdr * C_makeup = (V_bd + V_drift) * C_basin
           => CoC_eff = (V_ev + V_bd + V_drift) / (V_bd + V_drift)

    Physical feasibility bound:
      Because V_bd >= 0, the maximum physically achievable CoC for a given drift
      ratio f_d = V_drift / V_ev is:
           CoC_max = 1 + 1 / f_d
      If target_coc <= 1.0, ValueError is raised (impossible concentration ratio).
      If target_coc > CoC_max (e.g., extreme drift), V_bd = 0 and CoC_eff = CoC_max
      so that dissolved-solids conservation is NEVER violated by silent clamping!
    """
    if q_rej_kw_per_kw_it < 0.0:
        raise ValueError("Heat rejection cannot be negative.")
    if not (0.0 <= evap_fraction <= 1.0):
        raise ValueError("evap_fraction must be in [0, 1].")
    if target_coc <= 1.0:
        raise ValueError("Cycles of concentration (target_coc) must be > 1.0.")
    if drift_fraction_of_evap < 0.0:
        raise ValueError("drift_fraction_of_evap cannot be negative.")

    if evap_fraction == 0.0 or q_rej_kw_per_kw_it == 0.0:
        return (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, None, 0.0, 0.0)

    # 1 kWh = 3600 kJ; 1 kg water = 1 L water (at rho = 1000 kg/m^3)
    h_fg_kj_kg = latent_heat_vaporization_kj_kg(t_wb_c)
    v_ev = (3600.0 * evap_fraction * q_rej_kw_per_kw_it) / h_fg_kj_kg
    v_drift = drift_fraction_of_evap * v_ev

    # Exact steady-state blowdown from solids balance:
    # V_bd + V_drift = V_ev / (CoC - 1)
    required_purge = v_ev / (target_coc - 1.0)
    if required_purge >= v_drift:
        v_bd = required_purge - v_drift
        eff_coc = target_coc
    else:
        # Physically bounded by drift purge: V_bd = 0, CoC_eff = 1 + V_ev / V_drift
        v_bd = 0.0
        eff_coc = 1.0 + (v_ev / v_drift)

    v_withdr = v_ev + v_bd + v_drift
    v_cons = v_ev + v_drift
    v_disch = v_bd

    water_res = abs(v_withdr - (v_cons + v_disch))
    solids_res = abs(v_withdr - eff_coc * (v_bd + v_drift))
    return (v_ev, v_drift, v_bd, v_withdr, v_cons, v_disch, eff_coc, water_res, solids_res)


def coupled_hourly_cooling_state(
    t_db_c: float,
    rh_pct: float,
    pressure_kpa: float,
    cooling_type: str,
    target_coc: float = 4.0,
    ups_loss_frac: float = 0.08,
    misc_frac: float = 0.02,
    base_fan_pump_frac: float = 0.07,
    carnot_eff: float = 0.45,
    t_evap_c: float = 12.0,
    fan_altitude_exp: float = 2.0,
) -> CoolingMassBalanceResult:
    """
    Coupled M3 (PUE / thermodynamic chiller) + M4 (cooling water mass/solids balance)
    at a single meteorological state (T_db, RH, P).

    Supported cooling_type values (kept strictly separate — never inferred):
      - 'dry_air_cooled'
      - 'adiabatic_water_assist'
      - 'evaporative_tower'
      - 'hybrid_50_50'
    """
    valid_types = {
        "dry_air_cooled",
        "adiabatic_water_assist",
        "evaporative_tower",
        "hybrid_50_50",
    }
    if cooling_type not in valid_types:
        raise ValueError(f"Unsupported cooling_type '{cooling_type}'.")

    t_wb_c = exact_wet_bulb_c(t_db_c, rh_pct, pressure_kpa)
    fan_mult = altitude_fan_power_multiplier(t_db_c, pressure_kpa, fan_altitude_exp)

    if cooling_type == "hybrid_50_50":
        dry_res = coupled_hourly_cooling_state(
            t_db_c, rh_pct, pressure_kpa, "dry_air_cooled",
            target_coc, ups_loss_frac, misc_frac, base_fan_pump_frac,
            carnot_eff, t_evap_c, fan_altitude_exp
        )
        evap_res = coupled_hourly_cooling_state(
            t_db_c, rh_pct, pressure_kpa, "evaporative_tower",
            target_coc, ups_loss_frac, misc_frac, base_fan_pump_frac,
            carnot_eff, t_evap_c, fan_altitude_exp
        )
        v_withdr = 0.5 * (dry_res.withdrawal_l_per_kwh_it + evap_res.withdrawal_l_per_kwh_it)
        v_cons = 0.5 * (dry_res.consumption_l_per_kwh_it + evap_res.consumption_l_per_kwh_it)
        v_disch = 0.5 * (dry_res.discharge_l_per_kwh_it + evap_res.discharge_l_per_kwh_it)
        return CoolingMassBalanceResult(
            pue=0.5 * (dry_res.pue + evap_res.pue),
            cop=0.5 * (dry_res.cop + evap_res.cop),
            economizer_fraction=0.5 * (dry_res.economizer_fraction + evap_res.economizer_fraction),
            q_rej_kw_per_kw_it=0.5 * (dry_res.q_rej_kw_per_kw_it + evap_res.q_rej_kw_per_kw_it),
            evap_l_per_kwh_it=0.5 * evap_res.evap_l_per_kwh_it,
            drift_l_per_kwh_it=0.5 * evap_res.drift_l_per_kwh_it,
            blowdown_l_per_kwh_it=0.5 * evap_res.blowdown_l_per_kwh_it,
            withdrawal_l_per_kwh_it=v_withdr,
            consumption_l_per_kwh_it=v_cons,
            discharge_l_per_kwh_it=v_disch,
            effective_coc=evap_res.effective_coc,
            water_mass_balance_residual=abs(v_withdr - (v_cons + v_disch)),
            solids_mass_balance_residual=evap_res.solids_mass_balance_residual,
        )

    # Condenser sink temperature and economizer fraction
    if cooling_type == "evaporative_tower":
        t_cond_c = t_wb_c + 6.0  # tower approach (~3.5 K) + condenser approach (~2.5 K)
        # Smooth economizer bypass when T_wb < 18 C
        econ = max(0.0, min(1.0, (18.0 - t_wb_c) / 8.0))
        evap_frac = 0.80  # ~80% latent heat rejection in open cooling tower
        aux_frac = base_fan_pump_frac * (0.65 + 0.35 * fan_mult)
        coc_use = target_coc
    elif cooling_type == "adiabatic_water_assist":
        # Adiabatic pads activate only when T_db > 25 C
        if t_db_c > 25.0:
            t_sink = t_db_c - 0.70 * (t_db_c - t_wb_c)
            evap_frac = 0.14 * min(1.0, (t_db_c - 25.0) / 10.0)
        else:
            t_sink = t_db_c
            evap_frac = 0.0
        t_cond_c = t_sink + 8.0
        econ = max(0.0, min(1.0, (20.0 - t_sink) / 10.0))
        aux_frac = base_fan_pump_frac * (0.40 + 0.60 * fan_mult)
        coc_use = 10.0  # Once-through / high-concentration pad bleed (~10% bleed)
    else:  # dry_air_cooled
        t_cond_c = t_db_c + 10.0
        econ = max(0.0, min(1.0, (18.0 - t_db_c) / 10.0))
        evap_frac = 0.0
        aux_frac = base_fan_pump_frac * (0.25 + 0.75 * fan_mult)
        coc_use = target_coc

    t_e_k = t_evap_c + 273.15
    t_c_k = t_cond_c + 273.15
    lift_k = max(t_c_k - t_e_k, DELTA_T_MIN_K)
    cop = carnot_eff * (t_e_k / lift_k)

    chiller_power_per_kw_it = (1.0 - econ) / cop
    pue = 1.0 + ups_loss_frac + misc_frac + aux_frac + chiller_power_per_kw_it

    # Coupled heat rejection: IT load + chiller compressor work
    q_rej = 1.0 + chiller_power_per_kw_it

    v_ev, v_drift, v_bd, v_w, v_c, v_d, eff_coc, w_res, s_res = solve_cooling_water_mass_balance(
        q_rej_kw_per_kw_it=q_rej,
        evap_fraction=evap_frac,
        t_wb_c=t_wb_c,
        target_coc=coc_use,
        drift_fraction_of_evap=0.002 if cooling_type == "evaporative_tower" else 0.0,
    )

    return CoolingMassBalanceResult(
        pue=pue,
        cop=cop,
        economizer_fraction=econ,
        q_rej_kw_per_kw_it=q_rej,
        evap_l_per_kwh_it=v_ev,
        drift_l_per_kwh_it=v_drift,
        blowdown_l_per_kwh_it=v_bd,
        withdrawal_l_per_kwh_it=v_w,
        consumption_l_per_kwh_it=v_c,
        discharge_l_per_kwh_it=v_d,
        effective_coc=eff_coc,
        water_mass_balance_residual=w_res,
        solids_mass_balance_residual=s_res,
    )


def compare_era5_hourly_vs_monthly(
    hub_data: Dict,
    cooling_type: str,
    target_coc: float = 4.0,
) -> Dict:
    """
    Empirical 8,760-hour ERA5 hourly evaluation vs. 12-month monthly-average
    evaluation on the exact same CY2025 hourly meteorological dataset.
    Quantifies true empirical Jensen's inequality bias (hourly_mean - monthly_mean).
    """
    times: List[str] = hub_data["time"]
    temps: List[float] = hub_data["temperature_2m_c"]
    rhs: List[float] = hub_data["relative_humidity_2m_pct"]
    press_hpa: List[float] = hub_data["surface_pressure_hpa"]

    n = len(times)
    hourly_pues = []
    hourly_wue_c = []
    hourly_wue_w = []
    max_stull_diff = 0.0
    mean_stull_diff = 0.0

    # Group by YYYY-MM for monthly averages
    monthly_acc: Dict[str, List[Tuple[float, float, float]]] = {}
    for i in range(n):
        t_c = float(temps[i])
        rh = max(0.0, min(100.0, float(rhs[i])))
        p_kpa = float(press_hpa[i]) / 10.0
        ym = times[i][:7]
        monthly_acc.setdefault(ym, []).append((t_c, rh, p_kpa))

        res = coupled_hourly_cooling_state(t_c, rh, p_kpa, cooling_type, target_coc)
        hourly_pues.append(res.pue)
        hourly_wue_c.append(res.consumption_l_per_kwh_it)
        hourly_wue_w.append(res.withdrawal_l_per_kwh_it)

        twb_ex = exact_wet_bulb_c(t_c, rh, p_kpa)
        twb_st = stull_wet_bulb_c(t_c, rh)
        diff = abs(twb_ex - twb_st)
        mean_stull_diff += diff
        if diff > max_stull_diff:
            max_stull_diff = diff

    hourly_pue_mean = sum(hourly_pues) / n
    hourly_wue_c_mean = sum(hourly_wue_c) / n
    hourly_wue_w_mean = sum(hourly_wue_w) / n
    mean_stull_diff /= n

    # Evaluate on 12 monthly means (weighted by hours per month)
    m_pue_num = 0.0
    m_wue_c_num = 0.0
    m_wue_w_num = 0.0
    for ym, vals in monthly_acc.items():
        m_n = len(vals)
        t_m = sum(v[0] for v in vals) / m_n
        rh_m = sum(v[1] for v in vals) / m_n
        p_m = sum(v[2] for v in vals) / m_n
        res_m = coupled_hourly_cooling_state(t_m, rh_m, p_m, cooling_type, target_coc)
        m_pue_num += res_m.pue * m_n
        m_wue_c_num += res_m.consumption_l_per_kwh_it * m_n
        m_wue_w_num += res_m.withdrawal_l_per_kwh_it * m_n

    monthly_pue_mean = m_pue_num / n
    monthly_wue_c_mean = m_wue_c_num / n
    monthly_wue_w_mean = m_wue_w_num / n

    return {
        "data_basis": "EMPIRICAL_ERA5_HOURLY_CY2025",
        "hours_evaluated": n,
        "cooling_type": cooling_type,
        "elevation_m": hub_data.get("elevation_m"),
        "mean_pressure_kpa": round(sum(press_hpa) / (10.0 * n), 3),
        "hourly_annual_pue": round(hourly_pue_mean, 4),
        "monthly_mean_pue": round(monthly_pue_mean, 4),
        "empirical_jensen_pue_bias": round(hourly_pue_mean - monthly_pue_mean, 4),
        "hourly_annual_wue_cons_l_kwh": round(hourly_wue_c_mean, 4),
        "monthly_mean_wue_cons_l_kwh": round(monthly_wue_c_mean, 4),
        "empirical_jensen_wue_cons_bias": round(hourly_wue_c_mean - monthly_wue_c_mean, 4),
        "hourly_annual_wue_withdr_l_kwh": round(hourly_wue_w_mean, 4),
        "stull_vs_exact_twb_mean_diff_c": round(mean_stull_diff, 4),
        "stull_vs_exact_twb_max_diff_c": round(max_stull_diff, 4),
    }


# V1.2 Regime Parameter Presets (grounded in ASHRAE TC 9.9, LBNL, & Google/Uptime engineering literature)
M3_REGIME_PRESETS = {
    "colocation_frozen_v1_1": {
        "ups_loss_frac": 0.08,
        "misc_frac": 0.02,
        "base_fan_pump_frac": 0.07,
        "carnot_eff": 0.45,
        "t_evap_c": 12.0,
        "econ_twb_hi_c": 18.0,
        "econ_twb_span_c": 8.0,
        "evap_frac": 0.80,
        "basis": "V1.1 frozen colocation baseline (ASHRAE standard chilled water 12C, legacy/modern UPS 8%).",
    },
    "hyperscale_literature_v1_2": {
        "ups_loss_frac": 0.025,
        "misc_frac": 0.010,
        "base_fan_pump_frac": 0.030,
        "carnot_eff": 0.52,
        "t_evap_c": 20.0,
        "econ_twb_hi_c": 24.0,
        "econ_twb_span_c": 10.0,
        "evap_frac": 0.80,
        "basis": "V1.2 hyperscale engineering regime (ASHRAE A2/A3 elevated supply 20C, high-efficiency 97.5% UPS/distributed battery, extended waterside economizer).",
    },
}


def coupled_hourly_cooling_state_v1_2(
    t_db_c: float,
    rh_pct: float,
    pressure_kpa: float,
    cooling_type: str,
    regime: str = "colocation_frozen_v1_1",
    target_coc: float = 4.0,
    fan_altitude_exp: float = 1.5,
) -> CoolingMassBalanceResult:
    """
    V1.2 coupled M3+M4 state supporting both frozen V1.1 colocation and literature-grounded
    hyperscale thermodynamic regimes, plus parameterized fan_altitude_exp in [1.0, 2.0].
    """
    if regime not in M3_REGIME_PRESETS:
        raise ValueError(f"Unsupported regime '{regime}'.")
    if regime == "colocation_frozen_v1_1":
        return coupled_hourly_cooling_state(
            t_db_c, rh_pct, pressure_kpa, cooling_type,
            target_coc=target_coc, fan_altitude_exp=fan_altitude_exp
        )

    p = M3_REGIME_PRESETS[regime]
    t_wb_c = exact_wet_bulb_c(t_db_c, rh_pct, pressure_kpa)
    fan_mult = altitude_fan_power_multiplier(t_db_c, pressure_kpa, fan_altitude_exp)

    if cooling_type == "evaporative_tower":
        t_cond_c = t_wb_c + 4.5  # high-efficiency hyperscale tower + heat exchanger approach
        econ = max(0.0, min(1.0, (p["econ_twb_hi_c"] - t_wb_c) / p["econ_twb_span_c"]))
        evap_frac = p["evap_frac"]
        aux_frac = p["base_fan_pump_frac"] * (0.65 + 0.35 * fan_mult)
        coc_use = target_coc
    elif cooling_type == "adiabatic_water_assist":
        # Direct evaporative air-side free cooling (e.g., Meta/hyperscale evaporative air handlers)
        if t_db_c > 25.0:
            t_sink = t_db_c - 0.75 * (t_db_c - t_wb_c)
            evap_frac = 0.18 * min(1.0, (t_db_c - 25.0) / 10.0)
        else:
            t_sink = t_db_c
            evap_frac = 0.0
        t_cond_c = t_sink + 6.0
        econ = max(0.0, min(1.0, (25.0 - t_sink) / 10.0))
        aux_frac = p["base_fan_pump_frac"] * (0.40 + 0.60 * fan_mult)
        coc_use = 10.0
    elif cooling_type == "dry_air_cooled":
        t_cond_c = t_db_c + 8.0
        econ = max(0.0, min(1.0, (22.0 - t_db_c) / 10.0))
        evap_frac = 0.0
        aux_frac = p["base_fan_pump_frac"] * (0.25 + 0.75 * fan_mult)
        coc_use = target_coc
    else:
        raise ValueError(f"Unsupported cooling_type '{cooling_type}' for hyperscale regime.")

    t_e_k = p["t_evap_c"] + 273.15
    t_c_k = t_cond_c + 273.15
    lift_k = max(t_c_k - t_e_k, DELTA_T_MIN_K)
    cop = p["carnot_eff"] * (t_e_k / lift_k)

    chiller_power_per_kw_it = (1.0 - econ) / cop
    pue = 1.0 + p["ups_loss_frac"] + p["misc_frac"] + aux_frac + chiller_power_per_kw_it
    q_rej = 1.0 + chiller_power_per_kw_it

    v_ev, v_drift, v_bd, v_w, v_c, v_d, eff_coc, w_res, s_res = solve_cooling_water_mass_balance(
        q_rej_kw_per_kw_it=q_rej,
        evap_fraction=evap_frac,
        t_wb_c=t_wb_c,
        target_coc=coc_use,
        drift_fraction_of_evap=0.002 if cooling_type == "evaporative_tower" else 0.0,
    )
    return CoolingMassBalanceResult(
        pue=pue, cop=cop, economizer_fraction=econ, q_rej_kw_per_kw_it=q_rej,
        evap_l_per_kwh_it=v_ev, drift_l_per_kwh_it=v_drift, blowdown_l_per_kwh_it=v_bd,
        withdrawal_l_per_kwh_it=v_w, consumption_l_per_kwh_it=v_c, discharge_l_per_kwh_it=v_d,
        effective_coc=eff_coc, water_mass_balance_residual=w_res, solids_mass_balance_residual=s_res,
    )


def altitude_fan_sensitivity_bounds(
    t_db_c: float, pressure_kpa: float
) -> Dict[str, float]:
    """Returns VFD-relaxed (exp=1.0), nominal (exp=1.5), and constant-mass-flow (exp=2.0) fan multipliers."""
    return {
        "exp_1_0_vfd_relaxed": altitude_fan_power_multiplier(t_db_c, pressure_kpa, 1.0),
        "exp_1_5_nominal": altitude_fan_power_multiplier(t_db_c, pressure_kpa, 1.5),
        "exp_2_0_constant_mass_flow": altitude_fan_power_multiplier(t_db_c, pressure_kpa, 2.0),
    }


# ===========================================================================
# AEC-PI V1.3 Additions (V1.2 hyperscale preset preserved verbatim above)
# ===========================================================================

COLOCATION_VINTAGE_PRESETS = {
    "modern_post_2020": {
        "u_fixed": 0.015, "u_lin": 0.035, "u_quad": 0.015,  # Modern transformerless UPS (95-96% at 50% load)
        "m_fixed": 0.025, "m_var": 0.010,                   # Lighting, BMS, security, distribution
        "aux_standby": 0.045, "aux_var": 0.055,             # Standby CRAH/pumps + variable VFD fans/pumps
        "carnot_eff": 0.48, "t_evap_c": 14.0,
        "partload_cop_penalty": 0.12,                       # Mild chiller part-load efficiency drop
        "basis": "ASHRAE/LBNL modern multi-tenant colocation (post-2020, VFD chillers, high-eff UPS).",
    },
    "standard_2015_2020": {
        "u_fixed": 0.025, "u_lin": 0.050, "u_quad": 0.020,  # Double-conversion UPS (~92-93% at 50% load)
        "m_fixed": 0.035, "m_var": 0.015,
        "aux_standby": 0.065, "aux_var": 0.070,
        "carnot_eff": 0.43, "t_evap_c": 11.5,
        "partload_cop_penalty": 0.18,
        "basis": "Standard commercial colocation (2015-2020 vintage, chilled water + CRAH/CRAC).",
    },
    "legacy_pre_2015": {
        "u_fixed": 0.040, "u_lin": 0.065, "u_quad": 0.025,  # Older double-conversion UPS (~88-90% at 50% load)
        "m_fixed": 0.050, "m_var": 0.020,
        "aux_standby": 0.095, "aux_var": 0.085,
        "carnot_eff": 0.38, "t_evap_c": 9.5,
        "partload_cop_penalty": 0.25,
        "basis": "Legacy multi-tenant colocation (pre-2015, constant-speed auxiliaries, lower chilled-water setpoint).",
    },
}


@dataclass(frozen=True)
class ColocationPartLoadPUEResult:
    pue: float
    ups_loss_per_it: float
    misc_loss_per_it: float
    cooling_aux_per_it: float
    chiller_power_per_it: float
    effective_cop: float
    load_factor: float
    vintage: str
    cooling_type: str


def colocation_partload_pue_v1_3(
    t_db_c: float,
    rh_pct: float,
    pressure_kpa: float,
    cooling_type: str = "evaporative_tower",
    load_factor: float = 0.50,
    vintage: str = "standard_2015_2020",
    fan_altitude_exp: float = 1.5,
) -> ColocationPartLoadPUEResult:
    """
    V1.3 physically coupled commercial colocation PUE model incorporating:
      - Partial occupancy / average IT load factor (load_factor in (0, 1])
      - Double-conversion UPS part-load loss curve: u_fixed/lam + u_lin + u_quad*lam
      - Fixed + variable non-cooling electrical overhead: m_fixed/lam + m_var
      - Standby + variable cooling auxiliaries: aux_standby/lam + aux_var*fan_mult(P, T)
      - Chiller COP coupled to climate (exact barometric T_wb / T_db) AND part-load degradation
      - Facility vintage (modern_post_2020, standard_2015_2020, legacy_pre_2015)
    """
    if not (0.05 <= load_factor <= 1.0):
        raise ValueError("load_factor must be in [0.05, 1.0].")
    if vintage not in COLOCATION_VINTAGE_PRESETS:
        raise ValueError(f"Unsupported vintage '{vintage}'.")
    if cooling_type not in {"evaporative_tower", "dry_air_cooled", "adiabatic_water_assist", "hybrid_50_50"}:
        raise ValueError(f"Unsupported cooling_type '{cooling_type}'.")

    if cooling_type == "hybrid_50_50":
        r1 = colocation_partload_pue_v1_3(t_db_c, rh_pct, pressure_kpa, "evaporative_tower", load_factor, vintage, fan_altitude_exp)
        r2 = colocation_partload_pue_v1_3(t_db_c, rh_pct, pressure_kpa, "dry_air_cooled", load_factor, vintage, fan_altitude_exp)
        return ColocationPartLoadPUEResult(
            pue=0.5 * (r1.pue + r2.pue),
            ups_loss_per_it=0.5 * (r1.ups_loss_per_it + r2.ups_loss_per_it),
            misc_loss_per_it=0.5 * (r1.misc_loss_per_it + r2.misc_loss_per_it),
            cooling_aux_per_it=0.5 * (r1.cooling_aux_per_it + r2.cooling_aux_per_it),
            chiller_power_per_it=0.5 * (r1.chiller_power_per_it + r2.chiller_power_per_it),
            effective_cop=0.5 * (r1.effective_cop + r2.effective_cop),
            load_factor=load_factor,
            vintage=vintage,
            cooling_type="hybrid_50_50",
        )

    p = COLOCATION_VINTAGE_PRESETS[vintage]
    t_wb_c = exact_wet_bulb_c(t_db_c, rh_pct, pressure_kpa)
    fan_mult = altitude_fan_power_multiplier(t_db_c, pressure_kpa, fan_altitude_exp)

    # UPS and electrical distribution losses per unit IT load
    ups_loss = (p["u_fixed"] / load_factor) + p["u_lin"] + (p["u_quad"] * load_factor)
    misc_loss = (p["m_fixed"] / load_factor) + p["m_var"]

    # Condenser sink temperature and economizer fraction
    if cooling_type == "evaporative_tower":
        t_cond_c = t_wb_c + 6.0
        econ = max(0.0, min(1.0, (17.0 - t_wb_c) / 8.0))
        aux_var_eff = p["aux_var"] * (0.65 + 0.35 * fan_mult)
    elif cooling_type == "adiabatic_water_assist":
        t_sink = (t_db_c - 0.70 * (t_db_c - t_wb_c)) if t_db_c > 24.0 else t_db_c
        t_cond_c = t_sink + 8.0
        econ = max(0.0, min(1.0, (19.0 - t_sink) / 10.0))
        aux_var_eff = p["aux_var"] * (0.40 + 0.60 * fan_mult)
    else:  # dry_air_cooled
        t_cond_c = t_db_c + 10.0
        econ = max(0.0, min(1.0, (17.0 - t_db_c) / 10.0))
        aux_var_eff = p["aux_var"] * (0.25 + 0.75 * fan_mult)

    t_e_k = p["t_evap_c"] + 273.15
    t_c_k = t_cond_c + 273.15
    lift_k = max(t_c_k - t_e_k, DELTA_T_MIN_K)
    cop_full = p["carnot_eff"] * (t_e_k / lift_k)
    # Part-load chiller COP degradation at low load_factor (PLR)
    cop_eff = cop_full * (1.0 - p["partload_cop_penalty"] * (1.0 - load_factor))

    # Heat to reject includes IT load + UPS thermal dissipation inside conditioned space (~50% of UPS loss)
    thermal_load_per_it = 1.0 + 0.50 * ups_loss
    chiller_power = thermal_load_per_it * (1.0 - econ) / cop_eff
    cooling_aux = (p["aux_standby"] / load_factor) + aux_var_eff

    pue = 1.0 + ups_loss + misc_loss + cooling_aux + chiller_power
    return ColocationPartLoadPUEResult(
        pue=pue,
        ups_loss_per_it=ups_loss,
        misc_loss_per_it=misc_loss,
        cooling_aux_per_it=cooling_aux,
        chiller_power_per_it=chiller_power,
        effective_cop=cop_eff,
        load_factor=load_factor,
        vintage=vintage,
        cooling_type=cooling_type,
    )


@dataclass(frozen=True)
class DirectWaterV13Result:
    cooling_evap_l_kwh_it: float
    cooling_blowdown_l_kwh_it: float
    cooling_drift_l_kwh_it: float
    cooling_only_consumption_l_kwh_it: float
    cooling_only_withdrawal_l_kwh_it: float
    humidification_l_kwh_it: float
    domestic_and_treatment_l_kwh_it: float
    total_facility_withdrawal_l_kwh_it: float
    total_facility_withdrawal_l_kwh_total: float
    water_boundary_note: str


def direct_cooling_water_v1_3(
    t_db_c: float,
    rh_pct: float,
    pressure_kpa: float,
    cooling_type: str,
    pue_for_total_basis: float = 1.10,
    t_act_c: float = 20.0,
    evap_effectiveness: float = 0.78,
    target_coc: float = 4.0,
    recycle_fraction: float = 0.0,
    humidification_enabled: bool = True,
    domestic_treatment_l_kwh_it: float = 0.08,
) -> DirectWaterV13Result:
    """
    V1.3 Direct Water Requirements Model (M4) explicitly separating:
      1. Cooling-only water (evaporation + blowdown + drift)
      2. Humidification water (winter/dry-air hours when outdoor dew point < 5.5 C ASHRAE A1 min)
      3. Non-cooling domestic & water-treatment (RO reject / softener backwash) baseline
    Prevents conflating cooling-only evaporation with total facility water withdrawal!
    """
    if not (0.0 <= recycle_fraction <= 0.80):
        raise ValueError("recycle_fraction must be in [0.0, 0.80].")
    if not (0.50 <= evap_effectiveness <= 0.95):
        raise ValueError("evap_effectiveness must be in [0.50, 0.95].")

    t_wb_c = exact_wet_bulb_c(t_db_c, rh_pct, pressure_kpa)
    h_fg = latent_heat_vaporization_kj_kg(t_wb_c)

    # Estimate outdoor dew point (Magnus formula) for winter humidification check
    rh_safe = max(1.0, min(100.0, rh_pct))
    alpha_dp = math.log(rh_safe / 100.0) + (17.27 * t_db_c) / (t_db_c + 237.3)
    t_dp_c = (237.3 * alpha_dp) / (17.27 - alpha_dp)

    if cooling_type == "evaporative_tower":
        q_rej = max(1.0, pue_for_total_basis)
        v_ev, v_dr, v_bd, v_w, v_c, _, _, _, _ = solve_cooling_water_mass_balance(
            q_rej, 0.80, t_wb_c, target_coc, 0.002
        )
    elif cooling_type == "direct_evaporative_adiabatic":
        # Direct evaporative air-side free cooling (e.g., hyperscale evaporative air handlers)
        # Water evaporates whenever T_db > T_act_c proportionally to wet-bulb depression & airflow
        if t_db_c > t_act_c:
            wb_dep = max(0.0, t_db_c - t_wb_c)
            # Sensible-to-latent cooling load fraction carried by adiabatic pads
            # Bounded physically by thermal load (q_rej ~ 1.05 kW_th / kW_IT)
            pad_cool_c = evap_effectiveness * wb_dep
            # Typical air handler delta-T across server rack is ~12-15 K; fraction of cooling via evap:
            evap_frac = min(0.85, (pad_cool_c / 14.0) * min(1.0, (t_db_c - t_act_c) / 6.0))
        else:
            evap_frac = 0.0
        q_rej = 1.04
        v_ev, v_dr, v_bd, v_w, v_c, _, _, _, _ = solve_cooling_water_mass_balance(
            q_rej, evap_frac, t_wb_c, target_coc=6.0, drift_fraction_of_evap=0.0
        )
    elif cooling_type == "dry_air_cooled":
        v_ev = v_dr = v_bd = v_w = v_c = 0.0
    else:
        raise ValueError(f"Unsupported cooling_type '{cooling_type}' for M4 V1.3.")

    # Apply water recycling credit strictly to cooling makeup withdrawal (not evaporation loss)
    cooling_withdr_net = max(v_c, v_w * (1.0 - recycle_fraction))

    # Humidification in dry/cold air-side economizer hours (T_dp < 5.5 C ASHRAE A1 lower bound)
    if humidification_enabled and cooling_type == "direct_evaporative_adiabatic" and t_dp_c < 5.5:
        # Proportional to dew-point deficit below 5.5 C (~0.02-0.12 L/kWh_IT in cold/dry winter air)
        hum_l_kwh = min(0.15, 0.008 * (5.5 - t_dp_c))
    else:
        hum_l_kwh = 0.0

    total_withdr_it = cooling_withdr_net + hum_l_kwh + domestic_treatment_l_kwh_it
    total_withdr_tot = total_withdr_it / max(1.0, pue_for_total_basis)

    return DirectWaterV13Result(
        cooling_evap_l_kwh_it=v_ev,
        cooling_blowdown_l_kwh_it=v_bd,
        cooling_drift_l_kwh_it=v_dr,
        cooling_only_consumption_l_kwh_it=v_c,
        cooling_only_withdrawal_l_kwh_it=cooling_withdr_net,
        humidification_l_kwh_it=hum_l_kwh,
        domestic_and_treatment_l_kwh_it=domestic_treatment_l_kwh_it,
        total_facility_withdrawal_l_kwh_it=total_withdr_it,
        total_facility_withdrawal_l_kwh_total=total_withdr_tot,
        water_boundary_note="COOLING_ONLY_SEPARATED_FROM_TOTAL_FACILITY_WITHDRAWAL",
    )
