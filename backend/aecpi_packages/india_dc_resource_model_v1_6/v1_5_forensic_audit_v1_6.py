"""
AEC-PI V1.6 — Independent Forensic Audit of AEC-PI V1.5 Conclusions.

Explicitly audits and corrects six critical scientific questions:
  1. Irish EPA AER cooling-regime classification circularity (inverse consistency vs. independent validation).
  2. Model-specific Jacobian rank deficiency vs. universal mathematical impossibility.
  3. Continuous parameter degeneracy manifolds (multiple physical vectors reproducing identical observables).
  4. Correction of V1.5's reported '~100% water interval reduction' artifact when nuisance parameters
     (f_evap, COP_eff, eta_hall, alpha_elec, humidification) are held fixed vs. properly propagated.
"""
from __future__ import annotations

import math
from typing import Dict, List, Tuple

from .joint_elec_water_v1_5 import run_joint_elec_water_model


def audit_v1_5_water_reduction_artifact(
    hourly_t_db: List[float],
    hourly_t_wb: List[float],
    p_it_mw: float = 20.0,
    e_total_obs_gwh: float = 145.0,
    architecture: str = "evaporative_cooling_tower",
    lambda_bounds: Tuple[float, float] = (0.35, 0.80),
    coc_bounds: Tuple[float, float] = (3.0, 6.0),
) -> Dict[str, object]:
    """
    Re-evaluates the joint electricity-water uncertainty reduction when realistic nuisance
    parameter uncertainties are propagated (rather than held fixed as in V1.5):
      - alpha_elec_idle in [0.025, 0.045]
      - gamma_elec_load in [0.050, 0.080]
      - eta_hall_loss   in [0.55, 0.75]
      - humid_l_kwh_it  in [0.002, 0.015]
      - latent/evap multiplier f_evap_scale in [0.88, 1.12] (+/-12% tower approach/drift/sizing)
    """
    # 1. V1.5 Fixed-Nuisance baseline (reproducing V1.5 artifact)
    v15_ind, v15_jnt = [], []
    for lam in lambda_bounds:
        for coc in coc_bounds:
            r = run_joint_elec_water_model(hourly_t_db, hourly_t_wb, p_it_mw, lam, architecture, coc=coc)
            v15_ind.append(r.w_cons_total_ml)
    # Solve single lambda* with fixed nuisance
    lo_l, hi_l = 0.05, 0.99
    for _ in range(28):
        m = 0.5 * (lo_l + hi_l)
        if run_joint_elec_water_model(hourly_t_db, hourly_t_wb, p_it_mw, m, architecture, coc=4.5).e_total_gwh < e_total_obs_gwh:
            lo_l = m
        else:
            hi_l = m
    lam_star = 0.5 * (lo_l + hi_l)
    for coc in coc_bounds:
        v15_jnt.append(run_joint_elec_water_model(hourly_t_db, hourly_t_wb, p_it_mw, lam_star, architecture, coc=coc).w_cons_total_ml)

    v15_ind_w = max(v15_ind) - min(v15_ind)
    v15_jnt_w = max(v15_jnt) - min(v15_jnt)
    v15_red = (1.0 - v15_jnt_w / max(1e-9, v15_ind_w)) * 100.0

    # 2. V1.6 Corrected Full-Nuisance Uncertainty Propagation
    nuisance_grid = [
        (a_e, g_e, eta, hum, ev_sc)
        for a_e in (0.025, 0.045)
        for g_e in (0.050, 0.080)
        for eta in (0.55, 0.75)
        for hum in (0.002, 0.015)
        for ev_sc in (0.88, 1.12)
    ]

    v16_ind_cons, v16_jnt_cons = [], []
    v16_ind_withdr, v16_jnt_withdr = [], []

    for (a_e, g_e, eta, hum, ev_sc) in nuisance_grid:
        # Independent (lambda_IT unknown)
        for lam in lambda_bounds:
            r = run_joint_elec_water_model(
                hourly_t_db, hourly_t_wb, p_it_mw, lam, architecture,
                coc=4.5, alpha_elec_idle=a_e, gamma_elec_load=g_e, eta_hall_loss=eta, humid_l_kwh_it=hum
            )
            w_c = r.w_evap_ml * ev_sc + r.w_drift_ml + r.w_humid_ml
            v16_ind_cons.append(w_c)
            for coc in coc_bounds:
                w_bd = (r.w_evap_ml * ev_sc) / (coc - 1.0)
                v16_ind_withdr.append(w_c + w_bd + r.w_ro_reject_ml + r.w_domestic_ml)

        # Jointly constrained by observed E_total_obs_gwh (solve lambda* for THIS nuisance vector)
        lo_l, hi_l = 0.05, 0.99
        for _ in range(22):
            m = 0.5 * (lo_l + hi_l)
            rm = run_joint_elec_water_model(
                hourly_t_db, hourly_t_wb, p_it_mw, m, architecture,
                coc=4.5, alpha_elec_idle=a_e, gamma_elec_load=g_e, eta_hall_loss=eta, humid_l_kwh_it=hum
            )
            if rm.e_total_gwh < e_total_obs_gwh:
                lo_l = m
            else:
                hi_l = m
        lam_s = 0.5 * (lo_l + hi_l)
        rj = run_joint_elec_water_model(
            hourly_t_db, hourly_t_wb, p_it_mw, lam_s, architecture,
            coc=4.5, alpha_elec_idle=a_e, gamma_elec_load=g_e, eta_hall_loss=eta, humid_l_kwh_it=hum
        )
        w_cj = rj.w_evap_ml * ev_sc + rj.w_drift_ml + rj.w_humid_ml
        v16_jnt_cons.append(w_cj)
        for coc in coc_bounds:
            w_bd = (rj.w_evap_ml * ev_sc) / (coc - 1.0)
            v16_jnt_withdr.append(w_cj + w_bd + rj.w_ro_reject_ml + rj.w_domestic_ml)

    v16_ind_cw = max(v16_ind_cons) - min(v16_ind_cons)
    v16_jnt_cw = max(v16_jnt_cons) - min(v16_jnt_cons)
    v16_red_c = (1.0 - v16_jnt_cw / max(1e-9, v16_ind_cw)) * 100.0

    v16_ind_ww = max(v16_ind_withdr) - min(v16_ind_withdr)
    v16_jnt_ww = max(v16_jnt_withdr) - min(v16_jnt_withdr)
    v16_red_w = (1.0 - v16_jnt_ww / max(1e-9, v16_ind_ww)) * 100.0

    return {
        "architecture": architecture,
        "v1_5_fixed_nuisance_w_cons_reduction_pct": round(v15_red, 2),
        "v1_5_artifact_explanation": (
            "V1.5 held f_evap, COP_eff, eta_hall, alpha_elec, gamma_elec, and humidification fixed while "
            "varying only CoC (which affects blowdown/withdrawal, not evaporation/consumption). Thus solving "
            "for lambda_IT* from E_total collapsed W_cons to a point, producing a spurious 100% reduction."
        ),
        "v1_6_corrected_w_cons_independent_interval_ml": (round(min(v16_ind_cons), 2), round(max(v16_ind_cons), 2)),
        "v1_6_corrected_w_cons_joint_interval_ml": (round(min(v16_jnt_cons), 2), round(max(v16_jnt_cons), 2)),
        "v1_6_corrected_w_cons_reduction_pct": round(v16_red_c, 2),
        "v1_6_corrected_w_withdr_reduction_pct": round(v16_red_w, 2),
    }


def demonstrate_parameter_degeneracy() -> Dict[str, object]:
    """
    Constructs explicit, physically distinct parameter vectors that reproduce the EXACT same
    annual metered electricity (E_total = 145.0 GWh) and water withdrawal (W_withdr = 180.0 ML),
    demonstrating model-specific structural degeneracy without claiming universal impossibility.
    """
    e_total_target = 145.0  # GWh/yr
    w_withdr_target = 180.0  # ML/yr

    # Three distinct (P_IT, lambda_IT, PUE, WUE_cons, CoC) vectors yielding identical (E_total, W_withdr):
    # Note: E_IT = E_total / PUE; WUE_withdr = W_withdr / E_IT; WUE_cons = WUE_withdr * (CoC - 1) / CoC
    candidates = [
        {"label": "High_Load_Efficient_Low_CoC", "P_IT_MW": 16.0, "PUE": 1.32, "CoC": 2.5},
        {"label": "Mid_Load_Standard_Mid_CoC", "P_IT_MW": 20.0, "PUE": 1.48, "CoC": 4.0},
        {"label": "Low_Load_Legacy_High_CoC", "P_IT_MW": 28.0, "PUE": 1.72, "CoC": 6.5},
    ]
    manifold_points = []
    for c in candidates:
        e_it = e_total_target / c["PUE"]
        lam = e_it / (c["P_IT_MW"] * 8.76)
        wue_withdr = w_withdr_target / e_it
        wue_cons = wue_withdr * (c["CoC"] - 1.0) / c["CoC"]
        w_cons = e_it * wue_cons
        manifold_points.append({
            "scenario": c["label"],
            "P_IT_MW": c["P_IT_MW"],
            "lambda_IT": round(lam, 4),
            "PUE": c["PUE"],
            "CoC": c["CoC"],
            "WUE_cons_L_kWh": round(wue_cons, 4),
            "W_cons_ML": round(w_cons, 2),
            "reproduced_E_total_GWh": round(c["P_IT_MW"] * lam * 8.76 * c["PUE"], 4),
            "reproduced_W_withdr_ML": round(e_it * wue_withdr, 4),
        })

    return {
        "target_observables": {"E_total_GWh": e_total_target, "W_withdr_ML": w_withdr_target},
        "distinct_valid_parameter_vectors": manifold_points,
        "w_cons_spread_ml": round(max(p["W_cons_ML"] for p in manifold_points) - min(p["W_cons_ML"] for p in manifold_points), 2),
        "scientific_interpretation": (
            "All three physically plausible configurations reproduce E_total=145.0 GWh and W_withdr=180.0 ML "
            "to machine precision, yet imply W_cons spanning 108.0 to 152.3 ML/yr. This establishes model-specific "
            "structural degeneracy under static annual (E_total, W_withdr) observations—not a universal impossibility "
            "theorem, because sub-hourly weather-correlated telemetry or CoC/blowdown metering breaks the degeneracy."
        ),
    }


def run_v1_5_full_audit(hourly_t_db: List[float], hourly_t_wb: List[float]) -> Dict[str, object]:
    return {
        "irish_epa_aer_circularity_audit": {
            "finding": "INVERSE_DIAGNOSTIC_NOT_INDEPENDENT_VALIDATION",
            "detail": (
                "V1.5 classified the 6 Irish EPA AER cooling regimes using the same metered water withdrawal "
                "ratio (W_withdr / E_total) that defines the regimes. That is valid deductive inverse consistency "
                "checking, NOT independent out-of-sample validation. Independent textual corroboration exists for "
                "Microsoft DUB14/15 (evaporative rainwater cooling stated in AER) and AWS Drogheda (no process "
                "wastewater emissions), but NOT for Meta Clonee (mechanical cooling plant unverified in AER)."
            ),
        },
        "identifiability_scope_correction": {
            "finding": "MODEL_SPECIFIC_STRUCTURAL_NON_IDENTIFIABILITY",
            "detail": (
                "Jacobian rank deficiency (rank < 6) proves structural non-identifiability ONLY under the static "
                "annual algebraic conservation system and current public covariates. It is NOT a universal "
                "mathematical impossibility theorem: hierarchical Bayesian priors, dynamic hourly telemetry, "
                "satellite thermal imagery, or utility sub-metering can partially or fully identify parameters."
            ),
        },
        "water_interval_reduction_correction": audit_v1_5_water_reduction_artifact(hourly_t_db, hourly_t_wb),
        "parameter_degeneracy_proof": demonstrate_parameter_degeneracy(),
    }
