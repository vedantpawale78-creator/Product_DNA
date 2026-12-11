"""
model_registry.py – Model artifact versioning & production ML readiness gate.

Ensures Mode B (trained ML prediction) only activates when real, non-synthetic
historical & labelled failure datasets meet minimum sample thresholds and pass
chronological evaluation.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib

from config import (
    MIN_ML_FAILURE_LABELS,
    MIN_ML_TRAINING_SAMPLES,
    MODEL_ARTIFACTS_DIR,
)


METADATA_FILENAME = "registry_metadata.json"
BUNDLE_FILENAME = "predictive_models.joblib"


def _artifacts_dir(base_dir: str | Path | None = None) -> Path:
    path = Path(base_dir or MODEL_ARTIFACTS_DIR)
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_model_bundle(
    bundle: dict[str, Any],
    metadata: dict[str, Any],
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Save trained model bundle and evaluation metadata to disk."""
    root = _artifacts_dir(base_dir)
    bundle_path = root / BUNDLE_FILENAME
    meta_path = root / METADATA_FILENAME

    joblib.dump(bundle, bundle_path)

    full_meta = {
        **metadata,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "bundle_exists": True,
    }
    meta_path.write_text(json.dumps(full_meta, indent=2, default=str), encoding="utf-8")
    return full_meta


def load_model_metadata(base_dir: str | Path | None = None) -> dict[str, Any] | None:
    root = Path(base_dir or MODEL_ARTIFACTS_DIR)
    meta_path = root / METADATA_FILENAME
    if not meta_path.exists():
        return None
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def load_model_bundle(base_dir: str | Path | None = None) -> dict[str, Any] | None:
    root = Path(base_dir or MODEL_ARTIFACTS_DIR)
    bundle_path = root / BUNDLE_FILENAME
    if not bundle_path.exists():
        return None
    try:
        return joblib.load(bundle_path)
    except Exception:
        return None


def check_model_readiness(
    history_sample_count: int = 0,
    labelled_failure_count: int = 0,
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """
    Determine whether Mode B (trained ML) is ready for production predictions.
    Returns transparent readiness diagnostics without ever fabricating metrics.
    """
    meta = load_model_metadata(base_dir)
    root = Path(base_dir or MODEL_ARTIFACTS_DIR)
    bundle_exists = (root / BUNDLE_FILENAME).exists()

    if not meta or not bundle_exists:
        return {
            "ml_ready": False,
            "active_mode": "initial_estimation",
            "mode_label": "Mode A: Initial Estimation (Rule-Based & Statistical Fallback)",
            "model_name": "ProductDNA Heuristic & Degradation Estimator",
            "model_version": "1.0.0-mode-a",
            "last_trained_at": None,
            "training_samples": history_sample_count,
            "labelled_failures": labelled_failure_count,
            "min_required_samples": MIN_ML_TRAINING_SAMPLES,
            "min_required_failures": MIN_ML_FAILURE_LABELS,
            "validation_metrics": None,
            "is_synthetic_model": False,
            "reasons": [
                "No trained production ML model artifact found.",
                f"Requires >= {MIN_ML_TRAINING_SAMPLES} real historical scans and >= {MIN_ML_FAILURE_LABELS} verified failure/replacement labels.",
            ],
        }

    is_synthetic = bool(meta.get("is_synthetic", True))
    n_samples = int(meta.get("training_samples", 0))
    n_failures = int(meta.get("labelled_failures", 0))
    eval_metrics = meta.get("evaluation") or {}

    reasons: list[str] = []
    if is_synthetic:
        reasons.append("Saved model was trained on synthetic/testing data and is blocked from production Mode B.")
    if n_samples < MIN_ML_TRAINING_SAMPLES:
        reasons.append(f"Training sample count ({n_samples}) is below required minimum ({MIN_ML_TRAINING_SAMPLES}).")
    if n_failures < MIN_ML_FAILURE_LABELS:
        reasons.append(f"Labelled failure count ({n_failures}) is below required minimum ({MIN_ML_FAILURE_LABELS}).")
    if not eval_metrics:
        reasons.append("Chronological validation metrics are missing.")

    ml_ready = (not is_synthetic) and n_samples >= MIN_ML_TRAINING_SAMPLES and n_failures >= MIN_ML_FAILURE_LABELS and bool(eval_metrics)

    if ml_ready:
        return {
            "ml_ready": True,
            "active_mode": "trained_ml",
            "mode_label": "Mode B: Trained ML Prediction",
            "model_name": meta.get("model_name", "XGBoost-RUL + RandomForest-Component"),
            "model_version": meta.get("model_version", "1.0.0"),
            "last_trained_at": meta.get("trained_at") or meta.get("saved_at"),
            "training_samples": n_samples,
            "labelled_failures": n_failures,
            "min_required_samples": MIN_ML_TRAINING_SAMPLES,
            "min_required_failures": MIN_ML_FAILURE_LABELS,
            "validation_metrics": eval_metrics,
            "is_synthetic_model": False,
            "reasons": ["Production ML models verified and active."],
        }

    return {
        "ml_ready": False,
        "active_mode": "initial_estimation",
        "mode_label": "Mode A: Initial Estimation (Rule-Based & Statistical Fallback)",
        "model_name": "ProductDNA Heuristic & Degradation Estimator",
        "model_version": "1.0.0-mode-a",
        "last_trained_at": meta.get("trained_at") or meta.get("saved_at"),
        "training_samples": max(n_samples, history_sample_count),
        "labelled_failures": max(n_failures, labelled_failure_count),
        "min_required_samples": MIN_ML_TRAINING_SAMPLES,
        "min_required_failures": MIN_ML_FAILURE_LABELS,
        "validation_metrics": None if is_synthetic else eval_metrics,
        "is_synthetic_model": is_synthetic,
        "reasons": reasons,
    }
