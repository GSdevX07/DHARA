"""
AEC-PI V1.4 — Stratified IT Capacity Proxy Model (M1_V1_4)

Instead of widening a single universal interval, M1_V1_4 stratifies physical density
by facility category (enterprise_colo vs. hyperscale_ai_colo) and strictly separates
White-Space (data hall) area from Gross Building area.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class CapacityEstimateV14:
    method: str
    category: str
    it_mw_low: float
    it_mw_mid: float
    it_mw_high: float
    interval_width_mw: float


# Frozen literature + V1.3 development-set stratified bounds (ZERO fitting on V1.4 holdout)
RACK_KW_BOUNDS = {
    "enterprise_colo": (3.2, 5.2, 8.0),       # Standard enterprise / retail colocation
    "hyperscale_ai_colo": (5.5, 8.5, 15.0),   # Modern hyperscale / AI-ready campus
    "unclassified": (3.5, 6.2, 15.0),         # V1.3 unstratified fallback
}

GROSS_AREA_W_SQFT_BOUNDS = {
    "enterprise_colo": (30.0, 50.0, 75.0),
    "hyperscale_ai_colo": (60.0, 95.0, 145.0),
    "unclassified": (30.0, 68.0, 145.0),
}

WHITE_SPACE_W_SQFT_BOUNDS = {
    "enterprise_colo": (85.0, 130.0, 190.0),
    "hyperscale_ai_colo": (140.0, 210.0, 320.0),
    "unclassified": (85.0, 165.0, 320.0),
}

GROSS_TO_IT_RATIO = (0.58, 0.65, 0.72)


def estimate_it_mw_from_racks_v1_4(racks: float, category: str = "unclassified") -> CapacityEstimateV14:
    lo_d, mid_d, hi_d = RACK_KW_BOUNDS[category]
    lo, mid, hi = racks * lo_d / 1000.0, racks * mid_d / 1000.0, racks * hi_d / 1000.0
    return CapacityEstimateV14("racks_stratified", category, round(lo, 3), round(mid, 3), round(hi, 3), round(hi - lo, 3))


def estimate_it_mw_from_gross_area_v1_4(gross_sqft: float, category: str = "unclassified") -> CapacityEstimateV14:
    lo_d, mid_d, hi_d = GROSS_AREA_W_SQFT_BOUNDS[category]
    lo, mid, hi = gross_sqft * lo_d / 1e6, gross_sqft * mid_d / 1e6, gross_sqft * hi_d / 1e6
    return CapacityEstimateV14("gross_area_stratified", category, round(lo, 3), round(mid, 3), round(hi, 3), round(hi - lo, 3))


def estimate_it_mw_from_white_space_v1_4(white_sqft: float, category: str = "unclassified") -> CapacityEstimateV14:
    lo_d, mid_d, hi_d = WHITE_SPACE_W_SQFT_BOUNDS[category]
    lo, mid, hi = white_sqft * lo_d / 1e6, white_sqft * mid_d / 1e6, white_sqft * hi_d / 1e6
    return CapacityEstimateV14("white_space_stratified", category, round(lo, 3), round(mid, 3), round(hi, 3), round(hi - lo, 3))


def estimate_it_mw_from_gross_power_v1_4(gross_mw: float) -> CapacityEstimateV14:
    lo_r, mid_r, hi_r = GROSS_TO_IT_RATIO
    lo, mid, hi = gross_mw * lo_r, gross_mw * mid_r, gross_mw * hi_r
    return CapacityEstimateV14("gross_power_ratio", "all", round(lo, 3), round(mid, 3), round(hi, 3), round(hi - lo, 3))
