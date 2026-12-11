"""
rul_predictor.py – Overall Device Remaining Useful Life (RUL) & Future Health Forecasting.

Extends `rul.py` without removing it. Implements modular `BaseRULPredictor`:
  - `HeuristicRULPredictor` (Mode A): Repairability-aware weighted model + damped
    time-series health projection (avoids naive multiplicative penalties).
  - `MLRULPredictor` (Mode B): XGBoost Regressor (or HistGradientBoosting fallback)
    activated only when verified non-synthetic training data passes the readiness gate.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import numpy as np

from config import DEVICE_LIFESPAN_MONTHS
from rul import estimate_health_score, estimate_rul as legacy_estimate_rul
from .feature_engineering import FEATURE_COLUMNS, vectorize_features


def _risk_category_from_rul(rul_months: float | None, health_score: int) -> str:
    if health_score < 45 or (rul_months is not None and rul_months < 6):
        return "critical"
    if health_score < 65 or (rul_months is not None and rul_months < 15):
        return "high"
    if health_score < 82 or (rul_months is not None and rul_months < 30):
        return "moderate"
    return "low"


def _project_future_health(
    current_health: float,
    health_slope_per_month: float | None,
    batt_loss_per_month: float | None,
    ssd_wear_rate: float | None,
) -> dict[str, dict[str, Any]]:
    """
    Forecast expected device health at 3, 6, and 12 months with damped uncertainty bounds.
    """
    # Derive monthly health drift from measured slope if available; otherwise conservative baseline drift
    if health_slope_per_month is not None:
        # Dampen extreme short-term slopes to prevent wild linear extrapolation
        drift = float(np.clip(health_slope_per_month, -3.5, 0.2))
        basis = "historical_trend"
    else:
        estimated_drift = -0.35
        if batt_loss_per_month is not None:
            estimated_drift -= min(1.5, max(0.0, batt_loss_per_month) * 0.35)
        if ssd_wear_rate is not None:
            estimated_drift -= min(0.8, max(0.0, ssd_wear_rate) * 0.2)
        drift = estimated_drift
        basis = "baseline_wear_curve"

    projections: dict[str, dict[str, Any]] = {}
    for label, months in (("3m", 3), ("6m", 6), ("12m", 12)):
        projected = float(np.clip(current_health + drift * months, 5.0, 100.0))
        spread = round(2.5 + months * (0.6 if basis == "historical_trend" else 1.1), 1)
        projections[label] = {
            "months": months,
            "predicted_health": round(projected, 1),
            "lower_bound": round(max(5.0, projected - spread), 1),
            "upper_bound": round(min(100.0, projected + spread), 1),
            "basis": basis,
        }
    return projections


class BaseRULPredictor(ABC):
    """Modular predictor interface for overall device RUL and future health."""

    @abstractmethod
    def predict(
        self,
        snapshot: dict[str, Any],
        flags: list[dict[str, Any]],
        feature_bundle: dict[str, Any],
        degradation: dict[str, Any],
        baseline_created_at: str | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError


class HeuristicRULPredictor(BaseRULPredictor):
    """
    Mode A transparent RUL estimator.
    Accounts for modular repairability (battery/SSD are replaceable consumables,
    so worn consumables penalize chassis RUL proportionally rather than assuming
    total device failure equals minimum component life).
    """

    model_name = "ProductDNA Repairability-Aware Heuristic RUL"
    model_version = "2.0.0-mode-a"

    def predict(
        self,
        snapshot: dict[str, Any],
        flags: list[dict[str, Any]],
        feature_bundle: dict[str, Any],
        degradation: dict[str, Any],
        baseline_created_at: str | None = None,
    ) -> dict[str, Any]:
        features = feature_bundle["features"]
        signals = feature_bundle["available_signals"]

        health_score = int(
            features.get("health_score")
            if features.get("health_score") is not None
            else estimate_health_score(snapshot, flags)
        )
        legacy_rul, legacy_factors = legacy_estimate_rul(snapshot, flags, baseline_created_at)

        age_months = features.get("device_age_months")
        remaining_chassis = (
            max(3.0, DEVICE_LIFESPAN_MONTHS - float(age_months))
            if age_months is not None
            else float(DEVICE_LIFESPAN_MONTHS) * 0.75
        )

        # Repairable vs structural impact (additive weighted adjustment, not raw multiplication)
        repairable_penalty_months = 0.0
        batt_health = features.get("battery_health_pct")
        if batt_health is not None and batt_health < 85.0:
            # Battery is replaceable -> impacts convenience/value, partial RUL drag unless severely degraded
            repairable_penalty_months += (85.0 - float(batt_health)) * 0.25

        ssd_wear = features.get("ssd_wear_pct")
        if ssd_wear is not None and ssd_wear > 20.0:
            repairable_penalty_months += (float(ssd_wear) - 20.0) * 0.2

        # Structural & thermal stress penalties
        structural_penalty_months = 0.0
        crit_count = int(features.get("critical_flag_count") or 0)
        warn_count = int(features.get("warning_flag_count") or 0)
        structural_penalty_months += crit_count * 6.0 + warn_count * 2.0

        deg_class = degradation.get("classification", "Insufficient historical data")
        if deg_class == "Abnormal degradation":
            structural_penalty_months += 8.0
        elif deg_class == "Accelerated degradation":
            structural_penalty_months += 4.0

        has_any_signal = any([
            signals.get("battery"),
            signals.get("ssd_wear"),
            signals.get("ssd_health"),
            signals.get("device_age"),
            signals.get("cpu_temperature"),
            signals.get("gpu_temperature"),
        ])

        if not has_any_signal:
            est_rul = None
            model_source = "insufficient_data_estimation"
            uncertainty_radius = None
            confidence_label = "low"
            overall_failure_risk = 0.20
        else:
            raw_rul = max(2.0, remaining_chassis - min(18.0, repairable_penalty_months) - structural_penalty_months)
            # Blend smoothly with legacy RUL if available so continuity is preserved
            if legacy_rul is not None:
                est_rul = round(0.65 * raw_rul + 0.35 * float(legacy_rul), 1)
            else:
                est_rul = round(raw_rul, 1)

            history_pts = int(features.get("history_point_count") or 0)
            if history_pts >= 6 and signals.get("battery"):
                uncertainty_radius = 6.0
                confidence_label = "medium"
            elif history_pts >= 2:
                uncertainty_radius = 9.0
                confidence_label = "low-medium"
            else:
                uncertainty_radius = 12.0
                confidence_label = "low"

            model_source = "rule_based_estimation"
            overall_failure_risk = round(
                float(np.clip(1.0 - (health_score / 100.0) * 0.75 - (min(est_rul, 60.0) / 60.0) * 0.25, 0.03, 0.95)),
                3,
            )

        rates = degradation.get("rates") or {}
        future_health = _project_future_health(
            current_health=float(health_score),
            health_slope_per_month=rates.get("health_score_slope_per_month"),
            batt_loss_per_month=rates.get("battery_degradation_rate_per_month"),
            ssd_wear_rate=rates.get("ssd_wear_rate_per_month"),
        )
        risk_cat = _risk_category_from_rul(est_rul, health_score)

        return {
            "overall_device_health": health_score,
            "estimated_rul_months": est_rul,
            "legacy_rul_months": legacy_rul,
            "expected_health_3m": future_health["3m"]["predicted_health"],
            "expected_health_6m": future_health["6m"]["predicted_health"],
            "expected_health_12m": future_health["12m"]["predicted_health"],
            "future_health_projections": future_health,
            "overall_failure_risk": overall_failure_risk,
            "risk_category": risk_cat,
            "uncertainty": {
                "radius_months": uncertainty_radius,
                "lower_months": round(max(1.0, est_rul - uncertainty_radius), 1) if est_rul is not None and uncertainty_radius is not None else None,
                "upper_months": round(est_rul + uncertainty_radius, 1) if est_rul is not None and uncertainty_radius is not None else None,
                "confidence_label": confidence_label,
            },
            "repairability_adjusted": True,
            "repairability_note": (
                "Battery and storage wear are modeled as replaceable components; "
                "total laptop lifespan is not assumed equal to the shortest component lifespan."
            ),
            "model_source": model_source,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "factors": legacy_factors,
            "limitations": [
                "Mode A active: heuristic & statistical estimation used until sufficient real labelled failure data is collected.",
                "Predictions are estimates with uncertainty intervals, not guaranteed failure dates.",
            ],
        }


class MLRULPredictor(BaseRULPredictor):
    """
    Mode B trained RUL regressor (XGBoost Regressor / HistGradientBoosting fallback).
    Only instantiated when `model_registry.check_model_readiness()` returns `ml_ready=True`.
    """

    def __init__(self, model_pipeline: Any, metadata: dict[str, Any]):
        self.model_pipeline = model_pipeline
        self.metadata = metadata
        self.model_name = metadata.get("rul_model_name", "XGBRegressor-RUL")
        self.model_version = metadata.get("model_version", "1.0.0")
        self._fallback = HeuristicRULPredictor()

    def predict(
        self,
        snapshot: dict[str, Any],
        flags: list[dict[str, Any]],
        feature_bundle: dict[str, Any],
        degradation: dict[str, Any],
        baseline_created_at: str | None = None,
    ) -> dict[str, Any]:
        base_out = self._fallback.predict(snapshot, flags, feature_bundle, degradation, baseline_created_at)
        try:
            cols = self.metadata.get("feature_columns") or FEATURE_COLUMNS
            x = vectorize_features(feature_bundle["features"], cols)
            pred_rul = float(np.clip(self.model_pipeline.predict(x)[0], 1.0, float(DEVICE_LIFESPAN_MONTHS)))

            reg_eval = (self.metadata.get("evaluation") or {}).get("rul_regression") or {}
            rmse = reg_eval.get("rmse_months")
            radius = round(float(rmse) * 1.25, 1) if rmse is not None else 6.0

            base_out["estimated_rul_months"] = round(pred_rul, 1)
            base_out["model_source"] = "ml_prediction"
            base_out["model_name"] = self.model_name
            base_out["model_version"] = self.model_version
            base_out["uncertainty"] = {
                "radius_months": radius,
                "lower_months": round(max(1.0, pred_rul - radius), 1),
                "upper_months": round(pred_rul + radius, 1),
                "confidence_label": "medium-high" if len(feature_bundle["features"]) else "medium",
            }
            base_out["risk_category"] = _risk_category_from_rul(pred_rul, base_out["overall_device_health"])
            base_out["limitations"] = [
                "ML prediction trained on verified historical data; treat as probabilistic estimate rather than a guaranteed date.",
            ]
            return base_out
        except Exception as e:
            base_out["limitations"].append(f"ML RUL inference fallback triggered: {e}")
            return base_out
