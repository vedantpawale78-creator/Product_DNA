"""
Tests for NVIDIA Nemotron 3 shared client, sanitizer, image prep, and advisory features.
All HTTP calls are mocked; zero external network requests are made.
"""

from __future__ import annotations

import base64
import copy
import io
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests
from PIL import Image

AGENT_DIR = Path(__file__).resolve().parents[1]
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

import api_server
import baseline
import config
import diagnostic_agent
import nemotron_client
import nemotron_features


def _make_png_bytes(width: int = 120, height: int = 80) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color=(10, 80, 160))
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_jpeg_with_exif(width: int = 2400, height: int = 1800) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color=(200, 120, 40))
    exif = Image.Exif()
    exif[0x010F] = "TestCameraMake"
    exif[0x013B] = "Owner Secret Name"
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def _fake_db_fixture(monkeypatch: pytest.MonkeyPatch):
    db: dict[str, list[dict]] = {
        "device": [],
        "scans": [],
        "trust_scores": [],
        "tamper_events": [],
        "lifecycle_events": [],
        "user_profiles": [],
    }
    writes: list[tuple[str, str]] = []

    class _Resp:
        def __init__(self, data):
            self.data = data

    class _Query:
        def __init__(self, table: str):
            self._table = table
            self._op = "select"
            self._filters: list[tuple[str, object]] = []
            self._limit: int | None = None
            self._payload: dict | None = None

        def select(self, *_args):
            self._op = "select"
            return self

        def insert(self, payload: dict):
            self._op = "insert"
            self._payload = copy.deepcopy(payload)
            return self

        def update(self, payload: dict):
            self._op = "update"
            self._payload = copy.deepcopy(payload)
            return self

        def eq(self, col: str, val: object):
            self._filters.append((col, val))
            return self

        def order(self, *_args, **_kwargs):
            return self

        def limit(self, n: int):
            self._limit = n
            return self

        def execute(self):
            rows = db.setdefault(self._table, [])
            if self._op == "insert":
                writes.append((self._table, "insert"))
                row = copy.deepcopy(self._payload or {})
                row.setdefault("id", f"{self._table}-{len(rows) + 1}")
                row.setdefault("created_at", "2026-12-10T10:00:00+00:00")
                rows.append(row)
                return _Resp([copy.deepcopy(row)])
            if self._op == "update":
                writes.append((self._table, "update"))
                updated = []
                for r in rows:
                    if all(r.get(k) == v for k, v in self._filters):
                        r.update(copy.deepcopy(self._payload or {}))
                        updated.append(copy.deepcopy(r))
                return _Resp(updated)
            matched = [copy.deepcopy(r) for r in rows if all(r.get(k) == v for k, v in self._filters)]
            if self._limit is not None:
                matched = matched[: self._limit]
            return _Resp(matched)

    class _Auth:
        def get_user(self, token: str):
            role = token.replace("token-", "") if token.startswith("token-") else "owner"
            return type(
                "UserResp",
                (),
                {"user": type("User", (), {"id": f"uid-{role}", "email": f"{role}@test.com"})()},
            )()

    class _Client:
        auth = _Auth()

        def table(self, name: str):
            return _Query(name)

    fake_client = _Client()
    for mod in (diagnostic_agent, baseline, api_server, nemotron_features):
        if hasattr(mod, "get_client"):
            monkeypatch.setattr(mod, "get_client", lambda: fake_client)

    return db, writes


# ──────────────────────────────────────────────────────────────
# Client tests
# ──────────────────────────────────────────────────────────────

def test_nemotron_client_returns_none_on_timeout_500_and_malformed_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "NVIDIA_API_KEY", "nvapi-test-key")

    # Timeout
    monkeypatch.setattr(requests, "post", MagicMock(side_effect=requests.Timeout("timed out")))
    assert nemotron_client.chat([{"role": "user", "content": "hi"}], config.NEMOTRON_TEXT_MODEL) is None

    # 500 response
    resp_500 = MagicMock(status_code=500)
    monkeypatch.setattr(requests, "post", MagicMock(return_value=resp_500))
    assert nemotron_client.chat([{"role": "user", "content": "hi"}], config.NEMOTRON_TEXT_MODEL) is None

    # Malformed JSON
    resp_bad = MagicMock(status_code=200)
    resp_bad.json.side_effect = ValueError("bad json")
    monkeypatch.setattr(requests, "post", MagicMock(return_value=resp_bad))
    assert nemotron_client.chat([{"role": "user", "content": "hi"}], config.NEMOTRON_TEXT_MODEL) is None

    # Malformed choices shape
    resp_empty = MagicMock(status_code=200)
    resp_empty.json.return_value = {"choices": []}
    monkeypatch.setattr(requests, "post", MagicMock(return_value=resp_empty))
    assert nemotron_client.chat([{"role": "user", "content": "hi"}], config.NEMOTRON_TEXT_MODEL) is None


def test_nemotron_client_retries_once_on_429(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "NVIDIA_API_KEY", "nvapi-test-key")
    monkeypatch.setattr(nemotron_client.time, "sleep", lambda _s: None)

    r429 = MagicMock(status_code=429)
    r200 = MagicMock(status_code=200)
    r200.json.return_value = {"choices": [{"message": {"content": '{"ok": true}'}}]}
    post_mock = MagicMock(side_effect=[r429, r200])
    monkeypatch.setattr(requests, "post", post_mock)

    res = nemotron_client.chat([{"role": "user", "content": "hello"}], config.NEMOTRON_TEXT_MODEL, json_mode=True)
    assert res is not None
    assert res["content"] == '{"ok": true}'
    assert post_mock.call_count == 2


# ──────────────────────────────────────────────────────────────
# Sanitizer & Image preparation tests
# ──────────────────────────────────────────────────────────────

def test_sanitize_for_llm_removes_sensitive_fields_and_patterns() -> None:
    payload = {
        "serial_number": "MBSER999",
        "mac_address": "AA:BB:CC:DD:EE:FF",
        "device_id": "DEV-12345678",
        "owner_id": "11111111-2222-3333-4444-555555555555",
        "email": "owner@example.com",
        "phone_number": "+1-555-234-5678",
        "owner_name": "Alice Smith",
        "notes": (
            "Drive S/N S5GZNF0R123456 on AA:BB:CC:DD:EE:FF for DEV-ABCD1234 "
            "owned by user@example.com, call +91 98765 43210, "
            "user_id 11111111-2222-3333-4444-555555555555"
        ),
        "safe_date": "2026-12-10",
        "image_url": {"url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg=="},
    }

    cleaned = nemotron_client.sanitize_for_llm(payload)
    serialized = json.dumps(cleaned)

    for forbidden in (
        "MBSER999",
        "AA:BB:CC:DD:EE:FF",
        "DEV-12345678",
        "DEV-ABCD1234",
        "11111111-2222-3333-4444-555555555555",
        "owner@example.com",
        "user@example.com",
        "555-234-5678",
        "98765 43210",
        "Alice Smith",
        "S5GZNF0R123456",
    ):
        assert forbidden not in serialized

    assert cleaned["safe_date"] == "2026-12-10"
    assert cleaned["image_url"]["url"].startswith("data:image/png;base64,")


def test_prepare_image_rejects_bad_formats_oversized_and_strips_exif() -> None:
    # Reject non-PNG/JPEG (GIF)
    gif_buf = io.BytesIO()
    Image.new("RGB", (20, 20)).save(gif_buf, format="GIF")
    with pytest.raises(ValueError):
        nemotron_client.prepare_image(gif_buf.getvalue())

    # Reject plain text bytes
    with pytest.raises(ValueError):
        nemotron_client.prepare_image(b"not an image")

    # Reject oversized (> 5 MB)
    with pytest.raises(ValueError):
        nemotron_client.prepare_image(b"x" * (5 * 1024 * 1024 + 1))

    # Downscale >1600 px JPEG and strip EXIF
    raw_jpg = _make_jpeg_with_exif(2400, 1800)
    data_url = nemotron_client.prepare_image(raw_jpg)
    assert data_url.startswith("data:image/jpeg;base64,")

    decoded = base64.b64decode(data_url.split(",", 1)[1])
    with Image.open(io.BytesIO(decoded)) as out_img:
        assert max(out_img.size) <= 1600
        assert len(out_img.getexif()) == 0


# ──────────────────────────────────────────────────────────────
# Capabilities & Document Extraction tests
# ──────────────────────────────────────────────────────────────

def test_capabilities_disabled_without_key_and_enabled_with_key(monkeypatch: pytest.MonkeyPatch) -> None:
    client = api_server.app.test_client()

    monkeypatch.setattr(config, "NVIDIA_API_KEY", "")
    r_off = client.get("/capabilities")
    assert r_off.status_code == 200
    d_off = r_off.get_json()
    assert d_off["nemotron_enabled"] is False
    assert all(v is False for v in d_off["features"].values())

    monkeypatch.setattr(config, "NVIDIA_API_KEY", "nvapi-live-key")
    r_on = client.get("/capabilities")
    assert r_on.status_code == 200
    d_on = r_on.get_json()
    assert d_on["nemotron_enabled"] is True
    assert all(v is True for v in d_on["features"].values())


def test_document_extraction_rejects_invalid_schema_and_never_writes_db(monkeypatch: pytest.MonkeyPatch) -> None:
    db, writes = _fake_db_fixture(monkeypatch)
    db["user_profiles"].append({"id": "uid-owner", "role": "owner"})
    monkeypatch.setattr(config, "NVIDIA_API_KEY", "nvapi-test-key")

    # Mock vision model returning invalid component & invalid date
    bad_resp = MagicMock(status_code=200)
    bad_resp.json.return_value = {
        "choices": [{
            "message": {
                "content": json.dumps({
                    "component": "quantum_flux_capacitor",
                    "action": "repair",
                    "part_description": "Unknown part",
                    "part_serial_or_model": "SN123",
                    "service_date": "10/12/2026",
                    "service_center_name": "Center",
                    "confidence": 0.9,
                    "notes": "note",
                })
            }
        }]
    }
    monkeypatch.setattr(requests, "post", MagicMock(return_value=bad_resp))

    client = api_server.app.test_client()
    resp = client.post(
        "/lifecycle/extract-document",
        headers={"Authorization": "Bearer token-owner"},
        data={"file": (io.BytesIO(_make_png_bytes()), "receipt.png")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["valid"] is False
    assert body["ok"] is False
    assert writes == []

    # Valid response still never writes to DB
    good_resp = MagicMock(status_code=200)
    good_resp.json.return_value = {
        "choices": [{
            "message": {
                "content": json.dumps({
                    "component": "ram",
                    "action": "hardware_upgrade",
                    "part_description": "32 GB DDR5 SODIMM",
                    "part_serial_or_model": "MTC32G",
                    "service_date": "2026-12-01",
                    "service_center_name": "Care Service Center",
                    "confidence": 0.94,
                    "notes": "Upgraded memory",
                })
            }
        }]
    }
    monkeypatch.setattr(requests, "post", MagicMock(return_value=good_resp))

    resp_ok = client.post(
        "/lifecycle/extract-document",
        headers={"Authorization": "Bearer token-owner"},
        data={"file": (io.BytesIO(_make_png_bytes()), "receipt.png")},
        content_type="multipart/form-data",
    )
    assert resp_ok.status_code == 200
    body_ok = resp_ok.get_json()
    assert body_ok["ok"] is True
    assert body_ok["valid"] is True
    assert body_ok["fields"]["component"] == "ram"
    assert writes == []


# ──────────────────────────────────────────────────────────────
# Feature 2: Plain-language verdict fallback & determinism
# ──────────────────────────────────────────────────────────────

def test_plain_summary_falls_back_to_template_and_preserves_scores(monkeypatch: pytest.MonkeyPatch) -> None:
    db, _ = _fake_db_fixture(monkeypatch)
    monkeypatch.setattr(config, "NVIDIA_API_KEY", "")

    snap = {
        "cpu": {"model": "Intel Core i5-13450HX", "physical_cores": 10},
        "ram": [{"summary": {"installed_gb": 16.0}, "modules": []}],
        "disks": [{"physical_drives": [{"model": "Samsung 980", "size_gb": 512, "serial": "SER1"}], "smart_drives": [{"name": "Disk0", "health_status": "Healthy"}]}],
        "gpus": [{"name": "RTX 4050", "type": "discrete"}],
        "motherboard": {"product": "LOQ", "serial": "MB123"},
        "bios": {"version": "V1.0", "manufacturer": "Lenovo"},
        "battery": {"available": True, "health_pct": 95.0, "cycle_count": 20, "design_capacity_mwh": 60000, "manufacturer": "LGC"},
        "security": {"tpm_present": True, "secure_boot_enabled": True},
        "network_adapters": [],
    }
    dev_id = baseline.generate_device_id(snap)
    db["device"].append({
        "device_id": dev_id,
        "nickname": "Test Laptop",
        "serial_number": "MB123",
        "baseline_snapshot": copy.deepcopy(snap),
        "original_hardware": copy.deepcopy(snap),
        "verification_status": "verified",
        "created_at": "2025-01-01T00:00:00+00:00",
    })

    result = diagnostic_agent.run_diagnostic_scan(explicit_device_id=dev_id, snapshot_override=copy.deepcopy(snap))
    assert result["ok"] is True
    assert result["score"] == 100
    assert result["verification_status"] == "verified"
    assert result["rul_months"] is not None
    plain = result["analysis"]["plain_summary"]
    assert plain["badge"] == "verified_original"
    assert plain["source"] == "template"
    assert len(plain["sentences"]) == 2


# ──────────────────────────────────────────────────────────────
# Feature 4: Triage loop max 4 iterations & read-only tools
# ──────────────────────────────────────────────────────────────

def test_triage_stops_at_4_iterations_and_uses_only_readonly_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    db, writes = _fake_db_fixture(monkeypatch)
    db["user_profiles"].append({"id": "uid-service_center", "role": "service_center"})
    db["scans"].append({
        "id": "scan-flag-1",
        "device_id": "DEV-SECRET-99",
        "scan_type": "verification",
        "flags": [{"component": "ram", "severity": "warning", "message": "RAM changed"}],
        "created_at": "2026-12-10T09:00:00+00:00",
    })
    monkeypatch.setattr(config, "NVIDIA_API_KEY", "nvapi-test-key")

    # Model keeps calling tools (including an attempted disallowed write tool) forever
    tool_resp = MagicMock(status_code=200)
    tool_resp.json.return_value = {
        "choices": [{
            "message": {
                "content": None,
                "tool_calls": [
                    {
                        "id": "tc-1",
                        "type": "function",
                        "function": {"name": "get_flags", "arguments": '{"scan_id": "scan-flag-1"}'},
                    },
                    {
                        "id": "tc-bad",
                        "type": "function",
                        "function": {"name": "delete_device", "arguments": '{"device_id": "DEV-SECRET-99"}'},
                    },
                ],
            }
        }]
    }
    post_mock = MagicMock(return_value=tool_resp)
    monkeypatch.setattr(requests, "post", post_mock)

    client = api_server.app.test_client()
    resp = client.post(
        "/triage/scan-flag-1",
        headers={"Authorization": "Bearer token-service_center"},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    assert post_mock.call_count <= 4
    assert body["triage"]["source"] == "template"
    assert writes == []

    # Check only read-only tools were advertised to the model
    sent_tools = post_mock.call_args_list[0].kwargs["json"]["tools"]
    tool_names = {t["function"]["name"] for t in sent_tools}
    assert tool_names == {"get_scan", "get_flags", "get_lifecycle_events", "get_tamper_events"}
