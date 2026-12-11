"""
jev_questions.py – Structured Choice, Score, and Noul Questions for Jev System One.
"""

from __future__ import annotations

from typing import Any


def build_maintenance_questions() -> dict[str, dict[str, Any]]:
    """
    Define the 8 structured decision questions for Jev (`https://api.typesafe.ai/v1/systemone`).
    Uses official Jev primitive types: `choice`, `score`, and `noul`.
    """
    return {
        "highest_maintenance_priority": {
            "type": "choice",
            "instructions": (
                "Based on the laptop health metrics, degradation rates, component failure probabilities, "
                "and hardware verification flags, what is the single highest maintenance priority?"
            ),
            "criteria": {
                "battery_service": "Battery health degradation, high cycle count, or rapid battery loss requires battery inspection or replacement",
                "storage_backup_or_replace": "SSD SMART warning, high wear percentage, or elevated storage risk requires immediate backup or drive service",
                "thermal_cooling_service": "CPU or GPU thermal alerts or abnormal temperature trends require fan cleaning or thermal paste service",
                "hardware_integrity_audit": "Unverified hardware modifications, low trust score, or tamper flags require integrity verification",
                "routine_monitoring": "All measured subsystems are stable and require only standard periodic diagnostic scans",
            },
        },
        "immediate_inspection_component": {
            "type": "choice",
            "instructions": "Which single hardware subsystem requires immediate inspection first, if any?",
            "criteria": {
                "battery": "Battery health, cycles, or degradation anomaly needs immediate check",
                "ssd": "SSD SMART status, wear, or read errors need immediate check",
                "cpu_cooling": "CPU thermal readings or anomaly indicate cooling inspection",
                "gpu_cooling": "GPU thermal readings or anomaly indicate cooling inspection",
                "motherboard_or_tamper": "Hardware identity mismatch or tamper flag needs physical audit",
                "none": "No component requires immediate physical inspection",
            },
        },
        "maintenance_risk_level": {
            "type": "score",
            "instructions": "Rate the overall operational maintenance risk of this device right now.",
            "criteria": [
                "low risk: healthy components and verified hardware",
                "moderate risk: minor wear or early degradation, routine monitoring sufficient",
                "elevated risk: noticeable degradation or thermal stress, schedule service soon",
                "high risk: severe component wear, abnormal degradation, or integrity flags",
                "critical risk: imminent failure risk or severe SMART/tamper alert requiring immediate action",
            ],
        },
        "replace_battery_soon": {
            "type": "noul",
            "instructions": (
                "Should the battery be replaced soon based on measured battery health, cycle count, "
                "and historical battery degradation rate (answer true only if battery telemetry indicates replacement need)?"
            ),
        },
        "ssd_action": {
            "type": "choice",
            "instructions": "Should the SSD/storage drive be monitored or replaced?",
            "criteria": {
                "continue_normal_use": "SSD SMART health is healthy and wear is low",
                "monitor_closely": "SSD shows moderate wear, high fill level, or rising wear rate requiring closer monitoring",
                "backup_and_replace_soon": "SSD reports SMART warnings, severe wear, or high failure risk requiring backup and replacement",
            },
        },
        "preventive_maintenance_30_days": {
            "type": "noul",
            "instructions": "Is preventive maintenance or physical service recommended within the next 30 days?",
        },
        "suitable_for_continued_usage": {
            "type": "noul",
            "instructions": "Is the laptop suitable for continued everyday usage right now?",
        },
        "refurbish_vs_replace": {
            "type": "choice",
            "instructions": "Given overall RUL, repairability, and component conditions, is refurbishment/component repair more appropriate than full device replacement?",
            "criteria": {
                "continue_as_is": "Device is healthy enough to continue using without repair or replacement",
                "component_repair_or_refurbish": "Targeted component repair or refurbishment (e.g., battery, SSD, cooling) is more cost-effective than full replacement",
                "plan_full_device_replacement": "Multiple severe degradations or structural/board issues favor planning full laptop replacement",
            },
        },
    }
