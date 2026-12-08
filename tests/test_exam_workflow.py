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
    truong_khoa = _session(db, "truongkhoa01")
    subject = db.query_one("SELECT id FROM subjects WHERE code='LTM'")

    created = svc.create_request(gv, {
        "title": "Thi LTM cuối kỳ",
        "subject_id": subject["id"],
        "semester": "2",
        "academic_year": "2025-2026",
        "expected_student_count": 50,
        "expected_question_count": 30,
        "expected_paper_count": 5,
        "duration_minutes": 45,
        "exam_type": "TRAC_NGHIEM",
        "suggested_exam_date": "2026-06-15",
        "suggested_start_time": "08:00",
        "notes": "Thi cuối kỳ",
    }, "127.0.0.1")
    assert created["status"] == "CHO_PDT_DUYET"
    mine = svc.list_my_requests(gv)
    assert len(mine["items"]) == 1
    assert mine["items"][0]["academic_year"] == "2025-2026"

    bank_path = tmp_path / "workflow-bank.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["STT", "Nội dung", "A", "B", "C", "D", "Đáp án đúng", "Mức độ"])
    for i in range(1, 31):
        diff = "Dễ" if i <= 15 else ("TB" if i <= 24 else "Khó")
        ws.append([i, f"Câu yêu cầu {i}", "A", "B", "C", "D", "A", diff])
    wb.save(bank_path)
    imported = svc.import_bank(gv, bank_path, "127.0.0.1", subject["id"], created["id"])
    assert imported["imported"] == 30

    pdt_result = svc.approve(dao, {"request_id": created["id"]}, "127.0.0.1")
    assert pdt_result["status"] == "DA_DUYET"

    khoa_result = svc.approve(khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert khoa_result["status"] == "DA_DUYET"
    assert db.query_one("SELECT status FROM exam_requests WHERE id = ?", (created["id"],))["status"] == "DA_DUYET"

    generated = svc.generate_papers(khoa, {"request_id": created["id"], "so_cau": 30, "so_de": 5}, "127.0.0.1")
    assert generated["status"] == "DA_TAO_DE"
    assert len(generated["papers"]) == 5

    regenerated = svc.generate_papers(khoa, {"request_id": created["id"], "so_cau": 30, "so_de": 5}, "127.0.0.1")
    assert len(regenerated["papers"]) == 5

    with pytest.raises(ProtocolError) as pending:
        svc.send_to_khaothi(khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert pending.value.code == ERR.INVALID_STATE

    submitted = svc.submit_papers_for_approval(khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert submitted["paper_count"] == 5
    approved = svc.approve_papers(truong_khoa, {"request_id": created["id"], "comment": "Đạt yêu cầu"}, "127.0.0.1")
    assert approved["approved_papers"] == 5

    sent = svc.send_to_khaothi(khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert sent["status"] == "DA_XEP_LICH"
    assert len(sent["exam_ids"]) == 5
    bridged = db.query_all(
        """SELECT e.id, e.total_questions, ec.code, COUNT(ecq.id) AS mapped_questions
        FROM exam_request_papers rp
        JOIN exam_papers p ON p.id = rp.paper_id
        JOIN exams e ON e.id = rp.exam_id
        JOIN exam_codes ec ON ec.exam_id = e.id
        JOIN exam_code_questions ecq ON ecq.exam_code_id = ec.id
        WHERE p.request_id = ? GROUP BY e.id, ec.id ORDER BY e.id""",
        (created["id"],),
    )
    assert len(bridged) == 5
    assert all(row["total_questions"] == 30 and row["mapped_questions"] == 30 for row in bridged)
    assert all(db.query_one("SELECT COUNT(*) AS c FROM exam_plans WHERE exam_id = ?", (row["id"],))["c"] == 0 for row in bridged)
    db.close_all()


def test_send_to_khaothi_rejects_request_without_generated_papers(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "empty-handover.db")
    seed_database(db)
    users = UserService(db, SessionManager())
    svc = ExamWorkflowService(db, users)
    gv = _session(db, "gv01")
    dao = _session(db, "daotao01")
    khoa = _session(db, "khoa01")
    subject = db.query_one("SELECT id FROM subjects WHERE code='LTM'")
    created = svc.create_request(gv, {"title": "Yêu cầu chưa có đề", "subject_id": subject["id"]}, "127.0.0.1")
    svc.approve(dao, {"request_id": created["id"]}, "127.0.0.1")
    svc.approve(khoa, {"request_id": created["id"]}, "127.0.0.1")

    with pytest.raises(ProtocolError) as exc:
        svc.send_to_khaothi(khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert exc.value.code == ERR.INVALID_STATE
    db.close_all()


def test_return_and_resubmit_request(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "return.db")
    seed_database(db)
    users = UserService(db, SessionManager())
    svc = ExamWorkflowService(db, users)
    gv = _session(db, "gv01")
    dao = _session(db, "daotao01")
    subject = db.query_one("SELECT id FROM subjects WHERE code='LTM'")

    created = svc.create_request(gv, {"title": "Yêu cầu trả lại", "subject_id": subject["id"]}, "127.0.0.1")
    returned = svc.return_request(dao, {"request_id": created["id"], "reason": "Thiếu thông tin lớp"}, "127.0.0.1")
    assert returned["status"] == "NHAP"

    mine = svc.list_my_requests(gv)
    assert mine["items"][0]["reject_reason"] == "Thiếu thông tin lớp"

    resubmitted = svc.resubmit_request(gv, {"request_id": created["id"]}, "127.0.0.1")
    assert resubmitted["status"] == "CHO_PDT_DUYET"
    db.close_all()


def test_notification_is_persistent_and_read_state_updates(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "notification.db")
    seed_database(db)
    users = UserService(db, SessionManager())
    gv = _session(db, "gv01")

    notification_id = users.create_notification(
        gv.user_id,
        "TEST_NOTIFICATION",
        "Thông báo kiểm thử",
        "Nội dung thông báo",
        "exam_request",
        "123",
    )
    listed = users.list_notifications(gv)
    assert len(listed["items"]) >= 1
    unread = next(item for item in listed["items"] if item["id"] == notification_id)
    assert unread["is_read"] == 0

    read = users.mark_notification_read(gv, {"notification_id": notification_id})
    assert read["is_read"] is True
    marked = db.query_one("SELECT is_read FROM notifications WHERE id=?", (notification_id,))
    assert marked["is_read"] == 1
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

    duplicate_import = svc.import_bank(gv, bank_path, "127.0.0.1", selected["id"])
    assert duplicate_import["imported"] == 0
    assert duplicate_import["skipped_duplicates"] == 30

    with pytest.raises(ProtocolError) as exc:
        svc.import_bank(gv, bank_path, "127.0.0.1", 999999)
    assert exc.value.code == ERR.INVALID_PARAM
    db.close_all()
