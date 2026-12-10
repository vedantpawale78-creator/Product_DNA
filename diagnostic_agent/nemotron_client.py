"""
nemotron_client.py – Shared NVIDIA Nemotron 3 client, payload sanitizer, and image helper.

All outbound payloads are sanitized to strip serial numbers, MAC addresses, device IDs,
user IDs, emails, phone numbers, and owner names. All uploaded images are stripped of EXIF
metadata and downscaled before base64 encoding. Never raises into callers.
"""

from __future__ import annotations

import base64
import io
import json
import re
import time
from typing import Any, Iterable

import requests
from PIL import Image, ImageOps

import config

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_DIM = 1600
ALLOWED_IMAGE_FORMATS = {"PNG", "JPEG"}

_DATA_URL_RE = re.compile(r"^data:image/(?:png|jpeg);base64,[A-Za-z0-9+/=\s]+$", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_DEV_ID_RE = re.compile(r"\b(?:DEV|PDNA)-[A-Za-z0-9_-]{4,}\b", re.IGNORECASE)
_SERIAL_RE = re.compile(
    r"\b(?:S/N|SN|serial(?:\s*(?:no\.?|number))?)[:#\s-]*[A-Za-z0-9._-]{3,}\b",
    re.IGNORECASE,
)
_PAREN_SERIAL_RE = re.compile(r"\((?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{5,}\)")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\d)"
    r"|(?<!\d)\+\d{1,3}(?:[\s.-]?\d){6,12}(?!\d)"
)
_OWNER_LABEL_RE = re.compile(
    r"\b(?:owner|user|customer|technician)\s*[:=]\s*[A-Z][A-Za-z'.-]+(?:\s+[A-Z][A-Za-z'.-]+){0,2}",
    re.IGNORECASE,
)

_SENSITIVE_KEYS = {
    "serial",
    "serial_number",
    "detected_serial",
    "part_serial_or_model",
    "device_id",
    "suggested_device_id",
    "owner_id",
    "user_id",
    "uid",
    "performed_by",
    "actor_id",
    "triggered_by",
    "manufacturer_id",
    "from_owner_id",
    "to_owner_id",
    "mac",
    "mac_address",
    "bssid",
    "ipv4",
    "ip",
    "ip_address",
    "email",
    "actor_email",
    "to_owner_email",
    "requester_email",
    "owner_email",
    "phone",
    "phone_number",
    "owner_name",
    "actor_name",
    "full_name",
    "technician_name",
    "hostname",
    "claim_code",
    "password",
    "token",
    "api_key",
}


def _sanitize_string(text: str, extra_patterns: list[re.Pattern[str]]) -> str:
    if not text:
        return text
    if _DATA_URL_RE.match(text.strip()):
        return text

    s = _EMAIL_RE.sub("[redacted-email]", text)
    s = _MAC_RE.sub("[redacted-mac]", s)
    s = _UUID_RE.sub("[redacted-id]", s)
    s = _DEV_ID_RE.sub("[redacted-id]", s)
    s = _SERIAL_RE.sub("[redacted-serial]", s)
    s = _PAREN_SERIAL_RE.sub("([redacted-serial])", s)
    s = _PHONE_RE.sub("[redacted-phone]", s)
    s = _OWNER_LABEL_RE.sub("[redacted-name]", s)
    for pat in extra_patterns:
        s = pat.sub("[redacted]", s)
    return s


def sanitize_for_llm(
    obj: Any,
    extra_redact: Iterable[str] | None = None,
) -> Any:
    """
    Recursively remove serial numbers, MAC addresses, device IDs, user IDs,
    emails, phone numbers, and owner names from any dict, list, or string.
    """
    extra_patterns: list[re.Pattern[str]] = []
    if extra_redact:
        for val in extra_redact:
            cleaned = str(val or "").strip()
            if len(cleaned) >= 3:
                extra_patterns.append(re.compile(re.escape(cleaned), re.IGNORECASE))

    def _walk(item: Any) -> Any:
        if isinstance(item, dict):
            cleaned_dict: dict[str, Any] = {}
            for k, v in item.items():
                key_lower = str(k).strip().lower()
                if key_lower in _SENSITIVE_KEYS:
                    continue
                cleaned_dict[k] = _walk(v)
            return cleaned_dict
        if isinstance(item, list):
            return [_walk(x) for x in item]
        if isinstance(item, tuple):
            return [_walk(x) for x in item]
        if isinstance(item, str):
            return _sanitize_string(item, extra_patterns)
        return item

    return _walk(obj)


def prepare_image(raw_bytes: bytes) -> str:
    """
    Validate PNG/JPEG bytes (max 5 MB), strip EXIF/metadata, downscale to max 1600 px,
    and return a base64 data URL. Raises ValueError on invalid input.
    """
    if not isinstance(raw_bytes, (bytes, bytearray)) or len(raw_bytes) == 0:
        raise ValueError("Image payload is empty.")
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("Image exceeds the 5 MB size limit.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = (img.format or "").upper()
            if fmt not in ALLOWED_IMAGE_FORMATS:
                raise ValueError("Only PNG and JPEG images are supported.")

            img = ImageOps.exif_transpose(img)
            if fmt == "JPEG":
                target_mode = "RGB"
            elif img.mode in ("RGBA", "RGB", "L", "LA"):
                target_mode = img.mode
            else:
                target_mode = "RGBA" if "A" in img.getbands() else "RGB"

            if img.mode != target_mode:
                img = img.convert(target_mode)

            if max(img.size) > MAX_IMAGE_DIM:
                img.thumbnail((MAX_IMAGE_DIM, MAX_IMAGE_DIM), Image.Resampling.LANCZOS)

            # Copy pixel data into a fresh Image with zero EXIF / ancillary metadata
            clean = Image.new(img.mode, img.size)
            clean.putdata(list(img.getdata()))

            out_buf = io.BytesIO()
            save_kwargs: dict[str, Any] = {"format": fmt}
            if fmt == "JPEG":
                save_kwargs["quality"] = 90
            clean.save(out_buf, **save_kwargs)
            encoded = base64.b64encode(out_buf.getvalue()).decode("ascii")
            mime = "image/png" if fmt == "PNG" else "image/jpeg"
            return f"data:{mime};base64,{encoded}"
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Invalid image file: {exc}") from exc


def parse_json_content(text: str | None) -> dict[str, Any] | list[Any] | None:
    """Parse strict JSON from model text, stripping optional markdown code fences."""
    if not text or not isinstance(text, str):
        return None
    s = text.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if len(lines) >= 2:
            lines = lines[1:]
            if lines and lines[-1].strip().startswith("```"):
                lines = lines[:-1]
            s = "\n".join(lines).strip()
    try:
        return json.loads(s)
    except Exception:
        start = s.find("{")
        end = s.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(s[start : end + 1])
            except Exception:
                return None
        return None


def is_nemotron_enabled() -> bool:
    return bool((getattr(config, "NVIDIA_API_KEY", "") or "").strip())


def chat(
    messages: list[dict[str, Any]],
    model: str | None = None,
    json_mode: bool = False,
    thinking: bool = False,
    timeout: int | float = 20,
    tools: list[dict[str, Any]] | None = None,
    reasoning_budget: int | None = None,
) -> dict[str, Any] | None:
    """
    Call NVIDIA's OpenAI-compatible chat completions endpoint.
    Retries once on HTTP 429 after a short sleep.
    Never raises; returns None on missing key, timeout, non-200, or malformed output.
    """
    api_key = (getattr(config, "NVIDIA_API_KEY", "") or "").strip()
    if not api_key:
        return None

    base_url = (
        getattr(config, "NEMOTRON_BASE_URL", "") or "https://integrate.api.nvidia.com/v1"
    ).strip().rstrip("/")
    chosen_model = (
        (model or "").strip()
        or (getattr(config, "NEMOTRON_TEXT_MODEL", "") or "").strip()
        or "nvidia/nemotron-3-super-120b-a12b"
    )
    url = f"{base_url}/chat/completions"

    sanitized_messages = sanitize_for_llm(messages)
    body: dict[str, Any] = {
        "model": chosen_model,
        "messages": sanitized_messages,
        "temperature": 0.2,
        "chat_template_kwargs": {
            "enable_thinking": bool(thinking),
        },
    }
    if thinking and reasoning_budget is not None:
        body["reasoning_budget"] = int(reasoning_budget)
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if tools:
        body["tools"] = sanitize_for_llm(tools)

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    for attempt in range(2):
        try:
            resp = requests.post(url, headers=headers, json=body, timeout=timeout)
            if resp.status_code == 429 and attempt == 0:
                time.sleep(1.0)
                continue
            if resp.status_code != 200:
                return None

            data = resp.json()
            if not isinstance(data, dict):
                return None
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices:
                return None
            first = choices[0]
            if not isinstance(first, dict):
                return None
            msg = first.get("message")
            if not isinstance(msg, dict):
                return None

            content = msg.get("content")
            tool_calls = msg.get("tool_calls")
            if content is None and not tool_calls:
                return None

            return {
                "content": content if isinstance(content, str) else None,
                "tool_calls": tool_calls if isinstance(tool_calls, list) else [],
                "message": msg,
                "model": chosen_model,
                "usage": data.get("usage"),
            }
        except Exception:
            return None

    return None
