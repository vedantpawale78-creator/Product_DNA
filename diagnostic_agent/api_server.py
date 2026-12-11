"""
api_server.py – Local HTTP API for ProductDNA.

Bridges the React dashboard with local Windows hardware collection,
manufacturer baseline autofill, hardware verification scans, tamper
simulation, repair verification, and authorized re-baseline workflows.
"""

from __future__ import annotations

import secrets
import sys
import traceback
import uuid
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

from config import (
    API_SERVER_HOST,
    API_SERVER_PORT,
    TAMPER_SENSOR_AUTOSTART,
    WEEKLY_DIGEST_ENABLED,
    WEEKLY_DIGEST_INITIAL_DELAY_SEC,
    WEEKLY_DIGEST_INTERVAL_HOURS,
)
from tamper_sensor import get_tamper_monitor, list_serial_ports
from agents import (
    NextBestActionAgent,
    ReceiptToEventAgent,
    WeeklyDigestAgent,
    WeeklyDigestScheduler,
)
from agents.storage_fallback import get_user_preferences, save_user_preferences
from nemotron_client import is_nemotron_enabled
from nemotron_features import (
    build_resale_summary,
    check_device_photo,
    extract_lifecycle_document,
    triage_scan,
)
from hardware import collect_snapshot
from baseline import generate_device_id, extract_hardware_serial, lookup_registered_device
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
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, OPTIONS"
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


def _build_device_summary(dev: dict[str, Any]) -> dict[str, Any]:
    return {
        "device_id": dev.get("device_id"),
        "serial_number": dev.get("serial_number"),
        "manufacturer_name": dev.get("manufacturer_name"),
        "brand": dev.get("brand"),
        "model_name": dev.get("model_name"),
        "nickname": dev.get("nickname"),
        "manufacturing_date": dev.get("manufacturing_date"),
        "warranty_months": dev.get("warranty_months"),
    }


def _extract_user_meta(user_obj: Any) -> dict[str, Any]:
    meta = getattr(user_obj, "user_metadata", None)
    return meta if isinstance(meta, dict) else {}


def _default_user_code(user_id: str) -> str:
    return f"USR-{user_id.replace('-', '')[:8].upper()}"


def _upsert_profile_safely(
    user_id: str,
    email: str,
    full_name: str | None,
    role: str,
    phone: str | None = None,
    locality: str | None = None,
    user_code: str | None = None,
    organization: str | None = None,
) -> None:
    client = get_client()
    base_row: dict[str, Any] = {
        "id": user_id,
        "email": email,
        "full_name": full_name,
        "role": role,
        "role_status": "approved",
        "organization": organization,
    }
    ext_row = {
        **base_row,
        "phone": phone,
        "locality": locality,
        "user_code": user_code,
    }
    try:
        client.table("user_profiles").upsert(ext_row).execute()
    except Exception:
        # Fallback if migration 006 columns (phone, locality, user_code) have not been applied yet
        client.table("user_profiles").upsert(base_row).execute()


def _generate_magic_token_hash(email: str) -> str:
    link_resp = get_client().auth.admin.generate_link({"type": "magiclink", "email": email})
    props = getattr(link_resp, "properties", None)
    token_hash = getattr(props, "hashed_token", None) if props is not None else None
    if not token_hash:
        raise RuntimeError("Failed to generate authentication token for device owner.")
    return token_hash


def _find_local_registered_device(force_refresh: bool = True) -> tuple[dict[str, Any], str, str | None, dict[str, Any] | None]:
    snap = collect_snapshot(force_refresh=force_refresh, max_age_sec=120.0)
    candidate_id = generate_device_id(snap)
    detected_serial = extract_hardware_serial(snap)
    dev = lookup_registered_device(snap)
    return snap, candidate_id, detected_serial, dev


def _get_owner_details(owner_id: str) -> dict[str, Any]:
    client = get_client()
    prof_rows = (
        client.table("user_profiles")
        .select("*")
        .eq("id", owner_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    prof = prof_rows[0] if prof_rows else {}

    user_obj = None
    try:
        user_resp = client.auth.admin.get_user_by_id(owner_id)
        user_obj = getattr(user_resp, "user", None)
    except Exception:
        user_obj = None

    meta = _extract_user_meta(user_obj)
    email = prof.get("email") or (getattr(user_obj, "email", None) if user_obj else None) or ""
    full_name = prof.get("full_name") or meta.get("full_name")
    phone = prof.get("phone") or meta.get("phone")
    locality = prof.get("locality") or meta.get("locality")
    user_code = prof.get("user_code") or meta.get("user_code") or _default_user_code(owner_id)
    role = prof.get("role") or meta.get("role") or "owner"
    return {
        "id": owner_id,
        "email": email,
        "full_name": full_name,
        "phone": phone,
        "locality": locality,
        "user_code": user_code,
        "role": role,
    }


def _build_device_summary_from_snap(candidate_id: str, detected_serial: str | None, snap: dict[str, Any]) -> dict[str, Any]:
    mb = snap.get("motherboard") or {}
    mfg = (mb.get("system_manufacturer") or mb.get("manufacturer") or "").strip() or None
    model = (mb.get("system_model") or mb.get("product") or "").strip() or None
    nickname = " ".join(p for p in (mfg, model) if p) or "My Laptop"
    return {
        "device_id": candidate_id,
        "serial_number": detected_serial,
        "manufacturer_name": mfg,
        "brand": mfg,
        "model_name": model,
        "nickname": nickname,
        "manufacturing_date": None,
        "warranty_months": None,
    }


@app.route("/device-auth/detect", methods=["GET", "POST"])
def device_auth_detect():
    """
    Auto-detect the current physical device and determine owner login vs account creation:
      - account_exists: device is registered & owned -> return magiclink token_hash for direct login
      - needs_account:  device has no owner account yet (unclaimed or new) -> show owner creation form
    """
    try:
        snap, candidate_id, detected_serial, dev = _find_local_registered_device(force_refresh=True)
        if dev and dev.get("owner_id"):
            owner = _get_owner_details(dev["owner_id"])
            if not owner.get("email"):
                return jsonify({"ok": False, "error": "Owner account email is missing for this device."}), 500
            token_hash = _generate_magic_token_hash(owner["email"])
            return jsonify({
                "ok": True,
                "status": "account_exists",
                "device_id": dev["device_id"],
                "serial_number": dev.get("serial_number"),
                "email": owner["email"],
                "full_name": owner.get("full_name"),
                "user_code": owner.get("user_code"),
                "phone": owner.get("phone"),
                "locality": owner.get("locality"),
                "token_hash": token_hash,
                "device": _build_device_summary(dev),
            }), 200

        summary = _build_device_summary(dev) if dev else _build_device_summary_from_snap(candidate_id, detected_serial, snap)
        return jsonify({
            "ok": True,
            "status": "needs_account",
            "already_in_registry": bool(dev),
            "device_id": summary["device_id"],
            "serial_number": summary.get("serial_number"),
            "device": summary,
        }), 200
    except Exception:
        err = traceback.format_exc()
        print(f"[api] device-auth/detect error:\n{err}")
        return jsonify({"ok": False, "error": "Failed to detect this device."}), 500


@app.route("/device-auth/register", methods=["POST"])
def device_auth_register():
    """
    Create a device-bound owner account (name, email, phone, locality -> generated user ID)
    with no user-chosen password, register the device if new or claim if unclaimed, and sign in.
    """
    try:
        body: dict[str, Any] = request.get_json(silent=True) or {}
        name = str(body.get("name") or "").strip()
        email = str(body.get("email") or "").strip().lower()
        phone = str(body.get("phone") or "").strip()
        locality = str(body.get("locality") or "").strip()

        if not name or not email or not phone or not locality:
            return jsonify({"ok": False, "error": "Name, email, phone number, and locality are all required."}), 400
        if "@" not in email or "." not in email.split("@", 1)[-1]:
            return jsonify({"ok": False, "error": "Please enter a valid email address."}), 400

        snap, candidate_id, detected_serial, dev = _find_local_registered_device(force_refresh=False)
        if dev and dev.get("owner_id"):
            return jsonify({"ok": False, "error": "This device already has an owner account. Use Auto-Detect to sign in."}), 409

        client = get_client()
        existing = client.table("user_profiles").select("id,role").eq("email", email).limit(1).execute().data or []
        if existing:
            return jsonify({"ok": False, "error": "An account with this email already exists. Please use a different email."}), 409

        user_code = f"USR-{uuid.uuid4().hex[:8].upper()}"
        internal_password = secrets.token_urlsafe(32)

        try:
            created = client.auth.admin.create_user({
                "email": email,
                "password": internal_password,
                "email_confirm": True,
                "user_metadata": {
                    "full_name": name,
                    "phone": phone,
                    "locality": locality,
                    "user_code": user_code,
                    "role": "owner",
                },
            })
        except Exception as ce:
            msg = str(ce)
            if "already" in msg.lower() or "exists" in msg.lower() or "registered" in msg.lower():
                return jsonify({"ok": False, "error": "An account with this email already exists. Please use a different email."}), 409
            raise

        new_user = getattr(created, "user", None)
        if not new_user or not getattr(new_user, "id", None):
            return jsonify({"ok": False, "error": "Failed to create owner account."}), 500

        user_id = new_user.id
        _upsert_profile_safely(
            user_id=user_id,
            email=email,
            full_name=name,
            role="owner",
            phone=phone,
            locality=locality,
            user_code=user_code,
        )

        now_iso = datetime.now(timezone.utc).isoformat()
        if dev:
            target_device_id = dev["device_id"]
            update_res = (
                client.table("device")
                .update({
                    "owner_id": user_id,
                    "lifecycle_stage": "active" if dev.get("lifecycle_stage") == "manufactured" else (dev.get("lifecycle_stage") or "active"),
                    "updated_at": now_iso,
                })
                .eq("device_id", target_device_id)
                .is_("owner_id", "null")
                .execute()
            )
            if not update_res.data:
                return jsonify({"ok": False, "error": "Device was claimed concurrently by another account."}), 409
        else:
            summary = _build_device_summary_from_snap(candidate_id, detected_serial, snap)
            target_device_id = summary["device_id"]
            insert_payload: dict[str, Any] = {
                "device_id": target_device_id,
                "nickname": summary["nickname"],
                "baseline_snapshot": snap,
                "original_hardware": snap,
                "owner_id": user_id,
                "manufacturer_name": summary["manufacturer_name"],
                "brand": summary["brand"],
                "model_name": summary["model_name"],
                "serial_number": detected_serial,
                "verification_status": "verified",
                "lifecycle_stage": "active",
                "updated_at": now_iso,
            }
            client.table("device").insert(insert_payload).execute()
            client.table("lifecycle_events").insert({
                "device_id": target_device_id,
                "event_type": "registration",
                "title": "Device Registered",
                "description": f"Device registered on initial owner setup ({summary['nickname']}).",
                "performed_by": user_id,
                "actor_email": email,
                "actor_name": name,
                "actor_role": "owner",
                "verification_status": "verified",
            }).execute()

        client.table("device_claims").insert({
            "device_id": target_device_id,
            "claimed_by": user_id,
            "verification_method": "device_auto_detect",
            "status": "approved",
        }).execute()

        client.table("lifecycle_events").insert({
            "device_id": target_device_id,
            "event_type": "first_ownership_claim",
            "title": "First Ownership Claimed",
            "description": f"Device bound to owner {name} ({user_code}) in {locality}.",
            "performed_by": user_id,
            "actor_email": email,
            "actor_name": name,
            "actor_role": "owner",
            "verification_status": "verified",
            "metadata": {"user_code": user_code, "phone": phone, "locality": locality},
        }).execute()

        token_hash = _generate_magic_token_hash(email)
        return jsonify({
            "ok": True,
            "device_id": target_device_id,
            "email": email,
            "full_name": name,
            "user_code": user_code,
            "phone": phone,
            "locality": locality,
            "token_hash": token_hash,
        }), 200
    except Exception:
        err = traceback.format_exc()
        print(f"[api] device-auth/register error:\n{err}")
        return jsonify({"ok": False, "error": "Failed to register device owner account."}), 500


@app.route("/manufacturer/devices", methods=["GET"])
def manufacturer_devices():
    """Return only registered device names and public passport IDs for an authenticated manufacturer."""
    _, _, err_resp = _require_roles({"manufacturer", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        client = get_client()
        dev_rows = (
            client.table("device")
            .select("device_id,nickname,manufacturer_name,brand,model_name,created_at")
            .order("created_at", desc=True)
            .limit(1000)
            .execute()
            .data
            or []
        )
        safe_devices = [
            {
                "device_id": d.get("device_id"),
                "nickname": d.get("nickname"),
                "manufacturer_name": d.get("manufacturer_name"),
                "brand": d.get("brand"),
                "model_name": d.get("model_name"),
                "created_at": d.get("created_at"),
            }
            for d in dev_rows
            if d.get("device_id")
        ]
        return jsonify({"ok": True, "devices": safe_devices}), 200
    except Exception:
        err = traceback.format_exc()
        print(f"[api] manufacturer/devices error:\n{err}")
        return jsonify({"ok": False, "error": "Failed to load registered devices."}), 500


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


# ──────────────────────────────────────────────────────────────
# Three AI Agents: Next-Best-Action, Receipt-to-Event, Weekly Digest
# ──────────────────────────────────────────────────────────────

def _authorize_device_access(device_id: str, actor_id: str, role: str) -> tuple[dict[str, Any] | None, Any]:
    rows = (
        get_client()
        .table("device")
        .select("*")
        .eq("device_id", device_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not rows:
        return None, (jsonify({"ok": False, "error": "Device not found."}), 404)
    dev = rows[0]
    if role in ("manufacturer", "service_center", "refurbisher", "recycler", "admin"):
        return dev, None
    if dev.get("owner_id") == actor_id:
        return dev, None
    return None, (jsonify({"ok": False, "error": "You are not authorized to access this device."}), 403)


@app.route("/agents/preferences", methods=["GET", "POST", "PUT"])
def agents_preferences():
    """Read or update user's preferred AI language (en/hi/mr) and weekly digest settings."""
    actor_id, _, err_resp = _require_roles({"owner", "buyer", "manufacturer", "service_center", "refurbisher", "recycler", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        if request.method == "GET":
            return jsonify({"ok": True, "preferences": get_user_preferences(actor_id)}), 200
        body: dict[str, Any] = request.get_json(silent=True) or {}
        saved = save_user_preferences(actor_id, body)
        return jsonify({"ok": True, "preferences": saved}), 200
    except Exception:
        return jsonify({"ok": False, "error": "Failed to manage preferences."}), 500


@app.route("/agents/next-best-action/<device_id>", methods=["GET"])
def agents_next_best_action(device_id: str):
    """Return ONE prioritized, data-grounded Next Best Action recommendation."""
    actor_id, role, err_resp = _require_roles({"owner", "buyer", "manufacturer", "service_center", "refurbisher", "recycler", "admin"})
    if err_resp is not None:
        return err_resp
    _, auth_err = _authorize_device_access(device_id, actor_id, role)
    if auth_err is not None:
        return auth_err
    try:
        lang = request.args.get("lang") or get_user_preferences(actor_id).get("preferred_language", "en")
        res = NextBestActionAgent(client_factory=get_client).recommend(device_id=device_id, user_id=actor_id, language=lang, persist=True)
        return jsonify(res), 200
    except ValueError as ve:
        return jsonify({"ok": False, "error": str(ve)}), 404
    except Exception:
        return jsonify({"ok": False, "error": "Failed to compute next best action."}), 500


@app.route("/agents/receipt/extract", methods=["POST"])
def agents_receipt_extract():
    """Upload PDF/JPG/PNG receipt and extract editable lifecycle fields (never auto-creates events)."""
    actor_id, role, err_resp = _require_roles({"owner", "service_center", "refurbisher", "manufacturer", "recycler", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        uploaded = request.files.get("file") or request.files.get("receipt")
        if uploaded is None:
            return jsonify({"ok": False, "error": "Receipt file upload ('file') is required."}), 400
        raw_bytes = uploaded.read()
        device_id = (request.form.get("device_id") or "").strip() or None
        lang = request.form.get("lang") or get_user_preferences(actor_id).get("preferred_language", "en")
        res = ReceiptToEventAgent(client_factory=get_client).extract_receipt(
            raw_bytes=raw_bytes,
            filename=uploaded.filename or "receipt",
            user_id=actor_id,
            user_role=role,
            device_id=device_id,
            language=lang,
        )
        return jsonify(res), 200
    except ValueError as ve:
        return jsonify({"ok": False, "error": str(ve)}), 400
    except Exception:
        err = traceback.format_exc()
        print(f"[api] agents/receipt/extract error:\n{err}")
        return jsonify({"ok": False, "error": "Failed to extract receipt information."}), 500


@app.route("/agents/receipt/confirm", methods=["POST"])
def agents_receipt_confirm():
    """Confirm user-reviewed receipt fields and create the lifecycle event."""
    actor_id, role, err_resp = _require_roles({"owner", "service_center", "refurbisher", "manufacturer", "recycler", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        _, actor_email, _ = _resolve_actor()
        body: dict[str, Any] = request.get_json(silent=True) or {}
        res = ReceiptToEventAgent(client_factory=get_client).confirm_receipt(
            receipt_id=body.get("receipt_id"),
            user_id=actor_id,
            user_email=actor_email or "",
            user_role=role,
            payload=body,
        )
        return jsonify(res), 200
    except PermissionError as pe:
        return jsonify({"ok": False, "error": str(pe)}), 403
    except ValueError as ve:
        return jsonify({"ok": False, "error": str(ve)}), 400
    except Exception:
        err = traceback.format_exc()
        print(f"[api] agents/receipt/confirm error:\n{err}")
        return jsonify({"ok": False, "error": "Failed to confirm receipt event."}), 500


@app.route("/agents/receipt/<receipt_id>/cancel", methods=["POST"])
def agents_receipt_cancel(receipt_id: str):
    """Cancel an extracted receipt draft without creating a lifecycle event."""
    actor_id, _, err_resp = _require_roles({"owner", "service_center", "refurbisher", "manufacturer", "recycler", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        return jsonify(ReceiptToEventAgent(client_factory=get_client).cancel_receipt(receipt_id=receipt_id, user_id=actor_id)), 200
    except Exception:
        return jsonify({"ok": False, "error": "Failed to cancel receipt."}), 500


@app.route("/agents/digest", methods=["GET"])
def agents_digest_list():
    """Return user's stored weekly digests and notification/language preferences."""
    actor_id, _, err_resp = _require_roles({"owner", "buyer", "manufacturer", "service_center", "refurbisher", "recycler", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        device_id = (request.args.get("device_id") or "").strip() or None
        prefs = get_user_preferences(actor_id)
        digests = WeeklyDigestAgent(client_factory=get_client).list_for_user(user_id=actor_id, device_id=device_id, limit=20)
        unread_count = sum(1 for d in digests if d.get("in_app_status") == "unread")
        return jsonify({"ok": True, "digests": digests, "unread_count": unread_count, "preferences": prefs}), 200
    except Exception:
        return jsonify({"ok": False, "error": "Failed to fetch weekly digests."}), 500


@app.route("/agents/digest/run", methods=["POST"])
def agents_digest_run():
    """Evaluate weekly changes on demand for the current user's device."""
    actor_id, role, err_resp = _require_roles({"owner", "buyer", "manufacturer", "service_center", "refurbisher", "recycler", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        _, actor_email, _ = _resolve_actor()
        body: dict[str, Any] = request.get_json(silent=True) or {}
        device_id = str(body.get("device_id") or "").strip()
        if not device_id:
            return jsonify({"ok": False, "error": "device_id is required."}), 400
        dev, auth_err = _authorize_device_access(device_id, actor_id, role)
        if auth_err is not None:
            return auth_err

        prefs = get_user_preferences(actor_id)
        if not prefs.get("weekly_digest_enabled", True):
            return jsonify({"ok": True, "skipped": True, "reason": "weekly_digest_disabled"}), 200

        res = WeeklyDigestAgent(client_factory=get_client).generate_for_device(
            user_id=actor_id,
            user_email=actor_email or "",
            device=dev,
            language=body.get("lang") or prefs["preferred_language"],
            in_app_enabled=prefs["digest_in_app_enabled"],
            email_enabled=prefs["digest_email_enabled"],
            force=bool(body.get("force", False)),
        )
        return jsonify(res), 200
    except Exception:
        err = traceback.format_exc()
        print(f"[api] agents/digest/run error:\n{err}")
        return jsonify({"ok": False, "error": "Failed to generate weekly digest."}), 500


@app.route("/agents/digest/<digest_id>/read", methods=["POST"])
def agents_digest_mark_read(digest_id: str):
    """Mark an in-app weekly digest notification as read."""
    actor_id, _, err_resp = _require_roles({"owner", "buyer", "manufacturer", "service_center", "refurbisher", "recycler", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        updated = WeeklyDigestAgent(client_factory=get_client).mark_read(digest_id=digest_id, user_id=actor_id)
        return jsonify({"ok": True, "digest": updated}), 200
    except Exception:
        return jsonify({"ok": False, "error": "Failed to mark digest as read."}), 500


@app.route("/tamper/sensor/ports", methods=["GET"])
def tamper_sensor_ports():
    """List available USB/serial COM ports for ESP-12E sensor selection."""
    _, _, err_resp = _require_roles({"owner", "service_center", "manufacturer", "refurbisher", "admin"})
    if err_resp is not None:
        return err_resp
    return jsonify({"ok": True, "ports": list_serial_ports()}), 200


@app.route("/tamper/sensor/status", methods=["GET"])
def tamper_sensor_status():
    """Return live ESP-12E sensor connection state, enclosure status, and verification progress."""
    actor_id, role, err_resp = _require_roles({"owner", "buyer", "service_center", "manufacturer", "refurbisher", "recycler", "admin"})
    if err_resp is not None:
        return err_resp
    monitor = get_tamper_monitor()
    status = monitor.get_status()
    # Prevent disclosing another owner's sensor binding to unauthorized users
    if (
        status.get("configured")
        and status.get("owner_id")
        and status.get("owner_id") != actor_id
        and role not in ("manufacturer", "service_center", "refurbisher", "admin")
    ):
        return jsonify({
            "ok": True,
            "configured": False,
            "connection_status": "not_configured",
            "enclosure_state": "unknown",
            "verification_in_progress": False,
            "latest_alert": None,
            "note": "Sensor is bound to another device owner.",
        }), 200
    return jsonify(status), 200


@app.route("/tamper/sensor/configure", methods=["POST"])
def tamper_sensor_configure():
    """Bind an ESP-12E sensor to an authorized ProductDNA device and COM port."""
    actor_id, role, err_resp = _require_roles({"owner", "service_center", "manufacturer", "refurbisher", "admin"})
    if err_resp is not None:
        return err_resp
    try:
        body: dict[str, Any] = request.get_json(silent=True) or {}
        device_id = str(body.get("device_id") or "").strip()
        if not device_id:
            return jsonify({"ok": False, "error": "device_id is required."}), 400
        _, auth_err = _authorize_device_access(device_id, actor_id, role)
        if auth_err is not None:
            return auth_err

        status = get_tamper_monitor().configure(
            device_id=device_id,
            owner_id=actor_id,
            port_name=str(body.get("port_name") or "auto"),
            baud_rate=int(body.get("baud_rate") or 115200),
            sensor_id=str(body.get("sensor_id") or "ESP12E-DEFAULT"),
            polarity_verified=bool(body.get("polarity_verified", True)),
            inverted_polarity=bool(body.get("inverted_polarity", False)),
            auto_connect=bool(body.get("auto_connect", True)),
        )
        return jsonify(status), 200
    except ValueError as ve:
        return jsonify({"ok": False, "error": str(ve)}), 400
    except Exception:
        err = traceback.format_exc()
        print(f"[api] tamper/sensor/configure error:\n{err}")
        return jsonify({"ok": False, "error": "Failed to configure ESP-12E sensor."}), 500


@app.route("/tamper/sensor/connect", methods=["POST"])
def tamper_sensor_connect():
    """Start background serial monitoring for the configured ESP-12E sensor."""
    actor_id, role, err_resp = _require_roles({"owner", "service_center", "manufacturer", "refurbisher", "admin"})
    if err_resp is not None:
        return err_resp
    monitor = get_tamper_monitor()
    st = monitor.get_status()
    if st.get("device_id"):
        _, auth_err = _authorize_device_access(st["device_id"], actor_id, role)
        if auth_err is not None:
            return auth_err
    return jsonify(monitor.start_monitoring()), 200


@app.route("/tamper/sensor/disconnect", methods=["POST"])
def tamper_sensor_disconnect():
    """Stop background serial monitoring cleanly."""
    actor_id, role, err_resp = _require_roles({"owner", "service_center", "manufacturer", "refurbisher", "admin"})
    if err_resp is not None:
        return err_resp
    monitor = get_tamper_monitor()
    st = monitor.get_status()
    if st.get("device_id"):
        _, auth_err = _authorize_device_access(st["device_id"], actor_id, role)
        if auth_err is not None:
            return auth_err
    return jsonify(monitor.stop_monitoring()), 200


@app.route("/tamper/sensor/dismiss-alert", methods=["POST"])
def tamper_sensor_dismiss_alert():
    """Clear the transient dashboard alert banner after user reviews the scan result."""
    actor_id, role, err_resp = _require_roles({"owner", "service_center", "manufacturer", "refurbisher", "admin"})
    if err_resp is not None:
        return err_resp
    monitor = get_tamper_monitor()
    st = monitor.get_status()
    if st.get("device_id"):
        _, auth_err = _authorize_device_access(st["device_id"], actor_id, role)
        if auth_err is not None:
            return auth_err
    return jsonify(monitor.dismiss_alert()), 200


if __name__ == "__main__":
    scheduler = WeeklyDigestScheduler(
        interval_hours=WEEKLY_DIGEST_INTERVAL_HOURS,
        initial_delay_sec=WEEKLY_DIGEST_INITIAL_DELAY_SEC,
        enabled=WEEKLY_DIGEST_ENABLED,
    )
    scheduler.start()
    if TAMPER_SENSOR_AUTOSTART:
        monitor = get_tamper_monitor()
        if monitor.get_status().get("configured"):
            monitor.start_monitoring()
    print("=" * 55)
    print("  ProductDNA Local API")
    print(f"  http://{API_SERVER_HOST}:{API_SERVER_PORT}")
    if WEEKLY_DIGEST_ENABLED:
        print(f"  Weekly Digest Scheduler: active (every {WEEKLY_DIGEST_INTERVAL_HOURS:g}h)")
    print("  Press Ctrl+C to stop")
    print("=" * 55)
    app.run(host=API_SERVER_HOST, port=API_SERVER_PORT, debug=False, use_reloader=False)
