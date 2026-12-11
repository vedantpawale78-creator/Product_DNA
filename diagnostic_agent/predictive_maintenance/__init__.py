"""
predictive_maintenance – Layer 2 Machine Learning & Degradation Engine for ProductDNA.

Supports two transparent operating modes:
  - MODE A (initial_estimation): Rule-based & statistical degradation fallback when
    labelled real-world failure datasets are insufficient.
  - MODE B (trained_ml): Trained XGBoost/RandomForest/IsolationForest models activated
    only after passing the chronological evaluation & real-data readiness gate.
"""

from .data_collector import (
    extract_health_snapshot_metrics,
    record_health_snapshot,
    fetch_device_health_history,
    save_component_predictions,
    fetch_latest_component_predictions,
    save_maintenance_recommendations,
    fetch_maintenance_recommendations,
    save_diagnostic_report,
    fetch_diagnostic_reports,
)
from .degradation_model import compute_degradation_fingerprint
from .prediction_service import run_predictive_maintenance, get_model_status

__all__ = [
    "extract_health_snapshot_metrics",
    "record_health_snapshot",
    "fetch_device_health_history",
    "save_component_predictions",
    "fetch_latest_component_predictions",
    "save_maintenance_recommendations",
    "fetch_maintenance_recommendations",
    "save_diagnostic_report",
    "fetch_diagnostic_reports",
    "compute_degradation_fingerprint",
    "run_predictive_maintenance",
    "get_model_status",
]
