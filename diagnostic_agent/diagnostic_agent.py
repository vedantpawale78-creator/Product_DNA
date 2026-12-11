"""
diagnostic_agent.py – Core ProductDNA Diagnostic Agent & Shared Pipeline.

Manufacturer-first verification:
  - Matches the local machine against the manufacturer-registered passport
    (by explicit device_id, deterministic device_id, or hardware serial number).
  - Never fabricates an unverified manufacturer record if the device is not
    registered (returns 'Not Registered').
  - Preserves original_hardware / baseline_snapshot across all normal scans.
"""

from __future__ import annotations

import re
import sys
from datetime import datetime, timezone
from typing import Any

try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from hardware import collect_snapshot
from baseline import (
    generate_device_id,
    extract_hardware_serial,
    lookup_registered_device,
    get_baseline_snapshot,
    update_device_status,
    rebaseline_device,
)
from comparison import assess_components
from tamper import (
    get_sensor,
    make_tamper_event,
    record_tamper_event,
    update_tamper_result,
)
from trust_score import calculate_trust_score
from rul import estimate_rul, estimate_health_score
from ai_analysis import AnalysisContext, analyse
from jev_client import analyse_with_jev
from nemotron_features import build_plain_summary
from supabase_client import get_client
from config import DEVICE_NICKNAME


# ──────────────────────────────────────────────────────────────
# Supabase Helpers
# ──────────────────────────────────────────────────────────────

def _insert_scan(
    device_id: str,
    snapshot: dict,
    flags: list,
    scan_type: str = "verification",
    triggered_by: str | None = None,
) -> str | None:
    payload: dict[str, Any] = {
        "device_id": device_id,
        "snapshot": snapshot,
        "flags": flags,
        "scan_type": scan_type,
    }
    if triggered_by:
        payload["triggered_by"] = triggered_by

    try:
        resp = get_client().table("scans").insert(payload).execute()
        rows = resp.data or []
        return rows[0]["id"] if rows else None
    except Exception as e:
        print(f"[agent] Error inserting scan: {e}")
        return None


def _insert_trust_score(
    device_id: str,
    score: int,
    breakdown: list,
    rul_months: int | None,
    analysis: dict,
    scan_id: str | None = None,
    health_score: int | None = None,
) -> None:
    payload: dict[str, Any] = {
        "device_id": device_id,
        "score": score,
        "breakdown": breakdown,
        "rul_months": rul_months,
        "analysis": analysis,
    }
    if scan_id:
        payload["scan_id"] = scan_id
    if health_score is not None:
        payload["health_score"] = health_score

    try:
        get_client().table("trust_scores").insert(payload).execute()
    except Exception as e:
        print(f"[agent] Error inserting trust score: {e}")


def _fetch_previous_scores(device_id: str, limit: int = 5) -> list[int]:
    try:
        resp = (
            get_client()
            .table("trust_scores")
            .select("score")
            .eq("device_id", device_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return [r["score"] for r in (resp.data or [])]
    except Exception:
        return []


def _fetch_lifecycle_events(device_id: str, limit: int = 30) -> list[dict]:
    try:
        resp = (
            get_client()
            .table("lifecycle_events")
            .select("*")
            .eq("device_id", device_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []
    except Exception:
        return []


# ──────────────────────────────────────────────────────────────
# Verification Status Mapping
# ──────────────────────────────────────────────────────────────

VERIFICATION_LABELS = {
    "verified": "Original Hardware Verified",
    "hardware_modified": "Hardware Modified",
    "tamper_alert": "Hardware Modified",
    "verification_pending": "Verification Pending",
    "not_registered": "Not Registered",
}


def _determine_verification_status(
    flags: list[dict],
    component_results: list[dict[str, str]],
    tamper_events: list[dict],
    verified_components: set[str],
    has_pending_service: bool,
) -> str:
    hw_flags = [
        f for f in flags
        if f.get("type") in ("hardware_change", "security_change")
    ]
    unexplained = [
        f for f in hw_flags
        if (f.get("component") or "").lower() not in verified_components
    ]
    has_tamper_change = any(e.get("status") == "verified_change" for e in tamper_events)
    has_tamper_unverified = any(e.get("status") == "unverified" for e in tamper_events)

    if has_tamper_change or unexplained:
        return "hardware_modified"
    if has_pending_service or has_tamper_unverified:
        return "verification_pending"

    # If all core components are unverifiable (missing identifiers), do not claim verified
    verifiable_count = sum(1 for r in component_results if r.get("status") == "verified")
    if component_results and verifiable_count == 0:
        return "verification_pending"

    return "verified"


# ──────────────────────────────────────────────────────────────
# Core Diagnostic Scan Pipeline
# ──────────────────────────────────────────────────────────────

def run_diagnostic_scan(
    tamper_event_input: dict | None = None,
    scan_type: str = "verification",
    triggered_by: str | None = None,
    explicit_device_id: str | None = None,
    snapshot_override: dict | None = None,
    existing_tamper_event: dict | None = None,
) -> dict[str, Any]:
    """
    Collect hardware, match against the manufacturer-registered passport,
    compare with original baseline, compute trust/health/RUL/AI, and persist.
    """
    snapshot = snapshot_override if snapshot_override is not None else collect_snapshot()
    candidate_id = explicit_device_id or generate_device_id(snapshot)
    hw_serial = extract_hardware_serial(snapshot)

    device = lookup_registered_device(snapshot, explicit_device_id=explicit_device_id)
    if not device:
        return {
            "ok": False,
            "registered": False,
            "device_id": candidate_id,
            "serial_number": hw_serial,
            "verification_status": "not_registered",
            "verification_label": "Not Registered",
            "error": (
                "Device is not registered by its manufacturer in ProductDNA. "
                "Ask the manufacturer to register it or submit a registration request."
            ),
            "snapshot": snapshot,
        }

    device_id = device["device_id"]
    baseline_snapshot = get_baseline_snapshot(device_id) or {}
    flags, component_results = assess_components(baseline_snapshot, snapshot)

    lifecycle_events = _fetch_lifecycle_events(device_id)
    verified_components = {
        (e.get("component") or "").lower()
        for e in lifecycle_events
        if e.get("verification_status") == "verified" and e.get("component")
    }
    has_pending_service = any(
        e.get("verification_status") == "verification_pending"
        for e in lifecycle_events
    )

    recorded_tamper: dict | None = existing_tamper_event
    if recorded_tamper is None and tamper_event_input:
        recorded_tamper = record_tamper_event(device_id, tamper_event_input)

    scan_id = _insert_scan(
        device_id,
        snapshot,
        flags,
        scan_type="tamper_triggered" if recorded_tamper else scan_type,
        triggered_by=triggered_by,
    )

    hw_changed = any(
        f.get("type") in ("hardware_change", "security_change")
        for f in flags
    )
    changed_components = sorted({
        f.get("component", "unknown")
        for f in flags
        if f.get("type") in ("hardware_change", "security_change")
    })

    tamper_events_this_scan: list[dict] = []
    if recorded_tamper:
        new_tamper_status = "verified_change" if hw_changed else "verified_no_change"
        outcome = (
            "tampering_detected_changes_found"
            if hw_changed
            else "tampering_detected_no_changes"
        )
        if recorded_tamper.get("id"):
            update_tamper_result(
                recorded_tamper["id"],
                new_status=new_tamper_status,
                scan_id=scan_id,
                changed_components=changed_components,
                flags=flags,
                existing_metadata=recorded_tamper.get("metadata"),
                processing_status="completed",
                verification_outcome=outcome,
            )
        recorded_tamper["status"] = new_tamper_status
        recorded_tamper["scan_id"] = scan_id
        recorded_tamper["processing_status"] = "completed"
        recorded_tamper["verification_outcome"] = outcome
        tamper_events_this_scan = [recorded_tamper]

    verification_status = _determine_verification_status(
        flags,
        component_results,
        tamper_events_this_scan,
        verified_components,
        has_pending_service,
    )
    update_device_status(device_id, verification_status)

    prev_scores = _fetch_previous_scores(device_id)
    score, breakdown = calculate_trust_score(
        flags, tamper_events_this_scan, is_baseline=False, verified_components=verified_components
    )
    health_score = estimate_health_score(snapshot, flags)
    baseline_created_at = device.get("manufacturing_date") or device.get("created_at")
    rul_months, rul_factors = estimate_rul(snapshot, flags, baseline_created_at)

    analysis_ctx = AnalysisContext(
        snapshot=snapshot,
        flags=flags,
        tamper_events=tamper_events_this_scan,
        trust_score=score,
        rul_months=rul_months,
        baseline_created_at=baseline_created_at,
        previous_scores=list(reversed(prev_scores)),
        lifecycle_events=lifecycle_events,
        health_score=health_score,
    )
    analysis = analyse(analysis_ctx)
    jev_result = analyse_with_jev(
        flags=flags,
        tamper_events=tamper_events_this_scan,
        lifecycle_events=lifecycle_events,
        consistency=analysis.get("consistency_analysis"),
        trust_score=score,
        health_score=health_score,
    )
    if jev_result is not None:
        analysis["jev"] = jev_result
    analysis["plain_summary"] = build_plain_summary(
        verification_status=verification_status,
        flags=flags,
        verified_components=verified_components,
        score=score,
        health_score=health_score,
        rul_months=rul_months,
        jev_analysis=analysis.get("jev"),
    )
    analysis["rul_factors"] = rul_factors
    analysis["component_verification"] = component_results

    _insert_trust_score(
        device_id, score, breakdown, rul_months, analysis, scan_id=scan_id, health_score=health_score
    )

    return {
        "ok": True,
        "registered": True,
        "device_id": device_id,
        "nickname": device.get("nickname", DEVICE_NICKNAME),
        "is_baseline": False,
        "scan_id": scan_id,
        "score": score,
        "health_score": health_score,
        "rul_months": rul_months,
        "verification_status": verification_status,
        "verification_label": VERIFICATION_LABELS.get(verification_status, verification_status),
        "component_verification": component_results,
        "flags": flags,
        "breakdown": breakdown,
        "analysis": analysis,
        "tamper_event": recorded_tamper,
        "changed_components": changed_components,
        "snapshot": snapshot,
    }


def run_tamper_workflow(
    event_type: str = "enclosure_opened",
    source: str = "software_simulation",
    note: str | None = None,
    triggered_by: str | None = None,
    explicit_device_id: str | None = None,
) -> dict[str, Any]:
    """Execute the 6-step software tamper detection workflow."""
    event = make_tamper_event(
        event_type=event_type,
        source=source,
        metadata={
            "note": note or "Software-simulated tamper event (physical sensor slot ready).",
            "simulated": True,
        },
    )
    return run_diagnostic_scan(
        tamper_event_input=event,
        scan_type="tamper_triggered",
        triggered_by=triggered_by,
        explicit_device_id=explicit_device_id,
    )


SCAN_VERIFIABLE_COMPONENTS = {
    "ram",
    "storage",
    "battery",
    "gpu",
    "cpu",
    "motherboard",
    "bios",
}


def _norm_spec_text(text: str) -> str:
    s = (text or "").strip().lower()
    s = re.sub(r"(\d+)\.0+(\b|[a-z])", r"\1\2", s)
    s = re.sub(r"\s+", "", s)
    return s


def _component_snapshot_texts(snapshot: dict, target_comp: str) -> list[str]:
    if not snapshot:
        return []
    if target_comp == "cpu":
        cpu = snapshot.get("cpu") or {}
        return [str(cpu.get("model") or ""), f"{cpu.get('physical_cores') or ''} cores"]
    if target_comp == "ram":
        ram_entries = snapshot.get("ram") or []
        if not ram_entries:
            return []
        summary = ram_entries[0].get("summary") or {}
        modules = ram_entries[0].get("modules") or []
        cap = summary.get("installed_gb") or summary.get("total_gb")
        vals = [f"{cap} GB"] if cap is not None else []
        for m in modules:
            vals.append(
                f"{m.get('capacity_gb', '')}GB {m.get('manufacturer', '')} "
                f"{m.get('part_number', '')} {m.get('serial_number', '')} {m.get('type', '')}"
            )
        return vals
    if target_comp == "storage":
        disks = snapshot.get("disks") or []
        if not disks:
            return []
        vals: list[str] = []
        for d in disks[0].get("physical_drives") or []:
            vals.append(f"{d.get('model', '')} {d.get('size_gb', '')} GB {d.get('serial', '')}")
        return vals
    if target_comp == "gpu":
        gpus = snapshot.get("gpus") or ([snapshot["gpu"]] if snapshot.get("gpu") else [])
        return [str(g.get("name") or "") for g in gpus if isinstance(g, dict)]
    if target_comp == "motherboard":
        mb = snapshot.get("motherboard") or {}
        return [str(mb.get("product") or ""), str(mb.get("serial") or ""), str(mb.get("manufacturer") or "")]
    if target_comp == "bios":
        bios = snapshot.get("bios") or {}
        return [str(bios.get("version") or ""), str(bios.get("manufacturer") or ""), str(bios.get("serial") or "")]
    if target_comp == "battery":
        bat = snapshot.get("battery") or {}
        return [str(bat.get("manufacturer") or ""), f"{bat.get('design_capacity_mwh') or ''} mWh"]
    return []


def _spec_matches(
    expected_val: str,
    matching_flags: list[dict],
    snapshot: dict,
    target_comp: str,
) -> bool:
    exp_raw = (expected_val or "").strip().lower()
    exp_norm = _norm_spec_text(expected_val)
    if not exp_norm:
        return True

    candidates: list[str] = []
    for f in matching_flags:
        candidates.append(str(f.get("current_value") or ""))
        candidates.append(str(f.get("message") or ""))
    candidates.extend(_component_snapshot_texts(snapshot, target_comp))

    for cand in candidates:
        if not cand:
            continue
        if exp_norm in _norm_spec_text(cand):
            return True

    # Fallback: all alphanumeric tokens >= 2 chars appear in combined candidate text
    tokens = [t for t in re.findall(r"[a-z0-9]+", exp_raw) if len(t) >= 2]
    combined = " ".join(candidates).lower()
    combined_norm = _norm_spec_text(combined)
    if tokens and all((t in combined or _norm_spec_text(t) in combined_norm) for t in tokens):
        return True

    return False


def verify_lifecycle_update(
    lifecycle_event_id: str,
    run_fresh_scan: bool = True,
    triggered_by: str | None = None,
    snapshot_override: dict | None = None,
) -> dict[str, Any]:
    """
    Verify and validate a submitted repair/upgrade/replacement lifecycle record against
    a hardware scan compared with the manufacturer's original hardware profile.
    """
    resp = (
        get_client()
        .table("lifecycle_events")
        .select("*")
        .eq("id", lifecycle_event_id)
        .limit(1)
        .execute()
    )
    rows = resp.data or []
    if not rows:
        return {"ok": False, "error": "Lifecycle event not found."}

    event = rows[0]
    device_id = event["device_id"]
    target_comp = (event.get("component") or "").strip().lower()
    expected_val = (event.get("new_value") or "").strip()
    meta = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    part_changed = event.get("part_changed")
    if part_changed is None:
        part_changed = meta.get("part_changed")
    if part_changed is None:
        part_changed = bool(target_comp)

    component_results: list[dict[str, str]] = []
    snapshot: dict[str, Any] = {}

    if run_fresh_scan:
        scan_result = run_diagnostic_scan(
            scan_type="repair_verification",
            triggered_by=triggered_by,
            explicit_device_id=device_id,
            snapshot_override=snapshot_override,
        )
        if not scan_result.get("ok"):
            return scan_result
        flags = scan_result["flags"]
        scan_id = scan_result["scan_id"]
        component_results = scan_result.get("component_verification") or []
        snapshot = scan_result.get("snapshot") or {}
    else:
        s_resp = (
            get_client()
            .table("scans")
            .select("id, flags, snapshot")
            .eq("device_id", device_id)
            .order("created_at", desc=True)
            .limit(1)
            .execute()
        )
        s_rows = s_resp.data or []
        if not s_rows:
            return {"ok": False, "error": "No scan available for this device."}
        flags = s_rows[0].get("flags") or []
        scan_id = s_rows[0]["id"]
        snapshot = s_rows[0].get("snapshot") or {}
        if snapshot:
            _, component_results = assess_components(get_baseline_snapshot(device_id) or {}, snapshot)

    hw_flags = [
        f for f in flags
        if f.get("type") in ("hardware_change", "security_change")
    ]
    matching_flags = [
        f for f in flags
        if (f.get("component") or "").strip().lower() == target_comp
        and f.get("type") in ("hardware_change", "firmware_update", "security_change")
    ]
    comp_res = next(
        (r for r in component_results if (r.get("component") or "").strip().lower() == target_comp),
        None,
    )

    matched = False
    verifiable = True
    validation_outcome = "not_detected"
    new_status = "verification_pending"
    notes = ""

    if not part_changed:
        if not hw_flags:
            matched = True
            new_status = "verified"
            validation_outcome = "validated"
            notes = "Quick Scan validated: no hardware parts were changed compared to manufacturer baseline."
        else:
            changed_comps = ", ".join(sorted({(f.get("component") or "unknown").upper() for f in hw_flags}))
            matched = False
            new_status = "rejected"
            validation_outcome = "mismatch"
            notes = (
                f"Quick Scan mismatch: repair record stated 'No Part Changed', "
                f"but hardware scan detected changes in {changed_comps}."
            )
    elif not target_comp or target_comp not in SCAN_VERIFIABLE_COMPONENTS:
        verifiable = False
        matched = False
        new_status = "not_applicable"
        validation_outcome = "not_verifiable"
        comp_label = target_comp.upper() if target_comp else "Unspecified part"
        notes = (
            f"Quick Scan completed: {comp_label} cannot be verified automatically via OS hardware scan. "
            "Repair record saved with service center details."
        )
    elif comp_res and comp_res.get("status") == "unverifiable" and not matching_flags:
        verifiable = False
        matched = False
        new_status = "not_applicable"
        validation_outcome = "not_verifiable"
        notes = (
            f"Quick Scan could not verify {target_comp.upper()}: "
            f"{comp_res.get('detail', 'hardware identifiers unavailable in OS telemetry.')}"
        )
    elif matching_flags:
        if not expected_val or _spec_matches(expected_val, matching_flags, snapshot, target_comp):
            matched = True
            new_status = "verified"
            validation_outcome = "validated"
            detected_desc = "; ".join(f.get("current_value") or f.get("message", "") for f in matching_flags)
            notes = (
                f"Quick Scan validated: detected {target_comp.upper()} change ({detected_desc})"
                + (f" matching '{expected_val}'." if expected_val else ".")
            )
        else:
            curr_vals = ", ".join(f.get("current_value") or f.get("message", "") for f in matching_flags)
            matched = False
            new_status = "rejected"
            validation_outcome = "mismatch"
            notes = (
                f"Quick Scan mismatch: detected {target_comp.upper()} change ({curr_vals}), "
                f"which does not match submitted spec '{expected_val}'."
            )
    else:
        matched = False
        new_status = "verification_pending"
        validation_outcome = "not_detected"
        curr_detail = comp_res.get("detail") if comp_res else "matches factory baseline"
        notes = (
            f"Quick Scan did not detect any change in {target_comp.upper()} "
            f"(detected: {curr_detail}). Remains Verification Pending."
        )

    update_payload: dict[str, Any] = {
        "verification_status": new_status,
        "verification_notes": notes,
        "verified_scan_id": scan_id,
    }
    if matched:
        update_payload["verified_at"] = datetime.now(timezone.utc).isoformat()

    get_client().table("lifecycle_events").update(update_payload).eq("id", lifecycle_event_id).execute()

    if matched or new_status in ("not_applicable", "rejected"):
        run_diagnostic_scan(
            scan_type="repair_verification",
            triggered_by=triggered_by,
            explicit_device_id=device_id,
            snapshot_override=snapshot_override or snapshot or None,
        )

    return {
        "ok": True,
        "lifecycle_event_id": lifecycle_event_id,
        "verification_status": new_status,
        "matched": matched,
        "verifiable": verifiable,
        "validation_outcome": validation_outcome,
        "notes": notes,
        "scan_id": scan_id,
    }


def authorize_rebaseline(
    device_id: str,
    actor_id: str | None = None,
    actor_email: str | None = None,
    actor_role: str = "service_center",
    reason: str = "Authorized verification baseline refresh after verified service",
) -> dict[str, Any]:
    """Perform an authorized baseline update while preserving original_hardware."""
    allowed_roles = {"manufacturer", "service_center"}
    if actor_role not in allowed_roles:
        return {"ok": False, "error": f"Role '{actor_role}' is not authorized to re-baseline devices."}

    snap = collect_snapshot()
    dev = lookup_registered_device(snap, explicit_device_id=device_id)
    if not dev or dev["device_id"] != device_id:
        return {"ok": False, "error": "Local hardware does not match target device_id."}

    ok = rebaseline_device(
        device_id=device_id,
        snapshot=snap,
        actor_id=actor_id,
        actor_email=actor_email,
        actor_role=actor_role,
        reason=reason,
    )
    if not ok:
        return {"ok": False, "error": "Failed to update baseline in Supabase."}

    res = run_diagnostic_scan(
        scan_type="rebaseline",
        triggered_by=actor_id,
        explicit_device_id=device_id,
        snapshot_override=snap,
    )
    return {"ok": True, "device_id": device_id, "scan": res}


# ──────────────────────────────────────────────────────────────
# CLI Entry Point
# ──────────────────────────────────────────────────────────────

def _safe_print(text: str) -> None:
    try:
        print(text)
    except UnicodeEncodeError:
        print(text.encode("ascii", errors="replace").decode("ascii"))


def _print_summary(result: dict[str, Any]) -> None:
    sep = "-" * 62
    _safe_print(f"\n{sep}")
    _safe_print("  ProductDNA – Intelligent Digital Product Passport Agent")
    _safe_print(sep)
    if not result.get("registered", True):
        _safe_print(f"  Status       : {result.get('verification_label', 'Not Registered')}")
        _safe_print(f"  Candidate ID : {result.get('device_id')}")
        _safe_print(f"  Serial       : {result.get('serial_number') or 'Unavailable'}")
        _safe_print(f"\n  {result.get('error')}")
        _safe_print(f"{sep}\n")
        return

    _safe_print(f"  Device       : {result['nickname']}")
    _safe_print(f"  ID           : {result['device_id']}")
    _safe_print(f"  Time         : {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
    _safe_print(f"  Verification : {result.get('verification_label', result['verification_status'])}")
    _safe_print(sep)
    _safe_print(f"  Trust Score       : {result['score']} / 100")
    _safe_print(f"  Health Score (est): {result['health_score']} / 100 ({result['analysis'].get('health_status', 'Unknown')})")
    if result["rul_months"] is not None:
        _safe_print(f"  RUL (estimated)   : ~{result['rul_months']} months")
    _safe_print(f"\n  Summary: {result['analysis'].get('summary', '')}")
    for f in result.get("flags") or []:
        _safe_print(f"    [!] [{f.get('severity', '?').upper()}] {f.get('component', '?')}: {f.get('message', '')}")
    _safe_print(f"\n{sep}\n")


def main() -> None:
    print("[agent] ProductDNA agent starting...")
    sensor = get_sensor(sys.argv[1:])
    tamper_event = sensor.poll()
    result = run_diagnostic_scan(
        tamper_event_input=tamper_event,
        scan_type="tamper_triggered" if tamper_event else "verification",
    )
    _print_summary(result)


if __name__ == "__main__":
    main()
