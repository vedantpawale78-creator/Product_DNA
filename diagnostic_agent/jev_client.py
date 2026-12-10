"""
jev_client.py – Optional advisory TypeSafe Jev decision model client.

Calls OpenRouter's /api/alpha/decisions endpoint using sanitized diagnostic state
and precomputed metrics. Never raises and never alters deterministic scores.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

import requests

import config

JEV_API_URL = "https://openrouter.ai/api/alpha/decisions"
DEFAULT_JEV_MODEL = "typesafe/jev-1.14"
JEV_TIMEOUT_SECONDS = 8

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_DEV_ID_RE = re.compile(r"\b(?:DEV|PDNA)-[A-Za-z0-9_-]{4,}\b", re.IGNORECASE)
_SERIAL_RE = re.compile(
    r"\b(?:S/N|SN|serial(?:\s*(?:no\.?|number))?)[:#\s-]*[A-Za-z0-9._-]{3,}\b",
    re.IGNORECASE,
)
_PAREN_SERIAL_RE = re.compile(r"\((?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{5,}\)")


def _sanitize_text(text: Any, max_len: int = 180) -> str:
    """Strip emails, MAC addresses, device IDs, and serial numbers from text."""
    s = str(text or "").strip()
    if not s:
        return ""
    s = _EMAIL_RE.sub("[redacted-email]", s)
    s = _MAC_RE.sub("[redacted-mac]", s)
    s = _UUID_RE.sub("[redacted-id]", s)
    s = _DEV_ID_RE.sub("[redacted-id]", s)
    s = _SERIAL_RE.sub("[redacted-serial]", s)
    s = _PAREN_SERIAL_RE.sub("([redacted-serial])", s)
    if len(s) > max_len:
        s = s[: max_len - 3].rstrip() + "..."
    return s


def _parse_pct(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"(-?\d+(?:\.\d+)?)\s*%", str(value))
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            return None
    return None


def _days_since(ts: Any, now: datetime) -> int | None:
    if not ts or not isinstance(ts, str):
        return None
    try:
        parsed = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return max(0, (now - parsed).days)
    except Exception:
        return None


def _precompute_battery_metrics(flags: list[dict[str, Any]]) -> dict[str, float] | None:
    for f in flags:
        if not isinstance(f, dict):
            continue
        if (f.get("component") or "").lower() == "battery" and f.get("type") == "battery_degradation":
            base_pct = _parse_pct(f.get("baseline_value"))
            curr_pct = _parse_pct(f.get("current_value"))
            if base_pct is not None and curr_pct is not None:
                return {
                    "baseline_health_pct": round(base_pct, 2),
                    "current_health_pct": round(curr_pct, 2),
                    "health_delta_pct": round(curr_pct - base_pct, 2),
                    "health_loss_pct": round(base_pct - curr_pct, 2),
                }
    return None


def _build_sanitized_state(
    flags: list[dict[str, Any]] | None,
    tamper_events: list[dict[str, Any]] | None,
    lifecycle_events: list[dict[str, Any]] | None,
    consistency: dict[str, Any] | None,
    trust_score: int,
    health_score: int,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    safe_flags = flags if isinstance(flags, list) else []
    safe_tampers = tamper_events if isinstance(tamper_events, list) else []
    safe_lifecycle = lifecycle_events if isinstance(lifecycle_events, list) else []
    safe_consistency = consistency if isinstance(consistency, dict) else {}

    sanitized_flags: list[dict[str, Any]] = []
    severity_counts = {"critical": 0, "warning": 0, "info": 0}
    type_counts: dict[str, int] = {}

    for f in safe_flags:
        if not isinstance(f, dict):
            continue
        sev = str(f.get("severity") or "info").lower()
        ftype = str(f.get("type") or "unknown").lower()
        if sev in severity_counts:
            severity_counts[sev] += 1
        type_counts[ftype] = type_counts.get(ftype, 0) + 1
        sanitized_flags.append({
            "component": str(f.get("component") or "unknown").lower(),
            "severity": sev,
            "change_type": ftype,
            "change_kind": str(f.get("change_kind") or "modified").lower(),
            "message": _sanitize_text(f.get("message") or ""),
        })

    sanitized_tampers: list[dict[str, Any]] = []
    tamper_status_counts: dict[str, int] = {}
    for t in safe_tampers:
        if not isinstance(t, dict):
            continue
        status = str(t.get("status") or "unknown").lower()
        tamper_status_counts[status] = tamper_status_counts.get(status, 0) + 1
        entry: dict[str, Any] = {
            "event_type": str(t.get("event_type") or "unknown").lower(),
            "status": status,
        }
        days_ago = _days_since(t.get("detected_at") or t.get("created_at"), now)
        if days_ago is not None:
            entry["days_ago"] = days_ago
        sanitized_tampers.append(entry)

    sanitized_lifecycle: list[dict[str, Any]] = []
    lifecycle_status_counts: dict[str, int] = {}
    service_days: list[int] = []
    for e in safe_lifecycle:
        if not isinstance(e, dict):
            continue
        v_status = str(e.get("verification_status") or "unknown").lower()
        lifecycle_status_counts[v_status] = lifecycle_status_counts.get(v_status, 0) + 1
        item: dict[str, Any] = {
            "event_type": str(e.get("event_type") or "unknown").lower(),
            "component": str(e.get("component") or "").lower() or None,
            "verification_status": v_status,
        }
        days_ago = _days_since(e.get("verified_at") or e.get("created_at"), now)
        if days_ago is not None:
            item["days_ago"] = days_ago
            service_days.append(days_ago)
        sanitized_lifecycle.append(item)

    state: dict[str, Any] = {
        "trust_score": trust_score,
        "health_score": health_score,
        "score_gap": trust_score - health_score,
        "consistency_status": str(safe_consistency.get("status") or "unknown"),
        "explained_components": [
            _sanitize_text(c, max_len=60)
            for c in (safe_consistency.get("explained_components") or [])
        ],
        "unexplained_components": [
            _sanitize_text(c, max_len=60)
            for c in (safe_consistency.get("unexplained_components") or [])
        ],
        "consistency_summary": _sanitize_text(safe_consistency.get("summary") or ""),
        "flag_counts": {
            "total": len(sanitized_flags),
            **severity_counts,
            "by_type": type_counts,
        },
        "flags": sanitized_flags,
        "tamper_summary": {
            "total": len(sanitized_tampers),
            "by_status": tamper_status_counts,
        },
        "tamper_events": sanitized_tampers,
        "lifecycle_summary": {
            "total": len(sanitized_lifecycle),
            "by_verification_status": lifecycle_status_counts,
            "days_since_last_event": min(service_days) if service_days else None,
        },
        "lifecycle_events": sanitized_lifecycle,
    }

    battery_metrics = _precompute_battery_metrics(safe_flags)
    if battery_metrics is not None:
        state["battery_metrics"] = battery_metrics

    return state


def _build_questions() -> dict[str, dict[str, Any]]:
    return {
        "change_risk": {
            "type": "score",
            "instructions": (
                "Assess the overall hardware integrity risk level for this device based on "
                "the trust score, detected hardware or security change flags, tamper event "
                "statuses, and lifecycle consistency."
            ),
            "criteria": [
                "routine, no concern",
                "minor wear or authorized service change, low concern",
                "unexplained or unverified hardware modification requiring inspection, moderate concern",
                "very likely unauthorized tampering",
            ],
        },
        "tamper_intrusion": {
            "type": "noul",
            "instructions": (
                "Evaluate whether the logged tamper events together with the detected hardware "
                "changes and service record consistency indicate real unauthorized intrusion "
                "rather than a routine authorized service."
            ),
        },
        "lifecycle_recommendation": {
            "type": "choice",
            "instructions": (
                "Select the best next lifecycle action for this device based on its trust score, "
                "health score, hardware changes, tamper statuses, and service history."
            ),
            "criteria": {
                "repair": "Device needs targeted repair, component replacement, or authorized service verification.",
                "reuse": "Device is verified and healthy enough for continued operation or internal reuse as-is.",
                "resell": "Device has strong trust and health scores with verified integrity suitable for resale.",
                "recycle": "Device has severe degradation, critical unverified faults, or end-of-life wear requiring recycling.",
            },
        },
    }


def _copy_if_present(src: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k in keys:
        if k in src:
            out[k] = src[k]
    return out


def analyse_with_jev(
    flags: list[dict[str, Any]] | None,
    tamper_events: list[dict[str, Any]] | None,
    lifecycle_events: list[dict[str, Any]] | None,
    consistency: dict[str, Any] | None,
    trust_score: int,
    health_score: int,
) -> dict[str, Any] | None:
    """
    Query the TypeSafe Jev decision model as an advisory layer.
    Returns None if JEV_API_KEY is unset or on any request/parse error.
    """
    api_key = (getattr(config, "JEV_API_KEY", "") or "").strip()
    if not api_key:
        return None

    model = (getattr(config, "JEV_MODEL", "") or "").strip() or DEFAULT_JEV_MODEL

    try:
        state = _build_sanitized_state(
            flags=flags,
            tamper_events=tamper_events,
            lifecycle_events=lifecycle_events,
            consistency=consistency,
            trust_score=trust_score,
            health_score=health_score,
        )
        payload = {
            "model": model,
            "state": state,
            "questions": _build_questions(),
        }
        resp = requests.post(
            JEV_API_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=JEV_TIMEOUT_SECONDS,
        )
        if resp.status_code != 200:
            return None

        data = resp.json()
        if not isinstance(data, dict):
            return None

        answers = (
            data.get("answers")
            or data.get("decisions")
            or data.get("results")
            or data
        )
        if not isinstance(answers, dict):
            return None

        raw_risk = answers.get("change_risk")
        raw_tamper = answers.get("tamper_intrusion")
        raw_lifecycle = answers.get("lifecycle_recommendation")

        if not isinstance(raw_risk, dict) or "score" not in raw_risk:
            return None
        if not isinstance(raw_tamper, dict) or "noul" not in raw_tamper:
            return None
        noul_val = raw_tamper.get("noul")
        if isinstance(noul_val, bool) or not isinstance(noul_val, (int, float)):
            return None
        if not isinstance(raw_lifecycle, dict) or "choice" not in raw_lifecycle:
            return None

        change_risk = _copy_if_present(
            raw_risk, ("score", "confidence", "legend", "probabilities")
        )
        tamper_intrusion = _copy_if_present(
            raw_tamper, ("noul", "confidence", "probabilities")
        )
        tamper_intrusion["noul"] = float(noul_val)
        lifecycle_rec = _copy_if_present(
            raw_lifecycle, ("choice", "confidence", "probabilities")
        )

        return {
            "change_risk": change_risk,
            "tamper_intrusion": tamper_intrusion,
            "lifecycle_recommendation": lifecycle_rec,
            "engine": "jev",
            "model": model,
        }
    except Exception:
        return None
