"""
ai_analysis.py – ProductDNA Intelligent Analysis Engine.

Provides:
  - Device Health Score (0-100, estimated)
  - Remaining Useful Life (RUL) summary & confidence (estimated)
  - Predictive maintenance recommendations
  - Suspicious hardware modification analysis
  - Hardware change consistency analysis (comparing detected changes vs lifecycle records)
  - Clear distinction between MEASURED metrics and ESTIMATED metrics

Supports optional Cloud LLM enhancement (Gemini or OpenAI if API keys are configured)
with an automatic, zero-dependency local AI/statistical fallback so the project
never depends on paid external APIs.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from config import GEMINI_API_KEY, OPENAI_API_KEY
from rul import estimate_health_score


class AnalysisContext:
    """All inputs required by the ProductDNA AI analysis engine."""

    def __init__(
        self,
        snapshot: dict,
        flags: list[dict],
        tamper_events: list[dict],
        trust_score: int,
        rul_months: int | None,
        baseline_created_at: str | None = None,
        previous_scores: list[int] | None = None,
        lifecycle_events: list[dict] | None = None,
        health_score: int | None = None,
    ):
        self.snapshot = snapshot
        self.flags = flags
        self.tamper_events = tamper_events
        self.trust_score = trust_score
        self.rul_months = rul_months
        self.baseline_created_at = baseline_created_at
        self.previous_scores = previous_scores or []
        self.lifecycle_events = lifecycle_events or []
        self.health_score = (
            health_score
            if health_score is not None
            else estimate_health_score(snapshot, flags)
        )


def _health_label(score: int) -> str:
    if score >= 90:
        return "Excellent"
    if score >= 75:
        return "Good"
    if score >= 55:
        return "Fair"
    if score >= 35:
        return "Poor"
    return "Critical"


def _extract_measured_metrics(snapshot: dict) -> dict[str, Any]:
    batt = snapshot.get("battery", {}) or {}
    ram_sum = (snapshot.get("ram") or [{}])[0].get("summary", {}) if snapshot.get("ram") else {}
    disks = (snapshot.get("disks") or [{}])[0] if snapshot.get("disks") else {}
    smart = disks.get("smart_drives", [])
    sec = snapshot.get("security", {}) or {}

    return {
        "battery_health_pct": batt.get("health_pct"),
        "battery_cycle_count": batt.get("cycle_count"),
        "ram_installed_gb": ram_sum.get("installed_gb"),
        "storage_smart_health": [s.get("health_status") for s in smart] if smart else [],
        "tpm_present": sec.get("tpm_present"),
        "secure_boot_enabled": sec.get("secure_boot_enabled"),
    }


def _check_change_consistency(flags: list[dict], lifecycle_events: list[dict]) -> dict[str, Any]:
    """
    Compare detected hardware-change flags against recorded repair/upgrade/replacement
    lifecycle events to assess whether changes are explained by authorized service.
    """
    hw_flags = [
        f for f in flags
        if f.get("type") in ("hardware_change", "security_change")
    ]
    if not hw_flags:
        return {
            "status": "consistent",
            "summary": "All physical components match the registered baseline; no unexplained modifications.",
            "explained_components": [],
            "unexplained_components": [],
        }

    service_events = [
        e for e in lifecycle_events
        if e.get("event_type") in ("hardware_upgrade", "repair", "component_replacement", "rebaseline")
    ]
    verified_comps = {
        (e.get("component") or "").lower()
        for e in service_events
        if e.get("verification_status") == "verified"
    }
    pending_comps = {
        (e.get("component") or "").lower()
        for e in service_events
        if e.get("verification_status") == "verification_pending"
    }

    explained: list[str] = []
    unexplained: list[str] = []
    for f in hw_flags:
        comp = (f.get("component") or "unknown").lower()
        if comp in verified_comps:
            explained.append(comp)
        elif comp in pending_comps:
            explained.append(f"{comp} (pending service verification)")
        else:
            unexplained.append(comp)

    if unexplained and not explained:
        status = "inconsistent"
        summary = (
            f"Detected changes in {', '.join(sorted(set(unexplained)))} have no matching "
            "authorized repair or upgrade record."
        )
    elif unexplained:
        status = "partially_consistent"
        summary = (
            f"Some changes match service logs, but {', '.join(sorted(set(unexplained)))} "
            "lack authorization records."
        )
    else:
        status = "consistent_with_service"
        summary = "All detected hardware changes correspond to logged service or upgrade records."

    return {
        "status": status,
        "summary": summary,
        "explained_components": sorted(set(explained)),
        "unexplained_components": sorted(set(unexplained)),
    }


def _run_local_analysis(ctx: AnalysisContext) -> dict[str, Any]:
    """Deterministic + statistical local AI analysis engine (zero external API required)."""
    recommendations: list[str] = []
    suspicious: list[str] = []

    trust = ctx.trust_score
    health_score = ctx.health_score
    flags = ctx.flags
    battery = ctx.snapshot.get("battery", {}) or {}
    disks = ctx.snapshot.get("disks", []) or []
    sec = ctx.snapshot.get("security", {}) or {}

    consistency = _check_change_consistency(flags, ctx.lifecycle_events)

    # Combined health label reflects both physical health & integrity
    effective_score = round((health_score * 0.55) + (trust * 0.45))
    health_status = _health_label(effective_score)

    critical_flags = [f for f in flags if f.get("severity") == "critical"]
    warning_flags = [f for f in flags if f.get("severity") == "warning"]
    tamper_unverified = [e for e in ctx.tamper_events if e.get("status") == "unverified"]
    tamper_changed = [e for e in ctx.tamper_events if e.get("status") == "verified_change"]

    summary_parts: list[str] = []
    if not flags and not tamper_unverified and not tamper_changed:
        summary_parts.append(
            "Hardware remains consistent with the registered baseline with no unexplained modifications."
        )
    else:
        if critical_flags:
            comps = sorted({f.get("component", "unknown").upper() for f in critical_flags})
            summary_parts.append(f"Critical hardware changes detected in: {', '.join(comps)}.")
        if warning_flags:
            comps = sorted({f.get("component", "unknown").upper() for f in warning_flags})
            summary_parts.append(f"Hardware or wear alerts noted in: {', '.join(comps)}.")
        if tamper_unverified or tamper_changed:
            summary_parts.append(
                "Tamper event logged; inspect verification status and hardware diff."
            )

    # Predictive maintenance recommendations
    health_pct = battery.get("health_pct")
    cycles = battery.get("cycle_count")
    if health_pct is not None:
        if health_pct < 55:
            recommendations.append(
                f"Battery capacity has degraded to {health_pct:.1f}% (measured). Plan battery replacement soon."
            )
        elif health_pct < 75:
            recommendations.append(
                f"Battery health is {health_pct:.1f}% (measured). Calibrate charge limits and monitor wear."
            )
        elif health_pct < 88:
            recommendations.append(
                f"Battery health is good ({health_pct:.1f}% measured); avoid prolonged 100% heat exposure to preserve lifespan."
            )

    if cycles is not None and cycles > 600:
        recommendations.append(
            f"Battery has reached {cycles} charge cycles (measured); expect accelerated capacity wear over the next 6–12 months."
        )

    try:
        entry = disks[0] if disks else {}
        for p in entry.get("partitions", []):
            pct = p.get("percent")
            mp = p.get("mountpoint", "")
            if pct is not None and pct > 90:
                recommendations.append(
                    f"Volume {mp} is {pct:.0f}% full (measured). Free storage space to prevent SSD write amplification."
                )
            elif pct is not None and pct > 80:
                recommendations.append(
                    f"Volume {mp} is {pct:.0f}% full (measured). Archive unused files to maintain SSD performance."
                )
        for s in entry.get("smart_drives", []):
            hs = (s.get("health_status") or "").lower()
            if hs and hs not in ("healthy", "ok", "unknown"):
                recommendations.append(
                    f"Drive '{s.get('name')}' reported SMART status '{s.get('health_status')}'. Back up data immediately."
                )
    except Exception:
        pass

    if sec.get("secure_boot_enabled") is False:
        recommendations.append("Enable UEFI Secure Boot in firmware settings to protect boot integrity.")
    if sec.get("tpm_present") is False:
        recommendations.append("TPM security module is disabled or unavailable; verify BIOS security settings.")

    if consistency["unexplained_components"]:
        recommendations.append(
            "Verify unexplained component changes with an authorized service center or submit a lifecycle update."
        )

    if not recommendations:
        recommendations.append("All monitored subsystems are healthy. Continue periodic diagnostic scans.")

    # Suspicious pattern analysis
    if consistency["status"] in ("inconsistent", "partially_consistent"):
        suspicious.append(consistency["summary"])

    if len(ctx.previous_scores) >= 2:
        prev = ctx.previous_scores[-1]
        drop = prev - trust
        if drop >= 15:
            suspicious.append(
                f"Trust score dropped by {drop} points since the previous scan ({prev} → {trust})."
            )

    if tamper_changed:
        suspicious.append(
            "A tamper trigger coincided directly with structural hardware changes against the OEM baseline."
        )
    elif tamper_unverified:
        suspicious.append(
            "Unverified tamper event recorded without physical sensor confirmation."
        )

    if critical_flags and any(f.get("component") == "motherboard" for f in critical_flags):
        suspicious.append(
            "Motherboard identity mismatch suggests board swap or cloning risk."
        )

    rul_note = (
        f"Estimated remaining useful life: ~{ctx.rul_months} months (modeled estimate from measured battery, age, and storage signals)."
        if ctx.rul_months is not None
        else "Insufficient measured wear telemetry to estimate RUL."
    )

    return {
        "health_status": health_status,
        "health_score": health_score,
        "summary": " ".join(summary_parts) or "Analysis complete.",
        "maintenance_recommendations": recommendations,
        "suspicious_patterns": suspicious,
        "consistency_analysis": consistency,
        "rul_estimate_note": rul_note,
        "measured_metrics": _extract_measured_metrics(ctx.snapshot),
        "estimated_metrics": {
            "device_health_score": health_score,
            "rul_months": ctx.rul_months,
            "confidence": "medium" if health_pct is not None else "low",
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "engine": "local_ai_engine_v2",
    }


def _try_cloud_llm(ctx: AnalysisContext, baseline_result: dict[str, Any]) -> dict[str, Any] | None:
    """
    Optional Cloud LLM enrichment using Gemini or OpenAI REST APIs when configured.
    Falls back transparently to baseline_result if keys are absent or offline.
    """
    if not GEMINI_API_KEY and not OPENAI_API_KEY:
        return None

    try:
        import requests

        prompt = (
            "You are ProductDNA's hardware diagnostics AI. Given the following JSON diagnostic summary, "
            "return STRICT JSON with keys: summary (string), maintenance_recommendations (list of 2-4 concise strings), "
            "suspicious_patterns (list of concise strings, empty if none). "
            "Clearly treat health score and RUL as estimates.\n"
            + json.dumps({
                "trust_score": ctx.trust_score,
                "estimated_health_score": ctx.health_score,
                "estimated_rul_months": ctx.rul_months,
                "flags": ctx.flags,
                "tamper_events": ctx.tamper_events,
                "consistency": baseline_result.get("consistency_analysis"),
                "measured": baseline_result.get("measured_metrics"),
            }, default=str)
        )

        text_out = None
        engine_name = baseline_result["engine"]

        if GEMINI_API_KEY:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
            )
            r = requests.post(
                url,
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=8,
            )
            if r.ok:
                data = r.json()
                text_out = data["candidates"][0]["content"]["parts"][0]["text"]
                engine_name = "gemini_cloud_llm"
        elif OPENAI_API_KEY:
            r = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
                json={
                    "model": "gpt-4o-mini",
                    "messages": [{"role": "user", "content": prompt}],
                    "response_format": {"type": "json_object"},
                },
                timeout=8,
            )
            if r.ok:
                text_out = r.json()["choices"][0]["message"]["content"]
                engine_name = "openai_cloud_llm"

        if not text_out:
            return None

        start = text_out.find("{")
        end = text_out.rfind("}")
        if start >= 0 and end > start:
            parsed = json.loads(text_out[start : end + 1])
            enriched = dict(baseline_result)
            if isinstance(parsed.get("summary"), str) and parsed["summary"].strip():
                enriched["summary"] = parsed["summary"].strip()
            if isinstance(parsed.get("maintenance_recommendations"), list):
                enriched["maintenance_recommendations"] = parsed["maintenance_recommendations"]
            if isinstance(parsed.get("suspicious_patterns"), list):
                enriched["suspicious_patterns"] = parsed["suspicious_patterns"]
            enriched["engine"] = engine_name
            return enriched
    except Exception:
        pass
    return None


def analyse(ctx: AnalysisContext) -> dict[str, Any]:
    """Run local analysis first, then optionally enrich with Cloud LLM if configured."""
    try:
        local = _run_local_analysis(ctx)
        cloud = _try_cloud_llm(ctx, local)
        return cloud if cloud is not None else local
    except Exception as e:
        return {
            "health_status": "Unknown",
            "health_score": ctx.health_score,
            "summary": f"Analysis fallback active ({e}).",
            "maintenance_recommendations": [],
            "suspicious_patterns": [],
            "consistency_analysis": {"status": "unknown", "summary": "Unavailable"},
            "rul_estimate_note": "Unavailable.",
            "measured_metrics": {},
            "estimated_metrics": {"device_health_score": ctx.health_score, "rul_months": ctx.rul_months},
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "engine": "local_ai_engine_fallback",
        }
