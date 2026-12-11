"""
component_predictor.py – Component-Level Predictive Maintenance Engine.

Supports:
  - Battery (capacity, cycles, health %, degradation rate, temperature if available)
  - SSD/Storage (SMART health, wear %, read errors, storage usage, temperature)
  - CPU Thermal Condition (temperature if available, utilization, thermal anomaly; never claims exact failure date from temp alone)
  - GPU Thermal Condition (temperature if available, driver/status, thermal anomaly; never claims exact failure date from temp alone)
  - RAM (uses error telemetry only when available; explicitly marks monitoring-only when unavailable)
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import numpy as np

from .feature_engineering import FEATURE_COLUMNS, vectorize_features


def _risk_from_prob(prob: float | None) -> str:
    if prob is None:
        return "unavailable"
    if prob >= 0.70:
        return "critical"
    if prob >= 0.45:
        return "high"
    if prob >= 0.22:
        return "moderate"
    return "low"


def _monitoring_interval(risk_level: str) -> str:
    return {
        "critical": "Every 7 days (immediate inspection advised)",
        "high": "Every 14 days",
        "moderate": "Every 30 days",
        "low": "Every 60–90 days",
    }.get(risk_level, "Every 30–60 days (monitoring)")


class BaseComponentPredictor(ABC):
    """Modular component-level predictor interface."""

    @abstractmethod
    def predict_all(
        self,
        snapshot: dict[str, Any],
        feature_bundle: dict[str, Any],
        degradation: dict[str, Any],
    ) -> list[dict[str, Any]]:
        raise NotImplementedError


class HeuristicComponentPredictor(BaseComponentPredictor):
    """Mode A transparent component-level evaluator."""

    model_name = "ProductDNA Component Rule & Trend Estimator"
    model_version = "2.0.0-mode-a"

    def predict_all(
        self,
        snapshot: dict[str, Any],
        feature_bundle: dict[str, Any],
        degradation: dict[str, Any],
    ) -> list[dict[str, Any]]:
        return [
            self._predict_battery(snapshot, feature_bundle, degradation),
            self._predict_ssd(snapshot, feature_bundle, degradation),
            self._predict_cpu(snapshot, feature_bundle, degradation),
            self._predict_gpu(snapshot, feature_bundle, degradation),
            self._predict_ram(snapshot, feature_bundle),
        ]

    def _predict_battery(
        self,
        snapshot: dict[str, Any],
        feature_bundle: dict[str, Any],
        degradation: dict[str, Any],
    ) -> dict[str, Any]:
        batt = snapshot.get("battery") or {}
        metrics = feature_bundle["metrics"]
        rates = degradation.get("rates") or {}
        deg_rate = rates.get("battery_degradation_rate_per_month")
        step_anom = (degradation.get("step_anomalies") or {}).get("battery")

        unavailable: list[str] = []
        if metrics["battery_temperature"] is None:
            unavailable.append("battery_temperature")
        if metrics["battery_cycle_count"] is None:
            unavailable.append("battery_cycle_count")

        if batt.get("available") is False:
            return {
                "component_type": "battery",
                "available": False,
                "status": "Not Present (AC System)",
                "current_health": None,
                "measurements": {"available": False},
                "historical_degradation": "Not applicable (no internal battery detected).",
                "degradation_rate": None,
                "failure_probability": None,
                "risk_level": "unavailable",
                "confidence": None,
                "predicted_future_condition": "Not applicable",
                "horizons": [],
                "recommended_monitoring_interval": "N/A",
                "recommended_action": "No battery maintenance required.",
                "unavailable_signals": ["battery"],
                "model_name": self.model_name,
                "model_version": self.model_version,
                "model_source": "rule_based_estimation",
            }

        health = metrics["battery_health_pct"]
        cycles = metrics["battery_cycle_count"]
        if health is None:
            unavailable.append("battery_health_pct")
            return {
                "component_type": "battery",
                "available": False,
                "status": "Telemetry Unavailable",
                "current_health": None,
                "measurements": {
                    "design_capacity_mwh": batt.get("design_capacity_mwh"),
                    "full_charge_capacity_mwh": batt.get("full_charge_capacity_mwh"),
                    "cycle_count": cycles,
                    "temperature_c": metrics["battery_temperature"],
                },
                "historical_degradation": degradation.get("classification", "Insufficient historical data"),
                "degradation_rate": deg_rate,
                "failure_probability": None,
                "risk_level": "unavailable",
                "confidence": 0.2,
                "predicted_future_condition": "Battery capacity telemetry unavailable from OS/ACPI.",
                "horizons": [],
                "recommended_monitoring_interval": "Every 30 days",
                "recommended_action": "Run battery report / diagnostic scan with OEM power driver active.",
                "unavailable_signals": unavailable,
                "model_name": self.model_name,
                "model_version": self.model_version,
                "model_source": "insufficient_data_estimation",
            }

        prob = 0.05
        if health < 55:
            prob += 0.65
        elif health < 70:
            prob += 0.42
        elif health < 82:
            prob += 0.20
        if cycles is not None:
            if cycles > 800:
                prob += 0.20
            elif cycles > 500:
                prob += 0.10
        if deg_rate is not None and deg_rate > 2.0:
            prob += min(0.25, (deg_rate - 1.5) * 0.08)
        if step_anom:
            prob += 0.15

        prob = round(float(np.clip(prob, 0.02, 0.96)), 3)
        risk = _risk_from_prob(prob)
        drift = -(deg_rate if deg_rate is not None else 0.75)

        horizons = [
            {"horizon_days": 90, "predicted_health": round(float(np.clip(health + drift * 3, 5.0, 100.0)), 1)},
            {"horizon_days": 180, "predicted_health": round(float(np.clip(health + drift * 6, 5.0, 100.0)), 1)},
            {"horizon_days": 365, "predicted_health": round(float(np.clip(health + drift * 12, 5.0, 100.0)), 1)},
        ]

        if risk in ("critical", "high"):
            action = "Schedule battery inspection or replacement; avoid deep discharge and high heat."
            future_cond = f"Projected to drop near {horizons[1]['predicted_health']}% within 6 months."
        elif step_anom:
            action = "Unusual capacity drop detected; inspect battery cell wear and charging behavior."
            future_cond = f"Accelerated wear observed; 6-month projection ~{horizons[1]['predicted_health']}%."
        else:
            action = "Keep charge thresholds balanced (20–80% when stationary) and continue periodic scans."
            future_cond = f"Expected to remain around {horizons[1]['predicted_health']}% over the next 6 months."

        return {
            "component_type": "battery",
            "available": True,
            "status": "Healthy" if risk == "low" else ("Degraded" if risk in ("high", "critical") else "Monitor"),
            "current_health": round(float(health), 1),
            "measurements": {
                "health_pct": round(float(health), 1),
                "design_capacity_mwh": batt.get("design_capacity_mwh"),
                "full_charge_capacity_mwh": batt.get("full_charge_capacity_mwh"),
                "cycle_count": cycles,
                "temperature_c": metrics["battery_temperature"],
                "charge_percent": batt.get("percent"),
            },
            "historical_degradation": (
                f"Losing ~{deg_rate:.2f}%/month" if deg_rate is not None else degradation.get("classification", "Insufficient historical data")
            ),
            "degradation_rate": deg_rate,
            "failure_probability": prob,
            "risk_level": risk,
            "confidence": 0.72 if deg_rate is not None else 0.55,
            "predicted_future_condition": future_cond,
            "horizons": horizons,
            "recommended_monitoring_interval": _monitoring_interval(risk),
            "recommended_action": action,
            "unavailable_signals": unavailable,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "model_source": "rule_based_estimation",
        }

    def _predict_ssd(
        self,
        snapshot: dict[str, Any],
        feature_bundle: dict[str, Any],
        degradation: dict[str, Any],
    ) -> dict[str, Any]:
        metrics = feature_bundle["metrics"]
        extra = metrics.get("additional_metrics") or {}
        rates = degradation.get("rates") or {}
        wear_rate = rates.get("ssd_wear_rate_per_month")
        step_anom = (degradation.get("step_anomalies") or {}).get("ssd")

        disks = snapshot.get("disks") or []
        smart_drives = disks[0].get("smart_drives", []) if disks and isinstance(disks[0], dict) else []

        wear = metrics["ssd_wear_pct"]
        smart_status = metrics["ssd_health_status"]
        fill_pct = metrics["storage_usage_pct"]
        ssd_temp = extra.get("ssd_temperature_c")
        read_errors = extra.get("ssd_read_errors")
        poh = extra.get("ssd_power_on_hours")

        unavailable: list[str] = []
        if wear is None:
            unavailable.append("ssd_wear_pct")
        if ssd_temp is None:
            unavailable.append("ssd_temperature")
        if read_errors is None:
            unavailable.append("ssd_read_errors")

        if not smart_drives and fill_pct is None:
            return {
                "component_type": "ssd",
                "available": False,
                "status": "Telemetry Unavailable",
                "current_health": None,
                "measurements": {},
                "historical_degradation": "Insufficient SMART data",
                "degradation_rate": None,
                "failure_probability": None,
                "risk_level": "unavailable",
                "confidence": 0.2,
                "predicted_future_condition": "SMART & partition telemetry unavailable.",
                "horizons": [],
                "recommended_monitoring_interval": "Every 30 days",
                "recommended_action": "Verify NVMe/SATA SMART driver exposure.",
                "unavailable_signals": unavailable,
                "model_name": self.model_name,
                "model_version": self.model_version,
                "model_source": "insufficient_data_estimation",
            }

        # Derive SSD health % from wear_pct when available, otherwise from SMART health status
        current_health = round(max(0.0, 100.0 - float(wear)), 1) if wear is not None else (
            40.0 if (smart_status and smart_status.lower() not in ("healthy", "ok", "unknown")) else None
        )

        prob = 0.04
        if smart_status and smart_status.lower() not in ("healthy", "ok", "unknown"):
            prob += 0.70
        if wear is not None:
            if wear >= 80:
                prob += 0.55
            elif wear >= 60:
                prob += 0.30
            elif wear >= 35:
                prob += 0.12
        if read_errors is not None and read_errors > 0:
            prob += min(0.35, 0.15 + read_errors * 0.02)
        if fill_pct is not None and fill_pct > 90:
            prob += 0.08
        if wear_rate is not None and wear_rate > 2.5:
            prob += 0.15
        if step_anom:
            prob += 0.15

        prob = round(float(np.clip(prob, 0.02, 0.97)), 3)
        risk = _risk_from_prob(prob)

        drift = -(wear_rate if wear_rate is not None else 0.4)
        horizons: list[dict[str, Any]] = []
        if current_health is not None:
            horizons = [
                {"horizon_days": 90, "predicted_health": round(float(np.clip(current_health + drift * 3, 5.0, 100.0)), 1)},
                {"horizon_days": 180, "predicted_health": round(float(np.clip(current_health + drift * 6, 5.0, 100.0)), 1)},
                {"horizon_days": 365, "predicted_health": round(float(np.clip(current_health + drift * 12, 5.0, 100.0)), 1)},
            ]

        if risk in ("critical", "high"):
            action = "Back up critical data immediately and inspect SSD SMART attributes for replacement."
        elif fill_pct is not None and fill_pct > 85:
            action = "Free disk space below 80% to reduce NAND write amplification."
        else:
            action = "Storage SMART condition is stable; maintain regular backups."

        return {
            "component_type": "ssd",
            "available": True,
            "status": smart_status or ("Monitored" if current_health is None else ("Healthy" if risk == "low" else "Monitor")),
            "current_health": current_health,
            "measurements": {
                "smart_health_status": smart_status,
                "wear_pct": wear,
                "storage_usage_pct": fill_pct,
                "temperature_c": ssd_temp,
                "power_on_hours": poh,
                "read_errors": read_errors,
            },
            "historical_degradation": (
                f"Wear +{wear_rate:.2f}%/month" if wear_rate is not None else "Insufficient historical wear points"
            ),
            "degradation_rate": wear_rate,
            "failure_probability": prob,
            "risk_level": risk,
            "confidence": 0.70 if wear is not None else 0.45,
            "predicted_future_condition": (
                f"Estimated remaining SSD endurance ~{horizons[1]['predicted_health']}% in 6 months."
                if horizons
                else "Wear counter not exposed by drive controller; SMART status monitored."
            ),
            "horizons": horizons,
            "recommended_monitoring_interval": _monitoring_interval(risk),
            "recommended_action": action,
            "unavailable_signals": unavailable,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "model_source": "rule_based_estimation",
        }

    def _predict_thermal_processor(
        self,
        component_type: str,
        temp_c: float | None,
        util_pct: float | None,
        thermal_pattern: dict[str, Any],
        extra_measurements: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Shared thermal condition predictor for CPU & GPU.
        Never claims exact hardware failure dates from temperature readings alone.
        """
        unavailable: list[str] = []
        if temp_c is None:
            unavailable.append(f"{component_type}_temperature")
        if component_type == "gpu":
            unavailable.append("gpu_utilization")

        if temp_c is None:
            return {
                "component_type": component_type,
                "available": False,
                "status": "Thermal Sensor Unavailable",
                "current_health": None,
                "measurements": extra_measurements,
                "historical_degradation": "Temperature sensor not exposed by OS/firmware.",
                "degradation_rate": None,
                "failure_probability": None,
                "risk_level": "unavailable",
                "confidence": 0.25,
                "predicted_future_condition": (
                    f"{component_type.upper()} thermal sensor unavailable; cannot assess overheating risk without temperature telemetry."
                ),
                "horizons": [],
                "recommended_monitoring_interval": "Every 30 days",
                "recommended_action": f"Monitor {component_type.upper()} performance; run OEM thermal diagnostics if fan noise rises.",
                "unavailable_signals": unavailable,
                "model_name": self.model_name,
                "model_version": self.model_version,
                "model_source": "insufficient_data_estimation",
            }

        delta_c = thermal_pattern.get("delta_c")
        is_anom = bool(thermal_pattern.get("anomaly"))

        # Thermal overheating risk (cooling maintenance indicator, NOT an exact failure date)
        prob = 0.05
        if temp_c >= 92:
            prob += 0.65
        elif temp_c >= 84:
            prob += 0.35
        elif temp_c >= 75:
            prob += 0.15
        if is_anom:
            prob += 0.20
        if util_pct is not None and util_pct < 35 and temp_c >= 75:
            prob += 0.15  # High idle/low-load temp points to clogged cooling or dried paste

        prob = round(float(np.clip(prob, 0.03, 0.90)), 3)
        risk = _risk_from_prob(prob)
        thermal_health = round(float(np.clip(100.0 - max(0.0, temp_c - 50.0) * 1.4, 20.0, 100.0)), 1)

        if risk in ("critical", "high"):
            action = (
                f"{component_type.upper()} running hot ({temp_c:.1f}°C). "
                "Clean cooling fans/vents and inspect thermal paste; note that temperature alone does not predict a failure date."
            )
            future_cond = "Elevated overheating / thermal throttling risk if cooling maintenance is deferred."
        else:
            action = f"{component_type.upper()} operating within normal thermal envelope."
            future_cond = "Low thermal throttling risk under observed workload."

        return {
            "component_type": component_type,
            "available": True,
            "status": "Thermal Alert" if risk in ("high", "critical") else "Normal Thermal",
            "current_health": thermal_health,
            "measurements": extra_measurements,
            "historical_degradation": (
                f"Thermal delta {delta_c:+.1f}°C vs historical baseline"
                if delta_c is not None
                else "Establishing thermal baseline"
            ),
            "degradation_rate": delta_c,
            "failure_probability": prob,
            "risk_level": risk,
            "confidence": 0.60,
            "predicted_future_condition": future_cond,
            "horizons": [],
            "recommended_monitoring_interval": _monitoring_interval(risk),
            "recommended_action": action,
            "unavailable_signals": unavailable,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "model_source": "rule_based_estimation",
        }

    def _predict_cpu(
        self,
        snapshot: dict[str, Any],
        feature_bundle: dict[str, Any],
        degradation: dict[str, Any],
    ) -> dict[str, Any]:
        cpu = snapshot.get("cpu") or {}
        metrics = feature_bundle["metrics"]
        thermal_pattern = (degradation.get("thermal_patterns") or {}).get("cpu") or {}
        return self._predict_thermal_processor(
            component_type="cpu",
            temp_c=metrics["cpu_temperature"],
            util_pct=metrics["cpu_utilization"],
            thermal_pattern=thermal_pattern,
            extra_measurements={
                "model": cpu.get("model"),
                "temperature_c": metrics["cpu_temperature"],
                "utilization_pct": metrics["cpu_utilization"],
                "current_freq_mhz": cpu.get("current_freq_mhz"),
                "max_freq_mhz": cpu.get("max_freq_mhz"),
            },
        )

    def _predict_gpu(
        self,
        snapshot: dict[str, Any],
        feature_bundle: dict[str, Any],
        degradation: dict[str, Any],
    ) -> dict[str, Any]:
        gpus = snapshot.get("gpus") or ([snapshot["gpu"]] if snapshot.get("gpu") else [])
        primary = next((g for g in gpus if isinstance(g, dict) and g.get("type") == "discrete"), None) or (
            gpus[0] if gpus and isinstance(gpus[0], dict) else {}
        )
        metrics = feature_bundle["metrics"]
        thermal_pattern = (degradation.get("thermal_patterns") or {}).get("gpu") or {}
        return self._predict_thermal_processor(
            component_type="gpu",
            temp_c=metrics["gpu_temperature"],
            util_pct=None,
            thermal_pattern=thermal_pattern,
            extra_measurements={
                "name": primary.get("name"),
                "type": primary.get("type"),
                "vram_gb": primary.get("vram_gb"),
                "temperature_c": metrics["gpu_temperature"],
                "status": primary.get("status"),
            },
        )

    def _predict_ram(
        self,
        snapshot: dict[str, Any],
        feature_bundle: dict[str, Any],
    ) -> dict[str, Any]:
        metrics = feature_bundle["metrics"]
        extra = metrics.get("additional_metrics") or {}
        ram_entries = snapshot.get("ram") or []
        ram_sum = ram_entries[0].get("summary", {}) if ram_entries and isinstance(ram_entries[0], dict) else {}

        has_ecc = bool(extra.get("ram_error_telemetry_available"))
        err_count = extra.get("ram_error_count")

        if not has_ecc:
            return {
                "component_type": "ram",
                "available": False,
                "status": "Monitoring Only (No ECC/Error Telemetry)",
                "current_health": None,
                "measurements": {
                    "installed_gb": extra.get("ram_installed_gb"),
                    "memory_utilization_pct": metrics["memory_utilization"],
                    "slots_used": ram_sum.get("slots_used"),
                    "slots_total": ram_sum.get("slots_total"),
                },
                "historical_degradation": "Memory hardware error counters are not exposed on standard consumer SMBIOS/OS telemetry.",
                "degradation_rate": None,
                "failure_probability": None,
                "risk_level": "unavailable",
                "confidence": None,
                "predicted_future_condition": "Health percentage unavailable without ECC/WHEA hardware error counters.",
                "horizons": [],
                "recommended_monitoring_interval": "Every 60 days",
                "recommended_action": "Run Windows Memory Diagnostic if unexplained crashes occur.",
                "unavailable_signals": ["ram_ecc_errors", "ram_hardware_health"],
                "model_name": self.model_name,
                "model_version": self.model_version,
                "model_source": "insufficient_data_estimation",
            }

        prob = 0.03 if (err_count or 0) == 0 else round(float(np.clip(0.35 + (err_count or 0) * 0.1, 0.05, 0.95)), 3)
        risk = _risk_from_prob(prob)
        return {
            "component_type": "ram",
            "available": True,
            "status": "Healthy" if (err_count or 0) == 0 else "Memory Errors Detected",
            "current_health": 100.0 if (err_count or 0) == 0 else max(20.0, 100.0 - float(err_count or 0) * 10.0),
            "measurements": {
                "installed_gb": extra.get("ram_installed_gb"),
                "memory_utilization_pct": metrics["memory_utilization"],
                "error_count": err_count,
            },
            "historical_degradation": "Tracked via hardware memory error telemetry.",
            "degradation_rate": None,
            "failure_probability": prob,
            "risk_level": risk,
            "confidence": 0.78,
            "predicted_future_condition": "Low memory failure risk." if risk == "low" else "Elevated memory fault risk detected.",
            "horizons": [],
            "recommended_monitoring_interval": _monitoring_interval(risk),
            "recommended_action": "No action needed." if risk == "low" else "Test or replace affected DIMM module.",
            "unavailable_signals": [],
            "model_name": self.model_name,
            "model_version": self.model_version,
            "model_source": "rule_based_estimation",
        }


class MLComponentPredictor(BaseComponentPredictor):
    """
    Mode B RandomForest component failure-risk predictor.
    Enriches HeuristicComponentPredictor outputs with trained RandomForest probabilities
    for components that have verified failure-risk classifiers in the bundle.
    """

    def __init__(self, component_models: dict[str, Any], metadata: dict[str, Any]):
        self.component_models = component_models
        self.metadata = metadata
        self.model_version = metadata.get("model_version", "1.0.0")
        self._fallback = HeuristicComponentPredictor()

    def predict_all(
        self,
        snapshot: dict[str, Any],
        feature_bundle: dict[str, Any],
        degradation: dict[str, Any],
    ) -> list[dict[str, Any]]:
        results = self._fallback.predict_all(snapshot, feature_bundle, degradation)
        cols = self.metadata.get("feature_columns") or FEATURE_COLUMNS
        x = vectorize_features(feature_bundle["features"], cols)

        for comp_out in results:
            ctype = comp_out["component_type"]
            if not comp_out.get("available"):
                continue
            clf = self.component_models.get(ctype)
            if clf is None:
                continue
            try:
                proba = clf.predict_proba(x)[0]
                fail_prob = float(proba[1]) if len(proba) > 1 else float(proba[0])
                fail_prob = round(float(np.clip(fail_prob, 0.01, 0.99)), 3)
                comp_out["failure_probability"] = fail_prob
                comp_out["risk_level"] = _risk_from_prob(fail_prob)
                comp_out["recommended_monitoring_interval"] = _monitoring_interval(comp_out["risk_level"])
                comp_out["model_name"] = f"RandomForest-{ctype.upper()}"
                comp_out["model_version"] = self.model_version
                comp_out["model_source"] = "ml_prediction"
            except Exception:
                pass

        return results
