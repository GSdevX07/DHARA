"""
AEC-PI V1.8 Section 3: Dynamic Cooling Transition Equations.

All physical parameters are FROZEN from ASHRAE / engineering literature
prior to any independent holdout evaluation. No coefficients are tuned
to Yotta or any holdout facility.
"""

from __future__ import annotations
import math
from dataclasses import dataclass
from typing import Dict, List, Literal

TransitionModelType = Literal[
    "hard_threshold",
    "piecewise_linear",
    "smooth_logistic",
    "psychrometric_coupled",
]


@dataclass(frozen=True)
class CoolingArchitectureParams:
    """Frozen engineering parameters for an external heat-rejection class."""
    name: str
    f_max: float                # Maximum evaporative heat-rejection share [0, 1]
    t_c: float                  # Midpoint / hard activation dry-bulb temperature (deg C)
    t_on: float                 # Piecewise ramp onset dry-bulb temperature (deg C)
    t_full: float               # Piecewise full-evaporative dry-bulb temperature (deg C)
    k_logistic: float           # Logistic steepness (1 / deg C)
    rh_cutoff: float            # Relative humidity cutoff for adiabatic effectiveness (%)
    eta_pad: float              # Adiabatic pad saturation efficiency (0..1)
    coc_default: float          # Default cycles of concentration (for tower/adiabatic bleed)
    drift_frac_of_evap: float   # Drift as fraction of evaporative loss
    pue_base_elec: float        # Non-cooling electrical overhead (UPS/PDU/lighting)
    pue_cool_dry: float         # Cooling overhead in dry/free-cooling mode
    pue_cool_mech: float        # Incremental mechanical chiller overhead at high T_db
    w_noncool_l_per_kwh_it: float  # Prior engineering allowance for non-cooling site water (L/kWh_IT)


# Strictly FROZEN priors from ASHRAE TC 9.9, LBNL, and NREL engineering literature
# (NOT fitted to Yotta or OVHcloud holdout observations)
FROZEN_ARCHITECTURES: Dict[str, CoolingArchitectureParams] = {
    "adiabatic_air_chiller": CoolingArchitectureParams(
        name="Air-Cooled Chiller + Seasonal Adiabatic Assist",
        f_max=0.40,
        t_c=27.0,
        t_on=22.0,
        t_full=33.0,
        k_logistic=0.45,
        rh_cutoff=82.0,
        eta_pad=0.80,
        coc_default=4.0,       # Adiabatic pad flush/bleed ~25-33% of evaporation -> equiv COC~4
        drift_frac_of_evap=0.002,
        pue_base_elec=0.12,
        pue_cool_dry=0.14,
        pue_cool_mech=0.22,
        w_noncool_l_per_kwh_it=0.04,
    ),
    "dlc_dry_cooler_assist": CoolingArchitectureParams(
        name="Closed-Loop DLC + Dry Coolers (Seasonal Spray/Adiabatic Assist)",
        f_max=0.35,
        t_c=24.0,
        t_on=18.0,
        t_full=30.0,
        k_logistic=0.40,
        rh_cutoff=85.0,
        eta_pad=0.78,
        coc_default=4.0,
        drift_frac_of_evap=0.002,
        pue_base_elec=0.10,
        pue_cool_dry=0.08,
        pue_cool_mech=0.12,
        w_noncool_l_per_kwh_it=0.08,
    ),
    "hybrid_dry_open_tower": CoolingArchitectureParams(
        name="Hybrid Dry Cooler / Thermosyphon + Open Cooling Tower",
        f_max=0.65,
        t_c=16.0,
        t_on=8.0,
        t_full=24.0,
        k_logistic=0.30,
        rh_cutoff=95.0,
        eta_pad=0.85,
        coc_default=5.0,
        drift_frac_of_evap=0.001,
        pue_base_elec=0.04,
        pue_cool_dry=0.03,
        pue_cool_mech=0.08,
        w_noncool_l_per_kwh_it=0.02,
    ),
    "open_cooling_tower": CoolingArchitectureParams(
        name="Water-Cooled Chiller + Open Evaporative Cooling Tower",
        f_max=0.80,
        t_c=10.0,
        t_on=2.0,
        t_full=18.0,
        k_logistic=0.25,
        rh_cutoff=98.0,
        eta_pad=0.85,
        coc_default=5.0,
        drift_frac_of_evap=0.001,
        pue_base_elec=0.14,
        pue_cool_dry=0.16,
        pue_cool_mech=0.24,
        w_noncool_l_per_kwh_it=0.05,
    ),
    "pure_dry_air_cooled": CoolingArchitectureParams(
        name="Pure Dry Air-Cooled Chiller (Zero Evaporative Cooling)",
        f_max=0.0,
        t_c=50.0,
        t_on=50.0,
        t_full=60.0,
        k_logistic=0.45,
        rh_cutoff=80.0,
        eta_pad=0.0,
        coc_default=10.0,
        drift_frac_of_evap=0.0,
        pue_base_elec=0.14,
        pue_cool_dry=0.20,
        pue_cool_mech=0.28,
        w_noncool_l_per_kwh_it=0.03,
    ),
}


def latent_heat_vaporization_kj_per_kg(t_wb_c: float) -> float:
    """Temperature-dependent latent heat of vaporization h_fg(T_wb) in kJ/kg (valid 0..50 C)."""
    return max(2250.0, 2501.3 - 2.361 * t_wb_c)


def saturation_vapor_pressure_hpa(t_c: float) -> float:
    """Tetens formula for saturation vapor pressure (hPa)."""
    return 6.1078 * math.exp((17.27 * t_c) / (t_c + 237.3))


def moist_air_density_kg_per_m3(t_db_c: float, rh_pct: float, p_hpa: float = 1013.25) -> float:
    """Exact ideal-gas moist air density (kg/m^3) incorporating atmospheric pressure and humidity."""
    t_k = t_db_c + 273.15
    e_s = saturation_vapor_pressure_hpa(t_db_c)
    e_v = max(0.0, min(p_hpa * 0.5, (rh_pct / 100.0) * e_s))
    p_d_pa = (p_hpa - e_v) * 100.0
    p_v_pa = e_v * 100.0
    r_d = 287.058
    r_v = 461.495
    return (p_d_pa / (r_d * t_k)) + (p_v_pa / (r_v * t_k))


def humidity_attenuation(rh_pct: float, rh_cutoff: float) -> float:
    """Smooth psychrometric attenuation as RH approaches saturation/monsoon cutoff."""
    if rh_pct >= rh_cutoff + 8.0:
        return 0.05
    if rh_pct <= rh_cutoff - 12.0:
        return 1.0
    x = (rh_pct - (rh_cutoff - 12.0)) / 20.0
    return max(0.05, min(1.0, 1.0 - 0.95 * x))


def compute_hourly_evap_fraction(
    model_type: TransitionModelType,
    arch: CoolingArchitectureParams,
    t_db_c: float,
    rh_pct: float,
    t_wb_c: float,
    p_hpa: float = 1013.25,
    load_frac: float = 0.65,
    t_c_override: float | None = None,
    f_max_override: float | None = None,
) -> float:
    """
    Compute instantaneous evaporative heat-rejection fraction f_evap(t) in [0, 1].
    """
    f_max = arch.f_max if f_max_override is None else max(0.0, min(1.0, f_max_override))
    if f_max <= 0.0:
        return 0.0

    t_c = arch.t_c if t_c_override is None else t_c_override

    if model_type == "hard_threshold":
        if t_db_c > t_c and rh_pct < arch.rh_cutoff:
            return f_max
        return 0.0

    if model_type == "piecewise_linear":
        shift = t_c - arch.t_c
        t_on = arch.t_on + shift
        t_full = arch.t_full + shift
        if t_full <= t_on:
            ramp = 1.0 if t_db_c > t_on else 0.0
        else:
            ramp = max(0.0, min(1.0, (t_db_c - t_on) / (t_full - t_on)))
        return f_max * ramp * humidity_attenuation(rh_pct, arch.rh_cutoff)

    if model_type == "smooth_logistic":
        z = -arch.k_logistic * (t_db_c - t_c)
        z = max(-40.0, min(40.0, z))
        sig = 1.0 / (1.0 + math.exp(z))
        return f_max * sig * humidity_attenuation(rh_pct, arch.rh_cutoff)

    if model_type == "psychrometric_coupled":
        # Pressure-dependent air density reduces dry-coil sensible heat rejection at altitude
        rho = moist_air_density_kg_per_m3(t_db_c, rh_pct, p_hpa)
        rho_std = 1.204  # kg/m^3 at 20 C, 1013.25 hPa
        density_ratio = max(0.65, min(1.15, rho / rho_std))

        # Effective dry-cooler approach threshold shifts down slightly at high load & low air density
        t_eff_c = t_c - 2.5 * (load_frac - 0.65) - 3.0 * (1.0 - density_ratio)

        # Wet-bulb depression driving adiabatic/evaporative effectiveness
        wb_dep = max(0.0, t_db_c - t_wb_c)
        # Psychrometric driving factor: saturates near wb_dep = 6..10 C for adiabatic,
        # while open cooling towers still reject latent heat even at lower wb_dep
        if arch.name.startswith("Water-Cooled") or arch.name.startswith("Hybrid"):
            psychro_drive = max(0.25, min(1.0, 0.35 + 0.08 * wb_dep))
        else:
            psychro_drive = min(1.0, (arch.eta_pad * wb_dep) / 6.5) * humidity_attenuation(rh_pct, arch.rh_cutoff)

        z = -arch.k_logistic * (t_db_c - t_eff_c)
        z = max(-40.0, min(40.0, z))
        thermal_demand = 1.0 / (1.0 + math.exp(z))
        return max(0.0, min(f_max, f_max * thermal_demand * psychro_drive))

    raise ValueError(f"Unknown transition model_type: {model_type}")
