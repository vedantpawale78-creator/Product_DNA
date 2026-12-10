"""
trust_score.py – Explainable 0–100 Trust Score engine.

The score starts at 100 and deductions are made only for documented evidence
(unverified hardware changes, health degradations, security posture reductions,
and unverified tamper alerts). Verified authorized upgrades are noted cleanly
without punitive tamper deductions.
"""

from __future__ import annotations

from config import (
    PENALTY_CPU_CHANGE,
    PENALTY_MOTHERBOARD_CHANGE,
    PENALTY_RAM_CHANGE,
    PENALTY_STORAGE_CHANGE,
    PENALTY_GPU_CHANGE,
    PENALTY_BIOS_CHANGE,
    PENALTY_BATTERY_DEGRADED,
    PENALTY_BATTERY_REPLACED,
    PENALTY_SECURITY_DISABLED,
    PENALTY_NETWORK_CHANGE,
    PENALTY_TAMPER_UNVERIFIED,
)


def _deduction(factor: str, points: int, reason: str) -> dict:
    return {"factor": factor, "points": -abs(points), "reason": reason}


def calculate_trust_score(
    flags: list[dict],
    tamper_events: list[dict],
    is_baseline: bool = False,
    verified_components: set[str] | None = None,
) -> tuple[int, list[dict]]:
    """
    Compute trust score (0-100) and explainable breakdown.

    verified_components: set of component names ('ram', 'storage', 'battery', etc.)
    that have a matching VERIFIED authorized repair/upgrade record.
    """
    if is_baseline:
        return 100, [
            {
                "factor": "Baseline Established",
                "points": 0,
                "reason": "Initial verified hardware snapshot recorded.",
            }
        ]

    verified = {c.lower() for c in (verified_components or set())}
    score = 100
    breakdown: list[dict] = []
    applied: set[str] = set()

    for flag in flags:
        component = (flag.get("component") or "unknown").lower()
        severity = (flag.get("severity") or "info").lower()
        flag_type = (flag.get("type") or "hardware_change").lower()
        msg = flag.get("message", "Hardware change detected.")

        # Authorized, scan-verified hardware updates do not incur tamper penalties
        if component in verified and flag_type == "hardware_change":
            if f"verified_{component}" not in applied:
                breakdown.append({
                    "factor": f"Authorized {component.upper()} Update",
                    "points": 0,
                    "reason": f"{msg} (Confirmed against verified service record.)",
                })
                applied.add(f"verified_{component}")
            continue

        if component == "cpu" and component not in applied:
            penalty = PENALTY_CPU_CHANGE if severity == "critical" else PENALTY_CPU_CHANGE // 2
            breakdown.append(_deduction("CPU Integrity", penalty, msg))
            score -= penalty
            applied.add(component)

        elif component == "motherboard" and component not in applied:
            penalty = PENALTY_MOTHERBOARD_CHANGE
            breakdown.append(_deduction("Motherboard Identity", penalty, msg))
            score -= penalty
            applied.add(component)

        elif component == "ram" and component not in applied:
            penalty = PENALTY_RAM_CHANGE
            breakdown.append(_deduction("RAM Configuration", penalty, msg))
            score -= penalty
            applied.add(component)

        elif component == "storage":
            if flag_type == "storage_health" and "storage_health" not in applied:
                penalty = PENALTY_STORAGE_CHANGE + 5
                breakdown.append(_deduction("Storage Health", penalty, msg))
                score -= penalty
                applied.add("storage_health")
            elif "storage" not in applied:
                penalty = PENALTY_STORAGE_CHANGE
                breakdown.append(_deduction("Storage Configuration", penalty, msg))
                score -= penalty
                applied.add("storage")

        elif component == "gpu" and component not in applied:
            penalty = PENALTY_GPU_CHANGE if severity == "critical" else PENALTY_GPU_CHANGE // 2
            breakdown.append(_deduction("GPU Identity", penalty, msg))
            score -= penalty
            applied.add(component)

        elif component == "bios" and component not in applied:
            if flag_type == "firmware_update":
                breakdown.append({
                    "factor": "BIOS Firmware Update",
                    "points": 0,
                    "reason": msg,
                })
            else:
                penalty = PENALTY_BIOS_CHANGE if severity == "critical" else PENALTY_BIOS_CHANGE // 2
                breakdown.append(_deduction("BIOS Integrity", penalty, msg))
                score -= penalty
            applied.add(component)

        elif flag_type == "battery_degradation" and "battery_health" not in applied:
            penalty = PENALTY_BATTERY_DEGRADED
            breakdown.append(_deduction("Battery Health", penalty, msg))
            score -= penalty
            applied.add("battery_health")

        elif component == "battery" and flag_type == "hardware_change" and "battery_hw" not in applied:
            penalty = PENALTY_BATTERY_REPLACED
            breakdown.append(_deduction("Battery Hardware", penalty, msg))
            score -= penalty
            applied.add("battery_hw")

        elif component == "security" and "security" not in applied:
            penalty = PENALTY_SECURITY_DISABLED
            breakdown.append(_deduction("Security Hardware", penalty, msg))
            score -= penalty
            applied.add("security")

        elif component == "network" and severity != "info" and "network" not in applied:
            penalty = PENALTY_NETWORK_CHANGE
            breakdown.append(_deduction("Network Adapter", penalty, msg))
            score -= penalty
            applied.add("network")

    # Tamper events
    unverified_tamper = [e for e in tamper_events if e.get("status") == "unverified"]
    changed_tamper = [e for e in tamper_events if e.get("status") == "verified_change"]
    no_change_tamper = [e for e in tamper_events if e.get("status") == "verified_no_change"]

    if unverified_tamper:
        penalty = PENALTY_TAMPER_UNVERIFIED * len(unverified_tamper)
        breakdown.append(_deduction(
            "Unverified Tamper Event",
            penalty,
            f"{len(unverified_tamper)} unverified tamper event(s) awaiting inspection.",
        ))
        score -= penalty

    if changed_tamper:
        penalty = 10
        breakdown.append(_deduction(
            "Tamper Event With Hardware Change",
            penalty,
            "Tamper trigger coincided with hardware modifications against baseline.",
        ))
        score -= penalty

    if no_change_tamper and not unverified_tamper and not changed_tamper:
        breakdown.append({
            "factor": "Tamper Event Checked",
            "points": -2,
            "reason": "Enclosure/tamper trigger recorded; scan confirmed internal hardware matches baseline.",
        })
        score -= 2

    score = max(0, min(100, score))

    if not breakdown:
        breakdown.append({
            "factor": "Hardware Integrity",
            "points": 0,
            "reason": "All scanned components match the registered baseline.",
        })

    return score, breakdown
