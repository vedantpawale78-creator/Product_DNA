"""
model_evaluation.py – Chronological splitting & leak-free model evaluation.

Strictly avoids random shuffling of time-series health records so future
measurements never leak into training folds. Evaluates regression (RUL) and
classification (component failure risk) separately.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    r2_score,
    recall_score,
    roc_auc_score,
)


def chronological_split(
    records: list[dict[str, Any]],
    timestamp_key: str = "recorded_at",
    train_frac: float = 0.70,
    val_frac: float = 0.15,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Sort records strictly chronologically and partition into (train, val, test).
    Prevents temporal data leakage.
    """
    ordered = sorted(records, key=lambda r: str(r.get(timestamp_key) or r.get("created_at") or ""))
    n = len(ordered)
    if n < 3:
        return ordered, [], []
    n_train = max(1, int(n * train_frac))
    n_val = max(1, int(n * val_frac))
    if n_train + n_val >= n:
        n_val = max(1, (n - n_train) // 2)
    train = ordered[:n_train]
    val = ordered[n_train : n_train + n_val]
    test = ordered[n_train + n_val :]
    return train, val, test


def evaluate_regression(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float | None]:
    """Compute regression metrics (MAE, RMSE, R2) for RUL prediction."""
    if len(y_true) == 0:
        return {"mae_months": None, "rmse_months": None, "r2": None, "sample_count": 0}
    mae = float(mean_absolute_error(y_true, y_pred))
    rmse = float(np.sqrt(mean_squared_error(y_true, y_pred)))
    r2 = float(r2_score(y_true, y_pred)) if len(y_true) >= 2 and np.std(y_true) > 1e-9 else None
    return {
        "mae_months": round(mae, 3),
        "rmse_months": round(rmse, 3),
        "r2": round(r2, 4) if r2 is not None else None,
        "sample_count": int(len(y_true)),
    }


def evaluate_classification(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    y_prob: np.ndarray | None = None,
) -> dict[str, float | None]:
    """Compute binary classification metrics for component failure risk."""
    if len(y_true) == 0:
        return {"accuracy": None, "precision": None, "recall": None, "f1": None, "roc_auc": None, "sample_count": 0}
    acc = float(accuracy_score(y_true, y_pred))
    prec = float(precision_score(y_true, y_pred, zero_division=0))
    rec = float(recall_score(y_true, y_pred, zero_division=0))
    f1 = float(f1_score(y_true, y_pred, zero_division=0))
    auc = None
    if y_prob is not None and len(np.unique(y_true)) >= 2:
        try:
            auc = round(float(roc_auc_score(y_true, y_prob)), 4)
        except Exception:
            auc = None
    return {
        "accuracy": round(acc, 4),
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
        "roc_auc": auc,
        "sample_count": int(len(y_true)),
    }
