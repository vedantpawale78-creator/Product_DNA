"""
tamper_sensor.py – Non-blocking ESP-12E (ESP8266) USB serial tamper sensor module.

Features:
  - Auto/manual COM port discovery via pyserial
  - Background daemon reader at 115200 baud (never blocks Flask)
  - Strict message validation (DEVICE_CLOSED / TAMPER_DETECTED) & debounce/dedupe
  - Automatic USB disconnect detection and reconnect backoff
  - Secure sensor-to-device binding (persisted locally + synced to Supabase tamper_sensors)
  - Local retry queue if Supabase is temporarily unavailable during a tamper event
  - Async hardware diagnostic verification via existing diagnostic_agent pipeline
  - Clearly labeled Demo Mode (is_simulated=True) for testing without hardware
"""

from __future__ import annotations

import json
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

try:
    import serial
    import serial.tools.list_ports as list_ports
    _HAS_PYSERIAL = True
except ImportError:
    serial = None  # type: ignore
    list_ports = None  # type: ignore
    _HAS_PYSERIAL = False

from supabase_client import get_client
from tamper import (
    TamperSensorInterface,
    make_tamper_event,
    record_tamper_event,
    update_tamper_result,
)

SENSOR_STATES = ("connected", "disconnected", "reconnecting", "error", "not_configured")
ENCLOSURE_STATES = ("closed", "tampered", "unknown")
VALID_SERIAL_MESSAGES = {"DEVICE_CLOSED", "TAMPER_DETECTED"}

DEFAULT_SENSOR_ID = "ESP12E-DEFAULT"
DEFAULT_BAUD_RATE = 115200
DEFAULT_DEBOUNCE_SEC = 2.0
RECONNECT_DELAY_SEC = 3.0

_CACHE_DIR = Path(__file__).resolve().parent / ".agent_cache"
_CONFIG_PATH = _CACHE_DIR / "tamper_sensors.json"
_RETRY_QUEUE_PATH = _CACHE_DIR / "tamper_retry_queue.json"
_FILE_LOCK = threading.Lock()

_ESP_HINT_TOKENS = ("ch340", "ch341", "cp210", "silicon labs", "ftdi", "usb-serial", "usb serial", "wch", "uart", "esp")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_serial_message(
    raw_line: str | bytes | None,
    inverted_polarity: bool = False,
) -> str | None:
    """
    Validate an incoming ESP-12E serial line.
    Supports both:
      - Standard protocol: 'DEVICE_CLOSED' / 'TAMPER_DETECTED'
      - Raw digitalRead stream: 'Sensor: 0' / 'Sensor: 1'
        (default: 0 = DEVICE_CLOSED, 1 = TAMPER_DETECTED; flip with inverted_polarity=True)
    Returns canonical 'DEVICE_CLOSED' or 'TAMPER_DETECTED', or None if invalid/unknown.
    """
    if raw_line is None:
        return None
    if isinstance(raw_line, (bytes, bytearray)):
        text = bytes(raw_line).decode("utf-8", errors="ignore")
    else:
        text = str(raw_line)
    cleaned = text.replace("\x00", "").strip().upper()
    if cleaned in VALID_SERIAL_MESSAGES:
        return cleaned
    if cleaned.startswith("SENSOR:"):
        val = cleaned.split(":", 1)[1].strip()
        if val == "0":
            return "TAMPER_DETECTED" if inverted_polarity else "DEVICE_CLOSED"
        if val == "1":
            return "DEVICE_CLOSED" if inverted_polarity else "TAMPER_DETECTED"
    return None


def list_serial_ports() -> list[dict[str, Any]]:
    """Return available USB/serial COM ports with heuristic ESP8266/ESP-12E hint."""
    if not _HAS_PYSERIAL or list_ports is None:
        return []
    ports: list[dict[str, Any]] = []
    try:
        for p in list_ports.comports():
            desc = str(getattr(p, "description", "") or "")
            hwid = str(getattr(p, "hwid", "") or "")
            joined = f"{desc} {hwid}".lower()
            likely_esp = any(tok in joined for tok in _ESP_HINT_TOKENS)
            ports.append({
                "port": p.device,
                "description": desc,
                "hwid": hwid,
                "likely_esp": likely_esp,
            })
    except Exception:
        return []
    return ports


def resolve_serial_port(configured_port: str | None) -> str | None:
    """Resolve 'auto' or explicit COM port name."""
    port_val = (configured_port or "auto").strip()
    if not port_val:
        port_val = "auto"
    if port_val.lower() != "auto":
        return port_val

    available = list_serial_ports()
    if not available:
        return None
    esp_ports = [p for p in available if p.get("likely_esp")]
    if esp_ports:
        return esp_ports[0]["port"]
    if len(available) == 1:
        return available[0]["port"]
    return None


def _read_json_file(path: Path, default: Any) -> Any:
    with _FILE_LOCK:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default


def _write_json_file(path: Path, data: Any) -> None:
    with _FILE_LOCK:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def _load_sensor_configs() -> dict[str, dict[str, Any]]:
    data = _read_json_file(_CONFIG_PATH, {})
    return data if isinstance(data, dict) else {}


def _save_sensor_configs(configs: dict[str, dict[str, Any]]) -> None:
    _write_json_file(_CONFIG_PATH, configs)


def _sync_sensor_to_supabase(cfg: dict[str, Any], client_factory: Callable[[], Any] = get_client) -> None:
    """Best-effort sync of sensor-to-device metadata to Supabase tamper_sensors table."""
    try:
        client = client_factory()
        payload = {
            "sensor_id": cfg["sensor_id"],
            "device_id": cfg["device_id"],
            "owner_id": cfg["owner_id"],
            "port_name": cfg.get("port_name", "auto"),
            "baud_rate": int(cfg.get("baud_rate", DEFAULT_BAUD_RATE)),
            "connection_status": cfg.get("connection_status", "not_configured"),
            "enclosure_state": cfg.get("enclosure_state", "unknown"),
            "polarity_verified": bool(cfg.get("polarity_verified", False)),
            "last_seen_at": cfg.get("last_seen_at"),
            "last_event_at": cfg.get("last_event_at"),
            "updated_at": _now_iso(),
        }
        client.table("tamper_sensors").upsert(payload, on_conflict="sensor_id").execute()
    except Exception:
        # Local config remains authoritative if migration 008 is not yet run or DB offline
        pass


def map_verification_outcome(scan_result: dict[str, Any] | None) -> tuple[str, str, str, list[str], list[dict]]:
    """
    Map diagnostic_agent.run_diagnostic_scan() result into:
      (tamper_status, verification_outcome, processing_status, changed_components, flags)
    """
    if not scan_result or not scan_result.get("ok"):
        return (
            "unverified",
            "hardware_verification_failed",
            "scan_failed",
            [],
            [],
        )

    flags = scan_result.get("flags") or []
    changed = scan_result.get("changed_components") or []
    hw_changed = bool(changed) or any(
        f.get("type") in ("hardware_change", "security_change")
        for f in flags
    )
    if hw_changed:
        return (
            "verified_change",
            "tampering_detected_changes_found",
            "completed",
            changed,
            flags,
        )
    return (
        "verified_no_change",
        "tampering_detected_no_changes",
        "completed",
        [],
        flags,
    )


class Esp12eTamperMonitor(TamperSensorInterface):
    """
    Background monitor for ESP-12E magnetic reed switch over USB serial.
    Thread-safe; never raises or blocks Flask.
    """

    def __init__(
        self,
        serial_factory: Callable[..., Any] | None = None,
        scan_runner: Callable[..., dict[str, Any]] | None = None,
        client_factory: Callable[[], Any] = get_client,
        debounce_sec: float = DEFAULT_DEBOUNCE_SEC,
        reconnect_delay_sec: float = RECONNECT_DELAY_SEC,
    ):
        self._serial_factory = serial_factory
        self._scan_runner = scan_runner
        self._client_factory = client_factory
        self._debounce_sec = float(debounce_sec)
        self._reconnect_delay_sec = float(reconnect_delay_sec)

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._serial_conn: Any = None

        self._connection_status: str = "not_configured"
        self._enclosure_state: str = "unknown"
        self._active_port: str | None = None
        self._last_error: str | None = None
        self._last_message: str | None = None
        self._last_seen_at: str | None = None
        self._last_seen_persist_monotonic: float = 0.0
        self._last_event_at: str | None = None
        self._last_tamper_monotonic: float = 0.0

        self._verification_in_progress: bool = False
        self._pending_tamper_row: dict[str, Any] | None = None
        self._pending_tamper_cfg: dict[str, Any] | None = None
        self._latest_alert: dict[str, Any] | None = None
        self._active_sensor_id: str = DEFAULT_SENSOR_ID

        self._load_initial_config()

    def _load_initial_config(self) -> None:
        configs = _load_sensor_configs()
        if configs:
            first_id = next(iter(configs.keys()))
            self._active_sensor_id = first_id
            self._connection_status = "disconnected"

    def _get_active_config(self) -> dict[str, Any] | None:
        configs = _load_sensor_configs()
        if not configs:
            return None
        return configs.get(self._active_sensor_id) or next(iter(configs.values()))

    def is_available(self) -> bool:
        return self._connection_status == "connected"

    def configure(
        self,
        device_id: str,
        owner_id: str,
        port_name: str = "auto",
        baud_rate: int = DEFAULT_BAUD_RATE,
        sensor_id: str = DEFAULT_SENSOR_ID,
        polarity_verified: bool = True,
        inverted_polarity: bool = False,
        auto_connect: bool = True,
    ) -> dict[str, Any]:
        clean_sensor = (sensor_id or DEFAULT_SENSOR_ID).strip()[:64]
        clean_port = (port_name or "auto").strip() or "auto"
        baud = int(baud_rate or DEFAULT_BAUD_RATE)
        if baud <= 0:
            raise ValueError("Baud rate must be positive.")

        with self._lock:
            configs = _load_sensor_configs()
            prev = configs.get(clean_sensor, {})
            cfg = {
                "sensor_id": clean_sensor,
                "device_id": device_id.strip(),
                "owner_id": owner_id,
                "port_name": clean_port,
                "baud_rate": baud,
                "polarity_verified": bool(polarity_verified),
                "inverted_polarity": bool(inverted_polarity),
                "connection_status": self._connection_status if self._connection_status != "not_configured" else "disconnected",
                "enclosure_state": prev.get("enclosure_state", "unknown"),
                "last_seen_at": prev.get("last_seen_at"),
                "last_event_at": prev.get("last_event_at"),
                "updated_at": _now_iso(),
            }
            configs[clean_sensor] = cfg
            _save_sensor_configs(configs)
            self._active_sensor_id = clean_sensor
            if self._connection_status == "not_configured":
                self._connection_status = "disconnected"
            self._last_error = None

        _sync_sensor_to_supabase(cfg, client_factory=self._client_factory)
        if auto_connect:
            self.restart_monitoring()
        return self.get_status()

    def start_monitoring(self) -> dict[str, Any]:
        cfg = self._get_active_config()
        if not cfg:
            with self._lock:
                self._connection_status = "not_configured"
                self._last_error = "Bind this sensor to a registered ProductDNA device first."
            return self.get_status()

        with self._lock:
            if self._thread and self._thread.is_alive():
                return self.get_status()
            self._stop_event.clear()
            self._connection_status = "reconnecting"
            self._last_error = None
            self._thread = threading.Thread(
                target=self._reader_loop,
                name="productdna-esp12e-serial",
                daemon=True,
            )
            self._thread.start()
        return self.get_status()

    def stop_monitoring(self) -> dict[str, Any]:
        self._stop_event.set()
        conn = None
        with self._lock:
            conn = self._serial_conn
            self._serial_conn = None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        with self._lock:
            cfg = self._get_active_config()
            self._connection_status = "disconnected" if cfg else "not_configured"
            self._active_port = None
        return self.get_status()

    def restart_monitoring(self) -> dict[str, Any]:
        self.stop_monitoring()
        return self.start_monitoring()

    def _open_serial(self, port: str, baud: int) -> Any:
        if self._serial_factory is not None:
            return self._serial_factory(port, baudrate=baud, timeout=0.5)
        if not _HAS_PYSERIAL or serial is None:
            raise RuntimeError("pyserial is not installed in this Python environment.")
        return serial.Serial(port, baudrate=baud, timeout=0.5)

    def _reader_loop(self) -> None:
        while not self._stop_event.is_set():
            cfg = self._get_active_config()
            if not cfg:
                with self._lock:
                    self._connection_status = "not_configured"
                break

            target_port = resolve_serial_port(cfg.get("port_name"))
            if not target_port:
                with self._lock:
                    self._connection_status = "disconnected"
                    self._active_port = None
                    self._last_error = "No ESP-12E serial port detected. Waiting for USB connection..."
                if self._stop_event.wait(self._reconnect_delay_sec):
                    break
                continue

            conn = None
            try:
                conn = self._open_serial(target_port, int(cfg.get("baud_rate", DEFAULT_BAUD_RATE)))
                with self._lock:
                    self._serial_conn = conn
                    self._active_port = target_port
                    self._connection_status = "connected"
                    self._last_error = None
                self._update_persisted_sensor_state(connection_status="connected")
                self.flush_retry_queue()

                while not self._stop_event.is_set():
                    raw = conn.readline()
                    if not raw:
                        continue
                    active_cfg = self._get_active_config() or cfg
                    msg = validate_serial_message(
                        raw,
                        inverted_polarity=bool(active_cfg.get("inverted_polarity", False)),
                    )
                    if msg is None:
                        continue
                    self.process_serial_message(msg, is_simulated=False)

            except Exception as exc:
                with self._lock:
                    self._serial_conn = None
                    self._active_port = None
                    self._last_error = str(exc)[:200]
                    self._connection_status = "reconnecting" if not self._stop_event.is_set() else "disconnected"
                self._update_persisted_sensor_state(connection_status=self._connection_status)
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
                if self._stop_event.wait(self._reconnect_delay_sec):
                    break

    def _update_persisted_sensor_state(
        self,
        connection_status: str | None = None,
        enclosure_state: str | None = None,
        last_seen_at: str | None = None,
        last_event_at: str | None = None,
    ) -> None:
        configs = _load_sensor_configs()
        cfg = configs.get(self._active_sensor_id)
        if not cfg:
            return
        if connection_status is not None:
            cfg["connection_status"] = connection_status
        if enclosure_state is not None:
            cfg["enclosure_state"] = enclosure_state
        if last_seen_at is not None:
            cfg["last_seen_at"] = last_seen_at
        if last_event_at is not None:
            cfg["last_event_at"] = last_event_at
        cfg["updated_at"] = _now_iso()
        configs[self._active_sensor_id] = cfg
        _save_sensor_configs(configs)
        _sync_sensor_to_supabase(cfg, client_factory=self._client_factory)

    def process_serial_message(
        self,
        raw_message: str,
        is_simulated: bool = False,
        wait_for_scan: bool = False,
    ) -> dict[str, Any]:
        """
        Validate and process an ESP-12E serial message:
          - TAMPER_DETECTED (magnet lost / enclosure opened):
              Records tamper event immediately and alerts dashboard; waits for reconnect.
          - DEVICE_CLOSED (magnet reconnected / enclosure closed):
              Updates enclosure_state to closed; if a tamper event occurred while opened,
              automatically triggers a full hardware scan to detect any hardware changes.
        """
        cfg = self._get_active_config()
        msg = validate_serial_message(
            raw_message,
            inverted_polarity=bool(cfg.get("inverted_polarity", False)) if cfg else False,
        )
        if msg is None:
            return {"ok": False, "ignored": True, "reason": "invalid_or_unknown_message"}

        now_iso = _now_iso()
        now_mono = time.monotonic()

        with self._lock:
            self._last_message = msg
            self._last_seen_at = now_iso
            prev_enclosure = self._enclosure_state
            pending_row = self._pending_tamper_row
            pending_cfg = self._pending_tamper_cfg

        if msg == "DEVICE_CLOSED":
            should_persist = False
            with self._lock:
                self._enclosure_state = "closed"
                if prev_enclosure != "closed" or (now_mono - self._last_seen_persist_monotonic) >= 30.0:
                    self._last_seen_persist_monotonic = now_mono
                    should_persist = True

            if should_persist:
                self._update_persisted_sensor_state(enclosure_state="closed", last_seen_at=now_iso)

            # If magnet was previously lost (tamper occurred), reconnecting triggers full hardware scan!
            if prev_enclosure == "tampered" and (pending_row is not None or pending_cfg is not None):
                return self._start_reconnect_hardware_scan(
                    cfg=pending_cfg or cfg,
                    recorded_row=pending_row,
                    wait_for_scan=wait_for_scan,
                )

            return {"ok": True, "message": msg, "enclosure_state": "closed", "triggered": False}

        # msg == "TAMPER_DETECTED"
        if not cfg:
            return {"ok": False, "ignored": True, "reason": "sensor_not_configured"}

        with self._lock:
            if not is_simulated:
                if prev_enclosure == "tampered":
                    return {"ok": True, "ignored": True, "triggered": False, "reason": "duplicate_state_tampered"}
                if (now_mono - self._last_tamper_monotonic) < self._debounce_sec:
                    return {"ok": True, "ignored": True, "triggered": False, "reason": "debounced"}
                self._last_tamper_monotonic = now_mono

            self._enclosure_state = "tampered"
            self._last_event_at = now_iso
            self._last_seen_persist_monotonic = now_mono

        self._update_persisted_sensor_state(
            enclosure_state="tampered",
            last_seen_at=now_iso,
            last_event_at=now_iso,
        )

        # Require verified polarity on real hardware before firing automatic alerts
        if not is_simulated and not cfg.get("polarity_verified", True):
            return {
                "ok": True,
                "enclosure_state": "tampered",
                "triggered": False,
                "reason": "polarity_not_verified",
                "note": "Enclosure state updated to TAMPERED. Enable automatic tamper alerts in sensor settings.",
            }

        return self._record_tamper_and_await_close(
            cfg=cfg,
            is_simulated=is_simulated,
        )

    def _enqueue_retry(self, device_id: str, event: dict[str, Any]) -> None:
        queue = _read_json_file(_RETRY_QUEUE_PATH, [])
        if not isinstance(queue, list):
            queue = []
        ext_key = event.get("external_event_key")
        if ext_key and any(q.get("event", {}).get("external_event_key") == ext_key for q in queue):
            return
        queue.append({
            "device_id": device_id,
            "event": event,
            "queued_at": _now_iso(),
        })
        _write_json_file(_RETRY_QUEUE_PATH, queue[-100:])

    def flush_retry_queue(self) -> int:
        """Persist any queued offline tamper events to Supabase once DB connectivity returns."""
        queue = _read_json_file(_RETRY_QUEUE_PATH, [])
        if not isinstance(queue, list) or not queue:
            return 0

        remaining = []
        flushed = 0
        for item in queue:
            dev_id = item.get("device_id")
            ev = item.get("event")
            if not dev_id or not isinstance(ev, dict):
                continue
            ev_copy = dict(ev)
            ev_copy["processing_status"] = ev_copy.get("processing_status") or "completed"
            inserted = record_tamper_event(dev_id, ev_copy)
            if inserted:
                flushed += 1
            else:
                remaining.append(item)

        _write_json_file(_RETRY_QUEUE_PATH, remaining)
        return flushed

    def _record_tamper_and_await_close(
        self,
        cfg: dict[str, Any],
        is_simulated: bool,
    ) -> dict[str, Any]:
        device_id = cfg["device_id"]
        sensor_id = cfg["sensor_id"]
        conn_status = self._connection_status
        ext_key = f"esp12e-{sensor_id}-{uuid.uuid4().hex[:12]}"

        event = make_tamper_event(
            event_type="enclosure_opened",
            source="esp12e_serial",
            status="unverified",
            sensor_id=sensor_id,
            sensor_connection_status=conn_status,
            processing_status="waiting_for_close",
            verification_outcome="enclosure_opened_waiting_close",
            is_simulated=is_simulated,
            external_event_key=ext_key,
            metadata={
                "note": f"Magnet connection lost (enclosure opened) detected by ESP-12E sensor ({sensor_id}). Waiting for magnet reconnection to run full hardware scan.",
                "simulated": is_simulated,
                "port": self._active_port or cfg.get("port_name"),
            },
        )

        recorded = record_tamper_event(device_id, event)
        queued_offline = False
        if not recorded:
            queued_offline = True
            event["processing_status"] = "queued_retry"
            self._enqueue_retry(device_id, event)

        event_id = recorded.get("id") if recorded else ext_key
        alert_obj = {
            "event_id": event_id,
            "device_id": device_id,
            "sensor_id": sensor_id,
            "event_type": "enclosure_opened",
            "detected_at": event["detected_at"],
            "is_simulated": is_simulated,
            "verification_outcome": "enclosure_opened_waiting_close",
            "processing_status": "queued_retry" if queued_offline else "waiting_for_close",
            "scan_id": None,
            "changed_components": [],
        }

        with self._lock:
            self._pending_tamper_row = recorded
            self._pending_tamper_cfg = cfg
            self._verification_in_progress = False
            self._latest_alert = alert_obj

        return {
            "ok": True,
            "triggered": True,
            "enclosure_state": "tampered",
            "queued_offline": queued_offline,
            "alert": alert_obj,
        }

    def _start_reconnect_hardware_scan(
        self,
        cfg: dict[str, Any] | None,
        recorded_row: dict[str, Any] | None,
        wait_for_scan: bool = False,
    ) -> dict[str, Any]:
        if not cfg:
            return {"ok": True, "enclosure_state": "closed", "triggered": False}

        device_id = cfg["device_id"]
        with self._lock:
            self._pending_tamper_row = None
            self._pending_tamper_cfg = None
            self._verification_in_progress = True
            if self._latest_alert:
                self._latest_alert = {
                    **self._latest_alert,
                    "verification_outcome": "verification_pending",
                    "processing_status": "pending_verification",
                }
            alert_snapshot = dict(self._latest_alert) if self._latest_alert else {
                "event_id": (recorded_row or {}).get("id") or f"scan-{uuid.uuid4().hex[:8]}",
                "device_id": device_id,
                "sensor_id": cfg["sensor_id"],
                "event_type": "enclosure_opened",
                "detected_at": _now_iso(),
                "is_simulated": False,
                "verification_outcome": "verification_pending",
                "processing_status": "pending_verification",
                "scan_id": None,
                "changed_components": [],
            }

        if recorded_row and recorded_row.get("id"):
            update_tamper_result(
                event_id=recorded_row["id"],
                new_status="unverified",
                existing_metadata=recorded_row.get("metadata"),
                processing_status="pending_verification",
                verification_outcome="verification_pending",
            )

        worker = threading.Thread(
            target=self._run_verification_worker,
            args=(device_id, recorded_row, alert_snapshot, False),
            name="productdna-tamper-verify",
            daemon=True,
        )
        worker.start()
        if wait_for_scan:
            worker.join(timeout=45.0)

        return {
            "ok": True,
            "message": "DEVICE_CLOSED",
            "enclosure_state": "closed",
            "triggered": True,
            "scan_started": True,
            "alert": self._latest_alert,
        }

    def dismiss_alert(self) -> dict[str, Any]:
        with self._lock:
            self._latest_alert = None
        return self.get_status()

    def _run_verification_worker(
        self,
        device_id: str,
        recorded_row: dict[str, Any] | None,
        alert_obj: dict[str, Any],
        is_simulated: bool,
    ) -> None:
        scan_result: dict[str, Any] | None = None
        try:
            if self._scan_runner is not None:
                scan_result = self._scan_runner(
                    explicit_device_id=device_id,
                    existing_tamper_event=recorded_row,
                    scan_type="tamper_demo" if is_simulated else "tamper_physical",
                    triggered_by=None,
                )
            else:
                from diagnostic_agent import run_diagnostic_scan

                scan_result = run_diagnostic_scan(
                    existing_tamper_event=recorded_row,
                    scan_type="tamper_demo" if is_simulated else "tamper_physical",
                    explicit_device_id=device_id,
                )
        except Exception as exc:
            print(f"[tamper_sensor] Hardware verification worker error: {exc}", file=sys.stderr)
            scan_result = None

        t_status, outcome, proc_status, changed, flags = map_verification_outcome(scan_result)
        scan_id = scan_result.get("scan_id") if isinstance(scan_result, dict) else None

        if recorded_row and recorded_row.get("id"):
            update_tamper_result(
                event_id=recorded_row["id"],
                new_status=t_status,
                scan_id=scan_id,
                changed_components=changed,
                flags=flags,
                existing_metadata=recorded_row.get("metadata"),
                processing_status=proc_status,
                verification_outcome=outcome,
            )

        with self._lock:
            self._verification_in_progress = False
            if self._latest_alert and self._latest_alert.get("event_id") == alert_obj.get("event_id"):
                self._latest_alert = {
                    **self._latest_alert,
                    "verification_outcome": outcome,
                    "processing_status": proc_status,
                    "scan_id": scan_id,
                    "changed_components": changed,
                }

    def get_status(self) -> dict[str, Any]:
        cfg = self._get_active_config()
        retry_q = _read_json_file(_RETRY_QUEUE_PATH, [])
        retry_count = len(retry_q) if isinstance(retry_q, list) else 0
        with self._lock:
            return {
                "ok": True,
                "pyserial_available": _HAS_PYSERIAL,
                "configured": bool(cfg),
                "sensor_id": cfg.get("sensor_id") if cfg else None,
                "device_id": cfg.get("device_id") if cfg else None,
                "owner_id": cfg.get("owner_id") if cfg else None,
                "port_name": cfg.get("port_name") if cfg else None,
                "active_port": self._active_port,
                "baud_rate": cfg.get("baud_rate", DEFAULT_BAUD_RATE) if cfg else DEFAULT_BAUD_RATE,
                "polarity_verified": bool(cfg.get("polarity_verified", True)) if cfg else True,
                "inverted_polarity": bool(cfg.get("inverted_polarity", False)) if cfg else False,
                "connection_status": self._connection_status,
                "enclosure_state": self._enclosure_state,
                "last_message": self._last_message,
                "last_seen_at": self._last_seen_at,
                "last_event_at": self._last_event_at,
                "last_error": self._last_error,
                "verification_in_progress": self._verification_in_progress,
                "latest_alert": self._latest_alert,
                "retry_queue_count": retry_count,
            }


_MONITOR_SINGLETON: Esp12eTamperMonitor | None = None
_MONITOR_LOCK = threading.Lock()


def get_tamper_monitor() -> Esp12eTamperMonitor:
    global _MONITOR_SINGLETON
    with _MONITOR_LOCK:
        if _MONITOR_SINGLETON is None:
            _MONITOR_SINGLETON = Esp12eTamperMonitor()
        return _MONITOR_SINGLETON
