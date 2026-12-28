"""
time_dependent_load_v1_7.py — Monthly Discretized Operational Capacity & Implied Electrical Load.

Replaces constant-capacity annual assumptions with monthly integration across
commissioning phases, expansions, and partial-year operation.
Strictly separates Built, RFS, Operational, and Contracted capacity.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import List, Optional, Tuple

DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]  # Standard 365-day FY (Apr-Mar or Jan-Dec)


@dataclass(frozen=True)
class MonthlyCapacitySegment:
    name: str
    operational_it_mw: float
    start_month_1_to_12: int     # 1-indexed month of FY when operational
    end_month_1_to_12: int = 12
    maturity_tier: str = "mature"  # "ramp_up", "maturing", "mature"


@dataclass(frozen=True)
class TimeDependentLoadResult:
    year_end_operational_mw: float
    time_weighted_operational_mw: float
    time_weighting_ratio: float
    annual_capacity_mwh: float
    implied_lambda_mid: Optional[float]
    implied_lambda_low: Optional[float]
    implied_lambda_high: Optional[float]
    governance_note: str


def compute_time_weighted_capacity_and_load(
    segments: List[MonthlyCapacitySegment],
    metered_total_mwh: Optional[float] = None,
    pue_low: Optional[float] = None,
    pue_mid: Optional[float] = None,
    pue_high: Optional[float] = None,
    population_aligned: bool = True,
) -> TimeDependentLoadResult:
    monthly_mw = [0.0] * 12
    for seg in segments:
        if not (1 <= seg.start_month_1_to_12 <= seg.end_month_1_to_12 <= 12):
            raise ValueError(f"Invalid month range for segment {seg.name}")
        for m in range(seg.start_month_1_to_12 - 1, seg.end_month_1_to_12):
            monthly_mw[m] += seg.operational_it_mw

    total_hours = sum(d * 24 for d in DAYS_IN_MONTH)
    cap_mwh = sum(mw * d * 24 for mw, d in zip(monthly_mw, DAYS_IN_MONTH))
    tw_mw = cap_mwh / total_hours
    ye_mw = monthly_mw[-1]
    ratio = tw_mw / ye_mw if ye_mw > 0 else 0.0

    lam_mid = lam_lo = lam_hi = None
    if metered_total_mwh is not None and pue_mid is not None and cap_mwh > 0:
        if not population_aligned:
            note = "POPULATION_MISMATCH_QUARANTINED: Electricity and capacity cover incompatible populations."
        else:
            lam_mid = (metered_total_mwh / pue_mid) / cap_mwh
            if pue_high is not None and pue_low is not None:
                lam_lo = (metered_total_mwh / pue_high) / cap_mwh
                lam_hi = (metered_total_mwh / pue_low) / cap_mwh
            note = "Aligned monthly time-weighted inverse load range (for diagnosis only; NEVER used as input to predict the same electricity target)."
    else:
        note = "Time-weighted capacity computed without metered electricity inversion."

    return TimeDependentLoadResult(
        year_end_operational_mw=round(ye_mw, 3),
        time_weighted_operational_mw=round(tw_mw, 3),
        time_weighting_ratio=round(ratio, 4),
        annual_capacity_mwh=round(cap_mwh, 2),
        implied_lambda_mid=round(lam_mid, 4) if lam_mid is not None else None,
        implied_lambda_low=round(lam_lo, 4) if lam_lo is not None else None,
        implied_lambda_high=round(lam_hi, 4) if lam_hi is not None else None,
        governance_note=note,
    )
