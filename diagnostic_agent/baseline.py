"""
baseline.py – Device ID, lookup, and baseline management for ProductDNA.

Manufacturer-first model:
  - Devices are registered by the manufacturer with an immutable original_hardware
    profile and serial_number.
  - Buyers/agents match their physical machine against the manufacturer's record
    by Device ID or persistent hardware serial number (motherboard/BIOS serial).
  - Never fabricates fake manufacturer records when a device is unregistered.
"""

from __future__ import annotations

import hashlib
import platform
import uuid
from datetime import datetime, timezone
from typing import Any

from supabase_client import get_client

IGNORED_IDS = ("", "Unknown", "To be filled by O.E.M.", "None", "Default string")


def _clean_id(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s if s and s not in IGNORED_IDS else None


def generate_device_id(snapshot: dict) -> str:
    """
    Derive a deterministic ProductDNA Device ID from persistent factory
    hardware identifiers (motherboard serial, BIOS serial, board product, CPU ID).
    Does NOT use mutable OS hostname so factory IDs match buyer machines.
    """
    mb = snapshot.get("motherboard", {}) or {}
    bios = snapshot.get("bios", {}) or {}
    cpu = snapshot.get("cpu", {}) or {}

    parts = [
        _clean_id(mb.get("serial")),
        _clean_id(bios.get("serial")),
        _clean_id(mb.get("product")),
        _clean_id(cpu.get("processor_id")),
    ]
    stable = "|".join(p for p in parts if p)

    if stable:
        h = hashlib.sha256(stable.encode()).hexdigest()
        return f"PDNA-{h[:8].upper()}-{h[8:12].upper()}-{h[12:16].upper()}"

    host = (snapshot.get("os", {}) or {}).get("hostname") or platform.node() or str(uuid.uuid4())
    h = hashlib.sha256(str(host).encode()).hexdigest()
    return f"PDNA-{h[:8].upper()}-{h[8:12].upper()}-{h[12:16].upper()}"


def extract_hardware_serial(snapshot: dict) -> str | None:
    """Extract the most reliable chassis/motherboard/BIOS serial from a snapshot."""
    mb = snapshot.get("motherboard", {}) or {}
    bios = snapshot.get("bios", {}) or {}
    return _clean_id(mb.get("serial")) or _clean_id(bios.get("serial"))


# ──────────────────────────────────────────────────────────────
# Supabase Device Lookup & Management
# ──────────────────────────────────────────────────────────────

def fetch_device(device_id: str) -> dict | None:
    """Return the device row by device_id or None."""
    try:
        resp = (
            get_client()
            .table("device")
            .select("*")
            .eq("device_id", device_id)
            .limit(1)
            .execute()
        )
        rows = resp.data or []
        return rows[0] if rows else None
    except Exception as e:
        print(f"[baseline] Error fetching device: {e}")
        return None


def fetch_device_by_serial(serial_number: str) -> dict | None:
    """Return the device row matching a factory serial number (case-insensitive)."""
    cleaned = _clean_id(serial_number)
    if not cleaned:
        return None
    try:
        resp = (
            get_client()
            .table("device")
            .select("*")
            .eq("serial_number", cleaned)
            .limit(1)
            .execute()
        )
        rows = resp.data or []
        if rows:
            return rows[0]
        # Fallback case-insensitive scan when exact case differs
        all_resp = get_client().table("device").select("*").limit(200).execute()
        for row in all_resp.data or []:
            if (row.get("serial_number") or "").strip().lower() == cleaned.lower():
                return row
        return None
    except Exception as e:
        print(f"[baseline] Error looking up serial: {e}")
        return None


def lookup_registered_device(
    snapshot: dict,
    explicit_device_id: str | None = None,
) -> dict | None:
    """
    Match the current machine against a manufacturer-registered device record.
    Priority: explicit_device_id -> deterministic device_id -> hardware serial_number.
    """
    if explicit_device_id:
        dev = fetch_device(explicit_device_id.strip())
        if dev:
            return dev

    candidate_id = generate_device_id(snapshot)
    dev = fetch_device(candidate_id)
    if dev:
        return dev

    hw_serial = extract_hardware_serial(snapshot)
    if hw_serial:
        return fetch_device_by_serial(hw_serial)

    return None


def get_baseline_snapshot(device_id: str) -> dict | None:
    """Return the immutable original manufacturing/baseline hardware profile."""
    device = fetch_device(device_id)
    if not device:
        return None
    return device.get("original_hardware") or device.get("baseline_snapshot") or {}


def create_device(
    device_id: str,
    nickname: str,
    snapshot: dict,
    owner_id: str | None = None,
    manufacturer_name: str | None = None,
    brand: str | None = None,
    model_name: str | None = None,
    serial_number: str | None = None,
) -> dict | None:
    """
    Insert a registered device (intended for manufacturer/admin registration).
    """
    mb = snapshot.get("motherboard", {}) or {}
    resolved_serial = _clean_id(serial_number) or extract_hardware_serial(snapshot)
    payload: dict[str, Any] = {
        "device_id": device_id,
        "nickname": nickname,
        "baseline_snapshot": snapshot,
        "original_hardware": snapshot,
        "manufacturer_name": manufacturer_name or mb.get("system_manufacturer") or mb.get("manufacturer"),
        "brand": brand or mb.get("system_manufacturer") or mb.get("manufacturer"),
        "model_name": model_name or mb.get("system_model") or mb.get("product"),
        "serial_number": resolved_serial,
        "verification_status": "verified",
        "lifecycle_stage": "manufactured" if not owner_id else "active",
        "last_scan_at": datetime.now(timezone.utc).isoformat(),
    }
    if owner_id:
        payload["owner_id"] = owner_id

    try:
        resp = get_client().table("device").insert(payload).execute()
        rows = resp.data or []
        if rows:
            record_lifecycle_event(
                device_id=device_id,
                event_type="registration",
                title="Manufactured & Registered",
                description="Original manufacturing hardware profile and passport recorded.",
                actor_role="manufacturer",
                organization=payload.get("manufacturer_name"),
                performed_by=owner_id,
                verification_status="verified",
                metadata={"initial_device_id": device_id},
            )
            return rows[0]
        return None
    except Exception as e:
        print(f"[baseline] Error creating device: {e}")
        return None


def update_device_status(
    device_id: str,
    verification_status: str,
    last_scan_at: str | None = None,
) -> bool:
    """Update verification_status and last_scan_at without touching original_hardware."""
    try:
        payload: dict[str, Any] = {
            "verification_status": verification_status,
            "last_scan_at": last_scan_at or datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        get_client().table("device").update(payload).eq("device_id", device_id).execute()
        return True
    except Exception as e:
        print(f"[baseline] Note: could not update device status: {e}")
        return False


def rebaseline_device(
    device_id: str,
    snapshot: dict,
    actor_id: str | None = None,
    actor_email: str | None = None,
    actor_role: str = "service_center",
    reason: str = "Authorized hardware baseline update",
) -> bool:
    """
    Update the active verification baseline_snapshot after an authorized upgrade,
    while preserving the immutable original_hardware manufacturing record.
    """
    try:
        now_iso = datetime.now(timezone.utc).isoformat()
        get_client().table("device").update({
            "baseline_snapshot": snapshot,
            "verification_status": "verified",
            "last_scan_at": now_iso,
            "updated_at": now_iso,
        }).eq("device_id", device_id).execute()

        record_lifecycle_event(
            device_id=device_id,
            event_type="rebaseline",
            title="Authorized Verification Baseline Updated",
            description=reason,
            performed_by=actor_id,
            actor_email=actor_email,
            actor_role=actor_role,
            verification_status="verified",
            metadata={"rebaselined_at": now_iso},
        )
        return True
    except Exception as e:
        print(f"[baseline] Error during re-baseline: {e}")
        return False


def record_lifecycle_event(
    device_id: str,
    event_type: str,
    title: str,
    description: str = "",
    component: str | None = None,
    previous_value: str | None = None,
    new_value: str | None = None,
    performed_by: str | None = None,
    actor_email: str | None = None,
    actor_name: str | None = None,
    actor_role: str | None = None,
    organization: str | None = None,
    verification_status: str = "not_applicable",
    verification_notes: str | None = None,
    verified_scan_id: str | None = None,
    metadata: dict | None = None,
) -> dict | None:
    """Append a new immutable record to lifecycle_events."""
    try:
        payload: dict[str, Any] = {
            "device_id": device_id,
            "event_type": event_type,
            "title": title,
            "description": description,
            "component": component,
            "previous_value": previous_value,
            "new_value": new_value,
            "performed_by": performed_by,
            "actor_email": actor_email,
            "actor_name": actor_name,
            "actor_role": actor_role,
            "organization": organization,
            "verification_status": verification_status,
            "verification_notes": verification_notes,
            "verified_scan_id": verified_scan_id,
            "metadata": metadata or {},
        }
        if verification_status == "verified":
            payload["verified_at"] = datetime.now(timezone.utc).isoformat()
        resp = get_client().table("lifecycle_events").insert(payload).execute()
        rows = resp.data or []
        return rows[0] if rows else None
    except Exception as e:
        print(f"[baseline] Lifecycle event insert failed: {e}")
        return None
