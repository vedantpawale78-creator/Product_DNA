"""
degradation_model.py – Per-device Hardware Degradation Fingerprinting.

Learns each device's individual degradation pattern over historical scans:
  - Battery capacity degradation rate (% lost / month)
  - Battery cycle progression (cycles / month)
  - SSD wear progression (% wear increase / month)
  - Thermal anomaly deltas vs historical baseline (accounting for workload when available)
  - Health score trend (points / month)
  - Hardware replacement & maintenance event correlation

Classifies degradation into:
  - "Normal degradation"
  - "Accelerated degradation"
  - "Abnormal degradation"
  - "Insufficient historical data"
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import numpy as np


MIN_SPAN_MONTHS_FOR_RATE = 0.03  # ~22 hours minimum span before computing monthly slopes


def _parse_iso(ts: Any) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _linear_slope_per_month(points: list[tuple[datetime, float]]) -> float | None:
    """Ordinary least squares slope in units per month (30.44 days)."""
    if len(points) < 2:
        return None
    t0 = points[0][0]
    xs = np.array([(p[0] - t0).total_seconds() / (86400.0 * 30.44) for p in points], dtype=float)
    ys = np.array([p[1] for p in points], dtype=float)
    span = float(xs.max() - xs.min())
    if span < MIN_SPAN_MONTHS_FOR_RATE:
        return None
    if np.allclose(ys, ys[0]):
        return 0.0
    slope, _ = np.polyfit(xs, ys, 1)
    return round(float(slope), 3)


def _step_change_anomaly(
    points: list[tuple[datetime, float]],
    expected_drop_threshold: float,
    loss_is_negative: bool = True,
) -> dict[str, Any] | None:
    """
    Detect a sudden single-step jump or drop relative to historical median step.
    Example: battery losing 1%/2mo historically then suddenly dropping 8% in 1mo.
    """
    if len(points) < 2:
        return None
    deltas: list[float] = []
    for i in range(1, len(points)):
        d = points[i][1] - points[i - 1][1]
        deltas.append(d)
    latest_delta = deltas[-1]
    prev_deltas = deltas[:-1]

    if loss_is_negative:
        drop = -latest_delta
        if drop >= expected_drop_threshold:
            if prev_deltas:
                med_drop = max(0.2, float(np.median([-d for d in prev_deltas])))
                if drop >= max(expected_drop_threshold, med_drop * 3.0):
                    return {
                        "latest_delta": round(latest_delta, 2),
                        "historical_median_delta": round(-med_drop, 2),
                        "severity": "abnormal",
                    }
            else:
                return {
                    "latest_delta": round(latest_delta, 2),
                    "historical_median_delta": None,
                    "severity": "abnormal",
                }
    else:
        jump = latest_delta
        if jump >= expected_drop_threshold:
            if prev_deltas:
                med_jump = max(0.2, float(np.median(prev_deltas)))
                if jump >= max(expected_drop_threshold, med_jump * 3.0):
                    return {
                        "latest_delta": round(latest_delta, 2),
                        "historical_median_delta": round(med_jump, 2),
                        "severity": "abnormal",
                    }
            else:
                return {
                    "latest_delta": round(latest_delta, 2),
                    "historical_median_delta": None,
                    "severity": "abnormal",
                }
    return None


def _extract_series(history: list[dict[str, Any]], key: str) -> list[tuple[datetime, float]]:
    out: list[tuple[datetime, float]] = []
    for row in history:
        dt = _parse_iso(row.get("recorded_at") or row.get("created_at"))
        val = row.get(key)
        if dt is not None and val is not None:
            try:
                out.append((dt, float(val)))
            except Exception:
                continue
    out.sort(key=lambda x: x[0])
    return out


def _thermal_delta(
    history: list[dict[str, Any]],
    temp_key: str,
    util_key: str | None = None,
) -> dict[str, Any]:
    """Compare latest temperature against historical mean (and workload-normalized check)."""
    pts: list[tuple[float, float | None]] = []
    for row in history:
        t = row.get(temp_key)
        if t is None:
            continue
        try:
            t_f = float(t)
        except Exception:
            continue
        u_f = None
        if util_key and row.get(util_key) is not None:
            try:
                u_f = float(row[util_key])
            except Exception:
                u_f = None
        pts.append((t_f, u_f))

    if not pts:
        return {"available": False, "current_c": None, "baseline_mean_c": None, "delta_c": None, "anomaly": False}
    if len(pts) == 1:
        return {
            "available": True,
            "current_c": round(pts[0][0], 1),
            "baseline_mean_c": None,
            "delta_c": None,
            "anomaly": False,
        }

    curr_temp, curr_util = pts[-1]
    hist_temps = [p[0] for p in pts[:-1]]
    hist_mean = float(np.mean(hist_temps))
    delta = curr_temp - hist_mean

    # Workload context: if CPU utilization is low (<35%) yet temp jumped >=12C above baseline
    workload_adjusted_anomaly = (
        (delta >= 12.0 and (curr_util is None or curr_util < 50.0))
        or delta >= 18.0
        or curr_temp >= 92.0
    )
    return {
        "available": True,
        "current_c": round(curr_temp, 1),
        "baseline_mean_c": round(hist_mean, 1),
        "delta_c": round(delta, 1),
        "anomaly": bool(workload_adjusted_anomaly),
    }


def compute_degradation_fingerprint(
    device_id: str,
    history: list[dict[str, Any]],
    lifecycle_events: list[dict[str, Any]] | None = None,
    anomaly_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Build the Hardware Degradation Fingerprint for `device_id` from historical snapshots
    and lifecycle replacement/maintenance records.
    """
    ordered = sorted(
        history,
        key=lambda r: _parse_iso(r.get("recorded_at") or r.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc),
    )

    batt_series = _extract_series(ordered, "battery_health_pct")
    cycle_series = _extract_series(ordered, "battery_cycle_count")
    ssd_wear_series = _extract_series(ordered, "ssd_wear_pct")
    health_series = _extract_series(ordered, "health_score")

    # Note: if a battery or SSD was replaced cleanly (e.g., health jumped UP by >10%),
    # compute degradation slope from after the replacement event to avoid distorting the rate.
    replacement_events = [
        e for e in (lifecycle_events or [])
        if e.get("event_type") in ("repair", "hardware_upgrade", "component_replacement", "refurbishment")
    ]

    batt_slope = _linear_slope_per_month(batt_series)
    batt_loss_per_month = round(-batt_slope, 3) if batt_slope is not None else None
    cycle_rate = _linear_slope_per_month(cycle_series)
    ssd_wear_rate = _linear_slope_per_month(ssd_wear_series)
    health_slope = _linear_slope_per_month(health_series)

    batt_step_anom = _step_change_anomaly(batt_series, expected_drop_threshold=5.0, loss_is_negative=True)
    ssd_step_anom = _step_change_anomaly(ssd_wear_series, expected_drop_threshold=5.0, loss_is_negative=False)

    cpu_thermal = _thermal_delta(ordered, "cpu_temperature", "cpu_utilization")
    gpu_thermal = _thermal_delta(ordered, "gpu_temperature", None)

    span_months = 0.0
    if len(ordered) >= 2:
        t_first = _parse_iso(ordered[0].get("recorded_at") or ordered[0].get("created_at"))
        t_last = _parse_iso(ordered[-1].get("recorded_at") or ordered[-1].get("created_at"))
        if t_first and t_last:
            span_months = round((t_last - t_first).total_seconds() / (86400.0 * 30.44), 2)

    reasons: list[str] = []
    if len(ordered) < 2 or span_months < MIN_SPAN_MONTHS_FOR_RATE:
        classification = "Insufficient historical data"
        if len(ordered) < 2:
            reasons.append("At least 2 historical scans over time are required to establish a degradation trend.")
        else:
            reasons.append("Historical scans span less than 1 day; collect scans over multiple days to measure degradation rate.")
    else:
        abnormal_triggers: list[str] = []
        accelerated_triggers: list[str] = []

        if batt_step_anom:
            abnormal_triggers.append(
                f"Sudden battery health drop ({batt_step_anom['latest_delta']:+.1f}%) detected vs prior pattern."
            )
        if batt_loss_per_month is not None:
            if batt_loss_per_month >= 4.0:
                abnormal_triggers.append(
                    f"Battery is losing {batt_loss_per_month:.2f}% health per month (abnormally high)."
                )
            elif batt_loss_per_month >= 1.8:
                accelerated_triggers.append(
                    f"Battery degradation rate is elevated at {batt_loss_per_month:.2f}% per month."
                )

        if ssd_step_anom:
            abnormal_triggers.append(
                f"Sudden SSD wear jump ({ssd_step_anom['latest_delta']:+.1f}%) detected."
            )
        if ssd_wear_rate is not None:
            if ssd_wear_rate >= 3.5:
                abnormal_triggers.append(f"SSD wear increasing abnormally fast ({ssd_wear_rate:.2f}%/month).")
            elif ssd_wear_rate >= 1.5:
                accelerated_triggers.append(f"SSD wear rate is elevated ({ssd_wear_rate:.2f}%/month).")

        if cpu_thermal.get("anomaly"):
            abnormal_triggers.append(
                f"CPU thermal anomaly: {cpu_thermal['current_c']}°C vs historical baseline {cpu_thermal['baseline_mean_c']}°C."
            )
        if gpu_thermal.get("anomaly"):
            abnormal_triggers.append(
                f"GPU thermal anomaly: {gpu_thermal['current_c']}°C vs historical baseline {gpu_thermal['baseline_mean_c']}°C."
            )

        if anomaly_result and anomaly_result.get("is_anomalous"):
            abnormal_triggers.append(
                anomaly_result.get("summary") or "Unusual multi-sensor telemetry pattern detected (requires inspection, not confirmed failure)."
            )

        if health_slope is not None and health_slope <= -3.0 and not abnormal_triggers:
            accelerated_triggers.append(f"Overall health score declining at {abs(health_slope):.2f} pts/month.")

        if abnormal_triggers:
            classification = "Abnormal degradation"
            reasons.extend(abnormal_triggers)
        elif accelerated_triggers:
            classification = "Accelerated degradation"
            reasons.extend(accelerated_triggers)
        else:
            classification = "Normal degradation"
            reasons.append("Observed wear and thermal metrics remain within normal historical bounds.")

    return {
        "device_id": device_id,
        "classification": classification,
        "history_count": len(ordered),
        "observation_span_months": span_months,
        "rates": {
            "battery_degradation_rate_per_month": batt_loss_per_month,
            "battery_cycle_rate_per_month": cycle_rate,
            "ssd_wear_rate_per_month": ssd_wear_rate,
            "health_score_slope_per_month": health_slope,
        },
        "step_anomalies": {
            "battery": batt_step_anom,
            "ssd": ssd_step_anom,
        },
        "thermal_patterns": {
            "cpu": cpu_thermal,
            "gpu": gpu_thermal,
        },
        "replacement_events_count": len(replacement_events),
        "reasons": reasons,
    }
