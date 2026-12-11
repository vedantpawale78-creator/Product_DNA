"""
prediction_service.py – Orchestrates Layer 2 Predictive Maintenance Analysis.

Coordinates:
  1. Recording historical device health snapshots (with duplicate-scan prevention).
  2. Running anomaly detection (Isolation Forest / statistical fallback).
  3. Computing per-device Hardware Degradation Fingerprint.
  4. Checking ML Model Readiness (Mode A Initial Estimation vs Mode B Trained ML).
  5. Generating Overall Device RUL & Component-level Predictions.
  6. Persisting component predictions cleanly to Supabase.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .anomaly_detector import detect_telemetry_anomalies
from .component_predictor import HeuristicComponentPredictor, MLComponentPredictor
from .data_collector import (
    extract_health_snapshot_metrics,
    fetch_device_health_history,
    record_health_snapshot,
    save_component_predictions,
)
from .degradation_model import compute_degradation_fingerprint
from .feature_engineering import build_feature_bundle
from .model_registry import check_model_readiness, load_model_bundle, load_model_metadata
from .rul_predictor import HeuristicRULPredictor, MLRULPredictor


def get_model_status(
    history_sample_count: int = 0,
    labelled_failure_count: int = 0,
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Return current ML readiness status and mode details."""
    return check_model_readiness(
        history_sample_count=history_sample_count,
        labelled_failure_count=labelled_failure_count,
        base_dir=base_dir,
    )


def run_predictive_maintenance(
    device: dict[str, Any],
    snapshot: dict[str, Any],
    flags: list[dict[str, Any]],
    trust_score: int,
    health_score: int,
    scan_id: str | None = None,
    lifecycle_events: list[dict[str, Any]] | None = None,
    persist: bool = True,
    record_history: bool = True,
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """
    Execute the complete Layer 2 predictive maintenance pipeline for a device.
    """
    device_id = device["device_id"]
    baseline_created_at = device.get("manufacturing_date") or device.get("created_at")

    recorded_snapshot_row: dict[str, Any] | None = None
    if persist and record_history:
        recorded_snapshot_row = record_health_snapshot(
            device_id=device_id,
            snapshot=snapshot,
            scan_id=scan_id,
            health_score=health_score,
            trust_score=trust_score,
            baseline_created_at=baseline_created_at,
        )

    history = fetch_device_health_history(device_id, limit=120)
    current_metrics = extract_health_snapshot_metrics(
        snapshot=snapshot,
        health_score=health_score,
        trust_score=trust_score,
        baseline_created_at=baseline_created_at,
    )

    if not history:
        history = [
            {
                "device_id": device_id,
                "recorded_at": snapshot.get("timestamp"),
                **current_metrics,
            }
        ]

    # Step 1: Anomaly detection
    anomaly_result = detect_telemetry_anomalies(history, current_metrics)

    # Step 2: Per-device Hardware Degradation Fingerprint
    degradation = compute_degradation_fingerprint(
        device_id=device_id,
        history=history,
        lifecycle_events=lifecycle_events,
        anomaly_result=anomaly_result,
    )

    # Step 3: Feature Engineering
    feature_bundle = build_feature_bundle(
        snapshot=snapshot,
        history=history,
        flags=flags,
        lifecycle_events=lifecycle_events,
        degradation_rates=degradation.get("rates"),
        health_score=health_score,
        trust_score=trust_score,
        baseline_created_at=baseline_created_at,
    )

    # Step 4: Model Readiness Check (Mode A vs Mode B)
    readiness = check_model_readiness(
        history_sample_count=len(history),
        labelled_failure_count=sum(
            1
            for e in (lifecycle_events or [])
            if e.get("event_type") in ("component_replacement", "repair")
            and e.get("verification_status") == "verified"
        ),
        base_dir=base_dir,
    )

    if readiness.get("ml_ready"):
        bundle = load_model_bundle(base_dir) or {}
        meta = load_model_metadata(base_dir) or {}
        rul_predictor = (
            MLRULPredictor(bundle["rul_model"], meta)
            if bundle.get("rul_model") is not None
            else HeuristicRULPredictor()
        )
        comp_predictor = (
            MLComponentPredictor(bundle.get("component_models") or {}, meta)
            if bundle.get("component_models")
            else HeuristicComponentPredictor()
        )
    else:
        rul_predictor = HeuristicRULPredictor()
        comp_predictor = HeuristicComponentPredictor()

    rul_prediction = rul_predictor.predict(
        snapshot=snapshot,
        flags=flags,
        feature_bundle=feature_bundle,
        degradation=degradation,
        baseline_created_at=baseline_created_at,
    )
    component_predictions = comp_predictor.predict_all(
        snapshot=snapshot,
        feature_bundle=feature_bundle,
        degradation=degradation,
    )

    # Persist component & overall predictions when requested
    if persist:
        to_persist: list[dict[str, Any]] = list(component_predictions)
        future = rul_prediction.get("future_health_projections") or {}
        to_persist.append({
            "component_type": "overall",
            "prediction_type": "device_rul_and_health",
            "failure_probability": rul_prediction.get("overall_failure_risk"),
            "risk_level": rul_prediction.get("risk_category", "unknown"),
            "confidence": 0.7 if readiness.get("ml_ready") else 0.5,
            "model_name": rul_prediction.get("model_name"),
            "model_version": rul_prediction.get("model_version"),
            "horizons": [
                {"horizon_days": 90, "predicted_health": future.get("3m", {}).get("predicted_health")},
                {"horizon_days": 180, "predicted_health": future.get("6m", {}).get("predicted_health")},
                {"horizon_days": 365, "predicted_health": future.get("12m", {}).get("predicted_health")},
            ],
            "prediction_details": {
                "estimated_rul_months": rul_prediction.get("estimated_rul_months"),
                "uncertainty": rul_prediction.get("uncertainty"),
                "model_source": rul_prediction.get("model_source"),
            },
        })
        save_component_predictions(device_id, to_persist, scan_id=scan_id)

    return {
        "device_id": device_id,
        "recorded_snapshot": recorded_snapshot_row,
        "history_count": len(history),
        "history": history,
        "current_metrics": current_metrics,
        "available_signals": feature_bundle["available_signals"],
        "anomaly_detection": anomaly_result,
        "degradation_fingerprint": degradation,
        "rul_prediction": rul_prediction,
        "component_predictions": component_predictions,
        "model_status": readiness,
    }
