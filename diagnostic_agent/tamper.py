"""
tamper.py – Software-side tamper detection & future sensor abstraction.

Software CANNOT physically detect enclosure opening without a hardware sensor,
so this module provides:
  1. TamperSensorInterface for future hardware sensors (reed switch, ESP32, MQTT).
  2. ManualTestSensor / simulated tamper trigger via CLI (--tamper) or local API.
  3. Complete 6-step software tamper workflow helper functions.
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from typing import Any

from supabase_client import get_client


# ──────────────────────────────────────────────────────────────
# TamperEvent builder
# ──────────────────────────────────────────────────────────────

def make_tamper_event(
    event_type: str = "enclosure_opened",
    source: str = "manual_test",
    metadata: dict | None = None,
    status: str = "unverified",
) -> dict[str, Any]:
    """
    Create a tamper-event dict ready for Supabase insertion.
    status: "unverified" | "verified_no_change" | "verified_change"
    """
    return {
        "event_type": event_type,
        "source": source,
        "status": status,
        "detected_at": datetime.now(timezone.utc).isoformat(),
        "metadata": metadata or {},
    }


# ──────────────────────────────────────────────────────────────
# Supabase persistence
# ──────────────────────────────────────────────────────────────

def record_tamper_event(device_id: str, event: dict) -> dict | None:
    """Persist a tamper event in Supabase. Return inserted row or None."""
    try:
        resp = (
            get_client()
            .table("tamper_events")
            .insert({
                "device_id": device_id,
                "event_type": event["event_type"],
                "detected_at": event["detected_at"],
                "source": event["source"],
                "status": event.get("status", "unverified"),
                "metadata": event.get("metadata", {}),
            })
            .execute()
        )
        rows = resp.data or []
        return rows[0] if rows else None
    except Exception as e:
        print(f"[tamper] Error recording tamper event: {e}")
        return None


def update_tamper_result(
    event_id: str,
    new_status: str,
    scan_id: str | None = None,
    changed_components: list[str] | None = None,
    flags: list[dict] | None = None,
    existing_metadata: dict | None = None,
) -> None:
    """
    Update tamper event after hardware comparison completes.
    Records changed components and linked scan_id cleanly.
    """
    meta = dict(existing_metadata or {})
    meta["changed_components"] = changed_components or []
    meta["flag_count"] = len(flags or [])
    meta["evaluated_at"] = datetime.now(timezone.utc).isoformat()

    payload: dict[str, Any] = {
        "status": new_status,
        "metadata": meta,
    }
    if scan_id:
        payload["scan_id"] = scan_id

    try:
        get_client().table("tamper_events").update(payload).eq("id", event_id).execute()
    except Exception:
        # Fallback if scan_id column is not yet added in an older schema
        try:
            get_client().table("tamper_events").update({
                "status": new_status,
                "metadata": meta,
            }).eq("id", event_id).execute()
        except Exception as e2:
            print(f"[tamper] Error updating tamper status: {e2}")


def fetch_recent_tamper_events(device_id: str, limit: int = 10) -> list[dict]:
    """Fetch recent tamper events for a device."""
    try:
        resp = (
            get_client()
            .table("tamper_events")
            .select("*")
            .eq("device_id", device_id)
            .order("detected_at", desc=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []
    except Exception:
        return []


# ──────────────────────────────────────────────────────────────
# Sensor abstraction – extend here to support real hardware
# ──────────────────────────────────────────────────────────────

class TamperSensorInterface:
    """
    Abstract base for tamper sensor implementations.
    Subclass this to integrate physical sensors (ESP32 UART, MQTT, GPIO)
    without changing diagnostic agent or API workflow logic.
    """

    def is_available(self) -> bool:
        return False

    def poll(self) -> dict | None:
        return None


class ManualTestSensor(TamperSensorInterface):
    """
    Software simulation sensor activated via CLI (--tamper) or dashboard API.
    """

    def __init__(
        self,
        triggered: bool = False,
        event_type: str = "enclosure_opened",
        source: str = "manual_test",
        note: str | None = None,
    ):
        self._triggered = triggered
        self._event_type = event_type
        self._source = source
        self._note = note or "Simulated software tamper event for testing/demonstration."

    def is_available(self) -> bool:
        return True

    def poll(self) -> dict | None:
        if not self._triggered:
            return None
        return make_tamper_event(
            event_type=self._event_type,
            source=self._source,
            metadata={"note": self._note, "simulated": True},
        )


def get_sensor(cli_args: list[str] | None = None) -> TamperSensorInterface:
    """
    Factory returning the active tamper sensor.
    Extend here when physical hardware sensors are connected.
    """
    args = cli_args if cli_args is not None else sys.argv[1:]
    triggered = "--tamper" in args
    return ManualTestSensor(triggered=triggered, source="cli_flag" if triggered else "manual_test")
