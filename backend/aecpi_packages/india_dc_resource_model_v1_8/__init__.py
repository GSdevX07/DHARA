"""AEC-PI V1.8 — Dynamic Cooling Physics, Coupled Hourly Energy-Water Balance & Identifiability."""

from .dynamic_cooling_v1_8 import (
    CoolingArchitectureParams,
    FROZEN_ARCHITECTURES,
    compute_hourly_evap_fraction,
    latent_heat_vaporization_kj_per_kg,
    moist_air_density_kg_per_m3,
)
from .coupled_hourly_elec_water_v1_8 import (
    FacilityWaterBalance12,
    CoupledHourlyResult,
    simulate_coupled_hourly_facility,
)
from .identifiability_v1_8 import (
    map_wue_equivalence_region,
    ambattur_conditional_sensitivity_grid,
    evaluate_model_metrics,
)

__all__ = [
    "CoolingArchitectureParams",
    "FROZEN_ARCHITECTURES",
    "compute_hourly_evap_fraction",
    "latent_heat_vaporization_kj_per_kg",
    "moist_air_density_kg_per_m3",
    "FacilityWaterBalance12",
    "CoupledHourlyResult",
    "simulate_coupled_hourly_facility",
    "map_wue_equivalence_region",
    "ambattur_conditional_sensitivity_grid",
    "evaluate_model_metrics",
]
