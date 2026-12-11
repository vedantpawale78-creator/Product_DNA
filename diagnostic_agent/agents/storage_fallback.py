"""
storage_fallback.py – Resilient Supabase persistence helpers for the AI agents.

Uses Supabase tables directly when migration 007 is applied, and gracefully falls
back to local JSON storage / auth user_metadata if the live database has not yet
run migration 007 so existing workflows are never broken.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from supabase_client import get_client

_CACHE_DIR = Path(__file__).resolve().parent.parent / ".agent_cache"
_FILE_LOCK = threading.Lock()

SUPPORTED_LANGUAGES = ("en", "hi", "mr")


def normalize_language(lang: str | None) -> str:
    val = (lang or "").strip().lower()
    if val in SUPPORTED_LANGUAGES:
        return val
    return "en"


def _cache_path(name: str) -> Path:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return _CACHE_DIR / f"{name}.json"


def _read_cache_list(name: str) -> list[dict[str, Any]]:
    path = _cache_path(name)
    with _FILE_LOCK:
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def _write_cache_list(name: str, rows: list[dict[str, Any]]) -> None:
    path = _cache_path(name)
    with _FILE_LOCK:
        path.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")


def safe_insert_row(table: str, payload: dict[str, Any], cache_name: str) -> dict[str, Any]:
    """Insert into Supabase table; fall back to local JSON cache if schema is not migrated yet."""
    row_copy = dict(payload)
    try:
        res = get_client().table(table).insert(row_copy).execute()
        rows = res.data or []
        if rows:
            return rows[0]
    except Exception:
        pass

    row_copy.setdefault("id", str(uuid.uuid4()))
    row_copy.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    rows = _read_cache_list(cache_name)
    rows.insert(0, row_copy)
    _write_cache_list(cache_name, rows[:500])
    return row_copy


def safe_update_row(
    table: str,
    row_id: str,
    updates: dict[str, Any],
    cache_name: str,
) -> dict[str, Any] | None:
    try:
        res = get_client().table(table).update(updates).eq("id", row_id).execute()
        rows = res.data or []
        if rows:
            return rows[0]
    except Exception:
        pass

    rows = _read_cache_list(cache_name)
    updated_row = None
    for row in rows:
        if row.get("id") == row_id:
            row.update(updates)
            updated_row = row
            break
    if updated_row is not None:
        _write_cache_list(cache_name, rows)
    return updated_row


def safe_select_rows(
    table: str,
    filters: dict[str, Any],
    cache_name: str,
    order_col: str = "created_at",
    limit: int = 30,
) -> list[dict[str, Any]]:
    try:
        q = get_client().table(table).select("*")
        for k, v in filters.items():
            q = q.eq(k, v)
        res = q.order(order_col, desc=True).limit(limit).execute()
        return res.data or []
    except Exception:
        pass

    rows = _read_cache_list(cache_name)
    matched = [
        r for r in rows
        if all(r.get(k) == v for k, v in filters.items())
    ]
    matched.sort(key=lambda r: str(r.get(order_col) or ""), reverse=True)
    return matched[:limit]


def get_user_preferences(user_id: str) -> dict[str, Any]:
    """Read language and digest preferences from user_profiles with auth metadata fallback."""
    defaults = {
        "preferred_language": "en",
        "weekly_digest_enabled": True,
        "digest_in_app_enabled": True,
        "digest_email_enabled": False,
    }
    client = get_client()
    prof: dict[str, Any] = {}
    try:
        res = client.table("user_profiles").select("*").eq("id", user_id).limit(1).execute()
        if res.data:
            prof = res.data[0]
    except Exception:
        prof = {}

    meta: dict[str, Any] = {}
    try:
        user_resp = client.auth.admin.get_user_by_id(user_id)
        user_obj = getattr(user_resp, "user", None)
        raw_meta = getattr(user_obj, "user_metadata", None) if user_obj else None
        if isinstance(raw_meta, dict):
            meta = raw_meta
    except Exception:
        meta = {}

    lang = normalize_language(
        prof.get("preferred_language") or meta.get("preferred_language") or defaults["preferred_language"]
    )
    weekly = prof.get("weekly_digest_enabled")
    if weekly is None:
        weekly = meta.get("weekly_digest_enabled", defaults["weekly_digest_enabled"])
    in_app = prof.get("digest_in_app_enabled")
    if in_app is None:
        in_app = meta.get("digest_in_app_enabled", defaults["digest_in_app_enabled"])
    email_on = prof.get("digest_email_enabled")
    if email_on is None:
        email_on = meta.get("digest_email_enabled", defaults["digest_email_enabled"])

    return {
        "preferred_language": lang,
        "weekly_digest_enabled": bool(weekly),
        "digest_in_app_enabled": bool(in_app),
        "digest_email_enabled": bool(email_on),
    }


def save_user_preferences(user_id: str, prefs: dict[str, Any]) -> dict[str, Any]:
    """Persist language and digest preferences in user_profiles and auth user_metadata."""
    current = get_user_preferences(user_id)
    cleaned = {
        "preferred_language": normalize_language(prefs.get("preferred_language") or current["preferred_language"]),
        "weekly_digest_enabled": bool(
            prefs["weekly_digest_enabled"] if "weekly_digest_enabled" in prefs else current["weekly_digest_enabled"]
        ),
        "digest_in_app_enabled": bool(
            prefs["digest_in_app_enabled"] if "digest_in_app_enabled" in prefs else current["digest_in_app_enabled"]
        ),
        "digest_email_enabled": bool(
            prefs["digest_email_enabled"] if "digest_email_enabled" in prefs else current["digest_email_enabled"]
        ),
    }
    client = get_client()

    # Best-effort sync to user_profiles columns (requires migration 007)
    try:
        client.table("user_profiles").update(cleaned).eq("id", user_id).execute()
    except Exception:
        pass

    # Always sync to auth user_metadata so preferences persist even pre-migration
    try:
        user_resp = client.auth.admin.get_user_by_id(user_id)
        user_obj = getattr(user_resp, "user", None)
        existing_meta = getattr(user_obj, "user_metadata", None) if user_obj else {}
        merged_meta = dict(existing_meta) if isinstance(existing_meta, dict) else {}
        merged_meta.update(cleaned)
        client.auth.admin.update_user_by_id(user_id, {"user_metadata": merged_meta})
    except Exception:
        pass

    return cleaned
