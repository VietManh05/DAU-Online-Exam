from pathlib import Path

from openpyxl import Workbook

from common.protocol import ERR, ProtocolError
import pytest

from server.db_manager import DatabaseManager
from server.seed import seed_database
from server.services.exam_workflow_service import ExamWorkflowService
from server.services.user_service import UserService
from server.session_middleware import SessionInfo, SessionManager


def _session(db: DatabaseManager, username: str) -> SessionInfo:
    row = db.query_one(
        "SELECT u.id,u.username,u.full_name,r.code role_code,u.is_head_of_dept FROM users u JOIN roles r ON r.id=u.role_id WHERE u.username=?",
        (username,),
    )
    return SessionInfo("token", row["id"], row["username"], row["full_name"], row["role_code"], bool(row["is_head_of_dept"]), "test", "127.0.0.1", 999999)


def test_exam_request_workflow_generates_five_papers(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "workflow.db")
    seed_database(db)
    users = UserService(db, SessionManager())
    svc = ExamWorkflowService(db, users)

    gv = _session(db, "gv01")
    dao = _session(db, "daotao01")
    khoa = _session(db, "khoa01")
    subject = db.query_one("SELECT id FROM subjects WHERE code='LTM'")

    created = svc.create_request(gv, {"title": "Thi LTM cuối kỳ", "subject_id": subject["id"]}, "127.0.0.1")
    assert created["status"] == "CHO_PDT_DUYET"

    pdt_result = svc.approve(dao, {"request_id": created["id"]}, "127.0.0.1")
    assert pdt_result["status"] == "DA_DUYET"

    khoa_result = svc.approve(khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert khoa_result["status"] == "DA_TAO_DE"

    generated = svc.generate_papers(khoa, {"request_id": created["id"], "so_cau": 30, "so_de": 5}, "127.0.0.1")
    assert generated["status"] == "DA_TAO_DE"
    assert len(generated["papers"]) == 5

    sent = svc.send_to_khaothi(khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert sent["status"] == "DA_XEP_LICH"
    db.close_all()


def test_import_bank_uses_selected_subject(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "subject-bank.db")
    seed_database(db)
    users = UserService(db, SessionManager())
    svc = ExamWorkflowService(db, users)
    gv = _session(db, "gv01")
    subjects = db.query_all("SELECT id, code FROM subjects ORDER BY id")
    assert len(subjects) >= 2

    bank_path = tmp_path / "selected-subject.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["STT", "Nội dung", "A", "B", "C", "D", "Đáp án đúng", "Mức độ"])
    for i in range(1, 31):
        ws.append([i, f"Câu hỏi học phần {i}", "A", "B", "C", "D", "A", "Dễ"])
    wb.save(bank_path)

    selected = subjects[1]
    before = db.query_one(
        "SELECT COUNT(*) AS c FROM question_bank WHERE subject_id = ?",
        (selected["id"],),
    )["c"]
    imported = svc.import_bank(gv, bank_path, "127.0.0.1", selected["id"])
    assert imported["imported"] == 30
    assert db.query_one(
        "SELECT COUNT(*) AS c FROM question_bank WHERE subject_id = ?",
        (selected["id"],),
    )["c"] == before + 30

    with pytest.raises(ProtocolError) as exc:
        svc.import_bank(gv, bank_path, "127.0.0.1", 999999)
    assert exc.value.code == ERR.INVALID_PARAM
    db.close_all()
