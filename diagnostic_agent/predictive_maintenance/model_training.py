"""
model_training.py – Chronological Training Pipeline for ProductDNA ML Models.

Trains:
  1. XGBoost Regressor (or HistGradientBoostingRegressor fallback) for RUL regression.
  2. Random Forest Classifier for component failure-risk classification.
  3. Isolation Forest for multivariate telemetry anomaly detection.

Enforces chronological train/val/test splits to prevent data leakage and blocks
synthetic datasets from ever activating production Mode B predictions.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.ensemble import (
    HistGradientBoostingRegressor,
    IsolationForest,
    RandomForestClassifier,
)
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from config import MIN_ML_FAILURE_LABELS, MIN_ML_TRAINING_SAMPLES
from .feature_engineering import FEATURE_COLUMNS
from .model_evaluation import (
    chronological_split,
    evaluate_classification,
    evaluate_regression,
)
from .model_registry import save_model_bundle

try:
    from xgboost import XGBRegressor  # type: ignore
    _HAS_XGBOOST = True
except Exception:
    _HAS_XGBOOST = False


def _build_rul_estimator() -> tuple[Any, str]:
    if _HAS_XGBOOST:
        est = XGBRegressor(
            n_estimators=120,
            max_depth=4,
            learning_rate=0.06,
            subsample=0.85,
            colsample_bytree=0.85,
            random_state=42,
        )
        return est, "XGBRegressor"
    est = HistGradientBoostingRegressor(
        max_iter=120,
        max_depth=4,
        learning_rate=0.06,
        random_state=42,
    )
    return est, "HistGradientBoostingRegressor"


def _records_to_xy(
    records: list[dict[str, Any]],
    target_key: str,
    columns: list[str],
) -> tuple[np.ndarray, np.ndarray]:
    valid = [r for r in records if r.get(target_key) is not None]
    if not valid:
        return np.empty((0, len(columns))), np.empty((0,))
    x = np.array(
        [[float(r[c]) if r.get(c) is not None else np.nan for c in columns] for r in valid],
        dtype=float,
    )
    y = np.array([float(r[target_key]) for r in valid], dtype=float)
    return x, y


def train_predictive_models(
    records: list[dict[str, Any]],
    is_synthetic: bool = False,
    base_dir: str | Path | None = None,
    model_version: str = "1.0.0",
) -> dict[str, Any]:
    """
    Train and chronologically evaluate RUL regressor, component failure classifiers,
    and fleet Isolation Forest.

    IMPORTANT:
    If `is_synthetic=True`, artifacts are explicitly tagged `is_synthetic=True` so
    `model_registry.check_model_readiness()` will NEVER activate Mode B on real devices
    or present synthetic accuracy as real-world accuracy.
    """
    n_total = len(records)
    failure_labels = sum(
        1
        for r in records
        if r.get("battery_failed") in (1, True)
        or r.get("ssd_failed") in (1, True)
        or r.get("device_failed") in (1, True)
    )

    if not is_synthetic and (n_total < MIN_ML_TRAINING_SAMPLES or failure_labels < MIN_ML_FAILURE_LABELS):
        return {
            "ok": False,
            "trained": False,
            "is_synthetic": False,
            "training_samples": n_total,
            "labelled_failures": failure_labels,
            "min_required_samples": MIN_ML_TRAINING_SAMPLES,
            "min_required_failures": MIN_ML_FAILURE_LABELS,
            "message": (
                "Insufficient real labelled failure dataset to train Mode B ML models. "
                "Continuing in Mode A (Initial Estimation)."
            ),
        }

    train_rows, val_rows, test_rows = chronological_split(records, timestamp_key="recorded_at")
    eval_split = test_rows if test_rows else val_rows

    # 1. RUL Regression Model
    x_tr_rul, y_tr_rul = _records_to_xy(train_rows, "rul_months_label", FEATURE_COLUMNS)
    x_ev_rul, y_ev_rul = _records_to_xy(eval_split, "rul_months_label", FEATURE_COLUMNS)

    rul_est, rul_model_name = _build_rul_estimator()
    rul_pipeline = Pipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("model", rul_est),
    ])

    rul_eval: dict[str, Any] = {"sample_count": 0}
    if len(y_tr_rul) >= 5:
        rul_pipeline.fit(x_tr_rul, y_tr_rul)
        if len(y_ev_rul) > 0:
            preds = rul_pipeline.predict(x_ev_rul)
            rul_eval = evaluate_regression(y_ev_rul, preds)

    # 2. Component Failure-Risk Classifiers (RandomForest)
    component_models: dict[str, Any] = {}
    component_evals: dict[str, Any] = {}
    for comp, target in (("battery", "battery_failed"), ("ssd", "ssd_failed")):
        x_tr_c, y_tr_c = _records_to_xy(train_rows, target, FEATURE_COLUMNS)
        x_ev_c, y_ev_c = _records_to_xy(eval_split, target, FEATURE_COLUMNS)
        if len(y_tr_c) >= 5 and len(np.unique(y_tr_c)) >= 2:
            clf = Pipeline([
                ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
                ("scaler", StandardScaler()),
                ("rf", RandomForestClassifier(n_estimators=120, max_depth=6, random_state=42, class_weight="balanced")),
            ])
            clf.fit(x_tr_c, y_tr_c.astype(int))
            component_models[comp] = clf
            if len(y_ev_c) > 0:
                y_pred = clf.predict(x_ev_c)
                y_prob = clf.predict_proba(x_ev_c)[:, 1]
                component_evals[comp] = evaluate_classification(y_ev_c.astype(int), y_pred, y_prob)

    # 3. Fleet Isolation Forest
    x_tr_anom = np.array(
        [[float(r[c]) if r.get(c) is not None else np.nan for c in FEATURE_COLUMNS] for r in train_rows],
        dtype=float,
    )
    iso_pipeline = Pipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("scaler", StandardScaler()),
        ("iso", IsolationForest(n_estimators=100, contamination=0.08, random_state=42)),
    ])
    if len(x_tr_anom) >= 6:
        iso_pipeline.fit(x_tr_anom)

    evaluation = {
        "split_sizes": {"train": len(train_rows), "val": len(val_rows), "test": len(test_rows)},
        "rul_regression": rul_eval,
        "component_classification": component_evals,
        "chronological_split_verified": True,
        "evaluation_note": (
            "SYNTHETIC PIPELINE TEST ONLY - NOT REAL-WORLD ACCURACY"
            if is_synthetic
            else "Chronological holdout evaluation on real labelled records"
        ),
    }

    metadata = {
        "model_name": f"{rul_model_name} + RandomForest + IsolationForest",
        "rul_model_name": rul_model_name,
        "model_version": model_version,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "is_synthetic": is_synthetic,
        "training_samples": n_total,
        "labelled_failures": failure_labels,
        "feature_columns": FEATURE_COLUMNS,
        "evaluation": evaluation,
    }

    bundle = {
        "rul_model": rul_pipeline,
        "component_models": component_models,
        "anomaly_model": iso_pipeline,
    }

    saved_meta = save_model_bundle(bundle, metadata, base_dir=base_dir)
    return {
        "ok": True,
        "trained": True,
        "is_synthetic": is_synthetic,
        "production_activated": not is_synthetic,
        "metadata": saved_meta,
    }


def generate_synthetic_pipeline_test_dataset(n_samples: int = 80, seed: int = 42) -> list[dict[str, Any]]:
    """
    Generate synthetic telemetry strictly for unit testing and pipeline verification.
    Never used for production Mode B activation.
    """
    rng = np.random.default_rng(seed)
    base_ts = datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp()
    rows: list[dict[str, Any]] = []
    for i in range(n_samples):
        age = float(rng.uniform(1.0, 60.0))
        batt_h = float(np.clip(100.0 - age * rng.uniform(0.4, 1.1), 30.0, 100.0))
        ssd_w = float(np.clip(age * rng.uniform(0.2, 0.9), 0.0, 95.0))
        health = int(np.clip(100.0 - (100.0 - batt_h) * 0.4 - ssd_w * 0.3, 15, 100))
        rul = float(np.clip(84.0 - age - (100.0 - batt_h) * 0.25 - ssd_w * 0.2, 2.0, 82.0))
        rows.append({
            "recorded_at": datetime.fromtimestamp(base_ts + i * 86400, tz=timezone.utc).isoformat(),
            "battery_health_pct": round(batt_h, 2),
            "battery_cycle_count": int(age * 14),
            "battery_temperature": None,
            "ssd_wear_pct": round(ssd_w, 2),
            "storage_usage_pct": round(float(rng.uniform(25.0, 90.0)), 1),
            "cpu_temperature": round(float(rng.uniform(45.0, 88.0)), 1),
            "gpu_temperature": round(float(rng.uniform(42.0, 85.0)), 1),
            "cpu_utilization": round(float(rng.uniform(5.0, 85.0)), 1),
            "memory_utilization": round(float(rng.uniform(25.0, 85.0)), 1),
            "health_score": health,
            "trust_score": 100,
            "device_age_months": round(age, 2),
            "battery_degradation_rate_per_month": round((100.0 - batt_h) / max(1.0, age), 3),
            "ssd_wear_rate_per_month": round(ssd_w / max(1.0, age), 3),
            "health_score_slope_per_month": -0.6,
            "critical_flag_count": 0.0,
            "warning_flag_count": 1.0 if batt_h < 70 else 0.0,
            "verified_repair_count": 0.0,
            "history_point_count": float(i + 1),
            "rul_months_label": round(rul, 2),
            "battery_failed": int(batt_h < 62.0),
            "ssd_failed": int(ssd_w > 65.0),
            "device_failed": int(health < 45),
        })
    return rows
