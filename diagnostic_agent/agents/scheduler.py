"""
scheduler.py – Lightweight, non-blocking background scheduler for WeeklyDigestAgent.

Compatible with Flask/Windows without extra heavy dependencies. Runs in a daemon
thread and catches all exceptions so normal hardware scans and HTTP requests are
never impacted.
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Callable

from agents.weekly_digest import WeeklyDigestAgent


class WeeklyDigestScheduler:
    """Periodic daemon scheduler that runs WeeklyDigestAgent once per configured interval."""

    def __init__(
        self,
        interval_hours: float = 168.0,
        initial_delay_sec: float = 60.0,
        enabled: bool = True,
        runner: Callable[[], dict] | None = None,
    ):
        self.interval_sec = max(60.0, float(interval_hours) * 3600.0)
        self.initial_delay_sec = max(1.0, float(initial_delay_sec))
        self.enabled = bool(enabled)
        self._runner = runner or (lambda: WeeklyDigestAgent().run_all_users())
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if not self.enabled or (self._thread and self._thread.is_alive()):
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="productdna-weekly-digest", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def _loop(self) -> None:
        if self._stop_event.wait(self.initial_delay_sec):
            return
        while not self._stop_event.is_set():
            try:
                self._runner()
            except Exception as exc:
                print(f"[weekly-digest] background sweep error: {exc}", file=sys.stderr)
            if self._stop_event.wait(self.interval_sec):
                break
