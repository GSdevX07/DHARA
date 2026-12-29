"""
proxies.py — M1 capacity-proxy interval converters and M2 coupled vs. alternative
part-load electricity models.

Explicit scientific note:
High utilization (lambda) combined with high PUE is NOT universally physically
impossible across heterogeneous facilities (e.g., legacy DX/chilled-water plants
in hot-humid climates can run PUE >= 1.75 at lambda = 0.70, consistent with Sify's
FY24-25 portfolio PUE of 1.7554). Within a single fixed-architecture plant along
its part-load curve, fixed overhead alpha causes dPUE/dlambda = -alpha/lambda^2 < 0.
We therefore compare four admissible parameterizations side by side without claiming
that narrower scenario ranges automatically imply higher empirical accuracy.
"""

from dataclasses import dataclass
from typing import Dict, Tuple
import math

HOURS_PER_YEAR = 8760.0
SQFT_TO_M2 = 0.09290304


@dataclass(frozen=True)
class CapacityEnvelope:
    low_mw: float
    high_mw: float
    basis: str


@dataclass(frozen=True)
class ElectricityEnvelope:
    model_variant: str
    low_mwh: float
    central_mwh: float
    high_mwh: float
    ratio_r: float
    log_width: float
    pue_at_low_load_high_overhead: float
    pue_at_high_load_low_overhead: float
    note: str


def _validate_positive(val: float, name: str) -> None:
    if not (math.isfinite(val) and val > 0.0):
        raise ValueError(f"{name} must be strictly positive and finite, got {val}.")


def m1_gross_to_it_mw(gross_mw: float, r_low: float = 0.40, r_high: float = 0.67) -> CapacityEnvelope:
    """Level C proxy: gross electrical supply -> IT load envelope [r_low, r_high]."""
    _validate_positive(gross_mw, "gross_mw")
    if not (0.0 < r_low <= r_high <= 1.0):
        raise ValueError("Invalid IT-to-gross ratio bounds.")
    return CapacityEnvelope(gross_mw * r_low, gross_mw * r_high, "M1_GROSS_TO_IT_RATIO")


def m1_racks_to_it_mw(racks: float, kw_low: float = 4.2, kw_high: float = 10.3) -> CapacityEnvelope:
    """Level D proxy: rack count -> IT load envelope (4.2-10.3 kW/rack)."""
    _validate_positive(racks, "racks")
    if not (0.0 < kw_low <= kw_high):
        raise ValueError("Invalid rack power density bounds.")
    return CapacityEnvelope((racks * kw_low) / 1000.0, (racks * kw_high) / 1000.0, "M1_RACK_DENSITY")


def m1_area_sqft_to_it_mw(
    area_sqft: float, w_m2_low: float = 256.0, w_m2_high: float = 1163.0
) -> CapacityEnvelope:
    """Level E proxy: white-space/gross floor area -> IT load envelope (256-1,163 W/m^2)."""
    _validate_positive(area_sqft, "area_sqft")
    if not (0.0 < w_m2_low <= w_m2_high):
        raise ValueError("Invalid areal power density bounds.")
    area_m2 = area_sqft * SQFT_TO_M2
    return CapacityEnvelope((area_m2 * w_m2_low) / 1e6, (area_m2 * w_m2_high) / 1e6, "M1_AREA_DENSITY")


def facility_power_affine_mw(c_mw: float, lam: float, alpha: float, beta: float) -> float:
    """
    Coupled affine facility power law:
      P_facility(lambda) = C * (alpha + beta * lambda)
    Behavior at zero IT load (lambda = 0): P_facility(0) = C * alpha (non-zero
    parasitic/standby overhead; PUE diverges as 1/lambda -> +inf, as physically observed).
    """
    if not (math.isfinite(c_mw) and c_mw >= 0.0):
        raise ValueError("c_mw must be finite and non-negative.")
    if not (math.isfinite(lam) and 0.0 <= lam <= 1.0):
        raise ValueError("Utilization lambda must be in [0, 1].")
    if not (math.isfinite(alpha) and alpha >= 0.0):
        raise ValueError("Fixed overhead coefficient alpha must be >= 0.")
    if not (math.isfinite(beta) and beta >= 1.0):
        raise ValueError("Marginal power coefficient beta must be >= 1.0 (energy conservation: P_fac >= P_IT).")
    return c_mw * (alpha + beta * lam)


def pue_affine(lam: float, alpha: float, beta: float) -> float:
    """Implied PUE(lambda) = beta + alpha / lambda (undefined at lambda = 0)."""
    if not (math.isfinite(lam) and 0.0 < lam <= 1.0):
        raise ValueError("PUE requires utilization lambda in (0, 1].")
    if alpha < 0.0 or beta < 1.0:
        raise ValueError("Invalid affine coefficients (require alpha >= 0, beta >= 1).")
    return beta + alpha / lam


def compare_m2_electricity_models(
    c_mw: float,
    lam_bounds: Tuple[float, float, float] = (0.30, 0.50, 0.70),
) -> Dict[str, ElectricityEnvelope]:
    """
    Compares 4 physically admissible M2 annual electricity models for IT capacity c_mw:
      1. uncoupled_rectangular: lambda in [0.30, 0.70] x PUE in [1.30, 1.80]
      2. coupled_affine_modern: alpha in [0.08, 0.20], beta in [1.15, 1.38]
      3. coupled_affine_legacy_inclusive: alpha in [0.08, 0.25], beta in [1.15, 1.50]
         (accommodates legacy Indian colocation fleets with PUE ~1.75-1.85 at high load)
      4. coupled_quadratic_convex: P_fac = C*(alpha + beta*lambda + gamma2*lambda^2),
         gamma2 in [0.0, 0.12] capturing I^2R ohmic losses and condenser approach rise.
    """
    _validate_positive(c_mw, "c_mw")
    lam_lo, lam_mid, lam_hi = lam_bounds
    if not (0.0 < lam_lo <= lam_mid <= lam_hi <= 1.0):
        raise ValueError("Invalid utilization bounds.")

    results: Dict[str, ElectricityEnvelope] = {}

    # 1. Uncoupled rectangular
    u_lo = HOURS_PER_YEAR * c_mw * lam_lo * 1.30
    u_mid = HOURS_PER_YEAR * c_mw * lam_mid * 1.50
    u_hi = HOURS_PER_YEAR * c_mw * lam_hi * 1.80
    results["uncoupled_rectangular"] = ElectricityEnvelope(
        "uncoupled_rectangular", u_lo, u_mid, u_hi, u_hi / u_lo, math.log(u_hi / u_lo),
        1.80, 1.30,
        "Independent lambda x PUE rectangle; includes (lambda=0.70, PUE=1.80) corner."
    )

    # 2. Coupled affine (modern colocation/hyperscale fleet)
    m_lo = HOURS_PER_YEAR * facility_power_affine_mw(c_mw, lam_lo, 0.08, 1.15)
    m_mid = HOURS_PER_YEAR * facility_power_affine_mw(c_mw, lam_mid, 0.14, 1.24)
    m_hi = HOURS_PER_YEAR * facility_power_affine_mw(c_mw, lam_hi, 0.20, 1.38)
    results["coupled_affine_modern"] = ElectricityEnvelope(
        "coupled_affine_modern", m_lo, m_mid, m_hi, m_hi / m_lo, math.log(m_hi / m_lo),
        pue_affine(lam_lo, 0.20, 1.38), pue_affine(lam_hi, 0.08, 1.15),
        "Fixed-architecture affine part-load model for modern Indian colocation/hyperscale plants."
    )

    # 3. Coupled affine (legacy-inclusive Indian fleet, consistent with Sify 1.7554 portfolio PUE)
    l_lo = HOURS_PER_YEAR * facility_power_affine_mw(c_mw, lam_lo, 0.08, 1.15)
    l_mid = HOURS_PER_YEAR * facility_power_affine_mw(c_mw, lam_mid, 0.16, 1.30)
    l_hi = HOURS_PER_YEAR * facility_power_affine_mw(c_mw, lam_hi, 0.25, 1.50)
    results["coupled_affine_legacy_inclusive"] = ElectricityEnvelope(
        "coupled_affine_legacy_inclusive", l_lo, l_mid, l_hi, l_hi / l_lo, math.log(l_hi / l_lo),
        pue_affine(lam_lo, 0.25, 1.50), pue_affine(lam_hi, 0.08, 1.15),
        "Legacy-inclusive coupled affine model permitting PUE up to 1.86 at lambda=0.70."
    )

    # 4. Coupled quadratic convex-loss model (adds gamma2 * lambda^2 ohmic/condenser penalty)
    q_lo = HOURS_PER_YEAR * c_mw * (0.08 + 1.15 * lam_lo + 0.00 * (lam_lo ** 2))
    q_mid = HOURS_PER_YEAR * c_mw * (0.14 + 1.24 * lam_mid + 0.05 * (lam_mid ** 2))
    q_hi = HOURS_PER_YEAR * c_mw * (0.20 + 1.38 * lam_hi + 0.12 * (lam_hi ** 2))
    results["coupled_quadratic_convex"] = ElectricityEnvelope(
        "coupled_quadratic_convex", q_lo, q_mid, q_hi, q_hi / q_lo, math.log(q_hi / q_lo),
        (0.20 + 1.38 * lam_lo + 0.12 * lam_lo ** 2) / lam_lo,
        (0.08 + 1.15 * lam_hi) / lam_hi,
        "Adds convex I^2R distribution and peak condenser-approach loss term gamma2*lambda^2."
    )

    return results


def m1_area_sqft_to_it_mw_v1_2(
    area_sqft: float,
    area_basis: str = "gross_building",
) -> CapacityEnvelope:
    """
    V1.2 M1 floor-area converter distinguishing gross building area from IT whitespace.
    Empirical Indian disclosures (e.g., Yotta NM1 37.1 W/sqft gross, AdaniConneX Chennai 1
    35.0 W/sqft gross) report gross building area, where IT whitespace is ~25-35% of gross area.
      - gross_building: 25 to 65 W/sqft (269 to 700 W/m^2 gross)
      - whitespace:     80 to 250 W/sqft (861 to 2,691 W/m^2 whitespace)
    """
    _validate_positive(area_sqft, "area_sqft")
    if area_basis == "gross_building":
        return CapacityEnvelope((area_sqft * 25.0) / 1e6, (area_sqft * 65.0) / 1e6, "M1_GROSS_BUILDING_AREA_DENSITY")
    elif area_basis == "whitespace":
        return CapacityEnvelope((area_sqft * 80.0) / 1e6, (area_sqft * 250.0) / 1e6, "M1_WHITESPACE_AREA_DENSITY")
    else:
        raise ValueError("area_basis must be 'gross_building' or 'whitespace'.")


def m1_racks_to_it_mw_v1_3(racks: float, kw_low: float = 3.5, kw_high: float = 15.0) -> CapacityEnvelope:
    """
    V1.3 M1 rack-density converter reflecting 13 verified Indian commercial DC pairs
    (Yotta + CtrlS: empirical range 2.86-15.33 kW/rack; enterprise-to-AI-ready colocation).
    """
    _validate_positive(racks, "racks")
    return CapacityEnvelope((racks * kw_low) / 1000.0, (racks * kw_high) / 1000.0, "M1_V1_3_INDIA_RACK_DENSITY")


def m1_area_sqft_to_it_mw_v1_3(
    area_sqft: float, area_basis: str = "gross_building"
) -> CapacityEnvelope:
    """
    V1.3 M1 floor-area converter reflecting 8 verified Indian gross-building pairs
    (STT Chennai 7 35.7, AdaniConneX 35.0, Yotta NM1 37.1, Yotta G1 47.6, CtrlS DC3 68.5,
    CtrlS Chennai 72.0, Yotta D1 96.0, CtrlS DC1/2 101.5, CtrlS DC4/5 139-140 W/sqft):
      - gross_building: 30 to 145 W/sqft (multi-story traditional to high-density Indian colocation)
      - whitespace:     80 to 250 W/sqft
    """
    _validate_positive(area_sqft, "area_sqft")
    if area_basis == "gross_building":
        return CapacityEnvelope((area_sqft * 30.0) / 1e6, (area_sqft * 145.0) / 1e6, "M1_V1_3_GROSS_BUILDING_AREA")
    elif area_basis == "whitespace":
        return CapacityEnvelope((area_sqft * 80.0) / 1e6, (area_sqft * 250.0) / 1e6, "M1_V1_3_WHITESPACE_AREA")
    raise ValueError("area_basis must be 'gross_building' or 'whitespace'.")
