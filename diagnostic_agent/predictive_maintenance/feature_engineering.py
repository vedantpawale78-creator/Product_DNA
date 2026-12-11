"""
feature_engineering.py – Feature extraction & signal availability tracking.

Converts raw hardware snapshots + historical health snapshots + lifecycle events
into clean numeric feature vectors for degradation modeling, anomaly detection,
and ML RUL / component failure models without inventing missing sensor values.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .data_collector import extract_health_snapshot_metrics


FEATURE_COLUMNS: list[str] = [
    "battery_health_pct",
    "battery_cycle_count",
    "battery_temperature",
    "ssd_wear_pct",
    "storage_usage_pct",
    "cpu_temperature",
    "gpu_temperature",
    "cpu_utilization",
    "memory_utilization",
    "health_score",
    "trust_score",
    "device_age_months",
    "battery_degradation_rate_per_month",
    "ssd_wear_rate_per_month",
    "health_score_slope_per_month",
    "critical_flag_count",
    "warning_flag_count",
    "verified_repair_count",
    "history_point_count",
]


def build_feature_bundle(
    snapshot: dict[str, Any],
    history: list[dict[str, Any]] | None = None,
    flags: list[dict[str, Any]] | None = None,
    lifecycle_events: list[dict[str, Any]] | None = None,
    degradation_rates: dict[str, Any] | None = None,
    health_score: int | None = None,
    trust_score: int | None = None,
    baseline_created_at: str | None = None,
) -> dict[str, Any]:
    """
    Build a feature dictionary + signal availability metadata.
    Unmeasured sensors remain None in `features` and False in `available_signals`.
    """
    metrics = extract_health_snapshot_metrics(
        snapshot=snapshot,
        health_score=health_score,
        trust_score=trust_score,
        baseline_created_at=baseline_created_at,
    )
    extra = metrics.get("additional_metrics") or {}
    hist = history or []
    fl = flags or []
    lc = lifecycle_events or []
    rates = degradation_rates or {}

    verified_repairs = sum(
        1
        for e in lc
        if e.get("event_type") in ("repair", "hardware_upgrade", "component_replacement", "refurbishment")
        and e.get("verification_status") == "verified"
    )
    crit_flags = sum(1 for f in fl if f.get("severity") == "critical")
    warn_flags = sum(1 for f in fl if f.get("severity") == "warning")

    features: dict[str, float | None] = {
        "battery_health_pct": metrics["battery_health_pct"],
        "battery_cycle_count": float(metrics["battery_cycle_count"]) if metrics["battery_cycle_count"] is not None else None,
        "battery_temperature": metrics["battery_temperature"],
        "ssd_wear_pct": metrics["ssd_wear_pct"],
        "storage_usage_pct": metrics["storage_usage_pct"],
        "cpu_temperature": metrics["cpu_temperature"],
        "gpu_temperature": metrics["gpu_temperature"],
        "cpu_utilization": metrics["cpu_utilization"],
        "memory_utilization": metrics["memory_utilization"],
        "health_score": float(metrics["health_score"]) if metrics["health_score"] is not None else None,
        "trust_score": float(metrics["trust_score"]) if metrics["trust_score"] is not None else None,
        "device_age_months": metrics["device_age_months"],
        "battery_degradation_rate_per_month": rates.get("battery_degradation_rate_per_month"),
        "ssd_wear_rate_per_month": rates.get("ssd_wear_rate_per_month"),
        "health_score_slope_per_month": rates.get("health_score_slope_per_month"),
        "critical_flag_count": float(crit_flags),
        "warning_flag_count": float(warn_flags),
        "verified_repair_count": float(verified_repairs),
        "history_point_count": float(len(hist)),
    }

    available_signals = {
        "battery": extra.get("battery_available") is not False and metrics["battery_health_pct"] is not None,
        "battery_cycles": metrics["battery_cycle_count"] is not None,
        "battery_temperature": metrics["battery_temperature"] is not None,
        "ssd_wear": metrics["ssd_wear_pct"] is not None,
        "ssd_health": metrics["ssd_health_status"] is not None,
        "storage_usage": metrics["storage_usage_pct"] is not None,
        "cpu_temperature": metrics["cpu_temperature"] is not None,
        "cpu_utilization": metrics["cpu_utilization"] is not None,
        "gpu_temperature": metrics["gpu_temperature"] is not None,
        "memory_utilization": metrics["memory_utilization"] is not None,
        "ram_error_telemetry": bool(extra.get("ram_error_telemetry_available")),
        "device_age": metrics["device_age_months"] is not None,
    }

    return {
        "features": features,
        "metrics": metrics,
        "available_signals": available_signals,
    }


def vectorize_features(features: dict[str, Any], columns: list[str] | None = None) -> np.ndarray:
    """Convert feature mapping to a 2D float array (1 x D) using NaN for missing values."""
    cols = columns or FEATURE_COLUMNS
    row = [
        float(features[c]) if features.get(c) is not None else np.nan
        for c in cols
    ]
    return np.array([row], dtype=float)
