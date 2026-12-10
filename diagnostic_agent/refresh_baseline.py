"""
refresh_baseline.py – Explicit CLI tool for an authorized re-baseline.

Run only when intentionally updating the stored OEM baseline after an
authorized repair or hardware upgrade:
    python refresh_baseline.py
"""

from __future__ import annotations

import sys

try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from hardware import collect_snapshot
from baseline import generate_device_id, fetch_device, rebaseline_device


def main() -> None:
    print("[refresh] Collecting fresh hardware snapshot...")
    snap = collect_snapshot()
    device_id = generate_device_id(snap)
    print(f"[refresh] Device ID: {device_id}")

    dev = fetch_device(device_id)
    if not dev:
        print("[refresh] ERROR: Device not found in Supabase. Run diagnostic_agent.py first.")
        sys.exit(1)

    print(f"[refresh] Found device: {dev['nickname']} ({dev['device_id']})")
    ok = rebaseline_device(
        device_id=device_id,
        snapshot=snap,
        actor_role="service_center",
        reason="Manual CLI re-baseline",
    )
    if ok:
        print("[refresh] Authorized baseline re-established and lifecycle audit logged.")
    else:
        print("[refresh] ERROR: Failed to update baseline.")
        sys.exit(1)


if __name__ == "__main__":
    main()
