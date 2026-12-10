"""
rul.py – Remaining Useful Life (RUL) & Device Health Score estimation.

Clearly separates MEASURED inputs (battery health, cycle count, SMART wear,
storage fill, baseline age) from ESTIMATED outputs (health_score, rul_months).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from config import DEVICE_LIFESPAN_MONTHS


def _months_since(iso_timestamp: str) -> float | None:
    try:
        ts = datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        delta = now - ts
        return max(0.0, delta.days / 30.44)
    except Exception:
        return None


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _battery_factor(battery: dict) -> tuple[float, str]:
    if not battery or battery.get("available") is False:
        return 1.0, "No battery present (AC workstation/desktop)."
    health = battery.get("health_pct")
    cycles = battery.get("cycle_count")
    if health is None:
        return 0.95, "Battery health telemetry unavailable."

    mult = _clamp(health / 100.0, 0.2, 1.0)
    note = f"Measured battery health {health:.1f}%"
    if cycles is not None:
        note += f" across {cycles} cycles"
        if cycles > 800:
            mult *= 0.85
        elif cycles > 500:
            mult *= 0.92
    return mult, note + "."


def _age_factor(baseline_created_at: str | None) -> tuple[float, str]:
    if not baseline_created_at:
        return 1.0, "Registration age unavailable."
    months_old = _months_since(baseline_created_at)
    if months_old is None:
        return 1.0, "Registration age unavailable."
    consumed = _clamp(months_old / DEVICE_LIFESPAN_MONTHS, 0.0, 0.95)
    return 1.0 - consumed, f"Tracked for {months_old:.1f} months since registration."


def _storage_factor(disks: list) -> tuple[float, str]:
    try:
        entry = disks[0] if disks else {}
        smart = entry.get("smart_drives", [])
        for s in smart:
            hs = (s.get("health_status") or "").lower()
            if hs and hs not in ("healthy", "ok", "unknown"):
                return 0.65, f"SMART health warning ({s.get('health_status')})."
            wear = s.get("wear_pct")
            if wear is not None and wear > 70:
                return 0.8, f"SSD wear level at {wear}%."

        partitions = entry.get("partitions", [])
        if not partitions:
            return 1.0, "Storage usage unavailable."
        total = sum(p.get("total_gb") or 0 for p in partitions)
        used = sum(p.get("used_gb") or 0 for p in partitions)
        if total <= 0:
            return 1.0, "Storage usage unavailable."
        fill = used / total
        if fill > 0.92:
            return 0.9, f"Storage is {fill * 100:.0f}% full."
        return 1.0, f"Storage healthy ({fill * 100:.0f}% capacity used)."
    except Exception:
        return 1.0, "Storage factor unavailable."


def _hardware_flags_factor(flags: list) -> tuple[float, str]:
    critical = [f for f in flags if f.get("severity") == "critical"]
    warning = [f for f in flags if f.get("severity") == "warning"]
    if not critical and not warning:
        return 1.0, "Hardware configuration matches baseline."
    penalty = min(0.25, len(critical) * 0.08 + len(warning) * 0.03)
    return 1.0 - penalty, f"{len(critical)} critical, {len(warning)} warning change(s)."


def estimate_health_score(snapshot: dict, flags: list[dict]) -> int:
    """
    Compute a 0-100 Device Health Score (distinct from Tamper Trust Score).
    Reflects physical wear & operational health: battery health/cycles,
    storage SMART/fill, security posture, and hardware anomalies.
    """
    score = 100.0
    battery = snapshot.get("battery", {}) or {}
    if battery.get("available"):
        bh = battery.get("health_pct")
        if bh is not None and bh < 100:
            score -= (100.0 - bh) * 0.35
        cycles = battery.get("cycle_count")
        if cycles and cycles > 300:
            score -= min(12.0, (cycles - 300) / 80.0)

    disks = snapshot.get("disks", []) or []
    if disks:
        entry = disks[0]
        for s in entry.get("smart_drives", []):
            hs = (s.get("health_status") or "").lower()
            if hs and hs not in ("healthy", "ok", "unknown"):
                score -= 25.0
            wear = s.get("wear_pct")
            if wear is not None:
                score -= wear * 0.2
        partitions = entry.get("partitions", [])
        total = sum(p.get("total_gb") or 0 for p in partitions)
        used = sum(p.get("used_gb") or 0 for p in partitions)
        if total > 0 and (used / total) > 0.9:
            score -= 6.0

    sec = snapshot.get("security", {}) or {}
    if sec.get("tpm_present") is False:
        score -= 4.0
    if sec.get("secure_boot_enabled") is False:
        score -= 4.0

    for f in flags:
        if f.get("severity") == "critical":
            score -= 8.0
        elif f.get("severity") == "warning":
            score -= 4.0

    return int(round(_clamp(score, 5.0, 100.0)))


def estimate_rul(
    snapshot: dict,
    flags: list[dict],
    baseline_created_at: str | None = None,
) -> tuple[int | None, list[dict[str, Any]]]:
    """
    Estimate remaining useful life (RUL) in months.
    Returns (rul_months | None, factor_breakdown).
    """
    battery = snapshot.get("battery", {}) or {}
    disks = snapshot.get("disks", []) or []

    batt_mult, batt_exp = _battery_factor(battery)
    age_mult, age_exp = _age_factor(baseline_created_at)
    storage_mult, storage_exp = _storage_factor(disks)
    hw_mult, hw_exp = _hardware_flags_factor(flags)

    factors = [
        {"name": "Battery Health", "multiplier": round(batt_mult, 3), "note": batt_exp, "basis": "measured"},
        {"name": "Device Age", "multiplier": round(age_mult, 3), "note": age_exp, "basis": "measured"},
        {"name": "Storage Condition", "multiplier": round(storage_mult, 3), "note": storage_exp, "basis": "measured"},
        {"name": "Hardware Integrity", "multiplier": round(hw_mult, 3), "note": hw_exp, "basis": "measured"},
    ]

    has_signal = (
        battery.get("health_pct") is not None
        or baseline_created_at is not None
        or bool(disks and disks[0].get("smart_drives"))
    )
    if not has_signal:
        return None, factors

    combined_mult = batt_mult * age_mult * storage_mult * hw_mult
    rul_months = max(1, round(DEVICE_LIFESPAN_MONTHS * combined_mult))
    return rul_months, factors
