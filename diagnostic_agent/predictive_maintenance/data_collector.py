"""
data_collector.py – Historical health snapshot extraction and Supabase persistence.

Persists time-series snapshots to `device_health_history`, component predictions to
`component_health_predictions`, maintenance recommendations to `maintenance_recommendations`,
and diagnostic reports to `diagnostic_reports` with duplicate-scan protection.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from supabase_client import get_client


def _safe_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return round(float(val), 2)
    except Exception:
        return None


def _safe_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(round(float(val)))
    except Exception:
        return None


def compute_device_age_months(baseline_created_at: str | None) -> float | None:
    """Compute device age in months from manufacturing_date or created_at ISO timestamp."""
    if not baseline_created_at:
        return None
    try:
        raw = str(baseline_created_at).strip()
        if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
            ts = datetime.fromisoformat(raw + "T00:00:00+00:00")
        else:
            ts = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        delta_days = (datetime.now(timezone.utc) - ts).total_seconds() / 86400.0
        return round(max(0.0, delta_days / 30.44), 2)
    except Exception:
        return None


def extract_health_snapshot_metrics(
    snapshot: dict[str, Any],
    health_score: int | None = None,
    trust_score: int | None = None,
    baseline_created_at: str | None = None,
) -> dict[str, Any]:
    """
    Extract real measured telemetry from a hardware snapshot.
    Missing sensors stay explicitly None—never fabricated.
    """
    batt = snapshot.get("battery") or {}
    cpu = snapshot.get("cpu") or {}
    ram_entries = snapshot.get("ram") or []
    ram_sum = ram_entries[0].get("summary", {}) if ram_entries and isinstance(ram_entries[0], dict) else {}
    disks = snapshot.get("disks") or []
    disk_entry = disks[0] if disks and isinstance(disks[0], dict) else {}
    smart_drives = disk_entry.get("smart_drives") or []
    partitions = disk_entry.get("partitions") or []
    gpus = snapshot.get("gpus") or ([snapshot["gpu"]] if snapshot.get("gpu") else [])

    # SSD wear & health from primary SMART drive (or worst wear across drives)
    wear_vals = [_safe_float(s.get("wear_pct")) for s in smart_drives if s.get("wear_pct") is not None]
    ssd_wear_pct = max(wear_vals) if wear_vals else None
    ssd_health_status = None
    if smart_drives:
        statuses = [str(s.get("health_status") or "").strip() for s in smart_drives if s.get("health_status")]
        unhealthy = [st for st in statuses if st.lower() not in ("healthy", "ok", "unknown")]
        ssd_health_status = unhealthy[0] if unhealthy else (statuses[0] if statuses else None)

    ssd_temps = [_safe_float(s.get("temperature_c")) for s in smart_drives if s.get("temperature_c") is not None]
    power_on_vals = [_safe_int(s.get("power_on_hours")) for s in smart_drives if s.get("power_on_hours") is not None]
    read_err_vals = [_safe_int(s.get("read_errors")) for s in smart_drives if s.get("read_errors") is not None]

    # Storage capacity utilization across partitions
    total_gb = sum(float(p.get("total_gb") or 0) for p in partitions)
    used_gb = sum(float(p.get("used_gb") or 0) for p in partitions)
    storage_usage_pct = round((used_gb / total_gb) * 100.0, 2) if total_gb > 0 else None

    # CPU / GPU temperatures (None if OS does not expose sensor)
    cpu_temp = _safe_float(cpu.get("temperature_c"))
    if cpu_temp is None:
        cpu_temp = _safe_float(snapshot.get("cpu_temperature_c"))

    gpu_temps = [
        _safe_float(g.get("temperature_c"))
        for g in gpus
        if isinstance(g, dict) and g.get("temperature_c") is not None
    ]
    gpu_temp = max(gpu_temps) if gpu_temps else None

    batt_available = batt.get("available")
    battery_health_pct = _safe_float(batt.get("health_pct")) if batt_available is not False else None
    battery_cycle_count = _safe_int(batt.get("cycle_count")) if batt_available is not False else None
    battery_temperature = _safe_float(batt.get("temperature_c")) if batt_available is not False else None

    additional_metrics: dict[str, Any] = {
        "battery_available": batt_available,
        "battery_design_capacity_mwh": _safe_int(batt.get("design_capacity_mwh")),
        "battery_full_charge_capacity_mwh": _safe_int(batt.get("full_charge_capacity_mwh")),
        "ssd_temperature_c": max(ssd_temps) if ssd_temps else None,
        "ssd_power_on_hours": max(power_on_vals) if power_on_vals else None,
        "ssd_read_errors": sum(read_err_vals) if read_err_vals else None,
        "ram_installed_gb": _safe_float(ram_sum.get("installed_gb") or ram_sum.get("total_gb")),
        "ram_error_telemetry_available": bool(ram_sum.get("ecc_errors") is not None or ram_sum.get("error_count") is not None),
        "ram_error_count": _safe_int(ram_sum.get("ecc_errors") if ram_sum.get("ecc_errors") is not None else ram_sum.get("error_count")),
        "uptime_hours": _safe_float((snapshot.get("uptime") or {}).get("uptime_hours")),
    }

    return {
        "battery_health_pct": battery_health_pct,
        "battery_cycle_count": battery_cycle_count,
        "battery_temperature": battery_temperature,
        "ssd_wear_pct": ssd_wear_pct,
        "ssd_health_status": ssd_health_status,
        "storage_usage_pct": storage_usage_pct,
        "cpu_temperature": cpu_temp,
        "gpu_temperature": gpu_temp,
        "cpu_utilization": _safe_float(cpu.get("utilization_pct")),
        "memory_utilization": _safe_float(ram_sum.get("percent")),
        "health_score": _safe_int(health_score),
        "trust_score": _safe_int(trust_score),
        "device_age_months": compute_device_age_months(baseline_created_at),
        "additional_metrics": additional_metrics,
    }


def record_health_snapshot(
    device_id: str,
    snapshot: dict[str, Any],
    scan_id: str | None = None,
    health_score: int | None = None,
    trust_score: int | None = None,
    baseline_created_at: str | None = None,
    recorded_at: str | None = None,
) -> dict[str, Any] | None:
    """
    Persist a device health snapshot into `device_health_history`.
    Prevents duplicate history rows for the same `scan_id`.
    """
    client = get_client()
    if scan_id:
        try:
            existing = (
                client.table("device_health_history")
                .select("*")
                .eq("scan_id", scan_id)
                .limit(1)
                .execute()
            )
            if existing.data:
                return existing.data[0]
        except Exception:
            pass

    metrics = extract_health_snapshot_metrics(
        snapshot=snapshot,
        health_score=health_score,
        trust_score=trust_score,
        baseline_created_at=baseline_created_at,
    )
    payload: dict[str, Any] = {
        "device_id": device_id,
        "recorded_at": recorded_at or snapshot.get("timestamp") or datetime.now(timezone.utc).isoformat(),
        **metrics,
    }
    if scan_id:
        payload["scan_id"] = scan_id

    try:
        resp = client.table("device_health_history").insert(payload).execute()
        rows = resp.data or []
        return rows[0] if rows else payload
    except Exception as e:
        print(f"[pm.collector] Error inserting device_health_history: {e}")
        return None


def fetch_device_health_history(device_id: str, limit: int = 120) -> list[dict[str, Any]]:
    """Fetch historical health snapshots ordered oldest -> newest for trend modeling."""
    try:
        resp = (
            get_client()
            .table("device_health_history")
            .select("*")
            .eq("device_id", device_id)
            .order("recorded_at", desc=True)
            .limit(limit)
            .execute()
        )
        rows = list(resp.data or [])
        rows.reverse()
        return rows
    except Exception as e:
        print(f"[pm.collector] Error fetching device_health_history: {e}")
        return []


def save_component_predictions(
    device_id: str,
    predictions: list[dict[str, Any]],
    scan_id: str | None = None,
) -> list[dict[str, Any]]:
    """Persist component & overall predictions to `component_health_predictions`."""
    if not predictions:
        return []
    client = get_client()
    now_iso = datetime.now(timezone.utc).isoformat()
    saved: list[dict[str, Any]] = []

    for pred in predictions:
        horizons = pred.get("horizons") or [
            {
                "horizon_days": pred.get("prediction_horizon_days", 90),
                "predicted_health": pred.get("predicted_health"),
            }
        ]
        for h in horizons:
            row: dict[str, Any] = {
                "device_id": device_id,
                "component_type": pred["component_type"],
                "prediction_type": pred.get("prediction_type", "health_and_risk"),
                "predicted_at": now_iso,
                "prediction_horizon_days": int(h.get("horizon_days", 90)),
                "predicted_health": _safe_float(h.get("predicted_health")),
                "failure_probability": pred.get("failure_probability"),
                "risk_level": pred.get("risk_level", "unknown"),
                "confidence": pred.get("confidence"),
                "model_name": pred.get("model_name", "heuristic_baseline"),
                "model_version": pred.get("model_version", "1.0.0"),
                "prediction_details": pred.get("prediction_details", {}),
            }
            if scan_id:
                row["scan_id"] = scan_id
            try:
                resp = client.table("component_health_predictions").insert(row).execute()
                if resp.data:
                    saved.append(resp.data[0])
            except Exception as e:
                print(f"[pm.collector] Error saving component prediction ({pred.get('component_type')}): {e}")
    return saved


def fetch_latest_component_predictions(device_id: str, limit: int = 50) -> list[dict[str, Any]]:
    """Fetch recent component prediction rows."""
    try:
        resp = (
            get_client()
            .table("component_health_predictions")
            .select("*")
            .eq("device_id", device_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []
    except Exception:
        return []


def save_maintenance_recommendations(
    device_id: str,
    recommendations: list[dict[str, Any]],
    scan_id: str | None = None,
) -> list[dict[str, Any]]:
    """
    Persist maintenance recommendations without creating duplicate open rows
    for the exact same (component_type, recommendation_type).
    """
    if not recommendations:
        return []
    client = get_client()
    existing_open: list[dict[str, Any]] = []
    try:
        resp = (
            client.table("maintenance_recommendations")
            .select("*")
            .eq("device_id", device_id)
            .eq("status", "open")
            .limit(100)
            .execute()
        )
        existing_open = resp.data or []
    except Exception:
        pass

    existing_keys = {
        (r.get("component_type"), r.get("recommendation_type")): r
        for r in existing_open
    }

    saved: list[dict[str, Any]] = []
    for rec in recommendations:
        key = (rec.get("component_type", "device"), rec.get("recommendation_type", "inspection"))
        if key in existing_keys:
            # Update priority / risk / action on the existing open record
            ex = existing_keys[key]
            try:
                upd = (
                    client.table("maintenance_recommendations")
                    .update({
                        "priority": rec.get("priority", "medium"),
                        "description": rec.get("description", ex.get("description", "")),
                        "predicted_risk": rec.get("predicted_risk"),
                        "recommended_action": rec.get("recommended_action", ex.get("recommended_action", "")),
                    })
                    .eq("id", ex["id"])
                    .execute()
                )
                saved.extend(upd.data or [ex])
            except Exception:
                saved.append(ex)
            continue

        row: dict[str, Any] = {
            "device_id": device_id,
            "component_type": key[0],
            "recommendation_type": key[1],
            "priority": rec.get("priority", "medium"),
            "description": rec.get("description", ""),
            "predicted_risk": rec.get("predicted_risk"),
            "recommended_action": rec.get("recommended_action", ""),
            "status": "open",
        }
        if scan_id:
            row["scan_id"] = scan_id
        try:
            ins = client.table("maintenance_recommendations").insert(row).execute()
            saved.extend(ins.data or [row])
        except Exception as e:
            print(f"[pm.collector] Error saving maintenance recommendation: {e}")
    return saved


def fetch_maintenance_recommendations(device_id: str, limit: int = 50) -> list[dict[str, Any]]:
    try:
        resp = (
            get_client()
            .table("maintenance_recommendations")
            .select("*")
            .eq("device_id", device_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []
    except Exception:
        return []


def save_diagnostic_report(
    device_id: str,
    report_payload: dict[str, Any],
    scan_id: str | None = None,
) -> dict[str, Any] | None:
    """Persist structured diagnostic report for historical review."""
    row: dict[str, Any] = {
        "device_id": device_id,
        "overall_rul_months": _safe_float(report_payload.get("overall_rul_months")),
        "health_score": _safe_int(report_payload.get("health_score")),
        "trust_score": _safe_int(report_payload.get("trust_score")),
        "degradation_status": report_payload.get("degradation_status"),
        "prediction_mode": report_payload.get("prediction_mode", "initial_estimation"),
        "jev_available": bool(report_payload.get("jev_available", False)),
        "llm_engine": report_payload.get("llm_engine", "local_template"),
        "report_text": report_payload.get("report_text", ""),
        "report_sections": report_payload.get("report_sections", {}),
        "jev_decisions": report_payload.get("jev_decisions", {}),
    }
    if scan_id:
        row["scan_id"] = scan_id
    try:
        resp = get_client().table("diagnostic_reports").insert(row).execute()
        rows = resp.data or []
        return rows[0] if rows else row
    except Exception as e:
        print(f"[pm.collector] Error saving diagnostic report: {e}")
        return None


def fetch_diagnostic_reports(device_id: str, limit: int = 20) -> list[dict[str, Any]]:
    try:
        resp = (
            get_client()
            .table("diagnostic_reports")
            .select("*")
            .eq("device_id", device_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []
    except Exception:
        return []
