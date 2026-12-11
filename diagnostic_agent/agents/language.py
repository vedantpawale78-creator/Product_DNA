"""
language.py – Multilingual AI generation & deterministic fallback helpers
for English ('en'), Hindi ('hi'), and Marathi ('mr').
"""

from __future__ import annotations

import json
from typing import Any

import requests

import config
from nemotron_client import (
    chat as nemotron_chat,
    is_nemotron_enabled,
    parse_json_content,
    sanitize_for_llm,
)
from agents.storage_fallback import normalize_language

LANGUAGE_NAMES = {
    "en": "English",
    "hi": "Hindi (Devanagari script, simple everyday wording)",
    "mr": "Marathi (Devanagari script, simple everyday wording)",
}


def llm_json_completion(
    system_prompt: str,
    user_payload: Any,
    timeout: float = 15.0,
) -> tuple[dict[str, Any] | None, str]:
    """
    Call available Cloud LLM (Nemotron -> Gemini -> OpenAI) with sanitized JSON input.
    Returns (parsed_json_dict_or_None, source_name). Never raises.
    """
    sanitized = sanitize_for_llm(user_payload)
    user_text = json.dumps(sanitized, default=str) if not isinstance(sanitized, str) else sanitized

    # 1. NVIDIA Nemotron (already configured in repo)
    if is_nemotron_enabled():
        try:
            resp = nemotron_chat(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_text},
                ],
                model=config.NEMOTRON_TEXT_MODEL,
                json_mode=True,
                thinking=False,
                timeout=timeout,
            )
            if resp and resp.get("content"):
                parsed = parse_json_content(resp["content"])
                if isinstance(parsed, dict):
                    return parsed, "nemotron"
        except Exception:
            pass

    # 2. Gemini REST fallback
    gemini_key = (getattr(config, "GEMINI_API_KEY", "") or "").strip()
    if gemini_key:
        try:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"gemini-2.5-flash:generateContent?key={gemini_key}"
            )
            r = requests.post(
                url,
                json={
                    "contents": [{"parts": [{"text": f"{system_prompt}\n\nInput JSON:\n{user_text}"}]}],
                    "generationConfig": {"responseMimeType": "application/json"},
                },
                timeout=timeout,
            )
            if r.ok:
                data = r.json()
                raw = data["candidates"][0]["content"]["parts"][0]["text"]
                parsed = parse_json_content(raw)
                if isinstance(parsed, dict):
                    return parsed, "gemini"
        except Exception:
            pass

    # 3. OpenAI REST fallback
    openai_key = (getattr(config, "OPENAI_API_KEY", "") or "").strip()
    if openai_key:
        try:
            r = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {openai_key}"},
                json={
                    "model": "gpt-4o-mini",
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_text},
                    ],
                    "response_format": {"type": "json_object"},
                },
                timeout=timeout,
            )
            if r.ok:
                raw = r.json()["choices"][0]["message"]["content"]
                parsed = parse_json_content(raw)
                if isinstance(parsed, dict):
                    return parsed, "openai"
        except Exception:
            pass

    return None, "local"


def localize_fields_with_llm(
    facts: dict[str, Any],
    english_fallback: dict[str, Any],
    language: str,
    schema_hint: str,
) -> tuple[dict[str, Any], str]:
    """
    Use LLM to express grounded facts cleanly in the user's preferred language ('en'|'hi'|'mr'),
    always preserving technical component names (RAM, SSD, BIOS, TPM, CPU, GPU, SMART)
    and falling back safely if LLM output is unavailable or malformed.
    """
    lang = normalize_language(language)
    lang_desc = LANGUAGE_NAMES.get(lang, "English")

    sys_prompt = (
        f"You are ProductDNA's helpful device assistant. Write clear, non-technical text in {lang_desc}. "
        "Keep technical component names (RAM, SSD, CPU, GPU, BIOS, TPM, SMART, Battery) recognizable. "
        "ONLY state facts present in the input JSON; never invent warnings, dates, serials, or scores. "
        f"Return STRICT JSON matching: {schema_hint}"
    )
    parsed, source = llm_json_completion(sys_prompt, {"language": lang, "facts": facts, "draft": english_fallback})
    if parsed:
        return parsed, source
    return english_fallback, "local"
