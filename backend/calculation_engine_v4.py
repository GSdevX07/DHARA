"""
Data Center Natural Resource Depletion & Sustainability Platform
Frozen Baseline Executable Calculation Engine (calculation_engine_v4.py)

Author: Phase 2 Freeze & Phase 3 Implementation
Date: December 16, 2026
License: MIT

Core Scientific & Technical Standards:
- PUE & WUE_site / WUE_source: ISO/IEC 30134-2 & 30134-9; Mytton (2021)
  [DOI: 10.1038/s41545-021-00101-w]; Lei et al. (2025)
  [DOI: 10.1016/j.resconrec.2025.108310].
- Coupled Direct + Indirect Water & Carbon: Siddik, Shehabi & Marston (2021)
  [DOI: 10.1088/1748-9326/abfba1].
- Bottom-Up Energy & Load-Factor Discipline: Masanet et al. (2020)
  [DOI: 10.1126/science.aba3758].
- Watershed Exposure Context: Rosa et al. (2026)
  [DOI: 10.1021/acs.est.6c08088].

Frozen v4 Guardrails Enforced in Code:
1. Finite-Number Validation: All numeric inputs pass `_validate_finite()` rejecting
   None, booleans, non-numeric types, NaN, +inf, and -inf.
2. Strengthened 6-Field Reporting-Boundary Validation (`validate_reporting_boundary`):
   Matching entity scope alone is INSUFFICIENT. Combining measurements requires
   explicit compatibility checks across:
     (a) entity_id,
     (b) entity_scope,
     (c) metric_definition,
     (d) reporting_period,
     (e) units, and
     (f) accounting_boundary (e.g., Consumptive Water Use vs. Freshwater Withdrawal).
   Any mismatch raises ValueError unless `allow_proxy_scenario=True`, which flags
   the output as an illustrative proxy scenario with all mismatch reasons recorded.
3. Parent-Child Duplicate-Counting Guard (`validate_no_parent_child_overlap`):
   Prevents summing or counting individual child facilities together with their
   parent multi-building campus record.
4. Coordinate Precision Guard: `haversine_distance_km(..., require_verified_site=True)`
   accepts ONLY 'Exact Facility' and 'Verified Campus' coordinates.
5. Leap-Year Support: Explicit support for 8,760 h (standard) and 8,784 h (leap year).

Scientific Scope Disclaimer:
Unit tests verify arithmetic accuracy, input validation, and boundary-enforcement
software logic ONLY. Passing unit tests does NOT constitute empirical scientific
validation of external facility, grid, or watershed parameters.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

HOURS_PER_YEAR_STANDARD: float = 8760.0
HOURS_PER_LEAP_YEAR: float = 8784.0
US_GALLON_TO_LITERS: float = 3.785411784
LB_TO_KG: float = 0.45359237
EARTH_RADIUS_KM: float = 6371.0088

VALID_ENTITY_SCOPES = {
    "Individual Facility",
    "Multi-Building Campus",
    "Facility Cluster",
    "Cloud Region",
    "Operator Fleet",
}

VERIFIED_SITE_COORD_CLASSES = {
    "Exact Facility",
    "Verified Campus",
}

ALL_COORD_CLASSES = {
    "Exact Facility",
    "Verified Campus",
    "Approximate City",
    "Regional Centroid",
}


@dataclass(frozen=True)
class MeasurementBoundary:
    """Explicit 6-field reporting boundary metadata for any quantitative measurement."""

    entity_id: str
    entity_scope: str
    metric_definition: str
    reporting_period: str
    units: str
    accounting_boundary: str


def _validate_finite(value: object, name: str) -> float:
    """Validate that an input is present (not None), numeric (not bool), and finite."""
    if value is None:
        raise ValueError(f"{name} is required and cannot be None.")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a real number, got {type(value).__name__}.")
    val = float(value)
    if not math.isfinite(val):
        raise ValueError(f"{name} must be finite (not NaN or infinity); got {value}.")
    return val


def _require_non_empty(value: Optional[str], name: str) -> str:
    if value is None or not str(value).strip():
        raise ValueError(f"{name} is required and cannot be empty.")
    return str(value).strip()


def validate_reporting_boundary(
    boundary_a: MeasurementBoundary,
    boundary_b: MeasurementBoundary,
    *,
    require_same_entity_id: bool = True,
    require_same_metric_definition: bool = False,
    require_same_units: bool = False,
    require_same_accounting_boundary: bool = True,
    allow_proxy_scenario: bool = False,
) -> Dict[str, object]:
    """
    Strengthened 6-field reporting-boundary validation.

    Matching entity_scope alone is INSUFFICIENT. Verifies entity_id, entity_scope,
    metric_definition, reporting_period, units, and accounting_boundary.

    Raises:
        ValueError: If any required boundary field is missing, invalid, or
            incompatible when `allow_proxy_scenario` is False.
    """
    if boundary_a is None or boundary_b is None:
        raise ValueError("Both boundary_a and boundary_b are required.")

    for label, b in (("boundary_a", boundary_a), ("boundary_b", boundary_b)):
        _require_non_empty(b.entity_id, f"{label}.entity_id")
        scope = _require_non_empty(b.entity_scope, f"{label}.entity_scope")
        if scope not in VALID_ENTITY_SCOPES:
            raise ValueError(f"Unrecognized {label}.entity_scope: '{scope}'.")
        _require_non_empty(b.metric_definition, f"{label}.metric_definition")
        _require_non_empty(b.reporting_period, f"{label}.reporting_period")
        _require_non_empty(b.units, f"{label}.units")
        _require_non_empty(b.accounting_boundary, f"{label}.accounting_boundary")

    mismatches: List[str] = []
    if require_same_entity_id and boundary_a.entity_id.strip() != boundary_b.entity_id.strip():
        mismatches.append(
            f"entity_id mismatch ('{boundary_a.entity_id}' vs. '{boundary_b.entity_id}')"
        )
    if boundary_a.entity_scope.strip() != boundary_b.entity_scope.strip():
        mismatches.append(
            f"entity_scope mismatch ('{boundary_a.entity_scope}' vs. '{boundary_b.entity_scope}')"
        )
    if (
        require_same_metric_definition
        and boundary_a.metric_definition.strip() != boundary_b.metric_definition.strip()
    ):
        mismatches.append(
            f"metric_definition mismatch ('{boundary_a.metric_definition}' vs. '{boundary_b.metric_definition}')"
        )
    if boundary_a.reporting_period.strip() != boundary_b.reporting_period.strip():
        mismatches.append(
            f"reporting_period mismatch ('{boundary_a.reporting_period}' vs. '{boundary_b.reporting_period}')"
        )
    if require_same_units and boundary_a.units.strip() != boundary_b.units.strip():
        mismatches.append(
            f"units mismatch ('{boundary_a.units}' vs. '{boundary_b.units}')"
        )
    if (
        require_same_accounting_boundary
        and boundary_a.accounting_boundary.strip() != boundary_b.accounting_boundary.strip()
    ):
        mismatches.append(
            f"accounting_boundary mismatch ('{boundary_a.accounting_boundary}' vs. '{boundary_b.accounting_boundary}')"
        )

    if mismatches and not allow_proxy_scenario:
        raise ValueError(
            "Incompatible reporting boundaries detected: "
            + "; ".join(mismatches)
            + ". Set allow_proxy_scenario=True only for explicitly labelled illustrative modelling."
        )

    return {
        "compatible": len(mismatches) == 0,
        "is_proxy_scenario": len(mismatches) > 0,
        "mismatches": mismatches,
    }


def validate_no_parent_child_overlap(
    records: Iterable[Mapping[str, Optional[str]]],
) -> Dict[str, object]:
    """
    Prevent duplicate counting of individual child facilities alongside their parent
    campus record during aggregation or entity counts.

    Each record mapping should contain 'record_id' and optional 'parent_entity_id'.
    Raises ValueError if both a parent and one or more of its children are included
    in the same aggregation set.
    """
    rec_list = list(records)
    ids = {str(r.get("record_id", "")).strip() for r in rec_list if r.get("record_id")}
    overlaps: List[Tuple[str, str]] = []
    for r in rec_list:
        rid = str(r.get("record_id", "")).strip()
        pid = str(r.get("parent_entity_id") or "").strip()
        if pid and pid in ids:
            overlaps.append((rid, pid))
    if overlaps:
        pairs = ", ".join(f"child '{c}' with parent '{p}'" for c, p in overlaps)
        raise ValueError(
            f"Duplicate-counting guard triggered: aggregation includes both parent and child entities ({pairs})."
        )
    return {"valid": True, "record_count": len(rec_list), "overlaps": []}


def gallons_to_liters(gallons: float) -> float:
    """Convert US gallons to liters (exact NIST factor: 3.785411784 L/gal)."""
    g = _validate_finite(gallons, "gallons")
    if g < 0.0:
        raise ValueError("gallons must be non-negative.")
    return g * US_GALLON_TO_LITERS


def liters_to_cubic_meters(liters: float) -> float:
    """Convert liters to cubic meters (1,000 L = 1 m3)."""
    l_val = _validate_finite(liters, "liters")
    if l_val < 0.0:
        raise ValueError("liters must be non-negative.")
    return l_val / 1000.0


def lb_per_mwh_to_kg_per_kwh(lb_per_mwh: float) -> float:
    """Convert EPA eGRID emission rate (lb CO2/MWh) to kg CO2/kWh."""
    rate = _validate_finite(lb_per_mwh, "lb_per_mwh")
    if rate < 0.0:
        raise ValueError("lb_per_mwh must be non-negative.")
    return (rate * LB_TO_KG) / 1000.0


# 1. Annual IT Energy
def annual_it_energy_kwh(
    rated_it_power_mw: float,
    load_factor: float,
    hours_per_year: float = HOURS_PER_YEAR_STANDARD,
) -> float:
    p_mw = _validate_finite(rated_it_power_mw, "rated_it_power_mw")
    lf = _validate_finite(load_factor, "load_factor")
    hrs = _validate_finite(hours_per_year, "hours_per_year")

    if p_mw <= 0.0:
        raise ValueError("rated_it_power_mw must be strictly positive.")
    if not (0.0 < lf <= 1.0):
        raise ValueError(
            "load_factor must be explicitly justified in the interval (0, 1.0]."
        )
    if hrs <= 0.0 or hrs > HOURS_PER_LEAP_YEAR:
        raise ValueError(f"hours_per_year must be in (0, {HOURS_PER_LEAP_YEAR}].")
    return p_mw * 1000.0 * lf * hrs


# 2. Annual Facility Electricity
def annual_facility_electricity_kwh(it_energy_kwh: float, pue: float) -> float:
    e_it = _validate_finite(it_energy_kwh, "it_energy_kwh")
    pue_val = _validate_finite(pue, "pue")
    if e_it < 0.0:
        raise ValueError("it_energy_kwh must be non-negative.")
    if pue_val < 1.0:
        raise ValueError("PUE physically cannot be less than 1.0.")
    return e_it * pue_val


# 3. Power Usage Effectiveness (PUE)
def calculate_pue(
    total_facility_energy_kwh: float,
    it_equipment_energy_kwh: float,
) -> float:
    e_tot = _validate_finite(total_facility_energy_kwh, "total_facility_energy_kwh")
    e_it = _validate_finite(it_equipment_energy_kwh, "it_equipment_energy_kwh")
    if e_it <= 0.0:
        raise ValueError("it_equipment_energy_kwh must be strictly positive (non-zero).")
    if e_tot < 0.0:
        raise ValueError("total_facility_energy_kwh must be non-negative.")
    if e_tot < e_it:
        raise ValueError(
            "total_facility_energy_kwh cannot be less than it_equipment_energy_kwh (PUE >= 1.0)."
        )
    return e_tot / e_it


# 4. Water Usage Effectiveness (WUE_site)
def calculate_wue_site(
    annual_direct_water_liters: float,
    it_energy_kwh: float,
) -> float:
    w_dir = _validate_finite(annual_direct_water_liters, "annual_direct_water_liters")
    e_it = _validate_finite(it_energy_kwh, "it_energy_kwh")
    if w_dir < 0.0:
        raise ValueError("annual_direct_water_liters must be non-negative.")
    if e_it <= 0.0:
        raise ValueError("it_energy_kwh must be strictly positive (non-zero).")
    return w_dir / e_it


# 5. Annual Direct Water Consumption
def annual_direct_water_liters(
    it_energy_kwh: float,
    wue_site_l_per_kwh: float,
) -> float:
    e_it = _validate_finite(it_energy_kwh, "it_energy_kwh")
    wue = _validate_finite(wue_site_l_per_kwh, "wue_site_l_per_kwh")
    if e_it < 0.0:
        raise ValueError("it_energy_kwh must be non-negative.")
    if wue < 0.0:
        raise ValueError("wue_site_l_per_kwh must be non-negative.")
    return e_it * wue


# 6. Annual Indirect Water Consumption
def annual_indirect_water_liters(
    facility_electricity_kwh: float,
    grid_wcf_l_per_kwh: float,
) -> float:
    e_tot = _validate_finite(facility_electricity_kwh, "facility_electricity_kwh")
    wcf = _validate_finite(grid_wcf_l_per_kwh, "grid_wcf_l_per_kwh")
    if e_tot < 0.0:
        raise ValueError("facility_electricity_kwh must be non-negative.")
    if wcf < 0.0:
        raise ValueError("grid_wcf_l_per_kwh must be non-negative.")
    return e_tot * wcf


# 7. Combined Operational Water Consumption (Anti-Double-Counting)
def combined_operational_water_liters(
    direct_water_liters: float,
    indirect_water_liters: float,
) -> Dict[str, float]:
    w_dir = _validate_finite(direct_water_liters, "direct_water_liters")
    w_ind = _validate_finite(indirect_water_liters, "indirect_water_liters")
    if w_dir < 0.0 or w_ind < 0.0:
        raise ValueError("Water volumes must be non-negative.")
    total_l = w_dir + w_ind
    direct_share = (w_dir / total_l * 100.0) if total_l > 0.0 else 0.0
    return {
        "direct_liters": w_dir,
        "indirect_liters": w_ind,
        "total_liters": total_l,
        "total_m3": liters_to_cubic_meters(total_l),
        "direct_share_pct": direct_share,
    }


def calculate_wue_source(
    wue_site_l_per_kwh: float,
    pue: float,
    grid_wcf_l_per_kwh: float,
) -> float:
    wue = _validate_finite(wue_site_l_per_kwh, "wue_site_l_per_kwh")
    pue_val = _validate_finite(pue, "pue")
    wcf = _validate_finite(grid_wcf_l_per_kwh, "grid_wcf_l_per_kwh")
    if wue < 0.0 or wcf < 0.0:
        raise ValueError("wue_site_l_per_kwh and grid_wcf_l_per_kwh must be non-negative.")
    if pue_val < 1.0:
        raise ValueError("PUE must be >= 1.0.")
    return wue + (pue_val * wcf)


# 8. Scope 2 Location-Based Carbon Emissions
def annual_scope2_carbon(
    facility_electricity_kwh: float,
    grid_ef_kg_co2_per_kwh: float,
) -> Dict[str, float]:
    e_tot = _validate_finite(facility_electricity_kwh, "facility_electricity_kwh")
    ef = _validate_finite(grid_ef_kg_co2_per_kwh, "grid_ef_kg_co2_per_kwh")
    if e_tot < 0.0:
        raise ValueError("facility_electricity_kwh must be non-negative.")
    if ef < 0.0:
        raise ValueError("grid_ef_kg_co2_per_kwh must be non-negative.")
    kg_co2 = e_tot * ef
    return {
        "kg_co2": kg_co2,
        "metric_tonnes_co2": kg_co2 / 1000.0,
    }


# 9. Haversine Distance (with Coordinate Precision Guard)
def haversine_distance_km(
    lat1_deg: float,
    lon1_deg: float,
    lat2_deg: float,
    lon2_deg: float,
    coord1_class: Optional[str] = None,
    coord2_class: Optional[str] = None,
    require_verified_site: bool = False,
) -> float:
    lat1 = _validate_finite(lat1_deg, "lat1_deg")
    lon1 = _validate_finite(lon1_deg, "lon1_deg")
    lat2 = _validate_finite(lat2_deg, "lat2_deg")
    lon2 = _validate_finite(lon2_deg, "lon2_deg")

    for name, lat in (("lat1_deg", lat1), ("lat2_deg", lat2)):
        if not (-90.0 <= lat <= 90.0):
            raise ValueError(f"{name} must be in [-90, 90] degrees; got {lat}.")
    for name, lon in (("lon1_deg", lon1), ("lon2_deg", lon2)):
        if not (-180.0 <= lon <= 180.0):
            raise ValueError(f"{name} must be in [-180, 180] degrees; got {lon}.")

    for cname, cval in (("coord1_class", coord1_class), ("coord2_class", coord2_class)):
        if cval is not None:
            if cval not in ALL_COORD_CLASSES:
                raise ValueError(f"Unrecognized {cname}: '{cval}'.")
            if require_verified_site and cval not in VERIFIED_SITE_COORD_CLASSES:
                raise ValueError(
                    f"Coordinate precision guard: '{cval}' in {cname} is ineligible "
                    "for nearest-data-center calculations (requires 'Exact Facility' "
                    "or 'Verified Campus')."
                )
        elif require_verified_site:
            raise ValueError(
                f"{cname} must be explicitly specified when require_verified_site=True."
            )

    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(dlambda / 2.0) ** 2)
    )
    c = 2.0 * math.asin(min(1.0, math.sqrt(max(0.0, a))))
    return EARTH_RADIUS_KM * c


# 10. Sensitivity Analysis (One-at-a-Time & Min-Max Scenario Bands)
@dataclass(frozen=True)
class FacilityModelInputs:
    rated_it_power_mw: float
    load_factor: float
    pue: float
    wue_site_l_per_kwh: float
    grid_wcf_l_per_kwh: float
    grid_ef_kg_co2_per_kwh: float
    hours_per_year: float = HOURS_PER_YEAR_STANDARD
    entity_id: str = "SCENARIO-01"
    entity_scope: str = "Individual Facility"
    pue_entity_id: Optional[str] = None
    pue_scope: str = "Individual Facility"
    pue_metric_definition: str = "Operational_TTM_PUE"
    pue_period: str = "CY 2025"
    wue_entity_id: Optional[str] = None
    wue_scope: str = "Individual Facility"
    wue_metric_definition: str = "Site_WUE"
    wue_period: str = "CY 2025"
    water_accounting_boundary: str = "Consumptive Water Use"
    wcf_accounting_boundary: str = "Consumptive Water Use"
    allow_proxy_scenario: bool = False


def evaluate_facility(inputs: FacilityModelInputs) -> Dict[str, object]:
    """Run the coupled energy-water-carbon model with 6-field boundary verification."""
    if inputs is None:
        raise ValueError("inputs cannot be None.")

    base_energy_b = MeasurementBoundary(
        entity_id=inputs.entity_id,
        entity_scope=inputs.entity_scope,
        metric_definition="Annual_IT_Energy",
        reporting_period=inputs.pue_period,
        units="kWh/yr",
        accounting_boundary="Metered Facility Electricity",
    )
    pue_b = MeasurementBoundary(
        entity_id=inputs.pue_entity_id or inputs.entity_id,
        entity_scope=inputs.pue_scope,
        metric_definition=inputs.pue_metric_definition,
        reporting_period=inputs.pue_period,
        units="dimensionless",
        accounting_boundary="Metered Facility Electricity",
    )
    wue_b = MeasurementBoundary(
        entity_id=inputs.wue_entity_id or inputs.entity_id,
        entity_scope=inputs.wue_scope,
        metric_definition=inputs.wue_metric_definition,
        reporting_period=inputs.wue_period,
        units="L/kWh",
        accounting_boundary=inputs.water_accounting_boundary,
    )
    wcf_b = MeasurementBoundary(
        entity_id=inputs.wue_entity_id or inputs.entity_id,
        entity_scope=inputs.wue_scope,
        metric_definition="Grid_WCF",
        reporting_period=inputs.wue_period,
        units="L/kWh",
        accounting_boundary=inputs.wcf_accounting_boundary,
    )

    pue_check = validate_reporting_boundary(
        base_energy_b,
        pue_b,
        require_same_entity_id=True,
        require_same_metric_definition=False,
        require_same_units=False,
        require_same_accounting_boundary=True,
        allow_proxy_scenario=inputs.allow_proxy_scenario,
    )
    wue_check = validate_reporting_boundary(
        MeasurementBoundary(
            entity_id=inputs.entity_id,
            entity_scope=inputs.entity_scope,
            metric_definition="Direct_Water",
            reporting_period=inputs.pue_period,
            units="L/kWh",
            accounting_boundary="Consumptive Water Use",
        ),
        wue_b,
        require_same_entity_id=True,
        require_same_metric_definition=False,
        require_same_units=True,
        require_same_accounting_boundary=True,
        allow_proxy_scenario=inputs.allow_proxy_scenario,
    )
    wcf_check = validate_reporting_boundary(
        wue_b,
        wcf_b,
        require_same_entity_id=True,
        require_same_metric_definition=False,
        require_same_units=True,
        require_same_accounting_boundary=True,
        allow_proxy_scenario=inputs.allow_proxy_scenario,
    )

    e_it = annual_it_energy_kwh(
        inputs.rated_it_power_mw, inputs.load_factor, inputs.hours_per_year
    )
    e_total = annual_facility_electricity_kwh(e_it, inputs.pue)
    w_direct = annual_direct_water_liters(e_it, inputs.wue_site_l_per_kwh)
    w_indirect = annual_indirect_water_liters(e_total, inputs.grid_wcf_l_per_kwh)
    w_comb = combined_operational_water_liters(w_direct, w_indirect)
    carbon = annual_scope2_carbon(e_total, inputs.grid_ef_kg_co2_per_kwh)
    wue_src = calculate_wue_source(
        inputs.wue_site_l_per_kwh, inputs.pue, inputs.grid_wcf_l_per_kwh
    )

    all_mismatches = (
        list(pue_check["mismatches"])
        + list(wue_check["mismatches"])
        + list(wcf_check["mismatches"])
    )
    return {
        "annual_it_energy_mwh": e_it / 1000.0,
        "annual_facility_electricity_mwh": e_total / 1000.0,
        "direct_water_m3": liters_to_cubic_meters(w_direct),
        "indirect_water_m3": liters_to_cubic_meters(w_indirect),
        "combined_water_m3": w_comb["total_m3"],
        "wue_source_l_per_kwh": wue_src,
        "scope2_tonnes_co2": carbon["metric_tonnes_co2"],
        "is_proxy_scenario": bool(all_mismatches),
        "boundary_warnings": all_mismatches,
    }


def sensitivity_analysis(
    base: FacilityModelInputs,
    ranges: Dict[str, Tuple[float, float]],
) -> Dict[str, object]:
    if base is None:
        raise ValueError("base FacilityModelInputs cannot be None.")
    if ranges is None or not isinstance(ranges, dict):
        raise ValueError("ranges must be a non-None dictionary.")

    numeric_fields = {
        "rated_it_power_mw",
        "load_factor",
        "pue",
        "wue_site_l_per_kwh",
        "grid_wcf_l_per_kwh",
        "grid_ef_kg_co2_per_kwh",
        "hours_per_year",
    }
    for k, bounds in ranges.items():
        if k not in numeric_fields:
            raise KeyError(f"Unknown or non-numeric sensitivity parameter '{k}'.")
        if bounds is None or len(bounds) != 2:
            raise ValueError(f"Bounds for '{k}' must be a (low, high) 2-tuple.")
        lo = _validate_finite(bounds[0], f"ranges['{k}'][0]")
        hi = _validate_finite(bounds[1], f"ranges['{k}'][1]")
        if lo > hi:
            raise ValueError(
                f"Low bound ({lo}) cannot exceed high bound ({hi}) for '{k}'."
            )

    baseline_out = evaluate_facility(base)
    oat_results: Dict[str, Dict[str, object]] = {}

    for param, (lo, hi) in ranges.items():
        low_vec = FacilityModelInputs(**{**base.__dict__, param: lo})
        high_vec = FacilityModelInputs(**{**base.__dict__, param: hi})
        low_out = evaluate_facility(low_vec)
        high_out = evaluate_facility(high_vec)
        oat_results[param] = {
            "low_input": lo,
            "high_input": hi,
            "low_combined_water_m3": low_out["combined_water_m3"],
            "high_combined_water_m3": high_out["combined_water_m3"],
            "water_swing_m3": float(high_out["combined_water_m3"])
            - float(low_out["combined_water_m3"]),
            "low_scope2_tonnes_co2": low_out["scope2_tonnes_co2"],
            "high_scope2_tonnes_co2": high_out["scope2_tonnes_co2"],
            "carbon_swing_tonnes_co2": float(high_out["scope2_tonnes_co2"])
            - float(low_out["scope2_tonnes_co2"]),
        }

    low_all = FacilityModelInputs(
        **{**base.__dict__, **{k: v[0] for k, v in ranges.items()}}
    )
    high_all = FacilityModelInputs(
        **{**base.__dict__, **{k: v[1] for k, v in ranges.items()}}
    )

    return {
        "baseline": baseline_out,
        "oat_results": oat_results,
        "joint_scenarios": {
            "low_bound": evaluate_facility(low_all),
            "high_bound": evaluate_facility(high_all),
        },
    }
