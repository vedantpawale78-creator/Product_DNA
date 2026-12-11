"""
Comprehensive tests for the three ProductDNA AI agents:
  1. NextBestActionAgent (priority logic, grounded signals, multilingual en/hi/mr, fallback)
  2. ReceiptToEventAgent (PDF/PNG validation, extraction, matching, confirm-only workflow, RBAC)
  3. WeeklyDigestAgent (meaningful change detection, deduplication, multilingual, preferences, mark-read)
  4. Flask API integration endpoints (/agents/*)
"""

from __future__ import annotations

import copy
import io
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

AGENT_DIR = Path(__file__).resolve().parents[1]
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

import api_server
from agents import NextBestActionAgent, ReceiptToEventAgent, WeeklyDigestAgent
from agents import next_best_action as nba_mod
from agents import receipt_to_event as r2e_mod
from agents import storage_fallback as sf_mod
from agents import weekly_digest as wd_mod


class _FakeResp:
    def __init__(self, data):
        self.data = data


class _NotProxy:
    def __init__(self, query: "_FakeQuery"):
        self._q = query

    def is_(self, col: str, val: object):
        self._q._filters.append(("not_is", col, val))
        return self._q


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
        self.not_ = _NotProxy(self)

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
            if op == "not_is" and val == "null" and row.get(col) is None:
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
            matched.sort(key=lambda r: str(r.get(self._order_col) or ""), reverse=self._order_desc)
        if self._limit is not None:
            matched = matched[: self._limit]
        return _FakeResp(matched)


class _FakeAdminAuth:
    def __init__(self, users_by_id: dict[str, dict]):
        self._users_by_id = users_by_id

    def get_user_by_id(self, uid: str):
        u = self._users_by_id.get(uid)
        return SimpleNamespace(user=SimpleNamespace(**u) if u else None)

    def update_user_by_id(self, uid: str, attrs: dict):
        if uid in self._users_by_id and "user_metadata" in attrs:
            self._users_by_id[uid]["user_metadata"] = copy.deepcopy(attrs["user_metadata"])
        return self.get_user_by_id(uid)


class _FakeAuth:
    def __init__(self, users_by_id: dict[str, dict]):
        self.admin = _FakeAdminAuth(users_by_id)

    def get_user(self, jwt_token: str):
        u = self.admin._users_by_id.get(jwt_token)
        return SimpleNamespace(user=SimpleNamespace(id=u["id"], email=u["email"]) if u else None)


class _FakeClient:
    def __init__(self):
        self.db: dict[str, list[dict]] = {
            "user_profiles": [],
            "device": [],
            "scans": [],
            "trust_scores": [],
            "tamper_events": [],
            "lifecycle_events": [],
            "ownership_transfers": [],
            "receipt_uploads": [],
            "next_best_actions": [],
            "weekly_digests": [],
        }
        self.users_by_id: dict[str, dict] = {}
        self.auth = _FakeAuth(self.users_by_id)

    def table(self, name: str):
        return _FakeQuery(self.db, name)


def _make_minimal_pdf(text: str) -> bytes:
    """Build a valid single-page PDF containing uncompressed ASCII text for pypdf tests."""
    esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream_data = f"BT /F1 12 Tf 50 750 Td ({esc}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream_data)} >> stream\n".encode("latin-1") + stream_data + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.write(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return buf.getvalue()


def _make_png_bytes() -> bytes:
    img = Image.new("RGB", (64, 64), color=(240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def env(monkeypatch):
    client = _FakeClient()
    owner_id = "owner-1"
    other_owner_id = "owner-2"
    dev_id = "PDNA-TEST-1111"

    client.users_by_id[owner_id] = {"id": owner_id, "email": "owner1@example.com", "user_metadata": {}}
    client.users_by_id[other_owner_id] = {"id": other_owner_id, "email": "owner2@example.com", "user_metadata": {}}
    client.db["user_profiles"].extend([
        {"id": owner_id, "email": "owner1@example.com", "role": "owner", "preferred_language": "en", "weekly_digest_enabled": True, "digest_in_app_enabled": True, "digest_email_enabled": False},
        {"id": other_owner_id, "email": "owner2@example.com", "role": "owner", "preferred_language": "en"},
    ])
    now_iso = datetime.now(timezone.utc).isoformat()
    client.db["device"].append({
        "device_id": dev_id,
        "nickname": "Lenovo LOQ 15",
        "brand": "Lenovo",
        "model_name": "LOQ 15",
        "serial_number": "SN-LOQ-777",
        "owner_id": owner_id,
        "verification_status": "verified",
        "lifecycle_stage": "active",
        "last_scan_at": now_iso,
        "warranty_expiry": (datetime.now(timezone.utc) + timedelta(days=180)).date().isoformat(),
        "created_at": now_iso,
    })
    client.db["scans"].append({
        "id": "scan-1",
        "device_id": dev_id,
        "snapshot": {
            "battery": {"available": True, "health_pct": 92.0},
            "disks": [{"smart_drives": [{"name": "NVMe", "health_status": "Healthy"}]}],
            "security": {"tpm_present": True, "secure_boot_enabled": True},
        },
        "flags": [],
        "created_at": now_iso,
    })
    client.db["trust_scores"].append({
        "id": "ts-1",
        "device_id": dev_id,
        "score": 100,
        "health_score": 94,
        "analysis": {"maintenance_recommendations": ["All monitored subsystems are healthy."]},
        "created_at": now_iso,
    })

    # Disable external cloud calls during deterministic unit tests
    monkeypatch.setattr(nba_mod, "localize_fields_with_llm", lambda facts, english_fallback, language, schema_hint: (english_fallback, "local"))
    monkeypatch.setattr(wd_mod, "localize_fields_with_llm", lambda facts, english_fallback, language, schema_hint: (english_fallback, "local"))
    monkeypatch.setattr(r2e_mod, "llm_json_completion", lambda *a, **kw: (None, "local"))
    monkeypatch.setattr(r2e_mod, "_call_vision_llm_for_receipt", lambda *a, **kw: (None, "local"))

    monkeypatch.setattr(sf_mod, "get_client", lambda: client)
    monkeypatch.setattr(api_server, "get_client", lambda: client)

    return client, owner_id, other_owner_id, dev_id


def test_next_best_action_priorities_and_multilingual(env):
    client, owner_id, _, dev_id = env
    agent = NextBestActionAgent(client_factory=lambda: client)

    # 1. Healthy device -> low priority, no false warning
    res_healthy = agent.recommend(dev_id, user_id=owner_id, language="en")
    assert res_healthy["action_key"] == "healthy"
    assert res_healthy["priority"] == "low"

    # 2. Hindi and Marathi localization work cleanly
    res_hi = agent.recommend(dev_id, user_id=owner_id, language="hi")
    res_mr = agent.recommend(dev_id, user_id=owner_id, language="mr")
    assert res_hi["language"] == "hi" and res_hi["recommended_action"] != res_healthy["recommended_action"]
    assert res_mr["language"] == "mr" and res_mr["recommended_action"] != res_healthy["recommended_action"]

    # 3. Warranty expiring within 30 days -> medium priority
    client.db["device"][0]["warranty_expiry"] = (datetime.now(timezone.utc) + timedelta(days=20)).date().isoformat()
    res_war = agent.recommend(dev_id, user_id=owner_id, language="en")
    assert res_war["action_key"] == "warranty_expiring"
    assert res_war["priority"] == "medium"

    # 4. Battery health declining -> medium priority (higher than warranty)
    client.db["scans"][0]["snapshot"]["battery"]["health_pct"] = 68.0
    res_batt = agent.recommend(dev_id, user_id=owner_id, language="en")
    assert res_batt["action_key"] == "battery_declining"
    assert res_batt["priority"] == "medium"
    assert res_batt["cta_target"] == "hardware"

    # 5. Hardware modification -> high priority
    client.db["device"][0]["verification_status"] = "hardware_modified"
    client.db["scans"][0]["flags"] = [{"type": "hardware_change", "component": "ram", "severity": "critical"}]
    res_hw = agent.recommend(dev_id, user_id=owner_id, language="en")
    assert res_hw["action_key"] == "hardware_modified"
    assert res_hw["priority"] == "high"
    assert res_hw["cta_target"] == "lifecycle"


def test_receipt_to_event_pdf_image_validation_and_confirm_workflow(env, monkeypatch):
    client, owner_id, other_owner_id, dev_id = env
    agent = ReceiptToEventAgent(client_factory=lambda: client)

    # 1. Invalid / disguised file rejected
    with pytest.raises(ValueError, match="Unsupported or invalid"):
        agent.extract_receipt(b"MZ-fake-executable", "malware.pdf", owner_id, "owner")

    # 2. Valid PDF receipt extracted without creating any lifecycle_events
    pdf_bytes = _make_minimal_pdf(
        "Lenovo Authorized Care Center\n"
        "Date: 2026-12-01\n"
        "Serial Number: SN-LOQ-777\n"
        "Hardware Upgrade: 32 GB DDR5 RAM\n"
        "Total Paid: INR 4500\n"
        "12 months warranty\n"
    )
    ext_res = agent.extract_receipt(pdf_bytes, "ram_upgrade.pdf", owner_id, "owner", device_id=dev_id)
    assert ext_res["ok"] is True
    assert ext_res["file_type"] == "pdf"
    assert ext_res["extracted"]["service_date"] == "2026-12-01"
    assert ext_res["extracted"]["serial_number"] == "SN-LOQ-777"
    assert ext_res["extracted"]["component"] == "ram"
    assert ext_res["extracted"]["amount_paid"] == "INR 4500"
    assert ext_res["device_match"]["matched_device_id"] == dev_id
    assert ext_res["device_match"]["match_confidence"] == "high"
    assert len(client.db["lifecycle_events"]) == 0  # MUST NOT auto-create!
    assert len(client.db["receipt_uploads"]) == 1
    assert client.db["receipt_uploads"][0]["processing_status"] == "extracted"

    # 3. Cancel receipt does not create lifecycle event
    agent.cancel_receipt(ext_res["receipt_id"], owner_id)
    assert client.db["receipt_uploads"][0]["processing_status"] == "cancelled"
    assert len(client.db["lifecycle_events"]) == 0

    # 4. PNG receipt extraction with Vision LLM mock + missing fields flagged
    monkeypatch.setattr(
        r2e_mod,
        "_call_vision_llm_for_receipt",
        lambda _url: (
            {
                "receipt_type": "repair",
                "store_or_service_center": "Pune Laptop Care",
                "service_date": "",
                "brand": "Lenovo",
                "model": "LOQ 15",
                "serial_number": "",
                "component": "battery",
                "replacement_or_upgrade_details": "OEM 60Wh Battery",
                "repair_description": "Replaced degraded battery",
                "amount_paid": "₹3,800",
                "warranty_info": "6 months",
                "confidence": 0.88,
            },
            "nemotron_vision",
        ),
    )
    png_res = agent.extract_receipt(_make_png_bytes(), "bill.png", owner_id, "owner")
    assert png_res["ok"] is True
    assert "service_date" in png_res["missing_fields"]
    assert png_res["extracted"]["store_or_service_center"] == "Pune Laptop Care"
    assert len(client.db["lifecycle_events"]) == 0

    # 5. Unauthorized user cannot confirm receipt onto another owner's device
    with pytest.raises(PermissionError):
        agent.confirm_receipt(
            png_res["receipt_id"],
            other_owner_id,
            "owner2@example.com",
            "owner",
            {"device_id": dev_id, "event_type": "repair", "store_or_service_center": "X", "title": "Battery"},
        )

    # 6. Owner confirms edited fields -> creates lifecycle_events & links receipt
    monkeypatch.setattr(r2e_mod, "verify_lifecycle_update", lambda **kw: {"ok": True, "matched": True, "notes": "Validated"})
    conf_res = agent.confirm_receipt(
        png_res["receipt_id"],
        owner_id,
        "owner1@example.com",
        "owner",
        {
            "device_id": dev_id,
            "receipt_type": "repair",
            "event_type": "repair",
            "store_or_service_center": "Pune Laptop Care",
            "service_date": "2026-12-05",
            "part_changed": True,
            "component": "battery",
            "new_value": "OEM 60Wh Battery",
            "title": "Battery replacement",
            "description": "Replaced degraded battery",
            "amount_paid": "₹3,800",
            "warranty_info": "6 months",
        },
    )
    assert conf_res["ok"] is True
    assert len(client.db["lifecycle_events"]) == 1
    assert client.db["receipt_uploads"][-1]["processing_status"] == "confirmed"
    assert client.db["receipt_uploads"][-1]["confirmed_lifecycle_event_id"] == client.db["lifecycle_events"][0]["id"]


def test_weekly_digest_meaningful_changes_and_deduplication(env):
    client, owner_id, _, dev_id = env
    agent = WeeklyDigestAgent(client_factory=lambda: client)

    # 1. No recent changes (> 7 days old) -> skips unnecessary notification
    old_iso = (datetime.now(timezone.utc) - timedelta(days=20)).isoformat()
    client.db["scans"][0]["created_at"] = old_iso
    client.db["device"][0]["last_scan_at"] = old_iso
    res_skip = agent.generate_for_device(
        user_id=owner_id,
        user_email="owner1@example.com",
        device=client.db["device"][0],
        language="en",
    )
    assert res_skip["skipped"] is True
    assert res_skip["reason"] == "no_meaningful_changes"
    assert len(client.db["weekly_digests"]) == 0

    # 2. Meaningful change (new scan + battery drop) -> generates digest in Marathi
    now_iso = datetime.now(timezone.utc).isoformat()
    client.db["scans"].insert(0, {
        "id": "scan-2",
        "device_id": dev_id,
        "snapshot": {"battery": {"available": True, "health_pct": 84.0}},
        "flags": [],
        "created_at": now_iso,
    })
    res_created = agent.generate_for_device(
        user_id=owner_id,
        user_email="owner1@example.com",
        device=client.db["device"][0],
        language="mr",
    )
    assert res_created["skipped"] is False
    assert res_created["digest"]["language"] == "mr"
    assert res_created["digest"]["in_app_status"] == "unread"
    assert len(res_created["digest"]["bullets"]) >= 2

    # 3. Same period & content -> prevents duplicate digest
    res_dup = agent.generate_for_device(
        user_id=owner_id,
        user_email="owner1@example.com",
        device=client.db["device"][0],
        language="mr",
    )
    assert res_dup["skipped"] is True

    # 4. Mark read works
    digest_id = res_created["digest"]["id"]
    marked = agent.mark_read(digest_id, owner_id)
    assert marked["in_app_status"] == "read"


def test_flask_agent_endpoints_end_to_end(env):
    client, owner_id, _, dev_id = env
    http = api_server.app.test_client()
    headers = {"Authorization": f"Bearer {owner_id}"}

    # Preferences update -> Hindi
    r_pref = http.put("/agents/preferences", headers=headers, json={"preferred_language": "hi", "weekly_digest_enabled": True})
    assert r_pref.status_code == 200
    assert r_pref.get_json()["preferences"]["preferred_language"] == "hi"

    # Next Best Action reflects Hindi preference
    r_nba = http.get(f"/agents/next-best-action/{dev_id}", headers=headers)
    assert r_nba.status_code == 200
    assert r_nba.get_json()["language"] == "hi"

    # Weekly digest list & run
    r_run = http.post("/agents/digest/run", headers=headers, json={"device_id": dev_id})
    assert r_run.status_code == 200
    assert r_run.get_json()["skipped"] is False

    r_list = http.get(f"/agents/digest?device_id={dev_id}", headers=headers)
    assert r_list.status_code == 200
    body = r_list.get_json()
    assert body["unread_count"] == 1
    assert body["digests"][0]["language"] == "hi"
