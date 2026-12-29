"""
abstention.py — Adaptive Evidence-Constrained Abstention Mechanism.
Standalone Framework Governance Component (explicitly separate from M8 Future Demand).
"""
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class AbstentionDecision:
    estimate_permitted: bool
    reason_code: str
    explanation: str


def evaluate_abstention_gate(
    evidence_level: str,
    target_metric: str,
    cooling_type_verified: bool = False,
    is_island_grid: bool = False,
    is_contracted_re_only: bool = False,
) -> AbstentionDecision:
    """Enforces strict scientific refusal when evidence is insufficient or boundary-incompatible."""
    if is_contracted_re_only and target_metric in {"electricity", "pue", "wue"}:
        return AbstentionDecision(False, "CONTRACTED_RE_NOT_CONSUMPTION", "Contracted RE PPA volume cannot substitute for metered electricity consumption.")
    if is_island_grid and target_metric == "scope2_carbon":
        return AbstentionDecision(False, "ISLAND_GRID_EXCLUDED", "Mainland CEA emission factor (0.675 tCO2/MWh) is inapplicable to isolated island grids.")
    if evidence_level == "G":
        return AbstentionDecision(False, "LEVEL_G_UNVERIFIED_CAPACITY", "No verified capacity or proxy; strict abstention enforced.")
    if evidence_level == "F" and target_metric != "future_scenario_m8":
        return AbstentionDecision(False, "LEVEL_F_PLANNED_NOT_OPERATIONAL", "Planned/under-construction capacity is excluded from operational estimates; route to M8 conditional future scenarios only.")
    if target_metric == "direct_water_m4" and not cooling_type_verified:
        return AbstentionDecision(False, "UNKNOWN_COOLING_ARCHITECTURE", "Direct water estimation strictly refused when cooling architecture is unverified (prevents >800% architecture mismatch error).")
    return AbstentionDecision(True, "ADMISSIBLE_CONDITIONAL_ESTIMATE", f"Permitted under evidence level {evidence_level} for {target_metric}.")
