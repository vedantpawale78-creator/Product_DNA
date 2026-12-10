"""
api_server.py – Local HTTP API for ProductDNA.

Bridges the React dashboard with local Windows hardware collection,
manufacturer baseline autofill, hardware verification scans, tamper
simulation, repair verification, and authorized re-baseline workflows.
"""

from __future__ import annotations

import sys
import traceback
from datetime import datetime, timezone
from typing import Any

try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from flask import Flask, jsonify, request
from flask.wrappers import Response as FlaskResponse

try:
    from flask_cors import CORS
    _has_cors = True
except ImportError:
    _has_cors = False

from config import API_SERVER_HOST, API_SERVER_PORT
from nemotron_client import is_nemotron_enabled
from nemotron_features import (
    build_resale_summary,
    check_device_photo,
    extract_lifecycle_document,
    triage_scan,
)
from hardware import collect_snapshot
from baseline import generate_device_id, extract_hardware_serial
from diagnostic_agent import (
    run_diagnostic_scan,
    run_tamper_workflow,
    verify_lifecycle_update,
    authorize_rebaseline,
)
from supabase_client import get_client

app = Flask(__name__)
if _has_cors:
    CORS(app)
else:
    @app.after_request
    def add_cors(response: FlaskResponse):
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
        return response


def _resolve_actor() -> tuple[str | None, str | None, str | None]:
    """Resolve (user_id, email, role) from Supabase Auth Bearer JWT."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return None, None, None
    token = auth_header.split(" ", 1)[1].strip()
    if not token:
        return None, None, None
    try:
        user_resp = get_client().auth.get_user(token)
        user = getattr(user_resp, "user", None)
        if not user:
            return None, None, None
        prof = (
            get_client()
            .table("user_profiles")
            .select("role")
            .eq("id", user.id)
            .limit(1)
            .execute()
        )
        role = prof.data[0]["role"] if prof.data else "buyer"
        return user.id, user.email, role
    except Exception:
        return None, None, None


def _require_roles(allowed_roles: set[str]):
    actor_id, _, role = _resolve_actor()
    if not actor_id or not role:
        return None, None, (jsonify({"ok": False, "error": "Authentication required."}), 401)
    if role not in allowed_roles:
        return None, None, (jsonify({"ok": False, "error": f"Role '{role}' is not authorized."}), 403)
    return actor_id, role, None


def _read_uploaded_image_bytes() -> bytes:
    uploaded = request.files.get("file") or request.files.get("image")
    if uploaded is None:
        raise ValueError("Image file upload ('file') is required.")
    return uploaded.read()


@app.route("/capabilities", methods=["GET"])
def capabilities():
    enabled = is_nemotron_enabled()
    return jsonify({
        "ok": True,
        "nemotron_enabled": enabled,
        "features": {
            "document_extraction": enabled,
            "photo_check": enabled,
            "plain_summary": enabled,
            "triage": enabled,
            "resale_summary": enabled,
        },
    })


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "service": "ProductDNA Local Agent API",
        "time": datetime.now(timezone.utc).isoformat(),
    })


@app.route("/hardware", methods=["GET"])
def hardware():
    """Live hardware snapshot + candidate Device ID & serial (no DB writes)."""
    try:
        snap = collect_snapshot()
        return jsonify({
            "ok": True,
            "suggested_device_id": generate_device_id(snap),
            "detected_serial": extract_hardware_serial(snap),
            "snapshot": snap,
        })
    except Exception:
        return jsonify({"ok": False, "error": traceback.format_exc()}), 500


@app.route("/scan", methods=["GET", "POST"])
def scan():
    """Verify local hardware against manufacturer baseline and save scan."""
    try:
        actor_id, _, role = _resolve_actor()
        if role == "buyer":
            return jsonify({"ok": False, "error": "Claim ownership before running verification scans."}), 403

        body: dict[str, Any] = request.get_json(silent=True) or {}
        scan_type = body.get("scan_type") or "verification"
        explicit_device_id = body.get("device_id")

        result = run_diagnostic_scan(
            scan_type=scan_type,
            triggered_by=actor_id,
            explicit_device_id=explicit_device_id,
        )
        if not result.get("registered", True):
            return jsonify(result), 404
        return jsonify(result)
    except Exception:
        err = traceback.format_exc()
        print(f"[api] Scan error:\n{err}")
        return jsonify({"ok": False, "error": err}), 500


@app.route("/tamper/simulate", methods=["POST"])
def tamper_simulate():
    """Execute the 6-step software tamper detection workflow."""
    try:
        actor_id, _, role = _resolve_actor()
        if role and role not in ("owner", "service_center", "manufacturer", "refurbisher"):
            return jsonify({"ok": False, "error": f"Role '{role}' cannot trigger tamper checks."}), 403

        body: dict[str, Any] = request.get_json(silent=True) or {}
        event_type = body.get("event_type") or "enclosure_opened"
        note = body.get("note") or "Simulated software tamper trigger from ProductDNA dashboard."
        explicit_device_id = body.get("device_id")

        result = run_tamper_workflow(
            event_type=event_type,
            source="dashboard_simulation",
            note=note,
            triggered_by=actor_id,
            explicit_device_id=explicit_device_id,
        )
        if not result.get("registered", True):
            return jsonify(result), 404
        return jsonify(result)
    except Exception:
        err = traceback.format_exc()
        print(f"[api] Tamper simulation error:\n{err}")
        return jsonify({"ok": False, "error": err}), 500


@app.route("/verify-update", methods=["POST"])
def verify_update():
    """Verify a submitted service/repair/upgrade record against a hardware scan."""
    try:
        actor_id, _, role = _resolve_actor()
        if role and role not in ("owner", "service_center", "manufacturer", "refurbisher"):
            return jsonify({"ok": False, "error": f"Role '{role}' cannot verify service updates."}), 403

        body: dict[str, Any] = request.get_json(silent=True) or {}
        event_id = body.get("lifecycle_event_id")
        if not event_id:
            return jsonify({"ok": False, "error": "lifecycle_event_id is required."}), 400

        run_fresh = bool(body.get("run_fresh_scan", True))
        result = verify_lifecycle_update(
            lifecycle_event_id=event_id,
            run_fresh_scan=run_fresh,
            triggered_by=actor_id,
        )
        status_code = 200 if result.get("ok") else 400
        return jsonify(result), status_code
    except Exception:
        err = traceback.format_exc()
        print(f"[api] Verify update error:\n{err}")
        return jsonify({"ok": False, "error": err}), 500


@app.route("/rebaseline", methods=["POST"])
def rebaseline():
    """Authorized verification baseline update (manufacturer / service_center only)."""
    try:
        actor_id, actor_email, role = _resolve_actor()
        if not actor_id or not role:
            return jsonify({"ok": False, "error": "Authentication required for re-baseline."}), 401

        body: dict[str, Any] = request.get_json(silent=True) or {}
        device_id = body.get("device_id")
        reason = body.get("reason") or "Authorized hardware baseline update"
        if not device_id:
            return jsonify({"ok": False, "error": "device_id is required."}), 400

        result = authorize_rebaseline(
            device_id=device_id,
            actor_id=actor_id,
            actor_email=actor_email,
            actor_role=role,
            reason=reason,
        )
        status_code = 200 if result.get("ok") else 403
        return jsonify(result), status_code
    except Exception:
        err = traceback.format_exc()
        print(f"[api] Rebaseline error:\n{err}")
        return jsonify({"ok": False, "error": err}), 500


@app.route("/lifecycle/extract-document", methods=["POST"])
def lifecycle_extract_document():
    """Extract structured repair/receipt fields from PNG/JPEG upload (never writes to DB)."""
    _, _, err_resp = _require_roles({"owner", "service_center", "manufacturer", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        raw_bytes = _read_uploaded_image_bytes()
        res = extract_lifecycle_document(raw_bytes)
        if not res.get("ok") and "not configured" in (res.get("error") or "").lower():
            return jsonify(res), 503
        return jsonify(res), 200
    except ValueError as ve:
        return jsonify({"ok": False, "fields": None, "valid": False, "error": str(ve)}), 400
    except Exception:
        return jsonify({"ok": False, "fields": None, "valid": False, "error": "Document extraction failed."}), 500


@app.route("/scan/photo-check", methods=["POST"])
def scan_photo_check():
    """Advisory tamper seal / internal hardware photo check (never writes tamper_events or alters scores)."""
    _, _, err_resp = _require_roles({"service_center", "manufacturer", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        raw_bytes = _read_uploaded_image_bytes()
        res = check_device_photo(raw_bytes)
        return jsonify(res), 200
    except ValueError as ve:
        return jsonify({"ok": False, "error": str(ve)}), 400
    except Exception:
        return jsonify({"ok": False, "error": "Photo check failed."}), 500


@app.route("/triage/<scan_id>", methods=["POST"])
def triage_flagged_scan(scan_id: str):
    """Read-only service-center triage loop for a flagged scan."""
    _, _, err_resp = _require_roles({"service_center", "manufacturer", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        body, status_code = triage_scan(scan_id)
        return jsonify(body), status_code
    except Exception:
        return jsonify({"ok": False, "error": "Triage failed."}), 500


@app.route("/passport/<device_id>/resale-summary", methods=["POST"])
def passport_resale_summary(device_id: str):
    """Generate deterministic resale facts + advisory listing description."""
    actor_id, role, err_resp = _require_roles({"owner", "manufacturer", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        body, status_code = build_resale_summary(device_id, actor_id=actor_id, actor_role=role)
        return jsonify(body), status_code
    except Exception:
        return jsonify({"ok": False, "error": "Resale summary failed."}), 500


if __name__ == "__main__":
    print("=" * 55)
    print("  ProductDNA Local API")
    print(f"  http://{API_SERVER_HOST}:{API_SERVER_PORT}")
    print("  Press Ctrl+C to stop")
    print("=" * 55)
    app.run(host=API_SERVER_HOST, port=API_SERVER_PORT, debug=False, use_reloader=False)
