"""
Comprehensive test suite for ProductDNA AI Predictive Maintenance,
Degradation Fingerprinting, ML Readiness Gate, Jev Integration,
LLM Report Fallbacks, and Secured Flask API Endpoints.
"""

from __future__ import annotations

import copy
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

AGENT_DIR = Path(__file__).resolve().parents[1]
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

import api_server
import baseline
import diagnostic_agent
import tamper
from ai_analysis import generate_diagnostic_report
from jev_integration.jev_client import JevClient
from jev_integration.jev_decision_engine import evaluate_maintenance_decisions
from predictive_maintenance import data_collector
from predictive_maintenance.anomaly_detector import detect_telemetry_anomalies
from predictive_maintenance.component_predictor import HeuristicComponentPredictor
from predictive_maintenance.degradation_model import compute_degradation_fingerprint
from predictive_maintenance.feature_engineering import build_feature_bundle
from predictive_maintenance.model_evaluation import chronological_split
from predictive_maintenance.model_registry import check_model_readiness
from predictive_maintenance.model_training import (
    generate_synthetic_pipeline_test_dataset,
    train_predictive_models,
)
from predictive_maintenance.prediction_service import run_predictive_maintenance
from tests.test_productdna_workflow import _FakeSupabaseClient, _sample_snapshot


@pytest.fixture
def pm_supabase(monkeypatch):
    client = _FakeSupabaseClient()
    # Ensure new predictive maintenance tables exist in fake DB
    for tbl in (
        "device_health_history",
        "component_health_predictions",
        "maintenance_recommendations",
        "diagnostic_reports",
    ):
        client.db.setdefault(tbl, [])
    for mod in (baseline, tamper, diagnostic_agent, api_server, data_collector):
        monkeypatch.setattr(mod, "get_client", lambda: client)
    return client


def _register_and_claim(client: _FakeSupabaseClient):
    snap = _sample_snapshot()
    dev_id = baseline.generate_device_id(snap)
    client.db["user_profiles"].extend([
        {"id": "uid-mfg", "email": "oem@test.com", "role": "manufacturer"},
        {"id": "uid-owner", "email": "owner@test.com", "role": "buyer"},
        {"id": "uid-other", "email": "other@test.com", "role": "buyer"},
        {"id": "uid-svc", "email": "svc@test.com", "role": "service_center"},
    ])
    client.tokens["tok-mfg"] = ("uid-mfg", "oem@test.com")
    client.tokens["tok-owner"] = ("uid-owner", "owner@test.com")
    client.tokens["tok-other"] = ("uid-other", "other@test.com")
    client.tokens["tok-svc"] = ("uid-svc", "svc@test.com")

    client.rpc_register_manufacturer("uid-mfg", dev_id, "Lenovo", "Lenovo", "LOQ 15", "MBSER999", snap)
    client.rpc_claim_device("uid-owner", dev_id)
    dev = baseline.fetch_device(dev_id)
    return dev, snap


def test_health_history_collection_and_duplicate_scan_prevention(pm_supabase, tmp_path):
    dev, snap = _register_and_claim(pm_supabase)

    row1 = data_collector.record_health_snapshot(
        device_id=dev["device_id"],
        snapshot=snap,
        scan_id="scan-uuid-1",
        health_score=92,
        trust_score=100,
        baseline_created_at=dev["manufacturing_date"],
    )
    row2 = data_collector.record_health_snapshot(
        device_id=dev["device_id"],
        snapshot=snap,
        scan_id="scan-uuid-1",
        health_score=92,
        trust_score=100,
        baseline_created_at=dev["manufacturing_date"],
    )
    assert row1 is not None and row2 is not None
    assert len(pm_supabase.db["device_health_history"]) == 1
    assert row1["battery_health_pct"] == 95.0
    assert row1["battery_cycle_count"] == 100


def test_degradation_rate_and_abnormal_drop_anomaly_detection():
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # Normal 0.5%/month loss for 5 months, then sudden 8% drop in 1 month
    history = [
        {"recorded_at": (t0 + timedelta(days=30 * i)).isoformat(), "battery_health_pct": 96.0 - 0.5 * i, "ssd_wear_pct": 2.0 + 0.3 * i, "health_score": 95 - i}
        for i in range(5)
    ]
    history.append({
        "recorded_at": (t0 + timedelta(days=180)).isoformat(),
        "battery_health_pct": 85.0,  # sudden -9.0% drop
        "ssd_wear_pct": 4.0,
        "health_score": 82,
    })

    anom = detect_telemetry_anomalies(history, history[-1])
    assert anom["status"] == "unusual_measurement"
    assert anom["is_anomalous"] is True
    assert anom["confirmed_failure"] is False

    fp = compute_degradation_fingerprint("PDNA-TEST", history, anomaly_result=anom)
    assert fp["classification"] == "Abnormal degradation"
    assert fp["rates"]["battery_degradation_rate_per_month"] is not None
    assert fp["rates"]["battery_degradation_rate_per_month"] > 1.0


def test_insufficient_history_and_missing_sensor_handling(pm_supabase, tmp_path):
    dev, _ = _register_and_claim(pm_supabase)
    empty_snap = {
        "cpu": {"model": "Test CPU", "utilization_pct": None, "temperature_c": None},
        "ram": [{"summary": {"installed_gb": 16.0, "percent": 40.0}, "modules": []}],
        "disks": [{"partitions": [], "physical_drives": [], "smart_drives": []}],
        "gpus": [{"name": "Integrated GPU", "temperature_c": None}],
        "battery": {"available": True, "health_pct": None, "cycle_count": None},
        "security": {},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    pm = run_predictive_maintenance(
        device=dev,
        snapshot=empty_snap,
        flags=[],
        trust_score=100,
        health_score=95,
        scan_id="scan-missing-1",
        persist=True,
        base_dir=tmp_path,
    )
    assert pm["degradation_fingerprint"]["classification"] == "Insufficient historical data"
    assert pm["anomaly_detection"]["status"] == "insufficient_data"

    comps = {c["component_type"]: c for c in pm["component_predictions"]}
    # RAM without ECC error telemetry must NOT invent a health percentage
    assert comps["ram"]["current_health"] is None
    assert comps["ram"]["risk_level"] == "unavailable"
    assert "ram_ecc_errors" in comps["ram"]["unavailable_signals"]
    # CPU/GPU without temperature sensors must explicitly mark unavailable
    assert comps["cpu"]["current_health"] is None
    assert "cpu_temperature" in comps["cpu"]["unavailable_signals"]
    assert comps["gpu"]["current_health"] is None


def test_ml_readiness_gate_blocks_synthetic_and_evaluates_chronologically(tmp_path):
    syn = generate_synthetic_pipeline_test_dataset(n_samples=60)
    tr, val, te = chronological_split(syn, timestamp_key="recorded_at")
    assert tr[-1]["recorded_at"] <= val[0]["recorded_at"] <= te[0]["recorded_at"]

    # Training with synthetic data succeeds for pipeline test, but readiness gate MUST keep Mode A active
    res_syn = train_predictive_models(syn, is_synthetic=True, base_dir=tmp_path)
    assert res_syn["ok"] is True
    assert res_syn["production_activated"] is False

    readiness = check_model_readiness(history_sample_count=60, labelled_failure_count=20, base_dir=tmp_path)
    assert readiness["ml_ready"] is False
    assert readiness["active_mode"] == "initial_estimation"

    # Non-synthetic dataset below threshold is rejected safely
    res_small = train_predictive_models(syn[:10], is_synthetic=False, base_dir=tmp_path)
    assert res_small["ok"] is False
    assert res_small["trained"] is False

    # Valid non-synthetic dataset >= thresholds activates Mode B
    res_real = train_predictive_models(syn, is_synthetic=False, base_dir=tmp_path)
    assert res_real["ok"] is True
    assert res_real["production_activated"] is True
    readiness_ok = check_model_readiness(history_sample_count=60, labelled_failure_count=20, base_dir=tmp_path)
    assert readiness_ok["ml_ready"] is True
    assert readiness_ok["active_mode"] == "trained_ml"
    assert readiness_ok["validation_metrics"] is not None


def test_jev_api_integration_and_timeout_fallback(pm_supabase, monkeypatch, tmp_path):
    dev, snap = _register_and_claim(pm_supabase)
    pm = run_predictive_maintenance(
        device=dev,
        snapshot=snap,
        flags=[],
        trust_score=100,
        health_score=94,
        scan_id="scan-jev-1",
        persist=False,
        base_dir=tmp_path,
    )

    # 1. Mocked HTTP 200 Jev response
    class _MockResp:
        ok = True
        status_code = 200

        def json(self):
            return {
                "model": "jev-latest",
                "answers": {
                    "highest_maintenance_priority": {"type": "choice", "choice": "battery_service", "confidence": 0.91},
                    "immediate_inspection_component": {"type": "choice", "choice": "battery", "confidence": 0.87},
                    "maintenance_risk_level": {"type": "score", "score": 2.1, "confidence": 0.84},
                    "replace_battery_soon": {"type": "noul", "noul": 0.72},
                    "ssd_action": {"type": "choice", "choice": "continue_normal_use", "confidence": 0.93},
                    "preventive_maintenance_30_days": {"type": "noul", "noul": 0.68},
                    "suitable_for_continued_usage": {"type": "noul", "noul": 0.89},
                    "refurbish_vs_replace": {"type": "choice", "choice": "component_repair_or_refurbish", "confidence": 0.9},
                },
            }

    monkeypatch.setattr("jev_integration.jev_client._HAS_TYPESAFE_SDK", False)
    monkeypatch.setattr(requests, "post", lambda *a, **kw: _MockResp())
    client_ok = JevClient(api_key="test-key-secret")
    jev_ok = evaluate_maintenance_decisions(dev, 100, 94, "verified", [], pm, client=client_ok)
    assert jev_ok["jev_available"] is True
    assert jev_ok["highest_priority"] == "battery_service"
    assert jev_ok["replace_battery_soon"] is True
    assert jev_ok["risk_level"] == "elevated"

    # 2. Timeout -> deterministic fallback without crashing
    def _raise_timeout(*_a, **_kw):
        raise requests.Timeout("timed out")

    monkeypatch.setattr(requests, "post", _raise_timeout)
    jev_fb = evaluate_maintenance_decisions(dev, 100, 94, "verified", [], pm, client=client_ok)
    assert jev_fb["jev_available"] is False
    assert jev_fb["engine"] == "deterministic_fallback"
    assert len(jev_fb["recommendations"]) >= 1

    # 3. LLM unavailable fallback generates complete 12-section report
    report = generate_diagnostic_report(
        device=dev,
        trust_score=100,
        health_score=94,
        verification_status="verified",
        flags=[],
        consistency_analysis={"summary": "Consistent"},
        pm_result=pm,
        jev_result=jev_fb,
        use_cloud_llm=False,
    )
    assert report["llm_engine"] == "local_template"
    assert len(report["report_sections"]) == 12
    assert "Trust Score of 100/100" in report["report_text"]


def test_api_auth_ownership_full_scan_and_db_failure_resilience(pm_supabase, monkeypatch, tmp_path):
    dev, snap = _register_and_claim(pm_supabase)
    dev_id = dev["device_id"]
    client = api_server.app.test_client()

    # Unauthenticated -> 401
    assert client.get(f"/api/predictive-maintenance/{dev_id}").status_code == 401
    assert client.get("/api/model-status").status_code == 401

    # Unrelated buyer -> 403
    r_other = client.get(
        f"/api/predictive-maintenance/{dev_id}",
        headers={"Authorization": "Bearer tok-other"},
    )
    assert r_other.status_code == 403

    # Owner cannot trigger admin ML training -> 403
    r_train_owner = client.post(
        "/api/predictive-maintenance/train",
        headers={"Authorization": "Bearer tok-owner"},
        json={},
    )
    assert r_train_owner.status_code == 403

    # Full scan persists history, component predictions, recommendations, and diagnostic report
    scan_res = diagnostic_agent.run_diagnostic_scan(
        triggered_by="uid-owner",
        explicit_device_id=dev_id,
        snapshot_override=snap,
    )
    assert scan_res["ok"] is True
    assert scan_res["predictive_maintenance"] is not None
    assert scan_res["jev_decisions"] is not None
    assert scan_res["diagnostic_report"] is not None
    assert len(pm_supabase.db["device_health_history"]) == 1
    assert len(pm_supabase.db["component_health_predictions"]) >= 3
    assert len(pm_supabase.db["maintenance_recommendations"]) >= 1
    assert len(pm_supabase.db["diagnostic_reports"]) == 1

    # Authorized owner API requests succeed
    r_pm = client.get(
        f"/api/predictive-maintenance/{dev_id}",
        headers={"Authorization": "Bearer tok-owner"},
    )
    assert r_pm.status_code == 200
    body = r_pm.get_json()
    assert body["ok"] is True
    assert "predictive_maintenance" in body
    assert "jev_decisions" in body
    assert "diagnostic_report" in body

    r_hist = client.get(
        f"/api/device-health-history/{dev_id}",
        headers={"Authorization": "Bearer tok-owner"},
    )
    assert r_hist.status_code == 200 and r_hist.get_json()["count"] == 1

    r_status = client.get("/api/model-status", headers={"Authorization": "Bearer tok-owner"})
    assert r_status.status_code == 200
    status_json = r_status.get_json()
    assert "SUPABASE_KEY" not in str(status_json)
    assert "TYPESAFE_API_KEY" not in str(status_json)

    # Analyze endpoint works and updates recommendations/report without duplicating history
    r_analyze = client.post(
        f"/api/predictive-maintenance/analyze/{dev_id}",
        headers={"Authorization": "Bearer tok-owner"},
        json={"record_history": False},
    )
    assert r_analyze.status_code == 200
    assert len(pm_supabase.db["device_health_history"]) == 1

    # Database failure during predictive persistence must NOT crash core scan workflow
    monkeypatch.setattr(
        data_collector,
        "record_health_snapshot",
        lambda **_kw: (_ for _ in ()).throw(RuntimeError("DB write timeout")),
    )
    scan_res2 = diagnostic_agent.run_diagnostic_scan(
        triggered_by="uid-owner",
        explicit_device_id=dev_id,
        snapshot_override=copy.deepcopy(snap),
    )
    assert scan_res2["ok"] is True
    assert scan_res2["score"] == 100


def test_live_preview_endpoint_returns_full_jev_and_pm_without_db_writes(pm_supabase):
    snap = _sample_snapshot()
    pm_supabase.db["user_profiles"].append({"id": "uid-owner", "email": "owner@test.com", "role": "owner"})
    pm_supabase.tokens["tok-owner"] = ("uid-owner", "owner@test.com")
    client = api_server.app.test_client()

    # Unauthenticated -> 401
    assert client.post("/api/predictive-maintenance/preview", json={"snapshot": snap}).status_code == 401

    # Authenticated owner gets full live predictive maintenance + Jev decisions + report with 0 DB writes
    res = client.post(
        "/api/predictive-maintenance/preview",
        headers={"Authorization": "Bearer tok-owner"},
        json={"snapshot": snap},
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    assert body["registered"] is False
    assert body["preview"] is True
    assert len(body["predictive_maintenance"]["component_predictions"]) == 5
    assert body["jev_decisions"]["highest_priority"] is not None
    assert len(body["diagnostic_report"]["report_sections"]) == 12
    assert pm_supabase.db["device"] == []
    assert pm_supabase.db["scans"] == []
    assert pm_supabase.db["device_health_history"] == []
