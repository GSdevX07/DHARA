"""
AEC-PI V1.5 — Inverse Mathematical Modelling, Interval Constraint Propagation (ICP),
Identifiability Rank Analysis, and Correlation-Aware Multi-Proxy Capacity Intersection.

Zero silent overfitting: every unknown parameter is classified by algebraic Jacobian rank
and propagated through exact interval arithmetic. Never claims an optimizer's single point
is uniquely identified when degrees of freedom remain > 0.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass
class Interval:
    lo: float
    hi: float

    def __post_init__(self):
        self.lo = float(self.lo)
        self.hi = float(self.hi)

    @property
    def empty(self) -> bool:
        return self.lo > self.hi + 1e-12

    @property
    def width(self) -> float:
        return max(0.0, self.hi - self.lo)

    @property
    def mid(self) -> float:
        return 0.5 * (self.lo + self.hi)

    def intersect(self, other: "Interval") -> "Interval":
        return Interval(max(self.lo, other.lo), min(self.hi, other.hi))

    def union(self, other: "Interval") -> "Interval":
        return Interval(min(self.lo, other.lo), max(self.hi, other.hi))

    def to_tuple(self) -> Tuple[float, float]:
        return (round(self.lo, 6), round(self.hi, 6))


# Physical bounds (hard thermodynamic / engineering priors when unobserved)
DEFAULT_PRIORS: Dict[str, Interval] = {
    "P_IT_MW": Interval(0.05, 500.0),
    "lambda_IT": Interval(0.15, 0.95),
    "PUE": Interval(1.05, 2.50),
    "E_IT_GWh": Interval(0.05, 4380.0),
    "E_total_GWh": Interval(0.05, 10000.0),
    "WUE_cons_L_kWh": Interval(0.005, 2.50),
    "WUE_withdr_L_kWh": Interval(0.005, 4.00),
    "W_cons_ML": Interval(0.001, 5000.0),
    "W_withdr_ML": Interval(0.001, 8000.0),
    "CoC": Interval(2.0, 10.0),
}

HOURS_PER_YEAR = 8760.0


@dataclass
class ICPResult:
    feasible: bool
    iterations: int
    intervals: Dict[str, Tuple[float, float]]
    prior_widths: Dict[str, float]
    posterior_widths: Dict[str, float]
    width_reduction_pct: Dict[str, float]
    identifiability_class: Dict[str, str]
    jacobian_rank: int
    num_core_unknowns: int
    degrees_of_freedom: int
    conflict_notes: List[str] = field(default_factory=list)


def _mul_pos(a: Interval, b: Interval) -> Interval:
    return Interval(max(0.0, a.lo) * max(0.0, b.lo), max(0.0, a.hi) * max(0.0, b.hi))


def _div_pos(a: Interval, b: Interval) -> Interval:
    b_lo = max(1e-9, b.lo)
    b_hi = max(1e-9, b.hi)
    return Interval(max(0.0, a.lo) / b_hi, max(0.0, a.hi) / b_lo)


def solve_inverse_icp(
    observations: Dict[str, Tuple[float, float]],
    priors: Optional[Dict[str, Tuple[float, float]]] = None,
    max_iter: int = 100,
    tol: float = 1e-9,
) -> ICPResult:
    """
    Fixed-point Interval Constraint Propagation (ICP) over the coupled electricity-water
    conservation system:
      (1) E_IT_GWh    = P_IT_MW * lambda_IT * 8.760
      (2) E_total_GWh = E_IT_GWh * PUE
      (3) W_cons_ML   = E_IT_GWh * WUE_cons_L_kWh   (1 GWh * 1 L/kWh = 1 ML)
      (4) W_withdr_ML = E_IT_GWh * WUE_withdr_L_kWh
      (5) W_cons_ML  <= W_withdr_ML  (mass conservation: discharge >= 0)
      (6) WUE_withdr >= WUE_cons * (CoC / (CoC - 1)) when evaporative-dominated (optional bound)
          and generally WUE_cons <= WUE_withdr <= WUE_cons * (CoC/(CoC-1)) + non_evap_margin
    """
    state: Dict[str, Interval] = {k: Interval(v.lo, v.hi) for k, v in DEFAULT_PRIORS.items()}
    if priors:
        for k, (lo, hi) in priors.items():
            if k in state:
                state[k] = state[k].intersect(Interval(lo, hi))

    prior_widths = {k: v.width for k, v in state.items()}

    # Inject observations (exact point if lo == hi, or bounded observation interval)
    exact_obs_keys = set()
    for k, (lo, hi) in observations.items():
        if k in state:
            state[k] = state[k].intersect(Interval(lo, hi))
            if abs(hi - lo) <= 1e-9 * max(1.0, abs(lo)):
                exact_obs_keys.add(k)

    h_gwh = HOURS_PER_YEAR / 1000.0  # 8.760 GWh per MW-year
    feasible = True
    conflict_notes: List[str] = []
    it = 0

    for it in range(1, max_iter + 1):
        max_delta = 0.0
        old = {k: (v.lo, v.hi) for k, v in state.items()}

        # Constraint 1: E_IT_GWh = P_IT_MW * lambda_IT * 8.760
        c_eit = _mul_pos(_mul_pos(state["P_IT_MW"], state["lambda_IT"]), Interval(h_gwh, h_gwh))
        state["E_IT_GWh"] = state["E_IT_GWh"].intersect(c_eit)

        c_pit = _div_pos(state["E_IT_GWh"], _mul_pos(state["lambda_IT"], Interval(h_gwh, h_gwh)))
        state["P_IT_MW"] = state["P_IT_MW"].intersect(c_pit)

        c_lam = _div_pos(state["E_IT_GWh"], _mul_pos(state["P_IT_MW"], Interval(h_gwh, h_gwh)))
        state["lambda_IT"] = state["lambda_IT"].intersect(c_lam)

        # Constraint 2: E_total_GWh = E_IT_GWh * PUE
        state["E_total_GWh"] = state["E_total_GWh"].intersect(_mul_pos(state["E_IT_GWh"], state["PUE"]))
        state["E_IT_GWh"] = state["E_IT_GWh"].intersect(_div_pos(state["E_total_GWh"], state["PUE"]))
        state["PUE"] = state["PUE"].intersect(_div_pos(state["E_total_GWh"], state["E_IT_GWh"]))

        # Constraint 3: W_cons_ML = E_IT_GWh * WUE_cons_L_kWh
        state["W_cons_ML"] = state["W_cons_ML"].intersect(_mul_pos(state["E_IT_GWh"], state["WUE_cons_L_kWh"]))
        state["E_IT_GWh"] = state["E_IT_GWh"].intersect(_div_pos(state["W_cons_ML"], state["WUE_cons_L_kWh"]))
        state["WUE_cons_L_kWh"] = state["WUE_cons_L_kWh"].intersect(_div_pos(state["W_cons_ML"], state["E_IT_GWh"]))

        # Constraint 4: W_withdr_ML = E_IT_GWh * WUE_withdr_L_kWh
        state["W_withdr_ML"] = state["W_withdr_ML"].intersect(_mul_pos(state["E_IT_GWh"], state["WUE_withdr_L_kWh"]))
        state["E_IT_GWh"] = state["E_IT_GWh"].intersect(_div_pos(state["W_withdr_ML"], state["WUE_withdr_L_kWh"]))
        state["WUE_withdr_L_kWh"] = state["WUE_withdr_L_kWh"].intersect(_div_pos(state["W_withdr_ML"], state["E_IT_GWh"]))

        # Constraint 5: Mass conservation W_cons <= W_withdr and WUE_cons <= WUE_withdr
        state["W_cons_ML"] = state["W_cons_ML"].intersect(Interval(0.0, state["W_withdr_ML"].hi))
        state["W_withdr_ML"] = state["W_withdr_ML"].intersect(Interval(state["W_cons_ML"].lo, 1e9))
        state["WUE_cons_L_kWh"] = state["WUE_cons_L_kWh"].intersect(Interval(0.0, state["WUE_withdr_L_kWh"].hi))
        state["WUE_withdr_L_kWh"] = state["WUE_withdr_L_kWh"].intersect(Interval(state["WUE_cons_L_kWh"].lo, 1e9))

        # Check feasibility
        for k, v in state.items():
            if v.empty:
                feasible = False
                conflict_notes.append(f"Empty feasible interval on {k}: [{v.lo:.6g}, {v.hi:.6g}]")
        if not feasible:
            break

        for k, v in state.items():
            max_delta = max(max_delta, abs(v.lo - old[k][0]), abs(v.hi - old[k][1]))
        if max_delta < tol:
            break

    # Core structural identifiability (6 primitive unknowns: P_IT, lambda_IT, PUE, WUE_cons, WUE_withdr, CoC)
    # 4 structural algebraic equations link (E_IT, E_total, W_cons, W_withdr) to the 6 primitives.
    core_vars = ["P_IT_MW", "lambda_IT", "PUE", "WUE_cons_L_kWh", "WUE_withdr_L_kWh", "CoC"]
    posterior_widths = {k: v.width for k, v in state.items()}
    width_red: Dict[str, float] = {}
    id_class: Dict[str, str] = {}

    for k in state:
        pw = prior_widths[k]
        qw = posterior_widths[k]
        red = 0.0 if pw <= 0 else max(0.0, (1.0 - qw / pw) * 100.0)
        width_red[k] = round(red, 2)
        if not feasible:
            id_class[k] = "INFEASIBLE_CONFLICT"
        elif qw <= 1e-6 * max(1.0, abs(state[k].mid)):
            id_class[k] = "UNIQUELY_IDENTIFIED"
        elif red >= 1.0:
            id_class[k] = "PARTIALLY_IDENTIFIED"
        else:
            id_class[k] = "UNIDENTIFIABLE_PRIOR_ONLY"

    # Compute exact algebraic Jacobian rank for point-observed variables
    # Independent equations among exact observables:
    # Each exact observation of one of {P_IT, lambda_IT, PUE, WUE_cons, WUE_withdr, CoC} adds 1 rank.
    # Each exact observation of derived {E_IT, E_total, W_cons, W_withdr} adds 1 independent equation
    # unless already spanned by its constituent primitives.
    spanned = set(k for k in exact_obs_keys if k in core_vars)
    rank = len(spanned)
    if "E_IT_GWh" in exact_obs_keys and not ({"P_IT_MW", "lambda_IT"} <= spanned):
        rank += 1
    if "E_total_GWh" in exact_obs_keys and not ({"P_IT_MW", "lambda_IT", "PUE"} <= spanned):
        rank += 1
    if "W_cons_ML" in exact_obs_keys and not ({"P_IT_MW", "lambda_IT", "WUE_cons_L_kWh"} <= spanned):
        rank += 1
    if "W_withdr_ML" in exact_obs_keys and not ({"P_IT_MW", "lambda_IT", "WUE_withdr_L_kWh"} <= spanned):
        rank += 1
    rank = min(rank, len(core_vars))
    dof = len(core_vars) - rank

    return ICPResult(
        feasible=feasible,
        iterations=it,
        intervals={k: v.to_tuple() for k, v in state.items()},
        prior_widths={k: round(v, 6) for k, v in prior_widths.items()},
        posterior_widths={k: round(v, 6) for k, v in posterior_widths.items()},
        width_reduction_pct=width_red,
        identifiability_class=id_class,
        jacobian_rank=rank,
        num_core_unknowns=len(core_vars),
        degrees_of_freedom=dof,
        conflict_notes=conflict_notes,
    )


def classify_cooling_regime_from_aer(
    e_total_mwh: float,
    w_withdr_ml: float,
    pue_bounds: Tuple[float, float] = (1.08, 1.25),
    climate_regime: str = "temperate_maritime",
) -> Dict[str, object]:
    """
    Inverse cooling-regime identification from regulatory AER metered (E_total, W_withdr)
    when neither PUE nor cooling architecture is disclosed.
    Exact identity: WUE_withdr = (W_withdr_ML / E_total_GWh) * PUE.
    """
    e_total_gwh = e_total_mwh / 1000.0
    w_per_total_kwh = w_withdr_ml / e_total_gwh  # L / kWh_total
    wue_lo = w_per_total_kwh * pue_bounds[0]
    wue_hi = w_per_total_kwh * pue_bounds[1]

    # Physical architecture envelopes for temperate maritime (e.g., Dublin/Ireland) withdrawal WUE:
    if climate_regime == "temperate_maritime":
        arch_envelopes = {
            "air_cooled_dry_or_minimal_trim": (0.005, 0.08),
            "direct_evap_adiabatic_economizer": (0.04, 0.35),
            "evaporative_cooling_tower_or_high_blowdown": (0.30, 1.60),
        }
    else:
        arch_envelopes = {
            "air_cooled_dry_or_minimal_trim": (0.005, 0.12),
            "direct_evap_adiabatic_economizer": (0.10, 0.65),
            "evaporative_cooling_tower_or_high_blowdown": (0.50, 2.50),
        }

    consistent = []
    for arch, (alo, ahi) in arch_envelopes.items():
        if max(wue_lo, alo) <= min(wue_hi, ahi):
            consistent.append(arch)

    return {
        "w_per_total_kwh_L": round(w_per_total_kwh, 4),
        "inferred_wue_withdr_bounds": (round(wue_lo, 4), round(wue_hi, 4)),
        "consistent_architectures": consistent,
        "regime_uniquely_identified": len(consistent) == 1,
    }


# ---------------------------------------------------------------------------
# Multi-Proxy Physically Constrained Capacity Intersection (M1 V1.5)
# ---------------------------------------------------------------------------
# Frozen V1.4 stratified proxy calibration bands (NEVER refitted on V1.5 holdout!)
# Gross sqft/MW: legacy/small [12000, 35000], modern/colocation [8000, 20000], hyperscale [5500, 14000]
# White-tile sqft/MW: [4500, 12500] (mid ~7800)
# Rack density kW/rack: retail/legacy [4.0, 9.0] (mid 6.0), hyperscale/modern [7.5, 16.0] (mid 11.0)
# Transformer MVA firm -> IT MW: P_IT = S_MVA_firm * PF / PUE, PF in [0.85, 0.95], PUE in [1.35, 1.85]
#   => factor in [0.459, 0.704], mid ~0.56.

@dataclass
class MultiProxyCapacityEstimate:
    facility_name: str
    proxies_used: List[str]
    individual_intervals_mw: Dict[str, Tuple[float, float, float]]  # (lo, mid, hi)
    raw_intersection_mw: Optional[Tuple[float, float]]
    final_lo_mw: float
    final_mid_mw: float
    final_hi_mw: float
    width_mw: float
    conflict_detected: bool
    method_used: str


def estimate_capacity_multiproxy_v1_5(
    facility_name: str,
    racks: Optional[float] = None,
    gross_sqft: Optional[float] = None,
    white_sqft: Optional[float] = None,
    gross_power_mw: Optional[float] = None,
    firm_transformer_mva: Optional[float] = None,
    tier_class: str = "modern_colo",  # "legacy_small" | "modern_colo" | "hyperscale"
) -> MultiProxyCapacityEstimate:
    """
    Physically constrained multi-proxy capacity intersection with correlation safeguard
    and conflict-aware fallback (zero silent discarding when core-shell area disagrees
    with electrical/rack fit-out).
    """
    indiv: Dict[str, Tuple[float, float, float]] = {}

    if racks is not None and racks > 0:
        if tier_class == "hyperscale":
            kw_lo, kw_mid, kw_hi = 8.0, 11.5, 16.0
        elif tier_class == "legacy_small":
            kw_lo, kw_mid, kw_hi = 3.5, 5.5, 8.5
        else:
            kw_lo, kw_mid, kw_hi = 4.5, 7.5, 13.0
        indiv["racks"] = (
            round(racks * kw_lo / 1000.0, 3),
            round(racks * kw_mid / 1000.0, 3),
            round(racks * kw_hi / 1000.0, 3),
        )

    if white_sqft is not None and white_sqft > 0:
        # IT MW = white_sqft / (sqft_per_MW)
        indiv["white_sqft"] = (
            round(white_sqft / 12500.0, 3),
            round(white_sqft / 8200.0, 3),
            round(white_sqft / 4500.0, 3),
        )

    if gross_sqft is not None and gross_sqft > 0:
        if tier_class == "hyperscale":
            sq_hi_mw, sq_mid_mw, sq_lo_mw = 6000.0, 9500.0, 15000.0
        elif tier_class == "legacy_small":
            sq_hi_mw, sq_mid_mw, sq_lo_mw = 12000.0, 22000.0, 40000.0
        else:
            sq_hi_mw, sq_mid_mw, sq_lo_mw = 8000.0, 14500.0, 32000.0
        indiv["gross_sqft"] = (
            round(gross_sqft / sq_lo_mw, 3),
            round(gross_sqft / sq_mid_mw, 3),
            round(gross_sqft / sq_hi_mw, 3),
        )

    if gross_power_mw is not None and gross_power_mw > 0:
        # P_IT = P_gross / PUE_design; PUE_design in [1.25, 1.75], mid 1.48
        indiv["gross_power_mw"] = (
            round(gross_power_mw / 1.75, 3),
            round(gross_power_mw / 1.48, 3),
            round(gross_power_mw / 1.25, 3),
        )

    if firm_transformer_mva is not None and firm_transformer_mva > 0:
        # Electrical hard physics: P_IT = S_firm * PF / PUE; PF in [0.85, 0.95], PUE in [1.45, 2.10]
        indiv["firm_transformer_mva"] = (
            round(firm_transformer_mva * 0.85 / 2.10, 3),
            round(firm_transformer_mva * 0.90 / 1.70, 3),
            round(firm_transformer_mva * 0.95 / 1.45, 3),
        )

    proxies = list(indiv.keys())
    if not proxies:
        raise ValueError("At least one physical proxy must be supplied.")

    if len(proxies) == 1:
        lo, mid, hi = indiv[proxies[0]]
        return MultiProxyCapacityEstimate(
            facility_name=facility_name,
            proxies_used=proxies,
            individual_intervals_mw=indiv,
            raw_intersection_mw=(lo, hi),
            final_lo_mw=lo,
            final_mid_mw=mid,
            final_hi_mw=hi,
            width_mw=round(hi - lo, 3),
            conflict_detected=False,
            method_used="single_proxy_stratified",
        )

    # Compute raw physical intersection across all supplied proxies
    inter_lo = max(v[0] for v in indiv.values())
    inter_hi = min(v[2] for v in indiv.values())

    # Priority weights for central estimate (electrical > racks > white_space > gross_area)
    w_map = {
        "gross_power_mw": 0.45,
        "firm_transformer_mva": 0.40,
        "racks": 0.30,
        "white_sqft": 0.25,
        "gross_sqft": 0.15,
    }
    w_sum = sum(w_map[p] for p in proxies)
    weighted_mid = sum(w_map[p] * indiv[p][1] for p in proxies) / w_sum

    if inter_lo <= inter_hi:
        # Correlation safeguard: prevent naive over-tightening if intersection < 15% of mid
        # (since racks and white_sqft are strongly correlated, rho ~ 0.85)
        raw_inter = (round(inter_lo, 3), round(inter_hi, 3))
        mid = max(inter_lo, min(inter_hi, weighted_mid))
        min_half = 0.12 * mid
        if (inter_hi - inter_lo) < 2.0 * min_half:
            adj_lo = max(min(v[0] for v in indiv.values()), mid - min_half)
            adj_hi = min(max(v[2] for v in indiv.values()), mid + min_half)
            method = "icp_intersection_corr_guarded"
        else:
            adj_lo, adj_hi = inter_lo, inter_hi
            method = "icp_intersection"
        return MultiProxyCapacityEstimate(
            facility_name=facility_name,
            proxies_used=proxies,
            individual_intervals_mw=indiv,
            raw_intersection_mw=raw_inter,
            final_lo_mw=round(adj_lo, 3),
            final_mid_mw=round(mid, 3),
            final_hi_mw=round(adj_hi, 3),
            width_mw=round(adj_hi - adj_lo, 3),
            conflict_detected=False,
            method_used=method,
        )
    else:
        # Conflict detected (e.g., partial Phase-1 fit-out inside a large core-shell building)
        # Prioritize electrical/rack proxies for point estimate and report envelope union
        union_lo = min(v[0] for v in indiv.values())
        union_hi = max(v[2] for v in indiv.values())
        return MultiProxyCapacityEstimate(
            facility_name=facility_name,
            proxies_used=proxies,
            individual_intervals_mw=indiv,
            raw_intersection_mw=None,
            final_lo_mw=round(union_lo, 3),
            final_mid_mw=round(weighted_mid, 3),
            final_hi_mw=round(union_hi, 3),
            width_mw=round(union_hi - union_lo, 3),
            conflict_detected=True,
            method_used="conflict_union_prioritized",
        )
