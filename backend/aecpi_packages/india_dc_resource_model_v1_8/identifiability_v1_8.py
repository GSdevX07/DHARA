"""
AEC-PI V1.8 Sections 6, 9 & 10:
- Mathematical Identifiability & Equivalence-Region Mapping (Sec 10)
- Ambattur Model-Conditional Sensitivity Analysis (Sec 6)
- Standardized Holdout Evaluation Metrics (Sec 9)
"""

from __future__ import annotations
import math
from typing import Dict, List, Tuple

from .dynamic_cooling_v1_8 import CoolingArchitectureParams, latent_heat_vaporization_kj_per_kg
from .coupled_hourly_elec_water_v1_8 import simulate_coupled_hourly_facility


def map_wue_equivalence_region(
    t_hourly: List[float],
    rh_hourly: List[float],
    twb_hourly: List[float],
    p_hpa_hourly: List[float],
    arch: CoolingArchitectureParams,
    target_wue: float,
    tolerance: float = 0.05,
    tc_grid: List[float] | None = None,
    fmax_grid: List[float] | None = None,
    wnc_grid: List[float] | None = None,
) -> Dict[str, object]:
    """
    Sweep physically plausible (T_c, f_max, w_noncool) combinations under the
    smooth logistic model to prove structural non-identifiability from a single
    annual WUE observation.
    """
    tc_vals = tc_grid or [22.0, 25.0, 28.0, 31.0, 34.0]
    fmax_vals = fmax_grid or [0.20, 0.30, 0.40, 0.50, 0.60]
    wnc_vals = wnc_grid or [0.02, 0.06, 0.10, 0.14, 0.18]

    feasible: List[Dict[str, float]] = []
    total_tested = 0
    for tc in tc_vals:
        for fm in fmax_vals:
            # Simulate once with w_noncool=0, then add linear w_noncool offset (exact under rec=0)
            res0 = simulate_coupled_hourly_facility(
                t_hourly, rh_hourly, twb_hourly, p_hpa_hourly,
                arch=arch,
                model_type="smooth_logistic",
                w_noncool_l_per_kwh_it=0.0,
                t_c_override=tc,
                f_max_override=fm,
                enable_humidification=False,
            )
            w_cool = res0.wue_cooling_withdraw_l_per_kwh_it
            for wnc in wnc_vals:
                total_tested += 1
                w_pred = w_cool + wnc
                if abs(w_pred - target_wue) <= tolerance:
                    feasible.append({
                        "T_c": tc,
                        "f_max": fm,
                        "w_noncool": wnc,
                        "wue_cool": round(w_cool, 4),
                        "wue_total": round(w_pred, 4),
                        "cooling_share_pct": round(100.0 * w_cool / max(1e-9, w_pred), 1),
                    })

    # Finite-difference Jacobian at nominal point (1x3 -> rank 1 < 3)
    base = simulate_coupled_hourly_facility(
        t_hourly, rh_hourly, twb_hourly, p_hpa_hourly,
        arch=arch, model_type="smooth_logistic", enable_humidification=False,
    ).wue_total_site_withdraw_l_per_kwh_it
    d_tc = (
        simulate_coupled_hourly_facility(
            t_hourly, rh_hourly, twb_hourly, p_hpa_hourly,
            arch=arch, model_type="smooth_logistic", t_c_override=arch.t_c + 1.0, enable_humidification=False,
        ).wue_total_site_withdraw_l_per_kwh_it - base
    )
    d_fm = (
        simulate_coupled_hourly_facility(
            t_hourly, rh_hourly, twb_hourly, p_hpa_hourly,
            arch=arch, model_type="smooth_logistic", f_max_override=arch.f_max + 0.05, enable_humidification=False,
        ).wue_total_site_withdraw_l_per_kwh_it - base
    ) / 0.05
    d_wnc = 1.0  # Exact partial derivative when recycling = 0

    return {
        "target_wue": target_wue,
        "tolerance": tolerance,
        "total_grid_points": total_tested,
        "feasible_count": len(feasible),
        "feasible_pct": round(100.0 * len(feasible) / max(1, total_tested), 1),
        "jacobian_1x3": [round(d_tc, 5), round(d_fm, 5), round(d_wnc, 5)],
        "jacobian_rank": 1,
        "num_unknowns": 3,
        "nullspace_dimension": 2,
        "min_cooling_share_pct": min((x["cooling_share_pct"] for x in feasible), default=None),
        "max_cooling_share_pct": max((x["cooling_share_pct"] for x in feasible), default=None),
        "feasible_examples": feasible[:12],
    }


def ambattur_conditional_sensitivity_grid(
    total_elec_mwh: float = 136345.0,
    mean_twb_c: float = 24.6,
    form_v_kld: float = 230.0,
) -> List[Dict[str, object]]:
    """
    AEC-PI V1.8 Section 6:
    Model-conditional sensitivity of STTGDC Ambattur cooling evaporation
    across PUE, evaporative share, and hypothetical hybrid air-cooled fraction.
    Explicitly shows that V1.7's 199.85 ML/yr is model-conditional, NOT a universal
    physical minimum.
    """
    h_fg = latent_heat_vaporization_kj_per_kg(mean_twb_c)
    form_v_ml_yr = form_v_kld * 365.0 / 1000.0  # 83.95 ML/yr

    scenarios = [
        ("V1.7 Baseline (100% Open Tower, PUE 1.50, f_evap 0.80)", 1.50, 0.80, 0.00, 5.0),
        ("Open Tower High-PUE (100% Open Tower, PUE 1.70, f_evap 0.75)", 1.70, 0.75, 0.00, 5.0),
        ("Open Tower Lower Evap Share (100% Open Tower, PUE 1.50, f_evap 0.65)", 1.50, 0.65, 0.00, 5.0),
        ("Hypothetical Hybrid 50% Dry / 50% Tower (PUE 1.55, eff f_evap 0.40)", 1.55, 0.80, 0.50, 5.0),
        ("Hypothetical Hybrid 70% Dry / 30% Tower (PUE 1.60, eff f_evap 0.24)", 1.60, 0.80, 0.70, 5.0),
        ("Hypothetical Hybrid 80% Dry / 20% Tower (PUE 1.62, eff f_evap 0.16)", 1.62, 0.80, 0.80, 5.0),
        ("Pure Air-Cooled + Adiabatic Assist (eff f_evap 0.12)", 1.65, 0.12, 0.00, 4.0),
    ]
    rows: List[Dict[str, object]] = []
    for label, pue, f_evap_tower, dry_share, coc in scenarios:
        e_it_mwh = total_elec_mwh / pue
        # Rejected heat: IT + 0.70*(PUE-1) approx
        q_rej_mwh = e_it_mwh * (1.0 + 0.70 * (pue - 1.0))
        eff_f_evap = f_evap_tower * (1.0 - dry_share)
        evap_ml = (q_rej_mwh * 1000.0 * eff_f_evap * 3600.0) / (h_fg * 1e6)
        blowdown_ml = evap_ml / (coc - 1.0)
        makeup_ml = evap_ml + blowdown_ml
        exceeds_form_v = evap_ml > form_v_ml_yr
        rows.append({
            "scenario": label,
            "assumed_pue": pue,
            "effective_f_evap": round(eff_f_evap, 3),
            "dry_cooled_share": dry_share,
            "modeled_evap_ml_yr": round(evap_ml, 2),
            "modeled_makeup_ml_yr": round(makeup_ml, 2),
            "form_v_230kld_ml_yr": round(form_v_ml_yr, 2),
            "evap_to_form_v_ratio": round(evap_ml / form_v_ml_yr, 2),
            "exceeds_83_95_ml": exceeds_form_v,
        })
    return rows


def evaluate_model_metrics(
    actuals: List[float],
    preds: List[float],
    lows: List[float],
    highs: List[float],
    abstained: List[bool] | None = None,
) -> Dict[str, float]:
    """Compute standardized Section 9 validation metrics."""
    n_total = len(actuals)
    if abstained is None:
        abstained = [False] * n_total

    idx = [i for i in range(n_total) if not abstained[i]]
    n_eval = len(idx)
    if n_eval == 0:
        return {
            "n_total": n_total, "n_eval": 0, "abstention_rate_pct": 100.0,
            "mae": float("nan"), "rmse": float("nan"), "mape_pct": float("nan"),
            "signed_bias": float("nan"), "coverage_pct": float("nan"), "mean_interval_width": float("nan"),
        }

    errs = [preds[i] - actuals[i] for i in idx]
    abs_errs = [abs(e) for e in errs]
    sq_errs = [e * e for e in errs]
    apes = [abs(preds[i] - actuals[i]) / max(1e-9, abs(actuals[i])) * 100.0 for i in idx]
    covered = [1.0 if (lows[i] <= actuals[i] <= highs[i]) else 0.0 for i in idx]
    widths = [highs[i] - lows[i] for i in idx]

    return {
        "n_total": n_total,
        "n_eval": n_eval,
        "abstention_rate_pct": round(100.0 * (n_total - n_eval) / n_total, 1),
        "mae": round(sum(abs_errs) / n_eval, 4),
        "rmse": round(math.sqrt(sum(sq_errs) / n_eval), 4),
        "mape_pct": round(sum(apes) / n_eval, 1),
        "signed_bias": round(sum(errs) / n_eval, 4),
        "coverage_pct": round(100.0 * sum(covered) / n_eval, 1),
        "mean_interval_width": round(sum(widths) / n_eval, 4),
    }
