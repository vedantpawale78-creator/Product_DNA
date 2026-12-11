"""
jev_state_builder.py – Structured Device State Builder for Jev Decision Engine.
"""

from __future__ import annotations

from typing import Any


def build_jev_state(
    device: dict[str, Any],
    trust_score: int,
    health_score: int,
    verification_status: str,
    flags: list[dict[str, Any]],
    pm_result: dict[str, Any],
    lifecycle_events: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Assemble a clean, factual state object from verified Layer 1 & Layer 2 outputs.
    """
    rul = pm_result.get("rul_prediction") or {}
    deg = pm_result.get("degradation_fingerprint") or {}
    anom = pm_result.get("anomaly_detection") or {}
    comps = pm_result.get("component_predictions") or []
    metrics = pm_result.get("current_metrics") or {}
    rates = deg.get("rates") or {}
    thermals = deg.get("thermal_patterns") or {}

    comp_map = {c.get("component_type"): c for c in comps}
    batt = comp_map.get("battery") or {}
    ssd = comp_map.get("ssd") or {}
    cpu = comp_map.get("cpu") or {}
    gpu = comp_map.get("gpu") or {}
    ram = comp_map.get("ram") or {}

    lc = lifecycle_events or []
    recent_maintenance = [
        {
            "event_type": e.get("event_type"),
            "component": e.get("component"),
            "verification_status": e.get("verification_status"),
            "created_at": e.get("created_at"),
        }
        for e in lc[:8]
        if e.get("event_type") in ("repair", "hardware_upgrade", "component_replacement", "refurbishment")
    ]

    return {
        "device_id": device.get("device_id"),
        "model": f"{device.get('brand') or ''} {device.get('model_name') or device.get('nickname') or ''}".strip(),
        "device_health_score": health_score,
        "trust_score": trust_score,
        "verification_status": verification_status,
        "overall_rul_months": rul.get("estimated_rul_months"),
        "rul_risk_category": rul.get("risk_category"),
        "rul_model_source": rul.get("model_source"),
        "degradation_classification": deg.get("classification"),
        "degradation_reasons": deg.get("reasons") or [],
        "anomaly_status": anom.get("status"),
        "anomaly_is_unusual": bool(anom.get("is_anomalous")),
        "battery": {
            "available": batt.get("available"),
            "health_pct": metrics.get("battery_health_pct"),
            "cycle_count": metrics.get("battery_cycle_count"),
            "degradation_rate_pct_per_month": rates.get("battery_degradation_rate_per_month"),
            "failure_probability": batt.get("failure_probability"),
            "risk_level": batt.get("risk_level"),
        },
        "ssd": {
            "available": ssd.get("available"),
            "smart_health_status": metrics.get("ssd_health_status"),
            "wear_pct": metrics.get("ssd_wear_pct"),
            "wear_rate_pct_per_month": rates.get("ssd_wear_rate_per_month"),
            "storage_usage_pct": metrics.get("storage_usage_pct"),
            "failure_probability": ssd.get("failure_probability"),
            "risk_level": ssd.get("risk_level"),
        },
        "thermals": {
            "cpu_temperature_c": metrics.get("cpu_temperature"),
            "cpu_utilization_pct": metrics.get("cpu_utilization"),
            "cpu_thermal_anomaly": bool((thermals.get("cpu") or {}).get("anomaly")),
            "cpu_risk_level": cpu.get("risk_level"),
            "gpu_temperature_c": metrics.get("gpu_temperature"),
            "gpu_thermal_anomaly": bool((thermals.get("gpu") or {}).get("anomaly")),
            "gpu_risk_level": gpu.get("risk_level"),
        },
        "ram": {
            "status": ram.get("status"),
            "risk_level": ram.get("risk_level"),
            "error_telemetry_available": bool((pm_result.get("available_signals") or {}).get("ram_error_telemetry")),
        },
        "hardware_verification_flags": [
            {
                "component": f.get("component"),
                "severity": f.get("severity"),
                "type": f.get("type"),
                "message": f.get("message"),
            }
            for f in flags
        ],
        "maintenance_history": recent_maintenance,
    }
