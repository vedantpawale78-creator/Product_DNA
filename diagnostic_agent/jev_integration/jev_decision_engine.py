"""
jev_decision_engine.py – Intelligent Maintenance Decision Layer (Jev + Deterministic Fallback).

Evaluates the combined device state using Jev System One (`choice`, `score`, `noul`)
when configured and reachable; otherwise uses a deterministic rule-based decision
fallback while explicitly flagging `jev_available=False`.
"""

from __future__ import annotations

from typing import Any

from .jev_client import JevClient
from .jev_questions import build_maintenance_questions
from .jev_state_builder import build_jev_state


_PRIORITY_ACTION_MAP = {
    "battery_service": ("battery", "Inspect battery cells and plan battery replacement if capacity continues dropping."),
    "storage_backup_or_replace": ("ssd", "Back up critical data immediately and run full SMART diagnostics / plan SSD replacement."),
    "thermal_cooling_service": ("cpu", "Clean cooling fans/vents and inspect thermal paste to reduce operating temperatures."),
    "hardware_integrity_audit": ("device", "Review unexplained hardware modifications and verify service records or tamper alerts."),
    "routine_monitoring": ("device", "Continue periodic hardware verification and health monitoring scans."),
}

_SCORE_LABELS = ["low", "moderate", "elevated", "high", "critical"]


def _deterministic_fallback_decisions(state: dict[str, Any]) -> dict[str, Any]:
    """Deterministic fallback when Jev API is unconfigured or unavailable."""
    batt = state.get("battery") or {}
    ssd = state.get("ssd") or {}
    thermals = state.get("thermals") or {}
    flags = state.get("hardware_verification_flags") or []
    trust = int(state.get("trust_score") or 100)
    health = int(state.get("device_health_score") or 100)
    deg_class = state.get("degradation_classification") or ""

    batt_prob = float(batt.get("failure_probability") or 0.0)
    ssd_prob = float(ssd.get("failure_probability") or 0.0)
    cpu_risk = thermals.get("cpu_risk_level") or "low"
    gpu_risk = thermals.get("gpu_risk_level") or "low"
    unverified_hw = state.get("verification_status") in ("hardware_modified", "tamper_alert") or trust < 75

    # Priority & immediate component
    if ssd_prob >= 0.45 or (ssd.get("smart_health_status") and str(ssd.get("smart_health_status")).lower() not in ("healthy", "ok", "unknown")):
        priority = "storage_backup_or_replace"
        imm_comp = "ssd"
    elif unverified_hw:
        priority = "hardware_integrity_audit"
        imm_comp = "motherboard_or_tamper"
    elif batt_prob >= 0.45 or (batt.get("health_pct") is not None and float(batt["health_pct"]) < 70):
        priority = "battery_service"
        imm_comp = "battery"
    elif cpu_risk in ("high", "critical") or thermals.get("cpu_thermal_anomaly"):
        priority = "thermal_cooling_service"
        imm_comp = "cpu_cooling"
    elif gpu_risk in ("high", "critical") or thermals.get("gpu_thermal_anomaly"):
        priority = "thermal_cooling_service"
        imm_comp = "gpu_cooling"
    else:
        priority = "routine_monitoring"
        imm_comp = "none"

    max_prob = max(batt_prob, ssd_prob, 0.7 if unverified_hw else 0.0)
    if max_prob >= 0.70 or health < 45:
        risk_idx = 4
    elif max_prob >= 0.45 or health < 65 or deg_class == "Abnormal degradation":
        risk_idx = 3
    elif max_prob >= 0.25 or health < 80 or deg_class == "Accelerated degradation":
        risk_idx = 2
    elif flags or health < 90:
        risk_idx = 1
    else:
        risk_idx = 0

    replace_batt = bool(batt.get("available") and ((batt.get("health_pct") is not None and float(batt["health_pct"]) < 68) or batt_prob >= 0.50))
    if ssd_prob >= 0.45 or (ssd.get("wear_pct") is not None and float(ssd["wear_pct"]) >= 70):
        ssd_action = "backup_and_replace_soon"
    elif ssd_prob >= 0.22 or (ssd.get("storage_usage_pct") is not None and float(ssd["storage_usage_pct"]) > 85):
        ssd_action = "monitor_closely"
    else:
        ssd_action = "continue_normal_use"

    maint_30d = risk_idx >= 2
    suitable = risk_idx < 4 and ssd_action != "backup_and_replace_soon"
    rul_m = state.get("overall_rul_months")
    if risk_idx >= 4 and rul_m is not None and float(rul_m) < 8:
        refurb_choice = "plan_full_device_replacement"
    elif risk_idx >= 2:
        refurb_choice = "component_repair_or_refurbish"
    else:
        refurb_choice = "continue_as_is"

    return {
        "highest_maintenance_priority": {"type": "choice", "choice": priority, "confidence": None},
        "immediate_inspection_component": {"type": "choice", "choice": imm_comp, "confidence": None},
        "maintenance_risk_level": {
            "type": "score",
            "score": float(risk_idx),
            "label": _SCORE_LABELS[risk_idx],
            "confidence": None,
        },
        "replace_battery_soon": {"type": "noul", "noul": 0.85 if replace_batt else 0.15, "decision": replace_batt},
        "ssd_action": {"type": "choice", "choice": ssd_action, "confidence": None},
        "preventive_maintenance_30_days": {"type": "noul", "noul": 0.80 if maint_30d else 0.20, "decision": maint_30d},
        "suitable_for_continued_usage": {"type": "noul", "noul": 0.85 if suitable else 0.25, "decision": suitable},
        "refurbish_vs_replace": {"type": "choice", "choice": refurb_choice, "confidence": None},
    }


def _normalize_jev_answers(raw_answers: dict[str, Any], fallback_answers: dict[str, Any]) -> dict[str, Any]:
    """Normalize Jev answers into uniform decision objects without discarding confidence/probabilities."""
    out: dict[str, Any] = {}
    for q_key, fb in fallback_answers.items():
        ans = raw_answers.get(q_key)
        if not isinstance(ans, dict):
            out[q_key] = fb
            continue
        q_type = ans.get("type") or fb.get("type")
        if q_type == "choice":
            out[q_key] = {
                "type": "choice",
                "choice": ans.get("choice") or fb.get("choice"),
                "confidence": ans.get("confidence"),
                "probabilities": ans.get("probabilities"),
            }
        elif q_type == "score":
            sc = ans.get("score")
            idx = max(0, min(4, int(round(float(sc))))) if sc is not None else int(fb.get("score", 0))
            out[q_key] = {
                "type": "score",
                "score": float(sc) if sc is not None else fb.get("score"),
                "label": _SCORE_LABELS[idx],
                "confidence": ans.get("confidence"),
                "probabilities": ans.get("probabilities"),
                "legend": ans.get("legend"),
            }
        elif q_type == "noul":
            prob = ans.get("noul")
            prob_f = float(prob) if prob is not None else float(fb.get("noul", 0.5))
            out[q_key] = {
                "type": "noul",
                "noul": round(prob_f, 4),
                "decision": prob_f >= 0.5,
            }
        else:
            out[q_key] = fb
    return out


def _build_recommendations_from_decisions(
    decisions: dict[str, Any],
    state: dict[str, Any],
    pm_result: dict[str, Any],
) -> list[dict[str, Any]]:
    """Convert decisions + component predictions into actionable maintenance recommendations."""
    recs: list[dict[str, Any]] = []
    priority_choice = (decisions.get("highest_maintenance_priority") or {}).get("choice", "routine_monitoring")
    risk_score_obj = decisions.get("maintenance_risk_level") or {}
    risk_label = risk_score_obj.get("label", "low")
    maint_30d = bool((decisions.get("preventive_maintenance_30_days") or {}).get("decision"))

    prio_level = "critical" if risk_label == "critical" else ("high" if risk_label == "high" else ("medium" if maint_30d else "low"))

    comp_key, base_action = _PRIORITY_ACTION_MAP.get(priority_choice, ("device", "Continue periodic monitoring."))
    comp_preds = {c["component_type"]: c for c in (pm_result.get("component_predictions") or [])}

    # Primary recommendation from decision engine
    primary_prob = (comp_preds.get(comp_key) or {}).get("failure_probability")
    recs.append({
        "component_type": comp_key,
        "recommendation_type": priority_choice,
        "priority": prio_level,
        "description": f"Highest maintenance priority identified as {priority_choice.replace('_', ' ')} (overall risk: {risk_label}).",
        "predicted_risk": primary_prob,
        "recommended_action": base_action,
        "timeframe": "Within 7–14 days" if prio_level in ("critical", "high") else ("Within 30 days" if maint_30d else "Routine (60–90 days)"),
    })

    # Component-specific recommendations when risk is moderate or higher
    for ctype, comp in comp_preds.items():
        if not comp.get("available"):
            continue
        r_lvl = comp.get("risk_level")
        if r_lvl in ("moderate", "high", "critical") and ctype != comp_key:
            recs.append({
                "component_type": ctype,
                "recommendation_type": f"{ctype}_preventive_check",
                "priority": "critical" if r_lvl == "critical" else ("high" if r_lvl == "high" else "medium"),
                "description": comp.get("predicted_future_condition") or f"{ctype.upper()} shows {r_lvl} maintenance risk.",
                "predicted_risk": comp.get("failure_probability"),
                "recommended_action": comp.get("recommended_action") or f"Inspect {ctype.upper()}.",
                "timeframe": "Within 14 days" if r_lvl in ("high", "critical") else "Within 30–45 days",
            })

    # Degradation fingerprint anomaly alert
    deg = pm_result.get("degradation_fingerprint") or {}
    if deg.get("classification") in ("Abnormal degradation", "Accelerated degradation"):
        recs.append({
            "component_type": "device",
            "recommendation_type": "degradation_trend_review",
            "priority": "high" if deg["classification"] == "Abnormal degradation" else "medium",
            "description": "; ".join(deg.get("reasons") or [deg["classification"]]),
            "predicted_risk": None,
            "recommended_action": "Run a follow-up verification scan and inspect affected subsystems.",
            "timeframe": "Within 14–30 days",
        })

    return recs


def evaluate_maintenance_decisions(
    device: dict[str, Any],
    trust_score: int,
    health_score: int,
    verification_status: str,
    flags: list[dict[str, Any]],
    pm_result: dict[str, Any],
    lifecycle_events: list[dict[str, Any]] | None = None,
    client: JevClient | None = None,
) -> dict[str, Any]:
    """
    Execute the Jev Decision Intelligence Layer over verified device state,
    falling back transparently to deterministic logic if Jev is unavailable.
    """
    state = build_jev_state(
        device=device,
        trust_score=trust_score,
        health_score=health_score,
        verification_status=verification_status,
        flags=flags,
        pm_result=pm_result,
        lifecycle_events=lifecycle_events,
    )
    questions = build_maintenance_questions()
    fallback = _deterministic_fallback_decisions(state)

    jev_client = client or JevClient()
    resp = jev_client.evaluate(state, questions)

    if resp.get("ok"):
        decisions = _normalize_jev_answers(resp.get("answers") or {}, fallback)
        jev_available = True
        engine = f"jev:{resp.get('model', 'jev-latest')}"
        status_note = f"Jev decision engine active via {resp.get('transport')}."
    else:
        decisions = fallback
        jev_available = False
        engine = "deterministic_fallback"
        status_note = resp.get("error") or "Jev API unavailable; deterministic fallback decisions active."

    recommendations = _build_recommendations_from_decisions(decisions, state, pm_result)

    return {
        "jev_available": jev_available,
        "engine": engine,
        "status_note": status_note,
        "highest_priority": (decisions.get("highest_maintenance_priority") or {}).get("choice"),
        "immediate_inspection_component": (decisions.get("immediate_inspection_component") or {}).get("choice"),
        "risk_level": (decisions.get("maintenance_risk_level") or {}).get("label"),
        "risk_score": (decisions.get("maintenance_risk_level") or {}).get("score"),
        "preventive_maintenance_30_days": bool((decisions.get("preventive_maintenance_30_days") or {}).get("decision")),
        "suitable_for_continued_usage": bool((decisions.get("suitable_for_continued_usage") or {}).get("decision")),
        "replace_battery_soon": bool((decisions.get("replace_battery_soon") or {}).get("decision")),
        "ssd_action": (decisions.get("ssd_action") or {}).get("choice"),
        "refurbish_vs_replace": (decisions.get("refurbish_vs_replace") or {}).get("choice"),
        "decisions": decisions,
        "recommendations": recommendations,
        "state_summary": state,
    }
