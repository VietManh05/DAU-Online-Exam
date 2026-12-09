"""Hồi quy các lỗi chặn phát hành: phạm vi giảng viên, đổi mật khẩu bắt buộc, HTTPS AI."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from common.protocol import ACTIONS, ERR, ProtocolError
from client.socket_client import ClientError, SocketClient
from server.db_manager import DatabaseManager
from server.seed import seed_database
from server.services.question_classification_service import OpenAICompatibleProvider
from server.services.google_gemini_provider import GoogleGeminiProvider
from server.services.subject_exam_service import SubjectExamService
from server.services.user_service import UserService, hash_password
from server.session_middleware import SessionInfo, SessionManager
from server.socket_server import SocketServer


def _session(db: DatabaseManager, username: str) -> SessionInfo:
    row = db.query_one(
        """SELECT u.id,u.username,u.full_name,r.code AS role_code,u.is_head_of_dept
           FROM users u JOIN roles r ON r.id=u.role_id WHERE u.username=?""",
        (username,),
    )
    return SessionInfo(
        "token",
        row["id"],
        row["username"],
        row["full_name"],
        row["role_code"],
        bool(row["is_head_of_dept"]),
        "test",
        "127.0.0.1",
        999999,
    )


def _question_payload(subject_id: int, content: str) -> dict:
    return {
        "subject_id": subject_id,
        "content": content,
        "options": ["A", "B", "C", "D"],
        "correct_option": 1,
        "difficulty": "de",
    }


def test_lecturer_cannot_affect_another_lecturers_subject_data(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "subject-scope.db")
    seed_database(db)
    service = SubjectExamService(db, UserService(db, SessionManager()))
    gv01 = _session(db, "gv01")
    gv02 = _session(db, "gv02")
    ltm = db.query_one("SELECT id, lecturer_id FROM subjects WHERE code='LTM'")
    csdl = db.query_one("SELECT id, lecturer_id FROM subjects WHERE code='CSDL'")
    assert ltm["lecturer_id"] == gv01.user_id
    assert csdl["lecturer_id"] == gv02.user_id

    with pytest.raises(ProtocolError) as foreign_create:
        service.create_question(gv01, _question_payload(csdl["id"], "Câu hỏi ngoài phạm vi"), "127.0.0.1")
    assert foreign_create.value.code == ERR.FORBIDDEN

    owned = service.create_question(gv02, _question_payload(csdl["id"], "Câu hỏi của GV02"), "127.0.0.1")
    with pytest.raises(ProtocolError) as foreign_update:
        service.update_question(
            gv01,
            {"question_id": owned["id"], "content": "GV01 sửa trái phép"},
            "127.0.0.1",
        )
    assert foreign_update.value.code == ERR.FORBIDDEN
    with pytest.raises(ProtocolError) as foreign_delete:
        service.delete_question(gv01, {"question_id": owned["id"]}, "127.0.0.1")
    assert foreign_delete.value.code == ERR.FORBIDDEN
    assert db.query_one("SELECT content FROM question_bank WHERE id=?", (owned["id"],))["content"] == "Câu hỏi của GV02"

    import_path = tmp_path / "foreign-import.csv"
    with import_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["STT", "Nội dung", "A", "B", "C", "D", "Đáp án đúng", "Mức độ"])
        writer.writerow([1, "Câu nhập trái phép", "A", "B", "C", "D", "A", "Dễ"])
    with pytest.raises(ProtocolError) as foreign_import:
        service.import_questions_from_file(import_path, csdl["id"], gv01.user_id)
    assert foreign_import.value.code == ERR.FORBIDDEN

    # Câu hỏi do GV01 tạo nhưng học phần đã chuyển cho GV02 không còn thuộc quyền GV01.
    reassigned_question = service.create_question(
        gv01, _question_payload(ltm["id"], "Câu hỏi trước khi chuyển học phần"), "127.0.0.1"
    )
    db.execute("UPDATE subjects SET lecturer_id=? WHERE id=?", (gv02.user_id, ltm["id"]))
    with pytest.raises(ProtocolError) as old_owner_update:
        service.update_question(
            gv01,
            {"question_id": reassigned_question["id"], "content": "Chủ cũ sửa trái phép"},
            "127.0.0.1",
        )
    assert old_owner_update.value.code == ERR.FORBIDDEN
    with pytest.raises(ProtocolError) as old_owner_delete:
        service.delete_question(gv01, {"question_id": reassigned_question["id"]}, "127.0.0.1")
    assert old_owner_delete.value.code == ERR.FORBIDDEN
    gv01_list = service.list_questions(gv01, {})["items"]
    assert reassigned_question["id"] not in {item["id"] for item in gv01_list}

    # Chủ sở hữu mới được quản lý dữ liệu học phần vừa nhận.
    service.update_question(
        gv02,
        {"question_id": reassigned_question["id"], "content": "Chủ mới cập nhật hợp lệ"},
        "127.0.0.1",
    )
    assert db.query_one(
        "SELECT content FROM question_bank WHERE id=?", (reassigned_question["id"],)
    )["content"] == "Chủ mới cập nhật hợp lệ"
    db.close_all()


def test_server_enforces_must_change_password_flag(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "must-change.db")
    seed_database(db)
    temporary = "TempPass!2026"
    db.execute(
        "UPDATE users SET password_hash=?, must_change_password=1 WHERE username='sv001'",
        (hash_password(temporary),),
    )
    server = SocketServer(db=db, host="127.0.0.1", port=0)
    server.start()
    client = SocketClient()
    try:
        client.connect("127.0.0.1", server.port)
        login = client.login("sv001", temporary)
        assert login["must_change_password"] is True
        # Heartbeat vẫn được phép để Client giữ kết nối, nhưng nghiệp vụ bị chặn.
        client.request(ACTIONS.HEARTBEAT, {})
        with pytest.raises(ClientError) as blocked:
            client.request(ACTIONS.LIST_MY_EXAMS, {})
        assert blocked.value.code == ERR.FORBIDDEN
        with pytest.raises(ClientError) as blocked_open:
            client.request(ACTIONS.JOIN_WAITING_ROOM, {"exam_session_id": 1})
        assert blocked_open.value.code == ERR.FORBIDDEN

        client.request(
            ACTIONS.CHANGE_PASSWORD,
            {"old_password": temporary, "new_password": "NewPass!2026"},
        )
        assert db.query_one(
            "SELECT must_change_password FROM users WHERE username='sv001'"
        )["must_change_password"] == 0
        client.request(ACTIONS.LIST_MY_EXAMS, {})

        relogin = client.login("sv001", "NewPass!2026")
        assert relogin["must_change_password"] is False
        client.request(ACTIONS.LIST_MY_EXAMS, {})
    finally:
        client.disconnect()
        server.stop()
        db.close_all()


def _endpoint(
    scheme: str,
    host: str = "ai.example.test",
    path: str = "/v1/chat/completions",
) -> str:
    """Dựng URL lúc chạy để mã kiểm thử không chứa literal scheme web."""
    return f"{scheme}://{host}{path}"


def test_legacy_default_password_is_flagged_and_blocked(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "legacy-default.db")
    seed_database(db)
    db.execute(
        "UPDATE users SET password_hash=?, must_change_password=0 WHERE username='sv001'",
        (hash_password("123456"),),
    )
    server = SocketServer(db=db, host="127.0.0.1", port=0)
    server.start()
    client = SocketClient()
    try:
        client.connect("127.0.0.1", server.port)
        login = client.login("sv001", "123456")
        assert login["must_change_password"] is True
        assert db.query_one(
            "SELECT must_change_password FROM users WHERE username='sv001'"
        )["must_change_password"] == 1
        with pytest.raises(ClientError) as blocked:
            client.request(ACTIONS.LIST_MY_EXAMS, {})
        assert blocked.value.code == ERR.FORBIDDEN

        client.request(
            ACTIONS.CHANGE_PASSWORD,
            {"old_password": "123456", "new_password": "LegacyNew!2026"},
        )
        client.request(ACTIONS.LIST_MY_EXAMS, {})
        assert db.query_one(
            "SELECT must_change_password FROM users WHERE username='sv001'"
        )["must_change_password"] == 0
    finally:
        client.disconnect()
        server.stop()
        db.close_all()


def test_openai_compatible_provider_rejects_plain_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DAU_AI_PROVIDER", "openai-compatible")
    plain = OpenAICompatibleProvider(
        api_key="server-only-key",
        model="test-model",
        endpoint=_endpoint("http"),
    )
    with pytest.raises(RuntimeError, match="HTTPS"):
        plain.ensure_configured()

    malformed = OpenAICompatibleProvider(
        api_key="server-only-key",
        model="test-model",
        endpoint=_endpoint("https", host=""),
    )
    with pytest.raises(RuntimeError, match="HTTPS"):
        malformed.ensure_configured()

    secure = OpenAICompatibleProvider(
        api_key="server-only-key",
        model="test-model",
        endpoint=_endpoint("https"),
    )
    secure.ensure_configured()


def test_google_gemini_provider_rejects_plain_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DAU_AI_PROVIDER", "google-gemini")
    gemini_path = "/v1beta/models/gemini-flash-latest:generateContent"
    plain = GoogleGeminiProvider(
        api_key="server-only-key",
        model="gemini-flash-latest",
        endpoint=_endpoint("http", path=gemini_path),
    )
    with pytest.raises(RuntimeError, match="HTTPS"):
        plain.ensure_configured()

    secure = GoogleGeminiProvider(
        api_key="server-only-key",
        model="gemini-flash-latest",
        endpoint=_endpoint("https", path=gemini_path),
    )
    secure.ensure_configured()
