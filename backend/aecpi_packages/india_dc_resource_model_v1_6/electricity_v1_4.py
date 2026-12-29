"""
AEC-PI V1.4 — Lifecycle-Conditioned Electrical Load & Electricity Model (M2_V1_4)

Explicitly distinguishes electrical IT load factor (lambda_IT = P_IT_avg / P_IT_rated)
from server CPU/GPU utilization, and conditions lambda_IT on verified lifecycle stage
rather than applying one universal arbitrary default.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Tuple


LIFECYCLE_LOAD_BOUNDS: dict[str, Tuple[float, float, float]] = {
    "commissioning_yr1": (0.10, 0.22, 0.35),   # Year-1 commissioning / ramp (e.g., Equinix DB5x 14%-43%)
    "ramping_colo": (0.25, 0.40, 0.55),        # Expanding multi-tenant colocation (e.g., Sify ~33%)
    "mature_colo": (0.40, 0.55, 0.70),         # Mature contracted colocation
    "hyperscale_hpc": (0.40, 0.60, 0.80),      # Hyperscale / National Lab HPC (Frontier 42%, NERSC 56%)
    "unknown_operating": (0.30, 0.50, 0.70),   # Uninformed operating fallback (preserved from V1.3)
}


@dataclass(frozen=True)
class ElectricityV14Result:
    lifecycle_stage: str
    it_mw: float
    lambda_low: float
    lambda_mid: float
    lambda_high: float
    total_gwh_low: float
    total_gwh_mid: float
    total_gwh_high: float
    it_gwh_mid: float


def estimate_electricity_v1_4(
    it_mw: float,
    pue_low: float,
    pue_mid: float,
    pue_high: float,
    lifecycle_stage: str = "unknown_operating",
    hours_per_year: float = 8760.0,
) -> ElectricityV14Result:
    if lifecycle_stage not in LIFECYCLE_LOAD_BOUNDS:
        raise ValueError(f"Unknown lifecycle_stage: {lifecycle_stage}")
    lam_lo, lam_mid, lam_hi = LIFECYCLE_LOAD_BOUNDS[lifecycle_stage]
    # Note: lower load corresponds to higher PUE (coupled inverse monotonicity)
    it_gwh_lo = it_mw * lam_lo * hours_per_year / 1000.0
    it_gwh_mid = it_mw * lam_mid * hours_per_year / 1000.0
    it_gwh_hi = it_mw * lam_hi * hours_per_year / 1000.0

    # Coupled bounds: at low load PUE is higher (pue_high), at high load PUE is lower (pue_low)
    # Use min/max to guarantee monotonic envelope even under extreme PUE spread
    e_a = it_gwh_lo * pue_high
    e_b = it_gwh_hi * pue_low
    e_lo = min(e_a, it_gwh_lo * pue_mid)
    e_hi = max(e_b, it_gwh_hi * pue_mid)
    e_mid = it_gwh_mid * pue_mid

    return ElectricityV14Result(
        lifecycle_stage=lifecycle_stage,
        it_mw=round(it_mw, 3),
        lambda_low=lam_lo,
        lambda_mid=lam_mid,
        lambda_high=lam_hi,
        total_gwh_low=round(e_lo, 2),
        total_gwh_mid=round(e_mid, 2),
        total_gwh_high=round(e_hi, 2),
        it_gwh_mid=round(it_gwh_mid, 2),
    )
