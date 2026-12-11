"""
next_best_action.py – NextBestActionAgent for ProductDNA.

Analyzes actual database records (health score, verification status, detected hardware
modifications, tamper events, warranty expiry, recent repairs/upgrades, AI maintenance
recommendations, and pending ownership transfers) to surface ONE prioritized, grounded
recommendation in English, Hindi, or Marathi.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from agents.language import localize_fields_with_llm
from agents.storage_fallback import normalize_language, safe_insert_row
from nemotron_client import sanitize_for_llm
from supabase_client import get_client


# Localized deterministic templates (English, Hindi, Marathi)
_TEMPLATES: dict[str, dict[str, dict[str, str]]] = {
    "pending_transfer": {
        "en": {
            "recommended_action": "Review the pending ownership transfer for your device.",
            "reason": "An ownership transfer request is currently waiting for completion or cancellation.",
            "cta_label": "Open Transfers",
        },
        "hi": {
            "recommended_action": "अपने डिवाइस के लिए लंबित स्वामित्व हस्तांतरण (ownership transfer) की समीक्षा करें।",
            "reason": "एक स्वामित्व हस्तांतरण अनुरोध अभी पूरा होने या रद्द होने की प्रतीक्षा में है।",
            "cta_label": "हस्तांतरण देखें",
        },
        "mr": {
            "recommended_action": "तुमच्या डिव्हाइससाठी प्रलंबित असलेले मालकी हस्तांतरण (ownership transfer) तपासा.",
            "reason": "एक मालकी हस्तांतरण विनंती सध्या पूर्ण होण्याची किंवा रद्द करण्याची प्रतीक्षा करत आहे.",
            "cta_label": "हस्तांतरण पहा",
        },
    },
    "tamper_alert": {
        "en": {
            "recommended_action": "Inspect the recorded tamper alert and verify your hardware.",
            "reason": "A recent tamper event was logged without full resolution.",
            "cta_label": "Inspect Tamper Log",
        },
        "hi": {
            "recommended_action": "दर्ज की गई टैम्पर चेतावनी की जांच करें और अपना हार्डवेयर सत्यापित करें।",
            "reason": "हाल ही में एक टैम्पर घटना दर्ज हुई है जिसकी पूरी जांच बाकी है।",
            "cta_label": "टैम्पर लॉग देखें",
        },
        "mr": {
            "recommended_action": "नोंदवलेल्या टॅम्पर अलर्टची तपासणी करा आणि तुमचे हार्डवेअर सत्यापित करा.",
            "reason": "अलीकडेच एक टॅम्पर घटना नोंदवली गेली आहे ज्याची पूर्ण तपासणी बाकी आहे.",
            "cta_label": "टॅम्पर लॉग पहा",
        },
    },
    "hardware_modified": {
        "en": {
            "recommended_action": "A hardware change was detected. Verify whether this modification was authorized.",
            "reason": "Current hardware differs from the baseline in {components} without a verified service record.",
            "cta_label": "Review & Log Service",
        },
        "hi": {
            "recommended_action": "हार्डवेयर में बदलाव पाया गया है। जांचें कि यह बदलाव अधिकृत था या नहीं।",
            "reason": "{components} में वर्तमान हार्डवेयर मूल रिकॉर्ड से अलग है और इसका सत्यापित सर्विस रिकॉर्ड नहीं है।",
            "cta_label": "सर्विस रिकॉर्ड जांचें",
        },
        "mr": {
            "recommended_action": "हार्डवेअरमध्ये बदल आढळला आहे. हा बदल अधिकृत होता का ते तपासा.",
            "reason": "{components} मधील सध्याचे हार्डवेअर मूळ नोंदीपेक्षा वेगळे आहे आणि त्यासाठी प्रमाणित सर्व्हिस नोंद नाही.",
            "cta_label": "सर्व्हिस नोंद तपासा",
        },
    },
    "critical_health": {
        "en": {
            "recommended_action": "Check your storage and device health immediately and back up important files.",
            "reason": "Measured diagnostics indicate critical device or storage wear ({detail}).",
            "cta_label": "View Hardware Health",
        },
        "hi": {
            "recommended_action": "अपने स्टोरेज और डिवाइस हेल्थ की तुरंत जांच करें और ज़रूरी फ़ाइलों का बैकअप लें।",
            "reason": "डायग्नोस्टिक जांच में डिवाइस या स्टोरेज की स्थिति गंभीर पाई गई है ({detail})।",
            "cta_label": "हार्डवेयर हेल्थ देखें",
        },
        "mr": {
            "recommended_action": "तुमच्या स्टोरेज आणि डिव्हाइसच्या आरोग्याची त्वरित तपासणी करा आणि महत्त्वाच्या फाइल्सचा बॅकअप घ्या.",
            "reason": "डायग्नोस्टिक तपासणीत डिव्हाइस किंवा स्टोरेजची स्थिती गंभीर आढळली आहे ({detail})।",
            "cta_label": "हार्डवेअर आरोग्य पहा",
        },
    },
    "pending_repair": {
        "en": {
            "recommended_action": "Run a verification scan to validate your pending repair or upgrade record.",
            "reason": "You have {count} service or upgrade record(s) waiting for scan verification.",
            "cta_label": "Verify Pending Repair",
        },
        "hi": {
            "recommended_action": "अपने लंबित रिपेयर या अपग्रेड रिकॉर्ड को सत्यापित करने के लिए स्कैन चलाएं।",
            "reason": "आपके {count} सर्विस या अपग्रेड रिकॉर्ड स्कैन सत्यापन की प्रतीक्षा कर रहे हैं।",
            "cta_label": "लंबित रिपेयर जांचें",
        },
        "mr": {
            "recommended_action": "तुमची प्रलंबित दुरुस्ती किंवा अपग्रेड नोंद प्रमाणित करण्यासाठी स्कॅन चालवा.",
            "reason": "तुमच्या {count} सर्व्हिस किंवा अपग्रेड नोंदी स्कॅन पडताळणीच्या प्रतीक्षेत आहेत.",
            "cta_label": "प्रलंबित दुरुस्ती तपासा",
        },
    },
    "battery_declining": {
        "en": {
            "recommended_action": "Your laptop battery health is decreasing. Consider checking its battery condition.",
            "reason": "Measured battery health is {health_pct:.1f}%{delta_note}.",
            "cta_label": "Inspect Battery Status",
        },
        "hi": {
            "recommended_action": "आपके लैपटॉप की बैटरी हेल्थ कम हो रही है। बैटरी की स्थिति की जांच करने पर विचार करें।",
            "reason": "मापी गई बैटरी हेल्थ {health_pct:.1f}% है{delta_note}।",
            "cta_label": "बैटरी स्थिति देखें",
        },
        "mr": {
            "recommended_action": "तुमच्या लॅपटॉपच्या बॅटरीचे आरोग्य कमी होत आहे. बॅटरीची स्थिती तपासण्याचा विचार करा.",
            "reason": "मोजलेले बॅटरी आरोग्य {health_pct:.1f}% आहे{delta_note}.",
            "cta_label": "बॅटरी स्थिती पहा",
        },
    },
    "scan_overdue": {
        "en": {
            "recommended_action": "Your device has not been scanned recently. Run a hardware verification.",
            "reason": "{scan_reason}",
            "cta_label": "Verify Hardware Now",
        },
        "hi": {
            "recommended_action": "आपके डिवाइस का हाल ही में स्कैन नहीं हुआ है। हार्डवेयर सत्यापन चलाएं।",
            "reason": "{scan_reason}",
            "cta_label": "अभी हार्डवेयर सत्यापित करें",
        },
        "mr": {
            "recommended_action": "तुमचे डिव्हाइस अलीकडे स्कॅन केले गेले नाही. हार्डवेअर पडताळणी चालवा.",
            "reason": "{scan_reason}",
            "cta_label": "आत्ता हार्डवेअर सत्यापित करा",
        },
    },
    "warranty_expiring": {
        "en": {
            "recommended_action": "Your warranty is approaching its expiry date.",
            "reason": "Warranty expires on {expiry_date} (in {days_left} days). Review coverage before expiry.",
            "cta_label": "View Warranty Details",
        },
        "hi": {
            "recommended_action": "आपकी वारंटी समाप्त होने की तारीख नजदीक आ रही है।",
            "reason": "वारंटी {expiry_date} ({days_left} दिनों में) समाप्त हो रही है। समाप्ति से पहले कवरेज जांचें।",
            "cta_label": "वारंटी विवरण देखें",
        },
        "mr": {
            "recommended_action": "तुमची वॉरंटी संपण्याची तारीख जवळ येत आहे.",
            "reason": "वॉरंटी {expiry_date} रोजी ({days_left} दिवसांत) संपत आहे. मुदतीपूर्वी कव्हरेज तपासा.",
            "cta_label": "वॉरंटी तपशील पहा",
        },
    },
    "maintenance_tip": {
        "en": {
            "recommended_action": "{tip}",
            "reason": "Based on your latest measured scan telemetry.",
            "cta_label": "View Hardware Inventory",
        },
        "hi": {
            "recommended_action": "{tip}",
            "reason": "यह सुझाव आपके नवीनतम मापे गए हार्डवेयर स्कैन डेटा पर आधारित है।",
            "cta_label": "हार्डवेयर विवरण देखें",
        },
        "mr": {
            "recommended_action": "{tip}",
            "reason": "हा सल्ला तुमच्या अलीकडील मोजलेल्या हार्डवेअर स्कॅन माहितीवर आधारित आहे.",
            "cta_label": "हार्डवेअर माहिती पहा",
        },
    },
    "healthy": {
        "en": {
            "recommended_action": "Your device is healthy. No action is currently required.",
            "reason": "Hardware matches the verified baseline and no urgent alerts were found.",
            "cta_label": "Run Optional Scan",
        },
        "hi": {
            "recommended_action": "आपका डिवाइस स्वस्थ है। अभी किसी कार्रवाई की आवश्यकता नहीं है।",
            "reason": "हार्डवेयर सत्यापित मूल रिकॉर्ड से मेल खाता है और कोई गंभीर चेतावनी नहीं है।",
            "cta_label": "वैकल्पिक स्कैन चलाएं",
        },
        "mr": {
            "recommended_action": "तुमचे डिव्हाइस उत्तम स्थितीत आहे. सध्या कोणत्याही कारवाईची गरज नाही.",
            "reason": "हार्डवेअर प्रमाणित मूळ नोंदीशी जुळते आणि कोणतेही तातडीचे अलर्ट नाहीत.",
            "cta_label": "ऐच्छिक स्कॅन चालवा",
        },
    },
}


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        cleaned = value.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


class NextBestActionAgent:
    """Computes one prioritized, data-grounded next action for a registered device."""

    def __init__(self, client_factory=None):
        self._client_factory = client_factory

    def _get_client(self):
        return self._client_factory() if self._client_factory else get_client()

    def _fetch_device_bundle(self, device_id: str) -> dict[str, Any]:
        client = self._get_client()
        dev_rows = client.table("device").select("*").eq("device_id", device_id).limit(1).execute().data or []
        if not dev_rows:
            raise ValueError(f"Device '{device_id}' not found.")
        device = dev_rows[0]

        scans = (
            client.table("scans")
            .select("*")
            .eq("device_id", device_id)
            .order("created_at", desc=True)
            .limit(5)
            .execute()
            .data
            or []
        )
        scores = (
            client.table("trust_scores")
            .select("*")
            .eq("device_id", device_id)
            .order("created_at", desc=True)
            .limit(3)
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
        transfers = (
            client.table("ownership_transfers")
            .select("*")
            .eq("device_id", device_id)
            .eq("status", "pending")
            .order("created_at", desc=True)
            .limit(1)
            .execute()
            .data
            or []
        )
        return {
            "device": device,
            "scans": scans,
            "scores": scores,
            "tampers": tampers,
            "lifecycle": lifecycle,
            "pending_transfers": transfers,
        }

    def select_action_signal(self, bundle: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
        """Pure deterministic priority evaluation grounded strictly in supplied records."""
        now_dt = now or datetime.now(timezone.utc)
        device = bundle["device"]
        scans = bundle.get("scans") or []
        scores = bundle.get("scores") or []
        tampers = bundle.get("tampers") or []
        lifecycle = bundle.get("lifecycle") or []
        transfers = bundle.get("pending_transfers") or []

        latest_scan = scans[0] if scans else None
        prev_scan = scans[1] if len(scans) > 1 else None
        latest_score = scores[0] if scores else None
        snap = (latest_scan or {}).get("snapshot") or {}
        flags = (latest_scan or {}).get("flags") or []
        analysis = (latest_score or {}).get("analysis") or {}
        health_score = (latest_score or {}).get("health_score") or analysis.get("health_score")

        # 1. Pending ownership transfer
        if transfers:
            return {
                "action_key": "pending_transfer",
                "priority": "high",
                "cta_target": "lifecycle",
                "params": {},
                "facts": {"pending_transfer_count": len(transfers)},
            }

        # 2. Unresolved or structural tamper event
        active_tamper = [t for t in tampers if t.get("status") in ("unverified", "verified_change")]
        if active_tamper or device.get("verification_status") == "tamper_alert":
            return {
                "action_key": "tamper_alert",
                "priority": "high",
                "cta_target": "scans",
                "params": {},
                "facts": {"tamper_status": active_tamper[0].get("status") if active_tamper else "tamper_alert"},
            }

        # 3. Hardware modifications without verified authorization
        verified_comps = {
            (e.get("component") or "").strip().lower()
            for e in lifecycle
            if e.get("verification_status") == "verified" and e.get("component")
        }
        hw_flags = [f for f in flags if f.get("type") in ("hardware_change", "security_change")]
        unexplained = sorted({
            (f.get("component") or "hardware").upper()
            for f in hw_flags
            if (f.get("component") or "").strip().lower() not in verified_comps
        })
        if device.get("verification_status") in ("hardware_modified", "unverified_changes") or unexplained:
            comp_str = ", ".join(unexplained) if unexplained else "hardware components"
            return {
                "action_key": "hardware_modified",
                "priority": "high",
                "cta_target": "lifecycle",
                "params": {"components": comp_str},
                "facts": {"unexplained_components": unexplained, "verification_status": device.get("verification_status")},
            }

        # 4. Critical SMART / health condition
        smart_issues = []
        for disk in snap.get("disks") or []:
            for s in disk.get("smart_drives") or []:
                hs = (s.get("health_status") or "").strip().lower()
                if hs and hs not in ("healthy", "ok", "unknown"):
                    smart_issues.append(f"SMART {s.get('health_status')}")
        if smart_issues or (health_score is not None and int(health_score) < 50):
            detail = ", ".join(smart_issues) if smart_issues else f"Health Score {health_score}/100"
            return {
                "action_key": "critical_health",
                "priority": "high",
                "cta_target": "hardware",
                "params": {"detail": detail},
                "facts": {"health_score": health_score, "smart_issues": smart_issues},
            }

        # 5. Pending lifecycle verification
        pending_repairs = [
            e for e in lifecycle
            if e.get("verification_status") == "verification_pending"
            and e.get("event_type") in ("repair", "hardware_upgrade", "component_replacement")
        ]
        if pending_repairs:
            return {
                "action_key": "pending_repair",
                "priority": "medium",
                "cta_target": "lifecycle",
                "params": {"count": len(pending_repairs)},
                "facts": {"pending_repairs": len(pending_repairs)},
            }

        # 6. Battery health decreasing
        batt = snap.get("battery") or {}
        batt_health = batt.get("health_pct")
        prev_batt_health = ((prev_scan or {}).get("snapshot") or {}).get("battery", {}).get("health_pct")
        if batt.get("available") is not False and batt_health is not None:
            dropped = prev_batt_health is not None and (float(prev_batt_health) - float(batt_health) >= 5.0)
            if float(batt_health) < 75.0 or dropped:
                delta_note = (
                    f" (down from {float(prev_batt_health):.1f}%)"
                    if dropped and prev_batt_health is not None
                    else ""
                )
                return {
                    "action_key": "battery_declining",
                    "priority": "medium",
                    "cta_target": "hardware",
                    "params": {"health_pct": float(batt_health), "delta_note": delta_note},
                    "facts": {"battery_health_pct": float(batt_health), "previous_battery_health_pct": prev_batt_health},
                }

        # 7. Device has not been scanned recently (>14 days or never)
        last_scan_str = (latest_scan or {}).get("created_at") or device.get("last_scan_at")
        last_scan_dt = _parse_iso_dt(last_scan_str)
        if last_scan_dt is None:
            return {
                "action_key": "scan_overdue",
                "priority": "medium",
                "cta_target": "verify_hardware",
                "params": {"scan_reason": "No verification scan has been recorded yet for this device."},
                "facts": {"days_since_scan": None},
            }
        days_since = (now_dt - last_scan_dt).days
        if days_since >= 14:
            return {
                "action_key": "scan_overdue",
                "priority": "medium",
                "cta_target": "verify_hardware",
                "params": {"scan_reason": f"Last verification scan was {days_since} days ago."},
                "facts": {"days_since_scan": days_since},
            }

        # 8. Warranty approaching expiry (within 45 days)
        expiry_str = device.get("warranty_expiry")
        expiry_dt = _parse_iso_dt(expiry_str)
        if expiry_dt is not None:
            days_left = (expiry_dt.date() - now_dt.date()).days
            if 0 <= days_left <= 45:
                return {
                    "action_key": "warranty_expiring",
                    "priority": "medium",
                    "cta_target": "overview",
                    "params": {"expiry_date": str(expiry_str)[:10], "days_left": days_left},
                    "facts": {"warranty_expiry": str(expiry_str)[:10], "days_left": days_left},
                }

        # 9. Actionable low-priority maintenance tip backed by actual telemetry
        recs = [
            str(r).strip()
            for r in (analysis.get("maintenance_recommendations") or [])
            if str(r).strip() and "all monitored subsystems are healthy" not in str(r).lower()
        ]
        if recs:
            return {
                "action_key": "maintenance_tip",
                "priority": "low",
                "cta_target": "hardware",
                "params": {"tip": recs[0]},
                "facts": {"recommendation_count": len(recs)},
            }

        # 10. Healthy
        return {
            "action_key": "healthy",
            "priority": "low",
            "cta_target": "verify_hardware",
            "params": {},
            "facts": {"health_score": health_score, "trust_score": (latest_score or {}).get("score")},
        }

    def recommend(
        self,
        device_id: str,
        user_id: str | None = None,
        language: str = "en",
        persist: bool = True,
    ) -> dict[str, Any]:
        lang = normalize_language(language)
        bundle = self._fetch_device_bundle(device_id)
        signal = self.select_action_signal(bundle)

        key = signal["action_key"]
        params = signal["params"]

        def _render(target_lang: str) -> dict[str, str]:
            tmpl = _TEMPLATES[key][target_lang]
            return {
                "recommended_action": tmpl["recommended_action"].format(**params),
                "reason": tmpl["reason"].format(**params),
                "cta_label": tmpl["cta_label"].format(**params),
            }

        localized_fallback = _render(lang)
        english_draft = _render("en")

        source = "local"
        final_text = localized_fallback
        if lang == "en" or key == "maintenance_tip":
            # Optional LLM phrasing polish grounded in sanitized facts; falls back cleanly
            llm_out, llm_src = localize_fields_with_llm(
                facts=sanitize_for_llm({
                    "action_key": key,
                    "priority": signal["priority"],
                    "facts": signal["facts"],
                }),
                english_fallback=localized_fallback if lang != "en" else english_draft,
                language=lang,
                schema_hint='{"recommended_action": string, "reason": string, "cta_label": string}',
            )
            if (
                isinstance(llm_out, dict)
                and isinstance(llm_out.get("recommended_action"), str)
                and 5 <= len(llm_out["recommended_action"].strip()) <= 240
                and isinstance(llm_out.get("reason"), str)
                and 5 <= len(llm_out["reason"].strip()) <= 300
            ):
                final_text = {
                    "recommended_action": str(sanitize_for_llm(llm_out["recommended_action"].strip())),
                    "reason": str(sanitize_for_llm(llm_out["reason"].strip())),
                    "cta_label": str(sanitize_for_llm(str(llm_out.get("cta_label") or localized_fallback["cta_label"]).strip()))[:60],
                }
                source = llm_src

        result = {
            "ok": True,
            "device_id": device_id,
            "action_key": key,
            "priority": signal["priority"],
            "language": lang,
            "recommended_action": final_text["recommended_action"],
            "reason": final_text["reason"],
            "cta_label": final_text["cta_label"],
            "cta_target": signal["cta_target"],
            "source": source,
            "grounded_facts": signal["facts"],
        }

        if persist:
            safe_insert_row(
                "next_best_actions",
                {
                    "device_id": device_id,
                    "user_id": user_id,
                    "action_key": key,
                    "priority": signal["priority"],
                    "language": lang,
                    "recommended_action": result["recommended_action"],
                    "reason": result["reason"],
                    "cta_label": result["cta_label"],
                    "cta_target": signal["cta_target"],
                    "source": source,
                    "context_snapshot": signal["facts"],
                },
                cache_name="next_best_actions",
            )

        return result
