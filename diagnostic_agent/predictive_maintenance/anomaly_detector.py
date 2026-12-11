"""
anomaly_detector.py – Telemetry Anomaly Detection (Isolation Forest + Statistical Fallback).

Detects unusual sensor readings or sudden multi-metric shifts relative to a device's
historical pattern. Never equates an unusual reading directly to confirmed hardware failure.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler


ANOMALY_FEATURE_KEYS: list[str] = [
    "battery_health_pct",
    "battery_cycle_count",
    "ssd_wear_pct",
    "storage_usage_pct",
    "cpu_temperature",
    "gpu_temperature",
    "cpu_utilization",
    "memory_utilization",
    "health_score",
]


def detect_telemetry_anomalies(
    history: list[dict[str, Any]],
    current_metrics: dict[str, Any],
) -> dict[str, Any]:
    """
    Run Isolation Forest when >= 6 historical points exist on active columns,
    otherwise fall back to robust statistical IQR/MAD deviation checks.
    """
    rows = list(history or [])
    if len(rows) < 3:
        return {
            "status": "insufficient_data",
            "is_anomalous": False,
            "anomaly_score": None,
            "method": "none",
            "anomalous_signals": [],
            "confirmed_failure": False,
            "summary": "Insufficient historical snapshots (need >= 3) for baseline anomaly detection.",
        }

    # Select only columns that have at least 2 non-null values in history + non-null current
    active_cols: list[str] = []
    for key in ANOMALY_FEATURE_KEYS:
        hist_vals = [r.get(key) for r in rows if r.get(key) is not None]
        if len(hist_vals) >= 2 and current_metrics.get(key) is not None:
            active_cols.append(key)

    if not active_cols:
        return {
            "status": "insufficient_data",
            "is_anomalous": False,
            "anomaly_score": None,
            "method": "none",
            "anomalous_signals": [],
            "confirmed_failure": False,
            "summary": "No overlapping numeric telemetry columns available for anomaly detection.",
        }

    # Statistical per-signal Z/IQR check (interpretable evidence)
    anomalous_signals: list[dict[str, Any]] = []
    for key in active_cols:
        hist_vals = np.array([float(r[key]) for r in rows[:-1] if r.get(key) is not None], dtype=float)
        if len(hist_vals) < 2:
            hist_vals = np.array([float(r[key]) for r in rows if r.get(key) is not None], dtype=float)
        curr_val = float(current_metrics[key])
        med = float(np.median(hist_vals))
        mad = float(np.median(np.abs(hist_vals - med)))
        std = float(np.std(hist_vals))
        scale = max(mad * 1.4826, std, 1e-3)
        z = abs(curr_val - med) / scale

        # Avoid flagging tiny absolute jitter (e.g., 0.5% RAM utilization noise)
        min_abs_delta = {
            "battery_health_pct": 4.0,
            "battery_cycle_count": 40.0,
            "ssd_wear_pct": 3.0,
            "storage_usage_pct": 12.0,
            "cpu_temperature": 12.0,
            "gpu_temperature": 12.0,
            "cpu_utilization": 35.0,
            "memory_utilization": 25.0,
            "health_score": 8.0,
        }.get(key, 5.0)

        if z >= 3.0 and abs(curr_val - med) >= min_abs_delta:
            anomalous_signals.append({
                "signal": key,
                "current": round(curr_val, 2),
                "historical_median": round(med, 2),
                "deviation_sigma": round(z, 2),
            })

    # Isolation Forest when >= 6 observations exist
    if len(rows) >= 6:
        matrix = np.array(
            [[float(r[k]) if r.get(k) is not None else np.nan for k in active_cols] for r in rows],
            dtype=float,
        )
        curr_vec = np.array(
            [[float(current_metrics[k]) if current_metrics.get(k) is not None else np.nan for k in active_cols]],
            dtype=float,
        )
        imputer = SimpleImputer(strategy="median")
        scaler = StandardScaler()
        x_hist = scaler.fit_transform(imputer.fit_transform(matrix))
        x_curr = scaler.transform(imputer.transform(curr_vec))

        # If historical variance across all active columns is zero, skip IsolationForest
        if np.any(np.std(x_hist, axis=0) > 1e-6):
            iso = IsolationForest(
                n_estimators=100,
                contamination=0.1,
                random_state=42,
            )
            iso.fit(x_hist)
            pred = int(iso.predict(x_curr)[0])  # -1 anomaly, 1 normal
            raw_score = float(iso.decision_function(x_curr)[0])
            # Convert decision_function (higher=more normal) to [0, 1] anomaly likelihood
            anom_score = round(float(np.clip(0.5 - raw_score, 0.0, 1.0)), 3)
            is_anom = (pred == -1 and len(anomalous_signals) > 0) or (len(anomalous_signals) >= 2)
            status = "unusual_measurement" if is_anom else "normal"
            summary = (
                f"Unusual telemetry pattern detected in {', '.join(s['signal'] for s in anomalous_signals)}; "
                "inspection recommended (anomalous readings do not confirm hardware failure)."
                if is_anom
                else "Telemetry aligns with historical operating profile (Isolation Forest)."
            )
            return {
                "status": status,
                "is_anomalous": bool(is_anom),
                "anomaly_score": anom_score,
                "method": "isolation_forest",
                "anomalous_signals": anomalous_signals,
                "confirmed_failure": False,
                "summary": summary,
            }

    is_anom_stat = len(anomalous_signals) > 0
    return {
        "status": "unusual_measurement" if is_anom_stat else "normal",
        "is_anomalous": is_anom_stat,
        "anomaly_score": round(min(1.0, max((s["deviation_sigma"] / 6.0 for s in anomalous_signals), default=0.0)), 3),
        "method": "statistical_mad",
        "anomalous_signals": anomalous_signals,
        "confirmed_failure": False,
        "summary": (
            f"Statistical deviation observed in {', '.join(s['signal'] for s in anomalous_signals)}; "
            "recommend verification scan rather than assuming failure."
            if is_anom_stat
            else "Measurements fall within expected statistical bounds."
        ),
    }
