"""
Tests for device-bound owner authentication (/device-auth/detect, /device-auth/register)
and manufacturer all-devices listing (/manufacturer/devices).
"""

from __future__ import annotations

import copy
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

AGENT_DIR = Path(__file__).resolve().parents[1]
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

import api_server
import baseline


class _FakeResp:
    def __init__(self, data):
        self.data = data


class _FakeQuery:
    def __init__(self, db: dict[str, list[dict]], table: str):
        self._db = db
        self._table = table
        self._op = "select"
        self._filters: list[tuple[str, str, object]] = []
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

    def upsert(self, payload: dict):
        self._op = "upsert"
        self._payload = copy.deepcopy(payload)
        return self

    def update(self, payload: dict):
        self._op = "update"
        self._payload = copy.deepcopy(payload)
        return self

    def eq(self, col: str, val: object):
        self._filters.append(("eq", col, val))
        return self

    def is_(self, col: str, val: object):
        self._filters.append(("is", col, val))
        return self

    def order(self, col: str, desc: bool = False):
        self._order_col = col
        self._order_desc = desc
        return self

    def limit(self, n: int):
        self._limit = n
        return self

    def _matches(self, row: dict) -> bool:
        for op, col, val in self._filters:
            if op == "eq" and row.get(col) != val:
                return False
            if op == "is" and val == "null" and row.get(col) is not None:
                return False
        return True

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
            uid = row.get("id")
            for existing in rows:
                if existing.get("id") == uid:
                    existing.update(row)
                    return _FakeResp([copy.deepcopy(existing)])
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
            matched.sort(key=lambda r: r.get(self._order_col) or "", reverse=self._order_desc)
        if self._limit is not None:
            matched = matched[: self._limit]
        return _FakeResp(matched)


class _FakeAdminAuth:
    def __init__(self, users_by_id: dict[str, dict], tokens: dict[str, str]):
        self._users_by_id = users_by_id
        self._tokens = tokens

    def create_user(self, attrs: dict):
        email = attrs["email"].lower()
        for u in self._users_by_id.values():
            if u["email"].lower() == email:
                raise RuntimeError("User already registered")
        uid = str(uuid.uuid4())
        user_rec = {
            "id": uid,
            "email": email,
            "password": attrs.get("password"),
            "user_metadata": copy.deepcopy(attrs.get("user_metadata") or {}),
        }
        self._users_by_id[uid] = user_rec
        return SimpleNamespace(user=SimpleNamespace(**user_rec))

    def get_user_by_id(self, uid: str):
        u = self._users_by_id.get(uid)
        return SimpleNamespace(user=SimpleNamespace(**u) if u else None)

    def generate_link(self, params: dict):
        email = params["email"].lower()
        token = f"tok-{uuid.uuid4().hex[:12]}"
        self._tokens[token] = email
        return SimpleNamespace(properties=SimpleNamespace(hashed_token=token))


class _FakeAuth:
    def __init__(self, users_by_id: dict[str, dict], tokens: dict[str, str]):
        self.admin = _FakeAdminAuth(users_by_id, tokens)

    def get_user(self, jwt_token: str):
        u = self.admin._users_by_id.get(jwt_token)
        return SimpleNamespace(user=SimpleNamespace(id=u["id"], email=u["email"]) if u else None)


class _FakeClient:
    def __init__(self):
        self.db: dict[str, list[dict]] = {
            "device": [],
            "user_profiles": [],
            "device_claims": [],
            "lifecycle_events": [],
        }
        self.users_by_id: dict[str, dict] = {}
        self.tokens: dict[str, str] = {}
        self.auth = _FakeAuth(self.users_by_id, self.tokens)

    def table(self, name: str):
        return _FakeQuery(self.db, name)


@pytest.fixture
def fake_env(monkeypatch):
    client = _FakeClient()
    sample_snap = {
        "os": {"name": "Windows", "edition": "Windows 11"},
        "cpu": {"model": "Test CPU", "processor_id": "PROC-123"},
        "motherboard": {
            "manufacturer": "LENOVO",
            "product": "LNVNB161216",
            "serial": "SN-TEST-999",
            "system_manufacturer": "LENOVO",
            "system_model": "LOQ 15",
        },
        "bios": {"serial": "SN-TEST-999", "version": "BIOS-1"},
    }
    monkeypatch.setattr(api_server, "get_client", lambda: client)
    monkeypatch.setattr(baseline, "get_client", lambda: client)
    monkeypatch.setattr(api_server, "collect_snapshot", lambda **_kw: copy.deepcopy(sample_snap))
    return client, sample_snap


def test_device_auth_detect_and_passwordless_owner_lifecycle(fake_env):
    client, snap = fake_env
    http = api_server.app.test_client()
    dev_id = baseline.generate_device_id(snap)

    # 1. Brand-new device (not yet in DB) -> directly shows needs_account (no registration request needed)
    r1 = http.post("/device-auth/detect")
    assert r1.status_code == 200
    d1 = r1.get_json()
    assert d1["ok"] is True
    assert d1["status"] == "needs_account"
    assert d1["device_id"] == dev_id
    assert d1["serial_number"] == "SN-TEST-999"

    # 2. Missing fields rejected during owner registration
    r_bad = http.post("/device-auth/register", json={"name": "Aarav", "email": "aarav@example.com"})
    assert r_bad.status_code == 400

    # 3. Valid registration with ONLY name, email, phone, locality -> registers device, generates user_code & magiclink
    r2 = http.post(
        "/device-auth/register",
        json={
            "name": "Aarav Sharma",
            "email": "aarav@example.com",
            "phone": "+91 9876543210",
            "locality": "Pune",
        },
    )
    assert r2.status_code == 200
    d2 = r2.get_json()
    assert d2["ok"] is True
    assert d2["device_id"] == dev_id
    assert d2["user_code"].startswith("USR-")
    assert d2["token_hash"] in client.tokens
    assert len(client.db["device"]) == 1
    assert client.db["device"][0]["owner_id"] is not None
    assert client.db["device"][0]["lifecycle_stage"] == "active"

    # 4. Re-detecting same physical device now directly returns account_exists + token_hash
    r3 = http.post("/device-auth/detect")
    assert r3.status_code == 200
    d3 = r3.get_json()
    assert d3["status"] == "account_exists"
    assert d3["email"] == "aarav@example.com"
    assert d3["user_code"] == d2["user_code"]
    assert d3["token_hash"] in client.tokens


def test_device_auth_claims_pre_registered_unclaimed_device(fake_env):
    client, snap = fake_env
    http = api_server.app.test_client()
    dev_id = baseline.generate_device_id(snap)

    client.db["device"].append({
        "device_id": dev_id,
        "serial_number": "SN-TEST-999",
        "manufacturer_name": "LENOVO",
        "brand": "Lenovo",
        "model_name": "LOQ 15",
        "nickname": "Lenovo LOQ 15",
        "owner_id": None,
        "lifecycle_stage": "manufactured",
        "created_at": "2026-01-01T00:00:00Z",
    })

    r1 = http.post("/device-auth/detect")
    assert r1.status_code == 200
    assert r1.get_json()["status"] == "needs_account"

    r2 = http.post(
        "/device-auth/register",
        json={"name": "Riya", "email": "riya@example.com", "phone": "9876500000", "locality": "Delhi"},
    )
    assert r2.status_code == 200
    assert len(client.db["device"]) == 1
    assert client.db["device"][0]["owner_id"] is not None
    assert client.db["device"][0]["lifecycle_stage"] == "active"


def test_manufacturer_devices_endpoint_requires_manufacturer_and_lists_all(fake_env):
    client, snap = fake_env
    http = api_server.app.test_client()

    mfg_id = "mfg-user-1"
    owner_id = "owner-user-1"
    client.users_by_id[mfg_id] = {"id": mfg_id, "email": "mfg@hp.com", "user_metadata": {"role": "manufacturer"}}
    client.users_by_id[owner_id] = {
        "id": owner_id,
        "email": "owner@example.com",
        "user_metadata": {"full_name": "Neha", "phone": "9999999999", "locality": "Mumbai", "user_code": "USR-12345678"},
    }
    client.db["user_profiles"].extend([
        {"id": mfg_id, "email": "mfg@hp.com", "role": "manufacturer"},
        {"id": owner_id, "email": "owner@example.com", "role": "owner", "full_name": "Neha"},
    ])
    client.db["device"].extend([
        {
            "device_id": "PDNA-1",
            "serial_number": "S1",
            "manufacturer_name": "HP",
            "brand": "HP",
            "model_name": "Pavilion 15",
            "nickname": "HP Pavilion 15",
            "owner_id": owner_id,
            "created_at": "2026-01-02T00:00:00Z",
        },
        {
            "device_id": "PDNA-2",
            "serial_number": "S2",
            "manufacturer_name": "LENOVO",
            "brand": "Lenovo",
            "model_name": "LOQ 15",
            "nickname": "Lenovo LOQ 15",
            "owner_id": None,
            "created_at": "2026-01-01T00:00:00Z",
        },
    ])

    # Non-manufacturer rejected
    r_forbid = http.get("/manufacturer/devices", headers={"Authorization": f"Bearer {owner_id}"})
    assert r_forbid.status_code == 403

    # Manufacturer receives ONLY registered device names and public passport IDs (no owner PII or serial numbers)
    r_ok = http.get("/manufacturer/devices", headers={"Authorization": f"Bearer {mfg_id}"})
    assert r_ok.status_code == 200
    body = r_ok.get_json()
    assert body["ok"] is True
    assert "owners_by_id" not in body
    assert len(body["devices"]) == 2
    assert set(body["devices"][0].keys()) == {
        "device_id",
        "nickname",
        "manufacturer_name",
        "brand",
        "model_name",
        "created_at",
    }
    assert body["devices"][0]["model_name"] == "Pavilion 15"
    assert "owner_id" not in body["devices"][0]
    assert "serial_number" not in body["devices"][0]
