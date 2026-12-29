"""
select.py — Dual-Metric Selective Publication & Abstention Gate (AEC-PI V1.1).

Quantity-specific thresholds justified by decision materiality:
  - Electricity (MWh/yr) & Carbon (tCO2/yr):
      W_log <= ln(4) = 1.3863 (R <= 4.0): PUBLISH_CENTER_AND_RANGE
      W_log <= ln(6) = 1.7918 (R <= 6.0): PUBLISH_RANGE_ONLY
      W_log <= ln(8) = 2.0794 (R <= 8.0): SCREENING_ONLY
      W_log >  ln(8)          (R >  8.0): ABSTAIN
  - Direct Cooling Water (m^3/yr):
      When L == 0 (dry air-cooled or zero-water scenario):
        W_log is undefined (R = inf); apply Absolute Materiality Threshold:
          U == 0 -> PUBLISH_EXACT_ZERO_CONDITIONAL
          U <= abs_materiality_m3 (500,000 m^3/yr for conditional range) -> PUBLISH_RANGE_ONLY
          U >  abs_materiality_m3 -> SCREENING_ONLY
      When L > 0 (conditioned on known cooling scenario):
        Same W_log hierarchy as electricity.
  - Indirect Grid Water (m^3/yr):
      Inherits wider fuel-mix water intensity range (factor ~4.33x in M5 alone);
      uses W_log <= ln(12) = 2.4849 for PUBLISH_RANGE_ONLY (never publishes a
      single central point for indirect water without plant-specific dispatch).
"""

from dataclasses import dataclass
from typing import Optional
import math

WLOG_CENTER_MAX = math.log(4.0)      # 1.3863
WLOG_RANGE_MAX = math.log(6.0)       # 1.7918
WLOG_SCREENING_MAX = math.log(8.0)   # 2.0794
WLOG_INDIRECT_WATER_MAX = math.log(12.0)  # 2.4849
ABS_WATER_MATERIALITY_M3 = 500_000.0


@dataclass(frozen=True)
class GateDecision:
    decision: str
    interval_type: str
    log_width: Optional[float]
    ratio_r: Optional[float]
    abs_width: float
    rationale: str


def evaluate_publication_gate(
    low: float,
    high: float,
    quantity: str,
    interval_type: str = "SCENARIO_ENVELOPE",
    abs_materiality_threshold: float = ABS_WATER_MATERIALITY_M3,
) -> GateDecision:
    """Evaluates whether an interval [low, high] may be published, range-only, screening, or abstained."""
    if not (math.isfinite(low) and math.isfinite(high)):
        raise ValueError("Bounds must be finite.")
    if low < 0.0 or high < low:
        raise ValueError(f"Invalid interval bounds: [{low}, {high}].")

    abs_w = high - low

    # Zero lower bound case (e.g., dry air-cooled cooling water)
    if low == 0.0:
        if high == 0.0:
            return GateDecision(
                decision="PUBLISH_CENTER_AND_RANGE",
                interval_type=interval_type,
                log_width=0.0,
                ratio_r=1.0,
                abs_width=0.0,
                rationale="Exact zero conditional cooling water under dry air-cooled scenario.",
            )
        if abs_w <= abs_materiality_threshold:
            return GateDecision(
                decision="PUBLISH_RANGE_ONLY",
                interval_type=interval_type,
                log_width=None,
                ratio_r=None,
                abs_width=abs_w,
                rationale=f"Zero lower bound bypassed W_log; abs width {abs_w:.1f} <= materiality threshold {abs_materiality_threshold:.1f}.",
            )
        return GateDecision(
            decision="SCREENING_ONLY",
            interval_type=interval_type,
            log_width=None,
            ratio_r=None,
            abs_width=abs_w,
            rationale=f"Zero lower bound with large abs width {abs_w:.1f} > materiality threshold.",
        )

    ratio = high / low
    wlog = math.log(ratio)

    # Indirect water uses range-only threshold because Indian thermal water intensity varies ~4.3x
    if quantity == "indirect_water_m3":
        if wlog <= WLOG_INDIRECT_WATER_MAX:
            return GateDecision(
                decision="PUBLISH_RANGE_ONLY",
                interval_type=interval_type,
                log_width=round(wlog, 4),
                ratio_r=round(ratio, 3),
                abs_width=abs_w,
                rationale="Indirect power-generation water published as range-only due to generator-level cooling diversity.",
            )
        return GateDecision(
            decision="ABSTAIN",
            interval_type=interval_type,
            log_width=round(wlog, 4),
            ratio_r=round(ratio, 3),
            abs_width=abs_w,
            rationale=f"Indirect water W_log={wlog:.3f} exceeds max range-only threshold {WLOG_INDIRECT_WATER_MAX:.3f}.",
        )

    if wlog <= WLOG_CENTER_MAX:
        return GateDecision(
            decision="PUBLISH_CENTER_AND_RANGE",
            interval_type=interval_type,
            log_width=round(wlog, 4),
            ratio_r=round(ratio, 3),
            abs_width=abs_w,
            rationale=f"W_log={wlog:.4f} <= {WLOG_CENTER_MAX:.4f} (R={ratio:.3f} <= 4.0).",
        )
    if wlog <= WLOG_RANGE_MAX:
        return GateDecision(
            decision="PUBLISH_RANGE_ONLY",
            interval_type=interval_type,
            log_width=round(wlog, 4),
            ratio_r=round(ratio, 3),
            abs_width=abs_w,
            rationale=f"W_log={wlog:.4f} in (1.386, 1.792]; publish range only without central value.",
        )
    if wlog <= WLOG_SCREENING_MAX:
        return GateDecision(
            decision="SCREENING_ONLY",
            interval_type=interval_type,
            log_width=round(wlog, 4),
            ratio_r=round(ratio, 3),
            abs_width=abs_w,
            rationale=f"W_log={wlog:.4f} in (1.792, 2.079]; opt-in research screening only.",
        )
    return GateDecision(
        decision="ABSTAIN",
        interval_type=interval_type,
        log_width=round(wlog, 4),
        ratio_r=round(ratio, 3),
        abs_width=abs_w,
        rationale=f"W_log={wlog:.4f} > {WLOG_SCREENING_MAX:.4f} (R={ratio:.3f} > 8.0); unacceptably wide.",
    )
