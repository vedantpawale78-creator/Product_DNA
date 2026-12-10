"""
Comprehensive end-to-end test suite for ProductDNA Manufacturer-First
Digital Product Passport workflow.
"""

from __future__ import annotations

import copy
import hashlib
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

AGENT_DIR = Path(__file__).resolve().parents[1]
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

import hardware
import baseline
import comparison
import tamper
import diagnostic_agent
import api_server


# ──────────────────────────────────────────────────────────────
# In-memory Supabase PostgREST + RPC test double
# ──────────────────────────────────────────────────────────────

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

    def execute(self):
        rows = self._db.setdefault(self._table, [])
        now_iso = datetime.now(timezone.utc).isoformat()

        if self._op == "insert":
            row = copy.deepcopy(self._payload or {})
            row.setdefault("id", str(uuid.uuid4()))
            row.setdefault("created_at", now_iso)
            if self._table == "tamper_events":
                row.setdefault("detected_at", now_iso)
            rows.append(row)
            return _FakeResp([copy.deepcopy(row)])

        def _matches(r: dict) -> bool:
            return all(r.get(k) == v for k, v in self._filters)

        if self._op == "update":
            updated = []
            for r in rows:
                if _matches(r):
                    r.update(copy.deepcopy(self._payload or {}))
                    updated.append(copy.deepcopy(r))
            return _FakeResp(updated)

        matched = [copy.deepcopy(r) for r in rows if _matches(r)]
        if self._order_col:
            matched.sort(key=lambda r: r.get(self._order_col) or "", reverse=self._order_desc)
        if self._limit is not None:
            matched = matched[: self._limit]
        return _FakeResp(matched)


class _FakeAuth:
    def __init__(self, users_by_token: dict[str, tuple[str, str]]):
        self._users = users_by_token

    def get_user(self, token: str):
        info = self._users.get(token)
        if not info:
            return type("Resp", (), {"user": None})()
        uid, email = info
        user = type("User", (), {"id": uid, "email": email})()
        return type("Resp", (), {"user": user})()


class _FakeSupabaseClient:
    def __init__(self):
        self.db: dict[str, list[dict]] = {
            "device": [],
            "device_claim_secrets": [],
            "device_claims": [],
            "ownership_transfers": [],
            "registration_requests": [],
            "scans": [],
            "trust_scores": [],
            "tamper_events": [],
            "lifecycle_events": [],
            "user_profiles": [],
        }
        self.tokens: dict[str, tuple[str, str]] = {}
        self.auth = _FakeAuth(self.tokens)

    def table(self, name: str):
        return _FakeQuery(self.db, name)

    # Mirror the PostgreSQL SECURITY DEFINER RPC flows for end-to-end verification
    def rpc_register_manufacturer(
        self,
        actor_id: str,
        device_id: str,
        manufacturer_name: str,
        brand: str,
        model_name: str,
        serial_number: str,
        original_hardware: dict,
        claim_code: str = "",
    ) -> dict:
        prof = next((u for u in self.db["user_profiles"] if u["id"] == actor_id), None)
        if not prof or prof["role"] != "manufacturer":
            raise PermissionError("Only approved manufacturers can register devices.")
        row = {
            "id": str(uuid.uuid4()),
            "device_id": device_id,
            "nickname": f"{brand} {model_name}",
            "manufacturer_id": actor_id,
            "manufacturer_name": manufacturer_name,
            "brand": brand,
            "model_name": model_name,
            "serial_number": serial_number,
            "manufacturing_date": "2026-10-01",
            "manufacturing_location": "Bengaluru",
            "warranty_months": 24,
            "baseline_snapshot": copy.deepcopy(original_hardware),
            "original_hardware": copy.deepcopy(original_hardware),
            "owner_id": None,
            "verification_status": "verified",
            "lifecycle_stage": "manufactured",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self.db["device"].append(row)
        if claim_code.strip():
            self.db["device_claim_secrets"].append({
                "device_id": device_id,
                "claim_code_hash": hashlib.sha256(claim_code.strip().encode()).hexdigest(),
            })
        self.db["lifecycle_events"].append({
            "id": str(uuid.uuid4()),
            "device_id": device_id,
            "event_type": "registration",
            "title": "Manufactured & Registered",
            "actor_role": prof["role"],
            "organization": manufacturer_name,
            "verification_status": "verified",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        return row

    def rpc_claim_device(self, actor_id: str, device_id: str, claim_code: str = "") -> dict:
        dev = next((d for d in self.db["device"] if d["device_id"] == device_id), None)
        if not dev:
            raise ValueError("Device not found.")
        if dev["owner_id"] is not None:
            raise PermissionError("Device already claimed.")
        dev["owner_id"] = actor_id
        dev["lifecycle_stage"] = "active"
        prof = next((u for u in self.db["user_profiles"] if u["id"] == actor_id), None)
        if prof and prof["role"] == "buyer":
            prof["role"] = "owner"
        self.db["device_claims"].append({"device_id": device_id, "claimed_by": actor_id, "status": "approved"})
        self.db["lifecycle_events"].append({
            "id": str(uuid.uuid4()),
            "device_id": device_id,
            "event_type": "first_ownership_claim",
            "title": "First Ownership Claimed",
            "actor_role": "owner",
            "verification_status": "verified",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        return dev

    def rpc_transfer_ownership(self, from_id: str, to_id: str, device_id: str, transfer_code: str = "") -> dict:
        dev = next((d for d in self.db["device"] if d["device_id"] == device_id), None)
        if not dev or dev["owner_id"] != from_id:
            raise PermissionError("Only current owner can initiate transfer.")
        tr = {
            "id": str(uuid.uuid4()),
            "device_id": device_id,
            "from_owner_id": from_id,
            "transfer_code_hash": hashlib.sha256(transfer_code.strip().encode()).hexdigest() if transfer_code.strip() else None,
            "status": "pending",
        }
        self.db["ownership_transfers"].append(tr)
        # Accept transfer by new owner
        if to_id == from_id:
            raise PermissionError("Cannot transfer to self.")
        dev["owner_id"] = to_id
        tr["status"] = "accepted"
        tr["to_owner_id"] = to_id
        self.db["lifecycle_events"].append({
            "id": str(uuid.uuid4()),
            "device_id": device_id,
            "event_type": "ownership_transfer",
            "title": "Ownership Transferred",
            "actor_role": "owner",
            "verification_status": "verified",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        return dev


def _sample_snapshot() -> dict:
    return {
        "os": {"name": "Windows", "edition": "Windows 11 Home", "architecture": "AMD64", "hostname": "BUYER-PC"},
        "cpu": {"model": "Intel Core i5-13450HX", "manufacturer": "Intel", "physical_cores": 10, "logical_cores": 16, "utilization_pct": 20.0},
        "ram": [{
            "summary": {"total_gb": 15.7, "installed_gb": 16.0, "used_gb": 7.0, "available_gb": 8.7, "slots_total": 2, "slots_used": 1},
            "modules": [{"locator": "DIMM0", "capacity_gb": 16.0, "speed_mhz": 4800, "manufacturer": "Micron", "part_number": "MTC16G", "serial_number": "SER001", "type": "DDR5", "form_factor": "SODIMM"}],
        }],
        "disks": [{
            "partitions": [{"mountpoint": "C:\\", "total_gb": 476.0, "used_gb": 180.0, "free_gb": 296.0, "percent": 37.8}],
            "physical_drives": [{"model": "NVMe_SSD_512", "size_gb": 476.9, "serial": "DISK111", "interface": "NVMe", "status": "OK"}],
            "smart_drives": [{"name": "NVMe_SSD_512", "health_status": "Healthy", "bus_type": "NVMe"}],
        }],
        "gpu": {"name": "NVIDIA GeForce RTX 4050", "type": "discrete", "vram_gb": 6.0},
        "gpus": [{"name": "NVIDIA GeForce RTX 4050", "type": "discrete", "vram_gb": 6.0}, {"name": "Intel UHD Graphics", "type": "integrated", "vram_gb": 2.0}],
        "motherboard": {"manufacturer": "LENOVO", "product": "BOARD-X1", "serial": "MBSER999", "system_manufacturer": "LENOVO", "system_model": "LOQ 15"},
        "bios": {"manufacturer": "LENOVO", "version": "BIOS100", "release_date": "2026-01-01", "serial": "MBSER999"},
        "battery": {"available": True, "percent": 82.0, "plugged": True, "health_pct": 95.0, "design_capacity_mwh": 60000, "full_charge_capacity_mwh": 57000, "cycle_count": 100, "chemistry": "Lithium-Polymer", "manufacturer": "BATT-OEM"},
        "security": {"tpm_present": True, "tpm_version": "2.0", "secure_boot_enabled": True},
        "network_adapters": [{"name": "Wi-Fi", "physical": True, "mac": "AA-BB-CC-DD-EE-FF", "ipv4": "192.168.1.10", "is_up": True}],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@pytest.fixture
def fake_supabase(monkeypatch):
    client = _FakeSupabaseClient()
    for mod in (baseline, tamper, diagnostic_agent, api_server):
        monkeypatch.setattr(mod, "get_client", lambda: client)
    return client


# ──────────────────────────────────────────────────────────────
# Tests Covering Requirements 1–15
# ──────────────────────────────────────────────────────────────

def test_unregistered_device_returns_not_registered_without_fake_record(fake_supabase):
    snap = _sample_snapshot()
    res = diagnostic_agent.run_diagnostic_scan(snapshot_override=snap)
    assert res["ok"] is False
    assert res["registered"] is False
    assert res["verification_status"] == "not_registered"
    assert res["verification_label"] == "Not Registered"
    assert fake_supabase.db["device"] == []


def test_manufacturer_first_claim_duplicate_rejection_and_verification(fake_supabase, monkeypatch):
    factory_hw = _sample_snapshot()
    factory_hw["os"]["hostname"] = "FACTORY-LINE-01"
    dev_id = baseline.generate_device_id(factory_hw)

    fake_supabase.db["user_profiles"].extend([
        {"id": "uid-mfg", "email": "oem@lenovo.test", "role": "manufacturer"},
        {"id": "uid-buyer1", "email": "buyer1@test.com", "role": "buyer"},
        {"id": "uid-buyer2", "email": "buyer2@test.com", "role": "buyer"},
    ])
    fake_supabase.tokens["tok-buyer1"] = ("uid-buyer1", "buyer1@test.com")

    # 1. Unauthorized buyer cannot register factory device
    with pytest.raises(PermissionError):
        fake_supabase.rpc_register_manufacturer(
            "uid-buyer1", dev_id, "Lenovo", "Lenovo", "LOQ 15", "MBSER999", factory_hw
        )

    # 2. Manufacturer registers device (claim code optional / unused)
    fake_supabase.rpc_register_manufacturer(
        "uid-mfg", dev_id, "Lenovo", "Lenovo", "LOQ 15", "MBSER999", factory_hw
    )

    # 3. Signed-in buyer claims unclaimed device without a claim code
    claimed = fake_supabase.rpc_claim_device("uid-buyer1", dev_id)
    assert claimed["owner_id"] == "uid-buyer1"

    # 4. Duplicate claim by second buyer rejected
    with pytest.raises(PermissionError):
        fake_supabase.rpc_claim_device("uid-buyer2", dev_id)

    # 5. Buyer runs scan with different OS hostname & volatile telemetry -> Original Hardware Verified
    buyer_hw = copy.deepcopy(factory_hw)
    buyer_hw["os"]["hostname"] = "ALICE-LAPTOP"
    buyer_hw["cpu"]["utilization_pct"] = 92.0
    buyer_hw["battery"]["percent"] = 24.0
    res = diagnostic_agent.run_diagnostic_scan(snapshot_override=buyer_hw)
    assert res["ok"] is True
    assert res["device_id"] == dev_id
    assert res["verification_status"] == "verified"
    assert res["verification_label"] == "Original Hardware Verified"
    assert res["score"] == 100


def test_modification_tamper_repair_verification_and_ownership_transfer(fake_supabase, monkeypatch):
    base = _sample_snapshot()
    dev_id = baseline.generate_device_id(base)
    fake_supabase.db["user_profiles"].extend([
        {"id": "uid-mfg", "email": "oem@test.com", "role": "manufacturer"},
        {"id": "uid-owner1", "email": "owner1@test.com", "role": "buyer"},
        {"id": "uid-owner2", "email": "owner2@test.com", "role": "buyer"},
        {"id": "uid-svc", "email": "svc@test.com", "role": "service_center"},
    ])
    fake_supabase.tokens["tok-svc"] = ("uid-svc", "svc@test.com")
    fake_supabase.tokens["tok-owner1"] = ("uid-owner1", "owner1@test.com")

    fake_supabase.rpc_register_manufacturer("uid-mfg", dev_id, "Lenovo", "Lenovo", "LOQ 15", "MBSER999", base)
    fake_supabase.rpc_claim_device("uid-owner1", dev_id)

    # Hardware modification detected (RAM upgraded before service record)
    upgraded = copy.deepcopy(base)
    upgraded["ram"][0]["summary"]["installed_gb"] = 32.0
    upgraded["ram"][0]["modules"].append({
        "locator": "DIMM1", "capacity_gb": 16.0, "speed_mhz": 4800,
        "manufacturer": "Micron", "part_number": "MTC16G", "serial_number": "SER002", "type": "DDR5", "form_factor": "SODIMM",
    })
    res_mod = diagnostic_agent.run_diagnostic_scan(snapshot_override=upgraded)
    assert res_mod["verification_status"] == "hardware_modified"
    assert any(f["component"] == "ram" and f["change_kind"] == "added" for f in res_mod["flags"])

    # Submit repair/upgrade -> starts as verification_pending
    ev = baseline.record_lifecycle_event(
        device_id=dev_id,
        event_type="hardware_upgrade",
        title="RAM Upgrade 16 GB -> 32 GB",
        component="ram",
        previous_value="16.0 GB",
        new_value="32.0 GB",
        actor_role="service_center",
        verification_status="verification_pending",
    )
    assert ev is not None

    # If scan shows NO change -> MUST remain verification_pending
    v_pending = diagnostic_agent.verify_lifecycle_update(ev["id"], run_fresh_scan=True, snapshot_override=copy.deepcopy(base))
    assert v_pending["matched"] is False
    assert v_pending["verification_status"] == "verification_pending"

    # When scan confirms 32 GB RAM -> marked verified
    v_ok = diagnostic_agent.verify_lifecycle_update(ev["id"], run_fresh_scan=True, snapshot_override=upgraded)
    assert v_ok["matched"] is True
    assert v_ok["verification_status"] == "verified"

    # Tamper simulation workflow
    monkeypatch.setattr(diagnostic_agent, "collect_snapshot", lambda: copy.deepcopy(base))
    res_tamper = diagnostic_agent.run_tamper_workflow(explicit_device_id=dev_id)
    assert res_tamper["tamper_event"]["status"] == "verified_no_change"

    # Ownership transfer: owner1 -> owner2; then owner1 cannot transfer again
    fake_supabase.rpc_transfer_ownership("uid-owner1", "uid-owner2", dev_id)
    dev_after = baseline.fetch_device(dev_id)
    assert dev_after["owner_id"] == "uid-owner2"
    with pytest.raises(PermissionError):
        fake_supabase.rpc_transfer_ownership("uid-owner1", "uid-svc", dev_id)

    # Append-only lifecycle preserved
    types = [e["event_type"] for e in fake_supabase.db["lifecycle_events"]]
    assert "registration" in types
    assert "first_ownership_claim" in types
    assert "hardware_upgrade" in types
    assert "ownership_transfer" in types


def test_missing_identifiers_marked_unverifiable():
    base = {"cpu": {"model": "Unknown"}, "ram": [], "disks": [], "gpus": [], "motherboard": {"serial": "Unknown"}, "bios": {"version": "Unknown"}, "battery": {}, "security": {}}
    curr = copy.deepcopy(base)
    flags, comp_results = comparison.assess_components(base, curr)
    assert flags == []
    assert all(c["status"] == "unverifiable" for c in comp_results)


def test_flask_api_errors_and_real_collector(fake_supabase, monkeypatch):
    client = api_server.app.test_client()
    assert client.get("/health").status_code == 200
    assert client.post("/verify-update", json={}).status_code == 400
    assert client.post("/rebaseline", json={"device_id": "X"}).status_code == 401

    snap = hardware.collect_snapshot()
    assert snap["cpu"]["model"]
    assert "monitors" in snap and "peripherals" in snap and "security" in snap
    for key in (
        "chassis",
        "audio_devices",
        "wifi_connections",
        "bluetooth_connections",
        "bluetooth_radios",
        "wired_connections",
        "expansion_slots",
        "ports",
    ):
        assert key in snap
    assert all(w.get("state") == "connected" for w in snap["wifi_connections"])
    assert all(b.get("connected") is True for b in snap["bluetooth_connections"])
    assert all((p.get("category") or "").lower() != "bluetooth" for p in snap["peripherals"])


def test_owner_repair_entry_quick_scan_validation(fake_supabase):
    base = _sample_snapshot()
    dev_id = baseline.generate_device_id(base)
    fake_supabase.db["user_profiles"].extend([
        {"id": "uid-mfg", "email": "oem@test.com", "role": "manufacturer"},
        {"id": "uid-owner", "email": "owner@test.com", "role": "buyer"},
    ])
    fake_supabase.rpc_register_manufacturer("uid-mfg", dev_id, "Lenovo", "Lenovo", "LOQ 15", "MBSER999", base)
    fake_supabase.rpc_claim_device("uid-owner", dev_id)

    upgraded = copy.deepcopy(base)
    upgraded["ram"][0]["summary"]["installed_gb"] = 32.0
    upgraded["ram"][0]["modules"].append({
        "locator": "DIMM1", "capacity_gb": 16.0, "speed_mhz": 4800,
        "manufacturer": "Micron", "part_number": "MTC16G", "serial_number": "SER002", "type": "DDR5", "form_factor": "SODIMM",
    })

    # 1. Owner-entered repair with NO part changed: validated when hardware matches baseline
    no_part_ev = baseline.record_lifecycle_event(
        device_id=dev_id,
        event_type="repair",
        title="Cooling fan cleaning & thermal paste",
        actor_role="owner",
        organization="Care Service Pune",
        verification_status="verification_pending",
        metadata={"part_changed": False, "service_center_address": "FC Road, Pune 411004"},
    )
    assert no_part_ev is not None
    v_clean = diagnostic_agent.verify_lifecycle_update(no_part_ev["id"], run_fresh_scan=True, snapshot_override=copy.deepcopy(base))
    assert v_clean["matched"] is True
    assert v_clean["verification_status"] == "verified"
    assert v_clean["validation_outcome"] == "validated"

    # 2. Repair claiming NO part changed when RAM actually changed -> rejected (mismatch)
    v_lie = diagnostic_agent.verify_lifecycle_update(no_part_ev["id"], run_fresh_scan=True, snapshot_override=upgraded)
    assert v_lie["matched"] is False
    assert v_lie["verification_status"] == "rejected"
    assert v_lie["validation_outcome"] == "mismatch"

    # 3. Repair claiming RAM changed to "64 GB" when scan detects 32.0 GB -> rejected (mismatch)
    bad_spec_ev = baseline.record_lifecycle_event(
        device_id=dev_id,
        event_type="repair",
        title="RAM upgrade claimed 64 GB",
        component="ram",
        previous_value="16 GB",
        new_value="64 GB",
        actor_role="owner",
        organization="Care Service Pune",
        verification_status="verification_pending",
        metadata={"part_changed": True},
    )
    assert bad_spec_ev is not None
    v_bad_spec = diagnostic_agent.verify_lifecycle_update(bad_spec_ev["id"], run_fresh_scan=True, snapshot_override=upgraded)
    assert v_bad_spec["matched"] is False
    assert v_bad_spec["verification_status"] == "rejected"
    assert v_bad_spec["validation_outcome"] == "mismatch"

    # 4. Repair claiming RAM changed to "32 GB" (normalized vs "32.0 GB") -> validated
    good_spec_ev = baseline.record_lifecycle_event(
        device_id=dev_id,
        event_type="hardware_upgrade",
        title="RAM upgraded to 32 GB",
        component="ram",
        previous_value="16 GB",
        new_value="32 GB",
        actor_role="owner",
        organization="Care Service Pune",
        verification_status="verification_pending",
        metadata={"part_changed": True},
    )
    assert good_spec_ev is not None
    v_good_spec = diagnostic_agent.verify_lifecycle_update(good_spec_ev["id"], run_fresh_scan=True, snapshot_override=upgraded)
    assert v_good_spec["matched"] is True
    assert v_good_spec["verification_status"] == "verified"
    assert v_good_spec["validation_outcome"] == "validated"

    # 5. Non-scan-verifiable physical part (display) -> not_applicable / not_verifiable
    display_ev = baseline.record_lifecycle_event(
        device_id=dev_id,
        event_type="component_replacement",
        title="Replaced cracked IPS display panel",
        component="display",
        previous_value="BOE 1080p",
        new_value="AUO 144Hz 1080p",
        actor_role="owner",
        organization="Care Service Pune",
        verification_status="not_applicable",
        metadata={"part_changed": True},
    )
    assert display_ev is not None
    v_disp = diagnostic_agent.verify_lifecycle_update(display_ev["id"], run_fresh_scan=True, snapshot_override=upgraded)
    assert v_disp["verifiable"] is False
    assert v_disp["verification_status"] == "not_applicable"
    assert v_disp["validation_outcome"] == "not_verifiable"
