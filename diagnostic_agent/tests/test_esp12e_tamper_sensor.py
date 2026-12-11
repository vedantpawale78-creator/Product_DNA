"""
Tests for ESP-12E Physical Tamper Sensor integration (tamper_sensor.py + Flask endpoints).
Uses mocked serial streams and in-memory Supabase test doubles (physical ESP-12E hardware
is not attached in CI/sandbox).
"""

from __future__ import annotations

import copy
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

AGENT_DIR = Path(__file__).resolve().parents[1]
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

import api_server
import tamper
import tamper_sensor as ts_mod
from tamper_sensor import Esp12eTamperMonitor, validate_serial_message


class _FakeResp:
    def __init__(self, data):
        self.data = data


class _FakeQuery:
    def __init__(self, db: dict[str, list[dict]], table: str):
        self._db = db
        self._table = table
        self._op = "select"
        self._filters: list[tuple[str, object]] = []
        self._order_col: str | None = None
        self._order_desc = False
        self._limit: int | None = None
        self._payload: dict | None = None

    def select(self, *_args):
        self._op = "select"
        return self

    def insert(self, payload: dict):
        self._op = "insert"
        self._payload = copy.deepcopy(payload)
        return self

    def upsert(self, payload: dict, **_kwargs):
        self._op = "upsert"
        self._payload = copy.deepcopy(payload)
        return self

    def update(self, payload: dict):
        self._op = "update"
        self._payload = copy.deepcopy(payload)
        return self

    def eq(self, col: str, val: object):
        self._filters.append((col, val))
        return self

    def order(self, col: str, desc: bool = False):
        self._order_col = col
        self._order_desc = desc
        return self

    def limit(self, n: int):
        self._limit = n
        return self

    def _matches(self, row: dict) -> bool:
        return all(row.get(col) == val for col, val in self._filters)

    def execute(self):
        rows = self._db.setdefault(self._table, [])
        now_iso = datetime.now(timezone.utc).isoformat()

        if self._op == "insert":
            row = copy.deepcopy(self._payload)
            row.setdefault("id", str(uuid.uuid4()))
            row.setdefault("created_at", now_iso)
            rows.append(row)
            return _FakeResp([copy.deepcopy(row)])

        if self._op == "upsert":
            row = copy.deepcopy(self._payload)
            sid = row.get("sensor_id")
            for existing in rows:
                if sid and existing.get("sensor_id") == sid:
                    existing.update(row)
                    return _FakeResp([copy.deepcopy(existing)])
            row.setdefault("id", str(uuid.uuid4()))
            row.setdefault("created_at", now_iso)
            rows.append(row)
            return _FakeResp([copy.deepcopy(row)])

        if self._op == "update":
            updated = []
            for row in rows:
                if self._matches(row):
                    row.update(copy.deepcopy(self._payload))
                    updated.append(copy.deepcopy(row))
            return _FakeResp(updated)

        matched = [copy.deepcopy(r) for r in rows if self._matches(r)]
        if self._order_col:
            matched.sort(key=lambda r: str(r.get(self._order_col) or ""), reverse=self._order_desc)
        if self._limit is not None:
            matched = matched[: self._limit]
        return _FakeResp(matched)


class _FakeAuth:
    def __init__(self, users_by_id: dict[str, dict]):
        self._users_by_id = users_by_id

    def get_user(self, jwt_token: str):
        u = self._users_by_id.get(jwt_token)
        return SimpleNamespace(user=SimpleNamespace(id=u["id"], email=u["email"]) if u else None)


class _FakeClient:
    def __init__(self):
        self.db: dict[str, list[dict]] = {
            "user_profiles": [],
            "device": [],
            "tamper_events": [],
            "tamper_sensors": [],
            "scans": [],
        }
        self.users_by_id: dict[str, dict] = {}
        self.auth = _FakeAuth(self.users_by_id)
        self.fail_tamper_insert = False

    def table(self, name: str):
        if self.fail_tamper_insert and name == "tamper_events":
            raise RuntimeError("Simulated DB outage")
        return _FakeQuery(self.db, name)


@pytest.fixture
def sensor_env(tmp_path, monkeypatch):
    client = _FakeClient()
    owner_id = "owner-1"
    other_id = "owner-2"
    dev_id = "PDNA-ESP-1001"

    client.users_by_id[owner_id] = {"id": owner_id, "email": "owner1@example.com"}
    client.users_by_id[other_id] = {"id": other_id, "email": "owner2@example.com"}
    client.db["user_profiles"].extend([
        {"id": owner_id, "email": "owner1@example.com", "role": "owner"},
        {"id": other_id, "email": "owner2@example.com", "role": "owner"},
    ])
    client.db["device"].append({
        "device_id": dev_id,
        "owner_id": owner_id,
        "brand": "Lenovo",
        "model_name": "LOQ 15",
        "serial_number": "SN-ESP-1001",
    })

    # Redirect sensor config & retry queue files to tmp_path so tests never touch workspace files
    monkeypatch.setattr(ts_mod, "_CACHE_DIR", tmp_path)
    monkeypatch.setattr(ts_mod, "_CONFIG_PATH", tmp_path / "tamper_sensors.json")
    monkeypatch.setattr(ts_mod, "_RETRY_QUEUE_PATH", tmp_path / "tamper_retry_queue.json")
    monkeypatch.setattr(ts_mod, "get_client", lambda: client)
    monkeypatch.setattr(tamper, "get_client", lambda: client)
    monkeypatch.setattr(api_server, "get_client", lambda: client)

    return client, owner_id, other_id, dev_id


def test_serial_message_validation():
    assert validate_serial_message(b"DEVICE_CLOSED\r\n") == "DEVICE_CLOSED"
    assert validate_serial_message("  tamper_detected \n") == "TAMPER_DETECTED"
    assert validate_serial_message(b"\x00DEVICE_CLOSED\n") == "DEVICE_CLOSED"
    assert validate_serial_message("Sensor: 0\r\n") == "DEVICE_CLOSED"
    assert validate_serial_message("Sensor: 1\r\n") == "TAMPER_DETECTED"
    assert validate_serial_message("Sensor: 0", inverted_polarity=True) == "TAMPER_DETECTED"
    assert validate_serial_message("Sensor: 1", inverted_polarity=True) == "DEVICE_CLOSED"
    assert validate_serial_message("GARBAGE_NOISE") is None
    assert validate_serial_message("") is None
    assert validate_serial_message(None) is None


def test_tamper_state_transitions_dedupe_and_scan_outcomes(sensor_env):
    client, owner_id, _, dev_id = sensor_env
    scan_calls = []

    def fake_scan(**kwargs):
        scan_calls.append(kwargs)
        # First call: no hardware changes; second call: RAM changed
        if len(scan_calls) == 1:
            return {"ok": True, "scan_id": "scan-1", "flags": [], "changed_components": []}
        return {
            "ok": True,
            "scan_id": "scan-2",
            "flags": [{"type": "hardware_change", "component": "ram"}],
            "changed_components": ["ram"],
        }

    monitor = Esp12eTamperMonitor(scan_runner=fake_scan, client_factory=lambda: client, debounce_sec=0.05)

    # 1. Configure with polarity unverified -> detects enclosure state without firing alert
    monitor.configure(device_id=dev_id, owner_id=owner_id, port_name="COM5", polarity_verified=False, auto_connect=False)
    r_unv = monitor.process_serial_message("TAMPER_DETECTED")
    assert r_unv["enclosure_state"] == "tampered"
    assert r_unv["triggered"] is False
    assert r_unv["reason"] == "polarity_not_verified"
    assert len(client.db["tamper_events"]) == 0

    # 2. Verify polarity and close enclosure (no tamper happened yet -> no scan)
    monitor.configure(device_id=dev_id, owner_id=owner_id, port_name="COM5", polarity_verified=True, auto_connect=False)
    r_close = monitor.process_serial_message("Sensor: 0")
    assert r_close["enclosure_state"] == "closed"
    assert r_close["triggered"] is False
    assert len(scan_calls) == 0
    time.sleep(0.06)

    # 3. Magnet removed -> Sensor: 1 -> immediately records tamper event & waits for magnet reconnect
    r_open = monitor.process_serial_message("Sensor: 1")
    assert r_open["triggered"] is True
    assert r_open["enclosure_state"] == "tampered"
    assert len(client.db["tamper_events"]) == 1
    assert len(scan_calls) == 0  # Full hardware scan waits until magnet connects again!
    ev1 = client.db["tamper_events"][0]
    assert ev1["is_simulated"] is False
    assert ev1["source"] == "esp12e_serial"
    assert ev1["processing_status"] == "waiting_for_close"

    # 4. Duplicate Sensor: 1 while still open -> ignored (no duplicate event)
    r_dup = monitor.process_serial_message("Sensor: 1")
    assert r_dup["ignored"] is True
    assert len(client.db["tamper_events"]) == 1

    # 5. Magnet reconnected -> Sensor: 0 -> triggers full hardware scan & keeps tamper record!
    r_close2 = monitor.process_serial_message("Sensor: 0", wait_for_scan=True)
    assert r_close2["enclosure_state"] == "closed"
    assert r_close2["scan_started"] is True
    assert len(scan_calls) == 1
    assert len(client.db["tamper_events"]) == 1
    assert client.db["tamper_events"][0]["status"] == "verified_no_change"
    assert client.db["tamper_events"][0]["verification_outcome"] == "tampering_detected_no_changes"
    assert client.db["tamper_events"][0]["scan_id"] == "scan-1"

    # 6. Opened again and reconnected -> hardware change detected -> verified_change
    time.sleep(0.06)
    r_open2 = monitor.process_serial_message("TAMPER_DETECTED")
    assert r_open2["triggered"] is True
    assert len(client.db["tamper_events"]) == 2
    r_close3 = monitor.process_serial_message("DEVICE_CLOSED", wait_for_scan=True)
    assert r_close3["scan_started"] is True
    assert len(scan_calls) == 2
    ev2 = client.db["tamper_events"][1]
    assert ev2["status"] == "verified_change"
    assert ev2["verification_outcome"] == "tampering_detected_changes_found"
    assert ev2["scan_id"] == "scan-2"


def test_usb_disconnect_reconnect_and_offline_retry_queue(sensor_env, monkeypatch):
    client, owner_id, _, dev_id = sensor_env

    # Fake serial connection that delivers DEVICE_CLOSED, then disconnects (raises OSError),
    # then reconnects and delivers TAMPER_DETECTED.
    attempt = {"count": 0}

    class _FakeSerial:
        def __init__(self, lines):
            self._lines = list(lines)

        def readline(self):
            if self._lines:
                item = self._lines.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item
            time.sleep(0.02)
            return b""

        def close(self):
            return None

    def fake_serial_factory(_port, **_kw):
        attempt["count"] += 1
        if attempt["count"] == 1:
            return _FakeSerial([b"DEVICE_CLOSED\n", OSError("USB cable unplugged")])
        return _FakeSerial([b"TAMPER_DETECTED\n"])

    monkeypatch.setattr(ts_mod, "resolve_serial_port", lambda _p: "COM9")

    # Simulate DB outage during initial tamper event
    client.fail_tamper_insert = True
    monitor = Esp12eTamperMonitor(
        serial_factory=fake_serial_factory,
        scan_runner=lambda **_kw: {"ok": False},
        client_factory=lambda: client,
        debounce_sec=0.01,
        reconnect_delay_sec=0.05,
    )
    monitor.configure(device_id=dev_id, owner_id=owner_id, port_name="COM9", polarity_verified=True, auto_connect=True)

    # Wait up to 2s for disconnect + reconnect + TAMPER_DETECTED + retry queue write
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        st = monitor.get_status()
        if st["enclosure_state"] == "tampered" and st["connection_status"] == "connected" and st["retry_queue_count"] >= 1:
            break
        time.sleep(0.03)

    st = monitor.get_status()
    assert attempt["count"] >= 2
    assert st["connection_status"] == "connected"
    assert st["enclosure_state"] == "tampered"
    assert st["retry_queue_count"] == 1  # Queued safely instead of dropped!

    monitor.stop_monitoring()
    assert monitor.get_status()["connection_status"] == "disconnected"

    # Restore DB and flush retry queue
    client.fail_tamper_insert = False
    flushed = monitor.flush_retry_queue()
    assert flushed == 1
    assert monitor.get_status()["retry_queue_count"] == 0
    assert len(client.db["tamper_events"]) == 1


def test_flask_sensor_authorization_and_lifecycle(sensor_env, monkeypatch):
    client, owner_id, other_id, dev_id = sensor_env
    monitor = Esp12eTamperMonitor(
        scan_runner=lambda **_kw: {"ok": True, "scan_id": "scan-real", "flags": [], "changed_components": []},
        client_factory=lambda: client,
    )
    monkeypatch.setattr(api_server, "get_tamper_monitor", lambda: monitor)
    http = api_server.app.test_client()

    # Unauthorized user cannot bind sensor to another owner's device
    r_forbid = http.post(
        "/tamper/sensor/configure",
        headers={"Authorization": f"Bearer {other_id}"},
        json={"device_id": dev_id, "port_name": "auto"},
    )
    assert r_forbid.status_code == 403

    # Owner binds sensor (polarity enabled by default for magnet-loss detection)
    r_cfg = http.post(
        "/tamper/sensor/configure",
        headers={"Authorization": f"Bearer {owner_id}"},
        json={"device_id": dev_id, "port_name": "auto", "auto_connect": False},
    )
    assert r_cfg.status_code == 200
    assert r_cfg.get_json()["configured"] is True
    assert r_cfg.get_json()["polarity_verified"] is True

    # Unauthorized user cannot view owner's sensor binding
    r_other_st = http.get("/tamper/sensor/status", headers={"Authorization": f"Bearer {other_id}"})
    assert r_other_st.status_code == 200
    assert r_other_st.get_json()["configured"] is False

    # Physical serial magnet-loss -> reconnect triggers tamper event & scan
    monitor.process_serial_message("DEVICE_CLOSED")
    r_open = monitor.process_serial_message("TAMPER_DETECTED")
    assert r_open["triggered"] is True
    res = monitor.process_serial_message("DEVICE_CLOSED", wait_for_scan=True)
    assert res["scan_started"] is True
    assert len(client.db["tamper_events"]) == 1
    assert client.db["tamper_events"][0]["is_simulated"] is False
    assert client.db["tamper_events"][0]["source"] == "esp12e_serial"
    assert client.db["tamper_events"][0]["status"] == "verified_no_change"

    # Disconnect stops monitor cleanly
    r_disc = http.post("/tamper/sensor/disconnect", headers={"Authorization": f"Bearer {owner_id}"})
    assert r_disc.status_code == 200
    assert r_disc.get_json()["connection_status"] == "disconnected"
