"""
Tests for diagnostic_agent/jev_client.py advisory TypeSafe Jev client.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

AGENT_DIR = Path(__file__).resolve().parents[1]
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

import config
import jev_client


def _sample_inputs():
    flags = [
        {
            "type": "hardware_change",
            "change_kind": "replaced",
            "component": "storage",
            "severity": "warning",
            "message": "Storage drive replaced: 'Samsung 980 · 512 GB · S/N S5GZNF0R123456' -> 'WD Black · 1000 GB · S/N WD99887766'.",
            "baseline_value": "Samsung 980 · S/N S5GZNF0R123456",
            "current_value": "WD Black · S/N WD99887766",
        },
        {
            "type": "battery_degradation",
            "change_kind": "degraded",
            "component": "battery",
            "severity": "warning",
            "message": "Battery health degraded significantly (92.0% -> 68.0%).",
            "baseline_value": "92.0%",
            "current_value": "68.0%",
        },
        {
            "type": "hardware_change",
            "change_kind": "removed",
            "component": "network",
            "severity": "warning",
            "message": "Physical network adapter removed or changed (AA:BB:CC:DD:EE:FF).",
            "baseline_value": "AA:BB:CC:DD:EE:FF",
            "current_value": "Removed",
        },
    ]
    tamper_events = [
        {
            "id": "tamper-1",
            "device_id": "DEV-SECRET-12345",
            "event_type": "enclosure_opened",
            "status": "verified_change",
            "detected_at": "2026-12-01T10:00:00+00:00",
        }
    ]
    lifecycle_events = [
        {
            "id": "life-1",
            "device_id": "DEV-SECRET-12345",
            "event_type": "repair",
            "component": "storage",
            "verification_status": "verification_pending",
            "actor_email": "tech@example.com",
            "created_at": "2026-12-05T10:00:00+00:00",
        }
    ]
    consistency = {
        "status": "inconsistent",
        "summary": "Detected changes in storage, network for user@example.com lack authorization records.",
        "explained_components": [],
        "unexplained_components": ["storage", "network"],
    }
    return flags, tamper_events, lifecycle_events, consistency, 70, 74


def test_returns_none_with_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "JEV_API_KEY", "")
    post_mock = MagicMock()
    monkeypatch.setattr(requests, "post", post_mock)

    flags, tamper_events, lifecycle_events, consistency, trust, health = _sample_inputs()
    result = jev_client.analyse_with_jev(
        flags, tamper_events, lifecycle_events, consistency, trust, health
    )

    assert result is None
    post_mock.assert_not_called()


def test_returns_none_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "JEV_API_KEY", "test-jev-key")
    monkeypatch.setattr(config, "JEV_MODEL", "")

    def raise_timeout(*args, **kwargs):
        raise requests.Timeout("Request timed out")

    monkeypatch.setattr(requests, "post", raise_timeout)

    flags, tamper_events, lifecycle_events, consistency, trust, health = _sample_inputs()
    result = jev_client.analyse_with_jev(
        flags, tamper_events, lifecycle_events, consistency, trust, health
    )

    assert result is None


def test_returns_none_on_500_response(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "JEV_API_KEY", "test-jev-key")
    monkeypatch.setattr(config, "JEV_MODEL", "")

    resp = MagicMock()
    resp.status_code = 500
    resp.json.return_value = {"error": "Internal Server Error"}
    monkeypatch.setattr(requests, "post", MagicMock(return_value=resp))

    flags, tamper_events, lifecycle_events, consistency, trust, health = _sample_inputs()
    result = jev_client.analyse_with_jev(
        flags, tamper_events, lifecycle_events, consistency, trust, health
    )

    assert result is None


def test_returns_none_on_malformed_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "JEV_API_KEY", "test-jev-key")

    resp = MagicMock()
    resp.status_code = 200
    resp.json.side_effect = ValueError("Invalid JSON")
    monkeypatch.setattr(requests, "post", MagicMock(return_value=resp))

    flags, tamper_events, lifecycle_events, consistency, trust, health = _sample_inputs()
    result = jev_client.analyse_with_jev(
        flags, tamper_events, lifecycle_events, consistency, trust, health
    )

    assert result is None


def test_parses_valid_mocked_response_and_sanitizes_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "JEV_API_KEY", "test-jev-key")
    monkeypatch.setattr(config, "JEV_MODEL", "")

    mocked_api_payload = {
        "answers": {
            "change_risk": {
                "score": 3,
                "confidence": 0.82,
                "legend": [
                    "routine, no concern",
                    "minor wear or authorized service change, low concern",
                    "unexplained or unverified hardware modification requiring inspection, moderate concern",
                    "very likely unauthorized tampering",
                ],
                "probabilities": [0.02, 0.11, 0.72, 0.15],
            },
            "tamper_intrusion": {
                "noul": 0.64,
            },
            "lifecycle_recommendation": {
                "choice": "repair",
                "confidence": 0.79,
                "probabilities": {
                    "repair": 0.79,
                    "reuse": 0.10,
                    "resell": 0.04,
                    "recycle": 0.07,
                },
            },
        }
    }

    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = mocked_api_payload
    post_mock = MagicMock(return_value=resp)
    monkeypatch.setattr(requests, "post", post_mock)

    flags, tamper_events, lifecycle_events, consistency, trust, health = _sample_inputs()
    result = jev_client.analyse_with_jev(
        flags, tamper_events, lifecycle_events, consistency, trust, health
    )

    assert result == {
        "change_risk": {
            "score": 3,
            "confidence": 0.82,
            "legend": mocked_api_payload["answers"]["change_risk"]["legend"],
            "probabilities": [0.02, 0.11, 0.72, 0.15],
        },
        "tamper_intrusion": {
            "noul": 0.64,
        },
        "lifecycle_recommendation": {
            "choice": "repair",
            "confidence": 0.79,
            "probabilities": {
                "repair": 0.79,
                "reuse": 0.10,
                "resell": 0.04,
                "recycle": 0.07,
            },
        },
        "engine": "jev",
        "model": "typesafe/jev-1.14",
    }

    post_mock.assert_called_once()
    call_args, call_kwargs = post_mock.call_args
    assert call_args[0] == "https://openrouter.ai/api/alpha/decisions"
    assert call_kwargs["headers"]["Authorization"] == "Bearer test-jev-key"
    assert call_kwargs["timeout"] == 8

    sent_body = call_kwargs["json"]
    assert sent_body["model"] == "typesafe/jev-1.14"
    assert set(sent_body["questions"].keys()) == {
        "change_risk",
        "tamper_intrusion",
        "lifecycle_recommendation",
    }
    assert sent_body["questions"]["change_risk"]["type"] == "score"
    assert len(sent_body["questions"]["change_risk"]["criteria"]) == 4
    assert sent_body["questions"]["tamper_intrusion"]["type"] == "noul"
    assert "criteria" not in sent_body["questions"]["tamper_intrusion"]
    assert sent_body["questions"]["lifecycle_recommendation"]["type"] == "choice"
    assert set(sent_body["questions"]["lifecycle_recommendation"]["criteria"].keys()) == {
        "repair",
        "reuse",
        "resell",
        "recycle",
    }

    # Verify PII / hardware identifiers are stripped and battery delta is precomputed
    serialized_state = json.dumps(sent_body["state"])
    assert "S5GZNF0R123456" not in serialized_state
    assert "WD99887766" not in serialized_state
    assert "AA:BB:CC:DD:EE:FF" not in serialized_state
    assert "DEV-SECRET-12345" not in serialized_state
    assert "tech@example.com" not in serialized_state
    assert "user@example.com" not in serialized_state
    assert sent_body["state"]["battery_metrics"]["health_delta_pct"] == -24.0
