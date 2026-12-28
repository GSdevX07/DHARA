"""AEC-PI V1.7 — Water Recycling Mass/TDS Balance, Dry/Adiabatic Cooling, and Time-Dependent Load."""
from .water_recycling_v1_7 import WaterBalanceInputs, WaterBalanceResult, solve_water_recycling_balance
from .dry_adiabatic_water_v1_7 import DryAdiabaticInputs, DryAdiabaticResult, predict_dry_or_adiabatic_water
from .time_dependent_load_v1_7 import MonthlyCapacitySegment, TimeDependentLoadResult, compute_time_weighted_capacity_and_load
