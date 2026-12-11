"""
jev_client.py – Client for TypeSafe AI Jev (`https://api.typesafe.ai/v1/systemone`).

Supports the official `typesafe_sdk.TypeSafeClient` when installed AND falls back
to the documented HTTP REST API (`POST /v1/systemone`) using `requests`.
Never exposes API keys or fabricates responses when unavailable.
"""

from __future__ import annotations

from typing import Any

import requests

from config import JEV_API_URL, JEV_MODEL, JEV_TIMEOUT_SEC, TYPESAFE_API_KEY

try:
    from typesafe_sdk import Choice, Noul, Score, TypeSafeClient  # type: ignore
    _HAS_TYPESAFE_SDK = True
except Exception:
    _HAS_TYPESAFE_SDK = False


class JevClient:
    """Thin, fault-tolerant wrapper around TypeSafe AI's Jev System One API."""

    def __init__(
        self,
        api_key: str | None = None,
        api_url: str | None = None,
        model: str | None = None,
        timeout_sec: float | None = None,
    ):
        self.api_key = (api_key if api_key is not None else TYPESAFE_API_KEY).strip()
        self.api_url = (api_url or JEV_API_URL).strip()
        self.model = (model or JEV_MODEL).strip()
        self.timeout_sec = float(timeout_sec if timeout_sec is not None else JEV_TIMEOUT_SEC)

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def evaluate(
        self,
        state: dict[str, Any],
        questions: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        """
        Evaluate structured state against Jev questions.
        Returns:
          {
            "ok": bool,
            "available": bool,
            "transport": "typesafe_sdk" | "http_rest" | "unavailable",
            "model": str,
            "answers": dict[str, dict],
            "error": str | None,
          }
        """
        if not self.is_configured():
            return {
                "ok": False,
                "available": False,
                "transport": "unavailable",
                "model": self.model,
                "answers": {},
                "error": "TYPESAFE_API_KEY (or JEV_API_KEY) is not configured.",
            }

        if _HAS_TYPESAFE_SDK:
            sdk_res = self._evaluate_via_sdk(state, questions)
            if sdk_res["ok"]:
                return sdk_res
            # If SDK fails due to version signature differences, fall through to documented REST endpoint

        return self._evaluate_via_http(state, questions)

    def _evaluate_via_sdk(
        self,
        state: dict[str, Any],
        questions: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        try:
            sdk_questions: dict[str, Any] = {}
            for q_name, spec in questions.items():
                q_type = spec.get("type")
                if q_type == "choice":
                    sdk_questions[q_name] = Choice(
                        instructions=spec["instructions"],
                        criteria=spec["criteria"],
                    )
                elif q_type == "score":
                    sdk_questions[q_name] = Score(
                        instructions=spec["instructions"],
                        criteria=spec["criteria"],
                    )
                elif q_type == "noul":
                    sdk_questions[q_name] = Noul(instructions=spec["instructions"])

            with TypeSafeClient(api_key=self.api_key, timeout=self.timeout_sec) as client:
                resp = client.system_one(model=self.model, state=state, questions=sdk_questions)

            answers: dict[str, dict[str, Any]] = {}
            for k, v in (getattr(resp, "choices", None) or {}).items():
                answers[k] = {
                    "type": "choice",
                    "choice": getattr(v, "choice", None),
                    "probabilities": getattr(v, "probabilities", None),
                    "confidence": getattr(v, "confidence", None),
                }
            for k, v in (getattr(resp, "scores", None) or {}).items():
                answers[k] = {
                    "type": "score",
                    "score": getattr(v, "score", None),
                    "legend": getattr(v, "legend", None),
                    "probabilities": getattr(v, "probabilities", None),
                    "confidence": getattr(v, "confidence", None),
                }
            for k, v in (getattr(resp, "nouls", None) or {}).items():
                answers[k] = {
                    "type": "noul",
                    "noul": getattr(v, "noul", None),
                }

            return {
                "ok": True,
                "available": True,
                "transport": "typesafe_sdk",
                "model": self.model,
                "answers": answers,
                "error": None,
            }
        except Exception as e:
            return {
                "ok": False,
                "available": False,
                "transport": "typesafe_sdk",
                "model": self.model,
                "answers": {},
                "error": str(e),
            }

    def _evaluate_via_http(
        self,
        state: dict[str, Any],
        questions: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        try:
            resp = requests.post(
                self.api_url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.model,
                    "state": state,
                    "questions": questions,
                },
                timeout=self.timeout_sec,
            )
            if not resp.ok:
                return {
                    "ok": False,
                    "available": False,
                    "transport": "http_rest",
                    "model": self.model,
                    "answers": {},
                    "error": f"Jev API returned HTTP {resp.status_code}",
                }
            data = resp.json()
            answers = data.get("answers")
            if not isinstance(answers, dict):
                return {
                    "ok": False,
                    "available": False,
                    "transport": "http_rest",
                    "model": self.model,
                    "answers": {},
                    "error": "Unexpected response schema from Jev API.",
                }
            return {
                "ok": True,
                "available": True,
                "transport": "http_rest",
                "model": data.get("model", self.model),
                "answers": answers,
                "error": None,
            }
        except requests.Timeout:
            return {
                "ok": False,
                "available": False,
                "transport": "http_rest",
                "model": self.model,
                "answers": {},
                "error": "Jev API request timed out.",
            }
        except Exception as e:
            return {
                "ok": False,
                "available": False,
                "transport": "http_rest",
                "model": self.model,
                "answers": {},
                "error": f"Jev API unavailable: {e}",
            }
