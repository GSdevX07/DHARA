"""
AEC-PI V1.5 — Age/Maturity-Conditioned Blind Colocation PUE Model & Honest Benchmark Gate.

Tests whether conditioning blind commercial colocation PUE on commissioning vintage
(pre-2015 legacy vs. 2015-2019 mid-gen vs. 2020+ modern containment) + ambient climate
outperforms the simple Fixed 1.50 baseline when IT occupancy lambda_IT is unobserved.
Frozen priors BEFORE holdout evaluation — zero post-hoc tuning.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass
class ColocationPUEV15Estimate:
    point_pue: float
    lo_pue: float
    hi_pue: float
    mode: str
    vintage_band: str
    notes: str


def predict_colocation_pue_v1_5(
    mean_t_wb_c: float,
    commissioning_year: Optional[int] = None,
    observed_lambda_it: Optional[float] = None,
    cooling_architecture: Optional[str] = None,
) -> ColocationPUEV15Estimate:
    """
    Frozen physics-informed colocation PUE estimator:
      - If observed_lambda_it is known -> delegates to informed part-load affine physics:
        PUE = beta(climate, arch) + alpha(vintage) / lambda_IT
      - If observed_lambda_it is unknown (BLIND mode) -> tests vintage-conditioned
        maturity prior (frozen from industry engineering literature, NOT fit to holdout):
          * Pre-2015 legacy (no containment, older CRAHs): base 1.62, [1.45, 1.90]
          * 2015-2019 mid-gen: base 1.48, [1.32, 1.72]
          * 2020+ modern containment / high-efficiency chiller: base 1.38, [1.22, 1.62]
          * Unknown vintage: base 1.50, [1.25, 1.85]
        Plus mild wet-bulb climate trim: +0.006 * (mean_t_wb_c - 18.0).
    """
    climate_adj = 0.006 * (mean_t_wb_c - 18.0)

    if commissioning_year is None:
        v_band = "unknown_vintage"
        alpha_idle = 0.14
        blind_base = 1.50
        half_w = 0.25
    elif commissioning_year < 2015:
        v_band = "legacy_pre2015"
        alpha_idle = 0.18
        blind_base = 1.62
        half_w = 0.22
    elif commissioning_year < 2020:
        v_band = "midgen_2015_2019"
        alpha_idle = 0.14
        blind_base = 1.48
        half_w = 0.20
    else:
        v_band = "modern_2020_plus"
        alpha_idle = 0.11
        blind_base = 1.38
        half_w = 0.18

    if observed_lambda_it is not None:
        lam = max(0.15, min(0.95, observed_lambda_it))
        beta = 1.24 + climate_adj
        if cooling_architecture == "evaporative_cooling_tower":
            beta -= 0.04
        elif cooling_architecture == "air_cooled_dry":
            beta += 0.03
        pt = beta + alpha_idle / lam
        return ColocationPUEV15Estimate(
            point_pue=round(pt, 4),
            lo_pue=round(max(1.12, pt - 0.12), 4),
            hi_pue=round(pt + 0.14, 4),
            mode="informed_lambda_and_vintage",
            vintage_band=v_band,
            notes="Informed part-load affine PUE using observed lambda_IT and vintage alpha.",
        )

    # Strictly BLIND mode (lambda_IT unobserved)
    pt = max(1.18, blind_base + climate_adj)
    return ColocationPUEV15Estimate(
        point_pue=round(pt, 4),
        lo_pue=round(max(1.15, pt - half_w), 4),
        hi_pue=round(pt + half_w, 4),
        mode="blind_vintage_climate",
        vintage_band=v_band,
        notes="Blind vintage+climate colocation PUE (lambda_IT unknown).",
    )
