"""
weekly_digest.py – WeeklyDigestAgent for ProductDNA.

Periodically reviews device diagnostics, verification status, tamper events,
health/battery trends, lifecycle events, warranty expiry, and Next-Best-Action
recommendations. Generates concise multilingual (en/hi/mr) digests ONLY when
meaningful changes exist, prevents duplicates, stores digest records, and
delivers in-app + optional SMTP email notifications.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any

import config
from agents.language import localize_fields_with_llm
from agents.next_best_action import NextBestActionAgent
from agents.storage_fallback import (
    get_user_preferences,
    normalize_language,
    safe_insert_row,
    safe_select_rows,
    safe_update_row,
)
from nemotron_client import sanitize_for_llm
from supabase_client import get_client


_DIGEST_TITLES = {
    "en": "Your ProductDNA Weekly Update",
    "hi": "आपका ProductDNA साप्ताहिक अपडेट",
    "mr": "तुमचे ProductDNA साप्ताहिक अपडेट",
}

_BULLET_TEMPLATES: dict[str, dict[str, str]] = {
    "battery_drop": {
        "en": "Battery health has decreased from {prev:.1f}% to {curr:.1f}%.",
        "hi": "बैटरी हेल्थ {prev:.1f}% से घटकर {curr:.1f}% हो गई है।",
        "mr": "बॅटरीचे आरोग्य {prev:.1f}% वरून {curr:.1f}% पर्यंत कमी झाले आहे.",
    },
    "health_change": {
        "en": "Estimated device health score changed from {prev}/100 to {curr}/100.",
        "hi": "अनुमानित डिवाइस हेल्थ स्कोर {prev}/100 से बदलकर {curr}/100 हो गया है।",
        "mr": "अंदाजित डिव्हाइस आरोग्य स्कोअर {prev}/100 वरून {curr}/100 झाला आहे.",
    },
    "new_scans_clean": {
        "en": "{count} new hardware verification scan(s) completed with no unexpected changes.",
        "hi": "{count} नए हार्डवेयर सत्यापन स्कैन बिना किसी अनपेक्षित बदलाव के पूरे हुए।",
        "mr": "{count} नवीन हार्डवेअर पडताळणी स्कॅन अनपेक्षित बदलांशिवाय पूर्ण झाले.",
    },
    "new_scans_flagged": {
        "en": "{count} new hardware scan(s) flagged modifications ({components}).",
        "hi": "{count} नए हार्डवेयर स्कैन में बदलाव चिह्नित हुए ({components})।",
        "mr": "{count} नवीन हार्डवेअर स्कॅनमध्ये बदल आढळले ({components}).",
    },
    "verification_warning": {
        "en": "Device verification status requires attention: {status}.",
        "hi": "डिवाइस सत्यापन स्थिति पर ध्यान देने की आवश्यकता है: {status}।",
        "mr": "डिव्हाइस पडताळणी स्थितीकडे लक्ष देणे आवश्यक आहे: {status}.",
    },
    "tamper_events": {
        "en": "{count} tamper event(s) logged recently.",
        "hi": "हाल ही में {count} टैम्पर घटना(एं) दर्ज हुई हैं।",
        "mr": "अलीकडे {count} टॅम्पर घटना नोंदवल्या गेल्या आहेत.",
    },
    "pending_repairs": {
        "en": "{count} repair/upgrade record(s) are waiting for scan verification.",
        "hi": "{count} रिपेयर/अपग्रेड रिकॉर्ड स्कैन सत्यापन की प्रतीक्षा में हैं।",
        "mr": "{count} दुरुस्ती/अपग्रेड नोंदी स्कॅन पडताळणीच्या प्रतीक्षेत आहेत.",
    },
    "new_lifecycle": {
        "en": "{count} new lifecycle/service event(s) recorded.",
        "hi": "{count} नए लाइफसाइकिल/सर्विस इवेंट दर्ज हुए।",
        "mr": "{count} नवीन लाइफसायकल/सर्व्हिस नोंदी जोडल्या गेल्या.",
    },
    "warranty_expiring": {
        "en": "Warranty expires on {expiry} (in {days_left} days).",
        "hi": "वारंटी {expiry} ({days_left} दिनों में) समाप्त हो रही है।",
        "mr": "वॉरंटी {expiry} रोजी ({days_left} दिवसांत) संपत आहे.",
    },
}


def _parse_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def current_period_key(now: datetime | None = None) -> str:
    dt = now or datetime.now(timezone.utc)
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _send_email_smtp(to_email: str, subject: str, body_text: str) -> tuple[str, str | None]:
    host = (getattr(config, "SMTP_HOST", "") or "").strip()
    port = int(getattr(config, "SMTP_PORT", 587) or 587)
    user = (getattr(config, "SMTP_USER", "") or "").strip()
    password = (getattr(config, "SMTP_PASSWORD", "") or "").strip()
    from_addr = (getattr(config, "SMTP_FROM", "") or user).strip()

    if not host or not from_addr or not to_email:
        return "not_configured", "SMTP settings not configured in backend .env."

    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = from_addr
        msg["To"] = to_email
        msg.set_content(body_text)

        with smtplib.SMTP(host, port, timeout=10) as server:
            server.ehlo()
            if port in (587, 25):
                try:
                    server.starttls()
                except Exception:
                    pass
            if user and password:
                server.login(user, password)
            server.send_message(msg)
        return "sent", None
    except Exception as exc:
        return "failed", str(exc)[:200]


class WeeklyDigestAgent:
    """Evaluates weekly changes per device and creates deduplicated multilingual digests."""

    def __init__(self, client_factory=None):
        self._client_factory = client_factory
        self._nba = NextBestActionAgent(client_factory=client_factory)

    def _get_client(self):
        return self._client_factory() if self._client_factory else get_client()

    def _collect_changes(
        self,
        device: dict[str, Any],
        since_dt: datetime,
        now_dt: datetime,
    ) -> list[dict[str, Any]]:
        client = self._get_client()
        device_id = device["device_id"]

        scans = (
            client.table("scans")
            .select("*")
            .eq("device_id", device_id)
            .order("created_at", desc=True)
            .limit(10)
            .execute()
            .data
            or []
        )
        scores = (
            client.table("trust_scores")
            .select("*")
            .eq("device_id", device_id)
            .order("created_at", desc=True)
            .limit(5)
            .execute()
            .data
            or []
        )
        tampers = (
            client.table("tamper_events")
            .select("*")
            .eq("device_id", device_id)
            .order("detected_at", desc=True)
            .limit(10)
            .execute()
            .data
            or []
        )
        lifecycle = (
            client.table("lifecycle_events")
            .select("*")
            .eq("device_id", device_id)
            .order("created_at", desc=True)
            .limit(20)
            .execute()
            .data
            or []
        )

        changes: list[dict[str, Any]] = []

        # 1. Recent scans since last digest
        recent_scans = [
            s for s in scans
            if (_parse_dt(s.get("created_at")) or now_dt) >= since_dt
        ]
        if recent_scans:
            flagged_comps = sorted({
                (f.get("component") or "hardware").upper()
                for s in recent_scans
                for f in (s.get("flags") or [])
                if f.get("type") in ("hardware_change", "security_change")
            })
            if flagged_comps:
                changes.append({
                    "kind": "new_scans_flagged",
                    "count": len(recent_scans),
                    "components": ", ".join(flagged_comps),
                    "latest_scan_id": recent_scans[0].get("id"),
                })
            else:
                changes.append({
                    "kind": "new_scans_clean",
                    "count": len(recent_scans),
                    "latest_scan_id": recent_scans[0].get("id"),
                })

        # 2. Battery health delta between latest 2 scans
        if len(scans) >= 2:
            b_curr = ((scans[0].get("snapshot") or {}).get("battery") or {}).get("health_pct")
            b_prev = ((scans[1].get("snapshot") or {}).get("battery") or {}).get("health_pct")
            if b_curr is not None and b_prev is not None and (float(b_prev) - float(b_curr) >= 1.5):
                changes.append({
                    "kind": "battery_drop",
                    "prev": float(b_prev),
                    "curr": float(b_curr),
                })

        # 3. Health score delta
        if len(scores) >= 2:
            h_curr = scores[0].get("health_score")
            h_prev = scores[1].get("health_score")
            if h_curr is not None and h_prev is not None and abs(int(h_curr) - int(h_prev)) >= 5:
                changes.append({
                    "kind": "health_change",
                    "prev": int(h_prev),
                    "curr": int(h_curr),
                })

        # 4. Verification warning
        v_status = device.get("verification_status") or "verified"
        if v_status in ("hardware_modified", "tamper_alert", "unverified_changes", "verification_pending"):
            changes.append({
                "kind": "verification_warning",
                "status": v_status.replace("_", " "),
            })

        # 5. Recent tamper events
        recent_tampers = [
            t for t in tampers
            if (_parse_dt(t.get("detected_at") or t.get("created_at")) or now_dt) >= since_dt
        ]
        if recent_tampers:
            changes.append({
                "kind": "tamper_events",
                "count": len(recent_tampers),
                "latest_id": recent_tampers[0].get("id"),
            })

        # 6. Pending repairs / new lifecycle events
        pending_repairs = [
            e for e in lifecycle
            if e.get("verification_status") == "verification_pending"
            and e.get("event_type") in ("repair", "hardware_upgrade", "component_replacement")
        ]
        if pending_repairs:
            changes.append({
                "kind": "pending_repairs",
                "count": len(pending_repairs),
            })

        recent_lifecycle = [
            e for e in lifecycle
            if (_parse_dt(e.get("created_at")) or now_dt) >= since_dt
            and e.get("event_type") in ("repair", "hardware_upgrade", "component_replacement", "ownership_transfer", "refurbishment")
        ]
        if recent_lifecycle:
            changes.append({
                "kind": "new_lifecycle",
                "count": len(recent_lifecycle),
                "latest_id": recent_lifecycle[0].get("id"),
            })

        # 7. Warranty approaching expiry (<= 45 days)
        expiry_dt = _parse_dt(device.get("warranty_expiry"))
        if expiry_dt is not None:
            days_left = (expiry_dt.date() - now_dt.date()).days
            if 0 <= days_left <= 45:
                changes.append({
                    "kind": "warranty_expiring",
                    "expiry": str(device.get("warranty_expiry"))[:10],
                    "days_left": days_left,
                })

        return changes

    def generate_for_device(
        self,
        user_id: str,
        user_email: str,
        device: dict[str, Any],
        language: str | None = None,
        in_app_enabled: bool = True,
        email_enabled: bool = False,
        force: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        now_dt = now or datetime.now(timezone.utc)
        lang = normalize_language(language)
        device_id = device["device_id"]
        period_key = current_period_key(now_dt)

        existing = safe_select_rows(
            "weekly_digests",
            {"user_id": user_id, "device_id": device_id},
            cache_name="weekly_digests",
            limit=10,
        )
        if not force and any(d.get("period_key") == period_key for d in existing):
            return {"ok": True, "skipped": True, "reason": "already_generated_this_period"}

        last_dt = _parse_dt(existing[0].get("created_at")) if existing else None
        since_dt = last_dt or (now_dt - timedelta(days=7))
        changes = self._collect_changes(device, since_dt, now_dt)

        if not changes:
            return {"ok": True, "skipped": True, "reason": "no_meaningful_changes"}

        fingerprint = hashlib.sha256(
            json.dumps(changes, sort_keys=True, default=str).encode()
        ).hexdigest()[:24]

        if not force and any(d.get("content_fingerprint") == fingerprint for d in existing):
            return {"ok": True, "skipped": True, "reason": "duplicate_content_fingerprint"}

        nba = self._nba.recommend(device_id=device_id, user_id=user_id, language=lang, persist=False)
        recommended_action = nba["recommended_action"]

        bullets_local: list[str] = []
        for ch in changes[:5]:
            kind = ch["kind"]
            tmpl = _BULLET_TEMPLATES.get(kind, {}).get(lang) or _BULLET_TEMPLATES.get(kind, {}).get("en", "")
            if tmpl:
                bullets_local.append(tmpl.format(**ch))

        draft = {
            "title": _DIGEST_TITLES.get(lang, _DIGEST_TITLES["en"]),
            "bullets": bullets_local,
            "recommended_action": recommended_action,
        }

        source = "local"
        llm_out, llm_src = localize_fields_with_llm(
            facts=sanitize_for_llm({"changes": changes, "recommended_action": recommended_action}),
            english_fallback=draft,
            language=lang,
            schema_hint='{"title": string, "bullets": [string], "recommended_action": string}',
        )
        if (
            isinstance(llm_out, dict)
            and isinstance(llm_out.get("title"), str)
            and isinstance(llm_out.get("bullets"), list)
            and len(llm_out["bullets"]) >= 1
            and all(isinstance(b, str) and len(b.strip()) >= 5 for b in llm_out["bullets"])
        ):
            draft = {
                "title": str(sanitize_for_llm(llm_out["title"].strip()))[:120],
                "bullets": [str(sanitize_for_llm(b.strip()))[:240] for b in llm_out["bullets"][:5]],
                "recommended_action": str(sanitize_for_llm(str(llm_out.get("recommended_action") or recommended_action).strip()))[:240],
            }
            source = llm_src

        in_app_status = "unread" if in_app_enabled else "skipped"
        email_status = "skipped"
        email_error = None
        if email_enabled and user_email:
            email_body = (
                f"{draft['title']}\n\n"
                + "\n".join(f"- {b}" for b in draft["bullets"])
                + f"\n\nRecommended Action: {draft['recommended_action']}\n"
            )
            email_status, email_error = _send_email_smtp(user_email, draft["title"], email_body)

        # Avoid duplicate unique key if force=True in same ISO week
        insert_period = f"{period_key}-{fingerprint[:6]}" if (force and any(d.get("period_key") == period_key for d in existing)) else period_key

        saved = safe_insert_row(
            "weekly_digests",
            {
                "user_id": user_id,
                "device_id": device_id,
                "period_key": insert_period,
                "content_fingerprint": fingerprint,
                "language": lang,
                "title": draft["title"],
                "bullets": draft["bullets"],
                "recommended_action": draft["recommended_action"],
                "has_meaningful_changes": True,
                "in_app_status": in_app_status,
                "email_status": email_status,
                "email_error": email_error,
                "source": source,
            },
            cache_name="weekly_digests",
        )
        return {"ok": True, "skipped": False, "digest": saved}

    def run_all_users(self, now: datetime | None = None) -> dict[str, Any]:
        """Background sweep across authorized owners & their registered devices."""
        client = self._get_client()
        summary = {"processed": 0, "created": 0, "skipped": 0, "errors": 0}
        try:
            devices = (
                client.table("device")
                .select("*")
                .not_.is_("owner_id", "null")
                .limit(500)
                .execute()
                .data
                or []
            )
        except Exception:
            return summary

        for dev in devices:
            owner_id = dev.get("owner_id")
            if not owner_id:
                continue
            summary["processed"] += 1
            try:
                prefs = get_user_preferences(owner_id)
                if not prefs.get("weekly_digest_enabled", True):
                    summary["skipped"] += 1
                    continue

                email = ""
                try:
                    u = client.auth.admin.get_user_by_id(owner_id)
                    email = getattr(getattr(u, "user", None), "email", "") or ""
                except Exception:
                    pass

                res = self.generate_for_device(
                    user_id=owner_id,
                    user_email=email,
                    device=dev,
                    language=prefs["preferred_language"],
                    in_app_enabled=prefs["digest_in_app_enabled"],
                    email_enabled=prefs["digest_email_enabled"],
                    force=False,
                    now=now,
                )
                if res.get("skipped"):
                    summary["skipped"] += 1
                else:
                    summary["created"] += 1
            except Exception:
                summary["errors"] += 1

        return summary

    def list_for_user(self, user_id: str, device_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {"user_id": user_id}
        if device_id:
            filters["device_id"] = device_id
        rows = safe_select_rows("weekly_digests", filters, cache_name="weekly_digests", limit=limit)
        return [r for r in rows if r.get("in_app_status") != "skipped"]

    def mark_read(self, digest_id: str, user_id: str) -> dict[str, Any] | None:
        rows = safe_select_rows("weekly_digests", {"id": digest_id, "user_id": user_id}, "weekly_digests", limit=1)
        if not rows:
            return None
        return safe_update_row(
            "weekly_digests",
            digest_id,
            {"in_app_status": "read", "read_at": datetime.now(timezone.utc).isoformat()},
            cache_name="weekly_digests",
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run ProductDNA Weekly Digest Agent")
    parser.add_argument("--run-once", action="store_true", help="Run one weekly digest sweep and exit.")
    args = parser.parse_args()
    if args.run_once:
        res = WeeklyDigestAgent().run_all_users()
        print(json.dumps(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
