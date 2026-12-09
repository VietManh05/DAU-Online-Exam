"""Google Generative Language (Gemini) provider cho phân loại độ khó câu hỏi.

Khác với OpenAI-compatible: Gemini generateContent dùng header `X-goog-api-key`
và body `{contents:[{parts:[{text}]}]}` (không phải Chat Completions).
Bảo mật: API key chỉ được dùng tại Server, không hardcode, không ghi log.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

logger = logging.getLogger("dau.server.classification.gemini")

GEMINI_PROMPT_VERSION = "gemini-difficulty-v1"


class GoogleGeminiProvider:
    """Google Gemini (generativelanguage.googleapis.com) generateContent provider."""

    provider_name = "google-gemini"
    prompt_schema_version = GEMINI_PROMPT_VERSION

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        endpoint: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        opener=urlopen,
        sleep=time.sleep,
    ) -> None:
        self.provider = os.environ.get("DAU_AI_PROVIDER", "").strip().lower()
        self.api_key = api_key or os.environ.get("DAU_AI_API_KEY", "")
        self.model_name = model or os.environ.get("DAU_AI_MODEL", "gemini-flash-latest")
        if endpoint or os.environ.get("DAU_AI_ENDPOINT"):
            self.endpoint = endpoint or os.environ["DAU_AI_ENDPOINT"]
        else:
            self.endpoint = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{quote(self.model_name, safe='-_.')}:generateContent"
            )
        self.timeout = float(timeout if timeout is not None else os.environ.get("DAU_AI_TIMEOUT_SECONDS", "45"))
        self.max_retries = int(max_retries if max_retries is not None else os.environ.get("DAU_AI_MAX_RETRIES", "2"))
        self._opener = opener
        self._sleep = sleep

    def ensure_configured(self) -> None:
        if self.provider != "google-gemini":
            raise RuntimeError(
                "AI chưa được cấu hình trên Server. Hãy đặt DAU_AI_PROVIDER=google-gemini."
            )
        if not self.api_key:
            raise RuntimeError("Thiếu DAU_AI_API_KEY trong môi trường Server.")
        if not self.model_name:
            raise RuntimeError("Thiếu DAU_AI_MODEL trong môi trường Server.")
        if not self.endpoint.startswith("https://"):
            raise RuntimeError("DAU_AI_ENDPOINT của Gemini phải dùng HTTPS.")
        if self.timeout <= 0 or self.max_retries < 0:
            raise RuntimeError("Timeout hoặc số lần retry AI không hợp lệ.")

    def analyze(self, question: dict[str, Any]) -> dict[str, Any]:
        self.ensure_configured()
        options = question.get("options", [])
        options_text = "\n".join(
            f"{chr(64 + i+1)}. {opt.get('content','')}" for i, opt in enumerate(options)
        )
        answer_key = question.get("answer_key")
        prompt = (
            "You are an academic question difficulty classifier. Return ONLY a JSON object, no markdown.\n"
            "Analyze the question's actual knowledge depth, reasoning steps, ambiguity, answer quality and course level.\n"
            "Do NOT infer a missing answer key. Use difficulty EASY|MEDIUM|HARD|UNKNOWN, confidence_score 0..100.\n"
            "Confidence is uncalibrated model self-report, not proof of correctness.\n"
            "If content or answer evidence is insufficient or contradictory, use UNKNOWN.\n\n"
            f"Question: {question.get('content','')}\n"
            f"Topic: {question.get('topic','')}\n"
            f"Course: {question.get('course',{}).get('code','')} - {question.get('course',{}).get('name','')}\n"
            f"Options:\n{options_text}\n"
            f"Answer key: {answer_key if answer_key is not None else 'not provided'}\n"
            f"Explanation/guide: {question.get('explanation','')}\n\n"
            "Required JSON fields: suggested_difficulty, confidence_score, explanation, "
            "detected_ambiguities (array), missing_information (array), model_version, "
            "knowledge_topics (array), cognitive_level, reasoning_complexity, answer_analysis."
        )
        body = json.dumps({
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0,
            },
        }).encode("utf-8")
        req = Request(self.endpoint, data=body, headers={
            "X-goog-api-key": self.api_key,
            "Content-Type": "application/json",
        }, method="POST")

        envelope = None
        for attempt in range(self.max_retries + 1):
            try:
                with self._opener(req, timeout=self.timeout) as response:
                    envelope = json.loads(response.read().decode("utf-8"))
                break
            except HTTPError as exc:
                if exc.code not in (408, 429, 500, 502, 503, 504):
                    raise RuntimeError(f"AI provider returned HTTP {exc.code}") from None
                if attempt >= self.max_retries:
                    raise RuntimeError(f"AI provider transient HTTP {exc.code}") from None
            except (URLError, TimeoutError, OSError) as exc:
                if attempt >= self.max_retries:
                    raise RuntimeError(
                        f"AI provider unavailable: {type(exc).__name__}"
                    ) from None
            self._sleep(min(2**attempt, 8))

        try:
            parts = envelope["candidates"][0]["content"]["parts"]
            text = "".join(part.get("text", "") for part in parts)
            result = json.loads(text)
            if not isinstance(result, dict):
                raise ValueError("AI provider returned an invalid structured response")
            result.setdefault("model_version", self.model_name)
            return result
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("AI provider returned an invalid structured response") from exc
