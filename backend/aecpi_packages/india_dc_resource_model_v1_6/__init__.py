"""
AEC-PI V1.6 — Physics-Informed Statistical Learning & Fundamental Accuracy Limits.
Preserves V1.4/V1.5 modules and adds V1.6 forensic audit, consolidated dataset builder,
PISL models (Bayesian partial pooling, Ridge/GP residuals, Conformal intervals,
probabilistic cooling classifier, maturity load model), and Sobol fundamental limits.
"""
from .v1_5_forensic_audit_v1_6 import (
    audit_v1_5_water_reduction_artifact,
    demonstrate_parameter_degeneracy,
    run_v1_5_full_audit,
)
from .consolidate_dataset_v1_6 import consolidate_all_measured_data
from .pisl_models_v1_6 import (
    run_grouped_pisl_pue,
    run_grouped_pisl_water,
    run_grouped_pisl_capacity,
    evaluate_missing_cooling_classifier,
    evaluate_missing_electrical_load,
)
from .fundamental_limits_v1_6 import sobol_variance_decomposition

__version__ = "1.6.0"
