"""Server-side AI difficulty suggestions and lecturer-confirmed classifications."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from common.constants import ROLE_GIANG_VIEN, ROLE_KHOA
from common.protocol import ERR, ProtocolError
from server.session_middleware import SessionInfo
from server.services.google_gemini_provider import GoogleGeminiProvider

PROMPT_VERSION = "difficulty-v1"
_DIFFICULTIES = {"EASY": "de", "MEDIUM": "tb", "HARD": "kho", "UNKNOWN": "unknown"}
logger = logging.getLogger("dau.server.classification")


class DifficultyProvider(Protocol):
    provider_name: str
    model_name: str

    def analyze(self, question: dict[str, Any]) -> dict[str, Any]: ...


class OpenAICompatibleProvider:
    """Optional OpenAI-compatible Chat Completions provider, configured on the server."""

    provider_name = "openai-compatible"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        endpoint: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        opener=urlopen,
        sleep=time.sleep,
    ):
        self.provider = os.environ.get("DAU_AI_PROVIDER", "").strip().lower()
        self.api_key = api_key or os.environ.get("DAU_AI_API_KEY", "")
        self.model_name = model or os.environ.get("DAU_AI_MODEL", "")
        self.endpoint = endpoint or os.environ.get("DAU_AI_ENDPOINT", "https://api.openai.com/v1/chat/completions")
        self.timeout = float(timeout if timeout is not None else os.environ.get("DAU_AI_TIMEOUT_SECONDS", "45"))
        self.max_retries = int(max_retries if max_retries is not None else os.environ.get("DAU_AI_MAX_RETRIES", "2"))
        self._opener = opener
        self._sleep = sleep

    def ensure_configured(self) -> None:
        if self.provider not in ("openai-compatible", "openai_compatible"):
            raise RuntimeError(
                "AI chưa được cấu hình trên Server. Hãy đặt DAU_AI_PROVIDER=openai-compatible."
            )
        if not self.api_key or not self.model_name:
            raise RuntimeError(
                "Thiếu DAU_AI_API_KEY hoặc DAU_AI_MODEL trong môi trường Server."
            )
        try:
            endpoint_parts = urlsplit(self.endpoint)
            endpoint_is_secure = endpoint_parts.scheme.lower() == "https" and bool(endpoint_parts.hostname)
        except ValueError:
            endpoint_is_secure = False
        if not endpoint_is_secure:
            raise RuntimeError("DAU_AI_ENDPOINT phải dùng HTTPS.")
        if self.timeout <= 0 or self.max_retries < 0:
            raise RuntimeError("Timeout hoặc số lần retry AI không hợp lệ.")

    def analyze(self, question: dict[str, Any]) -> dict[str, Any]:
        self.ensure_configured()
        prompt = {
            "question": question["content"],
            "topic": question.get("topic", ""),
            "course": question.get("course", {}),
            "options": question.get("options", []),
            "answer_key": question.get("answer_key"),
            "instructions": (
                "Assess actual knowledge depth, reasoning steps, ambiguity, answer quality and course level. "
                "Do not infer a missing answer key. Return JSON only with suggested_difficulty "
                "EASY|MEDIUM|HARD|UNKNOWN, confidence_score 0..100, explanation, "
                "detected_ambiguities array, missing_information array, model_version, "
                "knowledge_topics array, cognitive_level, reasoning_complexity and answer_analysis. "
                "The confidence score is uncalibrated model self-report, not proof of correctness. "
                "If content or answer evidence is insufficient or contradictory, use UNKNOWN."
            ),
        }
        body = json.dumps({
            "model": self.model_name,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "You classify academic question difficulty for lecturer review. Never make an official decision."},
                {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
            ],
        }).encode("utf-8")
        req = Request(self.endpoint, data=body, headers={
            "Authorization": f"Bearer {self.api_key}",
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
            message = envelope["choices"][0]["message"]["content"]
            result = json.loads(message)
            if not isinstance(result, dict):
                raise ValueError("AI provider returned an invalid structured response")
            result.setdefault("model_version", self.model_name)
            return result
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("AI provider returned an invalid structured response") from exc


def question_fingerprint(question: dict[str, Any]) -> str:
    material = {
        "content": question.get("content", ""),
        "topic": question.get("topic", ""),
        "explanation": question.get("explanation", ""),
        "course": question.get("course", {}),
        "options": [
            {
                "content": option.get("content", ""),
                "is_correct": bool(option.get("is_correct")),
            }
            for option in question.get("options", [])
        ],
    }
    canonical = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_suggestion(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("AI result must be an object")
    difficulty = str(raw.get("suggested_difficulty", raw.get("difficulty", ""))).strip().upper()
    if difficulty not in _DIFFICULTIES:
        raise ValueError("AI difficulty is outside the supported schema")
    confidence = raw.get("confidence_score", raw.get("confidence"))
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not math.isfinite(confidence)
        or not 0 <= confidence <= 100
    ):
        raise ValueError("AI confidence must be between 0 and 100")
    ambiguity_values = raw.get("detected_ambiguities", raw.get("warnings", []))
    missing_values = raw.get("missing_information", [])
    for key, values in (
        ("knowledge_topics", raw.get("knowledge_topics", [])),
        ("detected_ambiguities", ambiguity_values),
        ("missing_information", missing_values),
    ):
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValueError(f"AI {key} must be a list of strings")
    for key in ("explanation", "answer_analysis", "reasoning_complexity", "cognitive_level"):
        if not isinstance(raw.get(key, ""), str):
            raise ValueError(f"AI {key} must be text")
    if not raw.get("explanation", "").strip():
        raise ValueError("AI explanation is required")
    model_version = raw.get("model_version")
    if not isinstance(model_version, str) or not model_version.strip():
        raise ValueError("AI model_version is required")
    return {
        "difficulty": _DIFFICULTIES[difficulty],
        "confidence": float(confidence),
        "knowledge_topics": raw.get("knowledge_topics", []),
        "cognitive_level": raw.get("cognitive_level", "UNKNOWN"),
        "reasoning_complexity": raw.get("reasoning_complexity", "UNKNOWN"),
        "answer_analysis": raw.get("answer_analysis", ""),
        "explanation": raw["explanation"],
        "warnings": list(ambiguity_values),
        "missing_information": list(missing_values),
        "model_version": model_version.strip(),
    }


class QuestionClassificationService:
    def __init__(self, db, provider: DifficultyProvider | None = None, max_attempts: int = 3):
        self.db = db
        if provider is not None:
            self.provider = provider
        else:
            ai_provider = os.environ.get("DAU_AI_PROVIDER", "").strip().lower()
            if ai_provider == "google-gemini":
                self.provider = GoogleGeminiProvider()
            else:
                self.provider = OpenAICompatibleProvider()
        self.max_attempts = max_attempts
        self._threads: dict[int, threading.Thread] = {}
        self._threads_lock = threading.Lock()
        self._rate_lock = threading.Lock()
        self._next_request_at = 0.0

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _wait_for_provider_slot(self) -> None:
        try:
            rate = int(os.environ.get("DAU_AI_RATE_LIMIT_PER_MINUTE", "30"))
        except ValueError as exc:
            raise RuntimeError("DAU_AI_RATE_LIMIT_PER_MINUTE must be an integer") from exc
        if rate <= 0:
            raise RuntimeError("DAU_AI_RATE_LIMIT_PER_MINUTE must be positive")
        with self._rate_lock:
            delay = max(0.0, self._next_request_at - time.monotonic())
            if delay:
                time.sleep(delay)
            self._next_request_at = time.monotonic() + 60.0 / rate

    fingerprint = staticmethod(question_fingerprint)

    @staticmethod
    def _question_payload(row: dict[str, Any], options: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "subject_id": row.get("subject_id"),
            "topic": row.get("topic") or "",
            "content": row.get("content") or "",
            "explanation": row.get("explanation") or "",
            "course": {"code": row.get("subject_code") or "", "name": row.get("subject_name") or ""},
            "options": options,
        }

    def create_job(
        self,
        actor: SessionInfo,
        question_ids: list[int] | None = None,
        batch_size: int = 10,
        subject_id: int | None = None,
    ) -> dict[str, Any]:
        self._require_role(actor, ROLE_KHOA)
        try:
            batch_size = int(batch_size)
        except (TypeError, ValueError) as exc:
            raise ProtocolError(ERR.INVALID_PARAM, "batch_size không hợp lệ") from exc
        if batch_size < 1 or batch_size > 100:
            raise ProtocolError(ERR.INVALID_PARAM, "batch_size phải từ 1 đến 100")
        if subject_id is not None and (not isinstance(subject_id, int) or subject_id <= 0):
            raise ProtocolError(ERR.INVALID_PARAM, "subject_id không hợp lệ")
        if question_ids is not None and (
            not isinstance(question_ids, list)
            or not question_ids
            or any(not isinstance(qid, int) or qid <= 0 for qid in question_ids)
            or len(set(question_ids)) != len(question_ids)
        ):
            raise ProtocolError(ERR.INVALID_PARAM, "Danh sách câu hỏi cần phân tích không hợp lệ")
        self._ensure_provider_ready()

        params: list[Any] = []
        where = [
            "q.is_active=1",
            "EXISTS (SELECT 1 FROM exam_request_bank_questions rbq JOIN exam_requests er ON er.id=rbq.request_id WHERE rbq.question_id=q.id AND er.status IN ('DA_DUYET','DA_TAO_DE'))",
        ]
        if subject_id is not None:
            where.append("q.subject_id=?")
            params.append(subject_id)
        if question_ids is not None:
            placeholders = ",".join("?" for _ in question_ids)
            where.append(f"q.id IN ({placeholders})")
            params.extend(question_ids)
        rows = self.db.query_all(
            """SELECT q.id,q.subject_id,q.topic,q.content,q.explanation,s.code AS subject_code,
                      s.name AS subject_name,
                      (SELECT json_group_array(json_object('order',o.option_order,'content',o.content,'is_correct',o.is_correct))
                       FROM question_options o WHERE o.question_id=q.id ORDER BY o.option_order) AS options_json
               FROM question_bank q JOIN subjects s ON s.id=q.subject_id
               WHERE """ + " AND ".join(where) + " ORDER BY q.id",
            tuple(params),
        )
        if question_ids is not None and len(rows) != len(question_ids):
            raise ProtocolError(
                ERR.FORBIDDEN,
                "Một hoặc nhiều câu hỏi không tồn tại, đã bị vô hiệu hóa hoặc ngoài phạm vi học phần",
            )
        if not rows:
            raise ProtocolError(ERR.INVALID_STATE, "Không có câu hỏi đang hoạt động để phân tích")
        fingerprint_by_question = {
            row["id"]: question_fingerprint(self._decode_question(row))
            for row in rows
        }
        now = self._now()
        try:
            with self.db.transaction() as conn:
                unprocessed = []
                for row in rows:
                    fingerprint = fingerprint_by_question[row["id"]]
                    prior = conn.execute(
                        """SELECT s.id,
                                  EXISTS (SELECT 1 FROM question_classifications c
                                          WHERE c.question_id=s.question_id
                                            AND c.content_fingerprint=s.content_fingerprint) AS reviewed
                           FROM question_classification_suggestions s
                           WHERE s.question_id=? AND s.content_fingerprint=?
                           ORDER BY s.id DESC LIMIT 1""",
                        (row["id"], fingerprint),
                    ).fetchone()
                    if prior and not prior["reviewed"]:
                        raise ProtocolError(
                            ERR.INVALID_STATE,
                            f"Câu hỏi #{row['id']} đang chờ giảng viên duyệt gợi ý AI",
                        )
                    if not prior:
                        unprocessed.append(row)
                skipped_existing = len(rows) - len(unprocessed)
                if not unprocessed:
                    raise ProtocolError(
                        ERR.INVALID_STATE,
                        "Tất cả câu hỏi đã có kết quả AI hợp lệ cho phiên bản hiện tại; "
                        "hãy chỉnh sửa câu hỏi hoặc chọn câu hỏi khác nếu muốn phân tích lại",
                    )
                rows = unprocessed
                initial_status = "PENDING"
                cur = conn.execute(
                    "INSERT INTO question_classification_jobs (created_by,status,batch_size,prompt_schema_version,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                    (actor.user_id, initial_status, batch_size, PROMPT_VERSION, now, now),
                )
                job_id = cur.lastrowid
                for row in rows:
                    question = self._decode_question(row)
                    fingerprint = question_fingerprint(question)
                    conn.execute(
                        "INSERT INTO question_classification_job_items (job_id,question_id,content_fingerprint,status,created_at,updated_at) VALUES (?,?,?,'PENDING',?,?)",
                        (job_id, row["id"], fingerprint, now, now),
                    )
        except sqlite3.IntegrityError as exc:
            raise ProtocolError(
                ERR.INVALID_STATE,
                "Một hoặc nhiều phiên bản câu hỏi đang được phân tích trong job khác",
            ) from exc
        return {
            "job_id": job_id,
            "status": initial_status,
            "question_count": len(rows),
            "skipped_existing": skipped_existing,
        }

    def resume_job(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        self._require_role(actor, ROLE_KHOA)
        job_id = self._int(data, "job_id")
        job = self._owned_job(actor, job_id)
        if job["status"] == "CANCELLED":
            raise ProtocolError(ERR.INVALID_STATE, "Job đã bị hủy")
        self.db.execute("UPDATE question_classification_jobs SET status='RUNNING',updated_at=? WHERE id=?", (self._now(), job_id))
        items = self.db.query_all(
            """SELECT i.*,q.topic,q.content,q.explanation,q.is_active,s.code AS subject_code,s.name AS subject_name,
                      (SELECT json_group_array(json_object('order',o.option_order,'content',o.content,'is_correct',o.is_correct))
                       FROM question_options o WHERE o.question_id=q.id ORDER BY o.option_order) AS options_json
               FROM question_classification_job_items i JOIN question_bank q ON q.id=i.question_id
               JOIN subjects s ON s.id=q.subject_id
               WHERE i.job_id=? AND i.status='PENDING' AND i.attempts<?
               ORDER BY i.id LIMIT ?""",
            (job_id, self.max_attempts, job["batch_size"]),
        )
        succeeded = failed = stale = 0
        for row in items:
            current_job = self.db.query_one(
                "SELECT status FROM question_classification_jobs WHERE id=?",
                (job_id,),
            )
            if not current_job or current_job["status"] in ("PAUSED", "CANCELLED"):
                break
            question = self._decode_question(row)
            if not row["is_active"] or question_fingerprint(question) != row["content_fingerprint"]:
                self.db.execute("UPDATE question_classification_job_items SET status='FAILED',last_error=?,updated_at=? WHERE id=?", ("Question changed since job creation; create a new job", self._now(), row["id"]))
                stale += 1
                continue
            self.db.execute("UPDATE question_classification_job_items SET status='RUNNING',attempts=attempts+1,updated_at=? WHERE id=?", (self._now(), row["id"]))
            try:
                self._wait_for_provider_slot()
                result = validate_suggestion(self.provider.analyze(question))
                now = self._now()
                with self.db.transaction() as conn:
                    current = conn.execute(
                        "SELECT j.status AS job_status,i.status AS item_status FROM question_classification_jobs j JOIN question_classification_job_items i ON i.job_id=j.id WHERE j.id=? AND i.id=?",
                        (job_id, row["id"]),
                    ).fetchone()
                    if not current or current["job_status"] in ("PAUSED", "CANCELLED") or current["item_status"] != "RUNNING":
                        continue
                    conn.execute(
                        """INSERT INTO question_classification_suggestions
                           (job_id,question_id,content_fingerprint,suggested_difficulty,confidence_score,explanation,
                            detected_ambiguities,missing_information,analysis_json,provider,model_version,prompt_schema_version,created_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (job_id, row["question_id"], row["content_fingerprint"], result["difficulty"], result["confidence"],
                         result["explanation"], json.dumps(result["warnings"], ensure_ascii=False),
                         json.dumps(result["missing_information"], ensure_ascii=False),
                         json.dumps(result, ensure_ascii=False), self.provider.provider_name, self.provider.model_name,
                         getattr(self.provider, "prompt_schema_version", PROMPT_VERSION), now),
                    )
                    conn.execute("UPDATE question_classification_job_items SET status='SUCCEEDED',last_error='',updated_at=? WHERE id=?", (now, row["id"]))
                succeeded += 1
            except Exception as exc:
                # Safe error: exception text from provider can contain request data.
                self.db.execute(
                    "UPDATE question_classification_job_items SET status='FAILED',last_error=?,updated_at=? WHERE id=?",
                    (f"{type(exc).__name__}: analysis failed", self._now(), row["id"]),
                )
                failed += 1
            time.sleep(0)
        counts = self._job_counts(job_id)
        terminal = counts["pending"] == 0 and counts["running"] == 0
        current_job = self.db.query_one(
            "SELECT status FROM question_classification_jobs WHERE id=?",
            (job_id,),
        )
        if current_job and current_job["status"] in ("PAUSED", "CANCELLED"):
            status = current_job["status"]
        else:
            status = "COMPLETED" if terminal and counts["failed"] == 0 else ("FAILED" if terminal else "RUNNING")
        self.db.execute("UPDATE question_classification_jobs SET status=?,updated_at=? WHERE id=?", (status, self._now(), job_id))
        return {"job_id": job_id, "status": status, "processed": succeeded + failed + stale, **counts}

    def status(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        self._require_role(actor, ROLE_KHOA)
        job_id = self._int(data, "job_id")
        return self.get_job(actor, job_id)

    def review_list(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        self._require_role(actor, ROLE_GIANG_VIEN)
        subject_id = int(data.get("subject_id", 0))
        rows = self.db.query_all(
            """SELECT s.id AS suggestion_id,s.question_id,s.content_fingerprint,s.suggested_difficulty,
                      s.confidence_score,s.explanation,s.detected_ambiguities,s.missing_information,
                      s.analysis_json,s.provider,s.model_version,s.prompt_schema_version,s.created_at,
                      q.subject_id,q.topic,q.content,q.explanation AS answer_guide,
                      subj.code AS subject_code,subj.name AS subject_name,
                      c.confirmed_difficulty,c.content_fingerprint AS confirmed_fingerprint,
                      (SELECT json_group_array(json_object('order',o.option_order,'content',o.content,'is_correct',o.is_correct))
                       FROM question_options o WHERE o.question_id=q.id ORDER BY o.option_order) AS options_json
               FROM question_classification_suggestions s JOIN question_bank q ON q.id=s.question_id
               JOIN subjects subj ON subj.id=q.subject_id
               LEFT JOIN question_classifications c ON c.question_id=q.id
               WHERE (?=0 OR q.subject_id=?) AND EXISTS (
                     SELECT 1 FROM subjects owned WHERE owned.id=q.subject_id AND owned.lecturer_id=?)
                 AND s.id=(SELECT MAX(s2.id) FROM question_classification_suggestions s2 WHERE s2.question_id=s.question_id)
               ORDER BY s.created_at,s.question_id""", (subject_id, subject_id, actor.user_id),
        )
        result = []
        for row in rows:
            row["options"] = json.loads(row.pop("options_json") or "[]")
            row["analysis"] = json.loads(row.pop("analysis_json") or "{}")
            row["detected_ambiguities"] = json.loads(row["detected_ambiguities"] or "[]")
            row["missing_information"] = json.loads(row["missing_information"] or "[]")
            current_fp = question_fingerprint(
                {
                    "content": row["content"],
                    "topic": row["topic"],
                    "explanation": row["answer_guide"],
                    "course": {"code": row["subject_code"], "name": row["subject_name"]},
                    "options": row["options"],
                }
            )
            row["id"] = row["suggestion_id"]
            row["question_fingerprint"] = row["content_fingerprint"]
            row["is_current_version"] = current_fp == row["content_fingerprint"]
            row["review_status"] = (
                "REVIEWED"
                if row["is_current_version"]
                and row["confirmed_fingerprint"] == row["content_fingerprint"]
                else "PENDING_REVIEW"
            )
            row["review_priority"] = (
                "DETAILED"
                if row["confidence_score"] < 50
                else "CAREFUL"
                if row["confidence_score"] < 80
                else "ORDINARY"
            )
            row["stale"] = not row["is_current_version"]
            result.append(row)
        return {"items": result}

    def review(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        self._require_role(actor, ROLE_GIANG_VIEN)
        suggestion_id = int(data["suggestion_id"]) if data.get("suggestion_id") else None
        suggestion = None
        if suggestion_id:
            suggestion = self.db.query_one(
                "SELECT * FROM question_classification_suggestions WHERE id=?",
                (suggestion_id,),
            )
            if not suggestion:
                raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy gợi ý AI")
        question_id = (
            int(data["question_id"])
            if data.get("question_id") is not None
            else suggestion["question_id"]
            if suggestion
            else 0
        )
        if question_id <= 0 or (
            suggestion and suggestion["question_id"] != question_id
        ):
            raise ProtocolError(ERR.INVALID_PARAM, "Question ID không hợp lệ")
        difficulty_raw = str(
            data.get(
                "confirmed_difficulty",
                suggestion["suggested_difficulty"] if suggestion else "",
            )
        ).strip().lower()
        if difficulty_raw not in {"de", "tb", "kho", "unknown"}:
            raise ProtocolError(ERR.INVALID_PARAM, "Độ khó chính thức không hợp lệ")
        note = str(data.get("note", ""))[:1000]
        question = self._get_question(question_id)
        if question.get("lecturer_id") != actor.user_id:
            raise ProtocolError(ERR.FORBIDDEN, "Giảng viên chỉ được duyệt câu hỏi thuộc phạm vi phụ trách")
        actual = question_fingerprint(question)
        fingerprint = str(
            data.get(
                "question_fingerprint",
                suggestion["content_fingerprint"] if suggestion else actual,
            )
        )
        if fingerprint != actual:
            raise ProtocolError(ERR.INVALID_STATE, "Câu hỏi đã thay đổi; cần phân tích và duyệt lại")
        if suggestion_id:
            if suggestion["content_fingerprint"] != actual:
                raise ProtocolError(ERR.INVALID_STATE, "Đề xuất AI không còn hợp lệ cho phiên bản câu hỏi này")
        previous = self.db.query_one("SELECT confirmed_difficulty FROM question_classifications WHERE question_id=? AND content_fingerprint=?", (question_id, actual))
        action = (
            "MARK_UNKNOWN"
            if difficulty_raw == "unknown"
            else "MANUAL"
            if not suggestion_id
            else "CONFIRM_AI"
            if difficulty_raw == suggestion["suggested_difficulty"]
            else "OVERRIDE"
        )
        source = "AI_CONFIRMED" if action == "CONFIRM_AI" else "LECTURER"
        now = self._now()
        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO question_classifications
                   (question_id,content_fingerprint,confirmed_difficulty,classification_source,reviewing_lecturer,confirmed_at,suggestion_id)
                   VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(question_id) DO UPDATE SET content_fingerprint=excluded.content_fingerprint,
                   confirmed_difficulty=excluded.confirmed_difficulty,classification_source=excluded.classification_source,
                   reviewing_lecturer=excluded.reviewing_lecturer,confirmed_at=excluded.confirmed_at,suggestion_id=excluded.suggestion_id""",
                (question_id, actual, difficulty_raw, source, actor.user_id, now, suggestion_id),
            )
            conn.execute(
                """INSERT INTO question_classification_review_events
                   (question_id,content_fingerprint,suggestion_id,reviewing_lecturer,action,previous_difficulty,confirmed_difficulty,review_note,reviewed_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (question_id, actual, suggestion_id, actor.user_id, action, previous["confirmed_difficulty"] if previous else None, difficulty_raw, note, now),
            )
        return {"question_id": question_id, "confirmed_difficulty": difficulty_raw, "reviewed_at": now, "note": note}

    def _ensure_provider_ready(self) -> None:
        if isinstance(self.provider, (OpenAICompatibleProvider, GoogleGeminiProvider)):
            try:
                self.provider.ensure_configured()
            except RuntimeError as exc:
                raise ProtocolError(ERR.INVALID_STATE, str(exc)) from exc

    def start_job(self, actor: SessionInfo, job_id: int) -> dict[str, Any]:
        self._require_role(actor, ROLE_KHOA)
        job = self._owned_job(actor, job_id)
        if job["status"] in ("CANCELLED", "COMPLETED"):
            raise ProtocolError(ERR.INVALID_STATE, f"Không thể khởi chạy job ở trạng thái {job['status']}")
        self._ensure_provider_ready()
        if job["status"] == "PAUSED":
            with self.db.transaction() as conn:
                now = self._now()
                conn.execute("UPDATE question_classification_jobs SET status='RUNNING',updated_at=? WHERE id=?", (now, job_id))
                conn.execute("UPDATE question_classification_job_items SET status='PENDING',updated_at=? WHERE job_id=? AND status='RUNNING'", (now, job_id))
        with self._threads_lock:
            thread = self._threads.get(job_id)
            if thread and thread.is_alive():
                return {"job_id": job_id, "status": "RUNNING", "already_running": True}
            thread = threading.Thread(target=self._run_job, args=(actor, job_id), name=f"question-classification-{job_id}", daemon=True)
            self._threads[job_id] = thread
            thread.start()
        return {"job_id": job_id, "status": "RUNNING"}

    def _run_job(self, actor: SessionInfo, job_id: int) -> None:
        try:
            while True:
                result = self.resume_job(actor, {"job_id": job_id})
                if result["status"] != "RUNNING":
                    break
        except Exception as exc:
            logger.error(
                "Classification worker failed: job_id=%s error_type=%s",
                job_id,
                type(exc).__name__,
            )
            self.db.execute("UPDATE question_classification_jobs SET status='FAILED',error_message='Background classification failed',updated_at=? WHERE id=? AND status='RUNNING'", (self._now(), job_id))
        finally:
            self.db.close_thread_connection()
            with self._threads_lock:
                self._threads.pop(job_id, None)

    def recover_interrupted_jobs(self) -> None:
        self.db.execute(
            "UPDATE question_classification_jobs SET status='PENDING',updated_at=? WHERE status='RUNNING'",
            (self._now(),),
        )
        self.db.execute(
            "UPDATE question_classification_job_items SET status='PENDING',updated_at=? WHERE status='RUNNING'",
            (self._now(),),
        )

    def get_job(self, actor: SessionInfo, job_id: int) -> dict[str, Any]:
        self._require_role(actor, ROLE_KHOA)
        job = self._owned_job(actor, job_id)
        counts = self._job_counts(job_id)
        return {
            "job_id": job_id,
            "status": job["status"],
            "error_message": job["error_message"],
            "progress": {
                "PENDING": counts["pending"],
                "RUNNING": counts["running"],
                "SUCCEEDED": counts["succeeded"],
                "FAILED": counts["failed"],
            },
            "question_count": counts["total"],
            **counts,
        }

    def pause_job(self, actor: SessionInfo, job_id: int) -> dict[str, Any]:
        self._require_role(actor, ROLE_KHOA)
        self._owned_job(actor, job_id)
        changed = self.db.execute(
            "UPDATE question_classification_jobs SET status='PAUSED',updated_at=? WHERE id=? AND status IN ('PENDING','RUNNING')",
            (self._now(), job_id),
        )
        if not changed:
            raise ProtocolError(ERR.INVALID_STATE, "Job không ở trạng thái có thể tạm dừng")
        return {"job_id": job_id, "status": "PAUSED"}

    def cancel_job(self, actor: SessionInfo, job_id: int) -> dict[str, Any]:
        self._require_role(actor, ROLE_KHOA)
        job = self._owned_job(actor, job_id)
        if job["status"] in ("COMPLETED", "CANCELLED"):
            raise ProtocolError(ERR.INVALID_STATE, "Job đã kết thúc, không thể hủy")
        now = self._now()
        with self.db.transaction() as conn:
            conn.execute("UPDATE question_classification_jobs SET status='CANCELLED',updated_at=? WHERE id=?", (now, job_id))
            conn.execute("UPDATE question_classification_job_items SET status='CANCELLED',updated_at=? WHERE job_id=? AND status IN ('PENDING','RUNNING')", (now, job_id))
        return {"job_id": job_id, "status": "CANCELLED"}

    def retry_failed(self, actor: SessionInfo, job_id: int) -> dict[str, Any]:
        self._require_role(actor, ROLE_KHOA)
        job = self._owned_job(actor, job_id)
        if job["status"] in ("CANCELLED", "COMPLETED"):
            raise ProtocolError(ERR.INVALID_STATE, f"Không thể thử lại job ở trạng thái {job['status']}")
        changed = self.db.execute(
            "UPDATE question_classification_job_items SET status='PENDING',attempts=0,last_error='',updated_at=? WHERE job_id=? AND status='FAILED'",
            (self._now(), job_id),
        )
        if not changed:
            raise ProtocolError(ERR.INVALID_STATE, "Job không có câu lỗi để thử lại")
        self.db.execute("UPDATE question_classification_jobs SET status='PENDING',updated_at=? WHERE id=?", (self._now(), job_id))
        return self.start_job(actor, job_id)

    def list_suggestions(self, actor: SessionInfo, question_id: int | None = None) -> dict[str, Any]:
        data = {"subject_id": 0}
        result = self.review_list(actor, data)
        if question_id is not None:
            result["items"] = [item for item in result["items"] if item["question_id"] == question_id]
        return result

    def review_suggestion(self, actor: SessionInfo, suggestion_id: int, confirmed_difficulty: str | None = None) -> dict[str, Any]:
        suggestion = self.db.query_one("SELECT * FROM question_classification_suggestions WHERE id=?", (suggestion_id,))
        if not suggestion:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề xuất AI")
        return self.review(actor, {
            "suggestion_id": suggestion_id,
            "question_id": suggestion["question_id"],
            "confirmed_difficulty": confirmed_difficulty or suggestion["suggested_difficulty"],
            "question_fingerprint": suggestion["content_fingerprint"],
        })

    def bulk_confirm(self, actor: SessionInfo, suggestion_ids: list[int] | None) -> dict[str, Any]:
        self._require_role(actor, ROLE_GIANG_VIEN)
        if (
            not isinstance(suggestion_ids, list)
            or not 1 <= len(suggestion_ids) <= 1000
            or any(not isinstance(value, int) or value <= 0 for value in suggestion_ids)
            or len(set(suggestion_ids)) != len(suggestion_ids)
        ):
            raise ProtocolError(ERR.INVALID_PARAM, "Chọn từ 1 đến 1000 đề xuất khác nhau để xác nhận")
        prepared = []
        for suggestion_id in suggestion_ids:
            suggestion = self.db.query_one(
                "SELECT * FROM question_classification_suggestions WHERE id=?",
                (suggestion_id,),
            )
            if not suggestion:
                raise ProtocolError(ERR.INVALID_PARAM, f"Không tìm thấy gợi ý #{suggestion_id}")
            question = self._get_question(suggestion["question_id"])
            if question.get("lecturer_id") != actor.user_id:
                raise ProtocolError(ERR.FORBIDDEN, "Một câu hỏi ngoài phạm vi phụ trách")
            actual = question_fingerprint(question)
            if actual != suggestion["content_fingerprint"]:
                raise ProtocolError(ERR.INVALID_STATE, "Có câu hỏi đã thay đổi; hãy phân tích lại")
            difficulty = suggestion["suggested_difficulty"]
            action = "MARK_UNKNOWN" if difficulty == "unknown" else "CONFIRM_AI"
            source = "AI_CONFIRMED" if action == "CONFIRM_AI" else "LECTURER"
            prepared.append(
                (
                    suggestion["question_id"],
                    actual,
                    difficulty,
                    action,
                    source,
                    suggestion_id,
                )
            )

        now = self._now()
        with self.db.transaction() as conn:
            for question_id, fingerprint, difficulty, action, source, suggestion_id in prepared:
                previous = conn.execute(
                    "SELECT confirmed_difficulty FROM question_classifications WHERE question_id=?",
                    (question_id,),
                ).fetchone()
                conn.execute(
                    """INSERT INTO question_classifications
                       (question_id,content_fingerprint,confirmed_difficulty,classification_source,
                        reviewing_lecturer,confirmed_at,suggestion_id)
                       VALUES (?,?,?,?,?,?,?)
                       ON CONFLICT(question_id) DO UPDATE SET
                         content_fingerprint=excluded.content_fingerprint,
                         confirmed_difficulty=excluded.confirmed_difficulty,
                         classification_source=excluded.classification_source,
                         reviewing_lecturer=excluded.reviewing_lecturer,
                         confirmed_at=excluded.confirmed_at,
                         suggestion_id=excluded.suggestion_id""",
                    (question_id, fingerprint, difficulty, source, actor.user_id, now, suggestion_id),
                )
                conn.execute(
                    """INSERT INTO question_classification_review_events
                       (question_id,content_fingerprint,suggestion_id,reviewing_lecturer,action,
                        previous_difficulty,confirmed_difficulty,review_note,reviewed_at)
                       VALUES (?,?,?,?,?,?,?,?,?)""",
                    (
                        question_id,
                        fingerprint,
                        suggestion_id,
                        actor.user_id,
                        action,
                        previous["confirmed_difficulty"] if previous else None,
                        difficulty,
                        "",
                        now,
                    ),
                )
        return {"confirmed_count": len(prepared), "question_ids": [item[0] for item in prepared]}

    def set_manual_classification(self, actor: SessionInfo, question_id: int, difficulty: str) -> dict[str, Any]:
        return self.review(actor, {"question_id": question_id, "confirmed_difficulty": difficulty})

    def history(self, actor: SessionInfo, question_id: int) -> dict[str, Any]:
        self._require_role(actor, ROLE_GIANG_VIEN)
        question = self._get_question(question_id)
        if question.get("lecturer_id") != actor.user_id:
            raise ProtocolError(ERR.FORBIDDEN, "Giảng viên chỉ được xem lịch sử câu hỏi thuộc phạm vi phụ trách")
        suggestions = self.db.query_all("SELECT id AS event_id,'AI' AS event_type,suggested_difficulty AS difficulty,confidence_score,explanation AS detail,created_at AS happened_at FROM question_classification_suggestions WHERE question_id=? ORDER BY created_at", (question_id,))
        reviews = self.db.query_all("SELECT id AS event_id,'REVIEW' AS event_type,confirmed_difficulty AS difficulty,review_note AS detail,reviewed_at AS happened_at,reviewing_lecturer AS actor_id,action,previous_difficulty FROM question_classification_review_events WHERE question_id=? ORDER BY reviewed_at", (question_id,))
        return {"question_id": question_id, "events": sorted(suggestions + reviews, key=lambda item: item["happened_at"])}

    def _owned_job(self, actor: SessionInfo, job_id: int) -> dict[str, Any]:
        job = self.db.query_one("SELECT * FROM question_classification_jobs WHERE id=?", (job_id,))
        if not job:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy job phân loại")
        if job["created_by"] != actor.user_id:
            raise ProtocolError(ERR.FORBIDDEN, "Job thuộc tài khoản Khoa khác")
        return job

    def _get_question(self, question_id: int) -> dict[str, Any]:
        row = self.db.query_one(
            """SELECT q.id,q.subject_id,q.created_by,q.topic,q.content,q.explanation,
                      s.lecturer_id,s.code AS subject_code,s.name AS subject_name,
                      (SELECT json_group_array(json_object('order',o.option_order,'content',o.content,'is_correct',o.is_correct))
                       FROM question_options o WHERE o.question_id=q.id ORDER BY o.option_order) AS options_json
               FROM question_bank q JOIN subjects s ON s.id=q.subject_id
               WHERE q.id=? AND q.is_active=1""", (question_id,),
        )
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy câu hỏi đang hoạt động")
        return self._decode_question(row)

    @staticmethod
    def _decode_question(row: dict[str, Any]) -> dict[str, Any]:
        options = json.loads(row.get("options_json") or "[]")
        correct = [item["order"] for item in options if item.get("is_correct")]
        return {
            "id": row["id"], "subject_id": row.get("subject_id"), "topic": row.get("topic") or "",
            "content": row.get("content") or "", "explanation": row.get("explanation") or "",
            "created_by": row.get("created_by"), "lecturer_id": row.get("lecturer_id"),
            "course": {
                "code": row.get("subject_code") or "",
                "name": row.get("subject_name") or "",
            },
            "options": options, "answer_key": correct[0] if len(correct) == 1 else None,
        }

    def _job_counts(self, job_id: int) -> dict[str, int]:
        row = self.db.query_one(
            """SELECT COUNT(*) total,
                      SUM(status='PENDING') pending,SUM(status='RUNNING') running,
                      SUM(status='SUCCEEDED') succeeded,SUM(status='FAILED') failed
               FROM question_classification_job_items WHERE job_id=?""", (job_id,),
        ) or {}
        return {key: int(row.get(key) or 0) for key in ("total", "pending", "running", "succeeded", "failed")}

    @staticmethod
    def _int(data: dict[str, Any], key: str) -> int:
        try:
            return int(data.get(key, 0))
        except (TypeError, ValueError) as exc:
            raise ProtocolError(ERR.INVALID_PARAM, f"{key} không hợp lệ") from exc

    @staticmethod
    def _require_role(actor: SessionInfo, role: str) -> None:
        if actor.role != role:
            raise ProtocolError(ERR.FORBIDDEN, "Không đủ quyền thực hiện thao tác")
