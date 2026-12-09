from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from common.protocol import ERR, ProtocolError
from server.db_manager import DatabaseManager
from server.seed import seed_database
from server.services.question_classification_service import (
    QuestionClassificationService,
    validate_suggestion,
)
from server.services.google_gemini_provider import GoogleGeminiProvider
from server.session_middleware import SessionInfo, SessionManager
from server.services.user_service import UserService


class FakeProvider:
    provider_name = "test-fake"
    model_name = "fixture-v1"

    def __init__(self):
        self.calls = 0

    def analyze(self, question):
        self.calls += 1
        assert question["answer_key"] == 1
        return {
            "difficulty": "MEDIUM",
            "confidence": 82,
            "knowledge_topics": ["Algorithms"],
            "cognitive_level": "APPLY",
            "reasoning_complexity": "MULTI_STEP",
            "answer_analysis": "The distractors are plausible.",
            "explanation": "Requires applying the concept in two steps.",
            "warnings": [],
            "model_version": self.model_name,
        }


def _session(db: DatabaseManager, username: str) -> SessionInfo:
    row = db.query_one(
        """SELECT u.id,u.username,u.full_name,r.code AS role_code,u.is_head_of_dept
           FROM users u JOIN roles r ON r.id=u.role_id WHERE u.username=?""",
        (username,),
    )
    return SessionInfo("token", row["id"], row["username"], row["full_name"], row["role_code"], bool(row["is_head_of_dept"]), "test", "127.0.0.1", 999999)


def _approved_request_with_question(db: DatabaseManager) -> tuple[int, int]:
    lecturer = db.query_one("SELECT id FROM users WHERE username='gv01'")
    subject = db.query_one("SELECT id FROM subjects WHERE code='LTM'")
    now = "2026-12-09T00:00:00Z"
    request_id = db.execute(
        """INSERT INTO exam_requests (title,subject_id,status,created_by,created_at,updated_at)
           VALUES ('Classification fixture',?,'DA_DUYET',?,?,?)""",
        (subject["id"], lecturer["id"], now, now),
    )
    question_id = db.execute(
        """INSERT INTO question_bank (subject_id,topic,difficulty,content,normalized_content,created_by,created_at,updated_at)
           VALUES (?,'Algorithms','de','What is the result of applying the algorithm?', 'what is the result of applying the algorithm?', ?,?,?)""",
        (subject["id"], lecturer["id"], now, now),
    )
    for order, content, correct in ((1, "Correct answer", 1), (2, "Distractor B", 0), (3, "Distractor C", 0), (4, "Distractor D", 0)):
        db.execute(
            "INSERT INTO question_options (question_id,option_order,content,is_correct) VALUES (?,?,?,?)",
            (question_id, order, content, correct),
        )
    db.execute("INSERT INTO exam_request_bank_questions (request_id,question_id) VALUES (?,?)", (request_id, question_id))
    return request_id, question_id


def test_ai_suggestion_requires_lecturer_review_and_preserves_history(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "classification.db")
    seed_database(db)
    request_id, question_id = _approved_request_with_question(db)
    provider = FakeProvider()
    service = QuestionClassificationService(db, provider)
    khoa = _session(db, "khoa01")
    lecturer = _session(db, "gv01")

    job = service.create_job(khoa, [question_id], 10, None)
    progress = service.resume_job(khoa, {"job_id": job["job_id"]})
    assert progress["status"] == "COMPLETED"
    assert progress["succeeded"] == 1
    assert provider.calls == 1
    assert db.query_one("SELECT COUNT(*) AS count FROM question_classifications WHERE question_id=?", (question_id,))["count"] == 0
    with pytest.raises(ProtocolError) as duplicate:
        service.create_job(khoa, [question_id], 10, None)
    assert duplicate.value.code == ERR.INVALID_STATE

    suggestion = service.list_suggestions(lecturer, question_id)["items"][0]
    result = service.review_suggestion(lecturer, suggestion["suggestion_id"], "kho")
    assert result["confirmed_difficulty"] == "kho"
    classification = db.query_one("SELECT confirmed_difficulty,classification_source FROM question_classifications WHERE question_id=?", (question_id,))
    assert classification == {"confirmed_difficulty": "kho", "classification_source": "LECTURER"}
    event = db.query_one("SELECT action,previous_difficulty,confirmed_difficulty,reviewing_lecturer FROM question_classification_review_events WHERE question_id=?", (question_id,))
    assert event["action"] == "OVERRIDE"
    assert event["previous_difficulty"] is None
    assert event["confirmed_difficulty"] == "kho"
    assert event["reviewing_lecturer"] == lecturer.user_id
    db.close_all()


def test_changed_question_cannot_be_confirmed_from_old_suggestion(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "classification-stale.db")
    seed_database(db)
    _, question_id = _approved_request_with_question(db)
    service = QuestionClassificationService(db, FakeProvider())
    khoa = _session(db, "khoa01")
    lecturer = _session(db, "gv01")
    job = service.create_job(khoa, [question_id], 10, None)
    service.resume_job(khoa, {"job_id": job["job_id"]})
    suggestion = service.list_suggestions(lecturer, question_id)["items"][0]
    db.execute("UPDATE question_bank SET content='Edited after analysis' WHERE id=?", (question_id,))

    with pytest.raises(ProtocolError) as exc:
        service.review_suggestion(lecturer, suggestion["suggestion_id"], "tb")
    assert exc.value.code == ERR.INVALID_STATE
    assert db.query_one("SELECT COUNT(*) AS count FROM question_classifications WHERE question_id=?", (question_id,))["count"] == 0
    db.close_all()


def test_ai_output_validation_rejects_invalid_confidence_and_difficulty() -> None:
    valid = {
        "difficulty": "EASY", "confidence": 95, "knowledge_topics": [], "cognitive_level": "REMEMBER",
        "reasoning_complexity": "SINGLE_STEP", "answer_analysis": "Clear key", "explanation": "Direct recall.", "warnings": [],
        "model_version": "fixture-v1",
    }
    assert validate_suggestion(valid)["difficulty"] == "de"
    for field, value in (("confidence", 101), ("difficulty", "IMPOSSIBLE")):
        invalid = {**valid, field: value}
        with pytest.raises(ValueError):
            validate_suggestion(invalid)


def test_gemini_provider_uses_generate_content_json_mode(monkeypatch) -> None:
    monkeypatch.setenv("DAU_AI_PROVIDER", "google-gemini")
    response_payload = {
        "candidates": [{
            "content": {
                "parts": [{
                    "text": json.dumps({
                        "suggested_difficulty": "MEDIUM",
                        "confidence_score": 82,
                        "explanation": "Requires applying the concept.",
                        "detected_ambiguities": [],
                        "missing_information": [],
                        "model_version": "gemini-flash-latest",
                        "knowledge_topics": ["Algorithms"],
                        "cognitive_level": "APPLY",
                        "reasoning_complexity": "MULTI_STEP",
                        "answer_analysis": "The answer key is consistent.",
                    }),
                }],
            },
        }],
    }
    captured = {}

    def fake_opener(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return io.BytesIO(json.dumps(response_payload).encode("utf-8"))

    provider = GoogleGeminiProvider(
        api_key="test-key-not-a-credential",
        model="gemini-flash-latest",
        opener=fake_opener,
    )
    result = provider.analyze({
        "content": "Question text",
        "topic": "Algorithms",
        "course": {"code": "CS101", "name": "Computer Science"},
        "options": [{"content": "Option A"}, {"content": "Option B"}],
        "answer_key": "A",
        "explanation": "Course explanation",
    })

    request = captured["request"]
    request_body = json.loads(request.data.decode("utf-8"))
    assert request.full_url.endswith("/models/gemini-flash-latest:generateContent")
    assert request.get_header("X-goog-api-key") == "test-key-not-a-credential"
    assert request_body["generationConfig"] == {
        "responseMimeType": "application/json",
        "temperature": 0,
    }
    assert validate_suggestion(result)["difficulty"] == "tb"


def test_create_job_requires_configured_provider_and_leaves_no_job(tmp_path: Path, monkeypatch) -> None:
    db = DatabaseManager(tmp_path / "classification-unconfigured.db")
    seed_database(db)
    _, question_id = _approved_request_with_question(db)
    for key in ("DAU_AI_PROVIDER", "DAU_AI_API_KEY", "DAU_AI_MODEL"):
        monkeypatch.delenv(key, raising=False)
    service = QuestionClassificationService(db)
    khoa = _session(db, "khoa01")

    with pytest.raises(ProtocolError) as exc:
        service.create_job(khoa, [question_id], 10, None)
    assert exc.value.code == ERR.INVALID_STATE
    assert db.query_one("SELECT COUNT(*) AS count FROM question_classification_jobs")["count"] == 0
    db.close_all()


def test_create_job_rejects_when_all_questions_already_reviewed(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "classification-reviewed.db")
    seed_database(db)
    _, question_id = _approved_request_with_question(db)
    service = QuestionClassificationService(db, FakeProvider())
    khoa = _session(db, "khoa01")
    lecturer = _session(db, "gv01")

    job = service.create_job(khoa, [question_id], 10, None)
    service.resume_job(khoa, {"job_id": job["job_id"]})
    suggestion = service.list_suggestions(lecturer, question_id)["items"][0]
    service.review_suggestion(lecturer, suggestion["suggestion_id"], "tb")

    with pytest.raises(ProtocolError) as exc:
        service.create_job(khoa, [question_id], 10, None)
    assert exc.value.code == ERR.INVALID_STATE
    assert db.query_one("SELECT COUNT(*) AS count FROM question_classification_jobs")["count"] == 1
    db.close_all()
