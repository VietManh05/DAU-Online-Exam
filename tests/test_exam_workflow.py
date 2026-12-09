from pathlib import Path
import json
import sqlite3
from types import SimpleNamespace

from openpyxl import Workbook

from common.protocol import ERR, ProtocolError
import pytest

from server.db_manager import CURRENT_SCHEMA_VERSION, DatabaseManager
from server.seed import seed_database
from server.services.exam_workflow_service import ExamWorkflowService
from server.services.scheduling_security_service import SchedulingSecurityService
from server.services.user_service import UserService
from server.session_middleware import SessionInfo, SessionManager



def _session(db: DatabaseManager, username: str) -> SessionInfo:
    row = db.query_one(
        "SELECT u.id,u.username,u.full_name,r.code role_code,u.is_head_of_dept FROM users u JOIN roles r ON r.id=u.role_id WHERE u.username=?",
        (username,),
    )
    return SessionInfo("token", row["id"], row["username"], row["full_name"], row["role_code"], bool(row["is_head_of_dept"]), "test", "127.0.0.1", 999999)


def test_exam_request_workflow_generates_four_papers_without_reuse(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "workflow.db")
    seed_database(db)
    users = UserService(db, SessionManager())
    svc = ExamWorkflowService(db, users)
    scheduling = SchedulingSecurityService(db, users)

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
        "expected_question_count": 25,
        "expected_paper_count": 4,
        "duration_minutes": 30,
        "exam_type": "TRAC_NGHIEM",
        "suggested_exam_date": "2026-06-15",
        "suggested_start_time": "08:00",
        "notes": "Thi cuối kỳ",
    }, "127.0.0.1")
    assert created["status"] == "CHO_PDT_DUYET"
    with pytest.raises(ProtocolError) as premature_khoa_reject:
        svc.reject(khoa, {"request_id": created["id"], "reason": "Not yet"}, "127.0.0.1")
    assert premature_khoa_reject.value.code == ERR.FORBIDDEN
    with pytest.raises(ProtocolError) as hidden_pdt_request:
        svc.list_pending(khoa, {"status": "CHO_PDT_DUYET"})
    assert hidden_pdt_request.value.code == ERR.FORBIDDEN
    mine = svc.list_my_requests(gv)
    assert len(mine["items"]) == 1
    assert mine["items"][0]["academic_year"] == "2025-2026"

    bank_path = tmp_path / "workflow-bank.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["STT", "Nội dung", "A", "B", "C", "D", "Đáp án đúng", "Mức độ"])
    for i in range(1, 101):
        diff = "Dễ" if i <= 52 else ("TB" if i <= 80 else "Khó")
        ws.append([i, f"Câu yêu cầu {i}", "A", "B", "C", "D", "A", diff])
    wb.save(bank_path)
    imported = svc.import_bank(gv, bank_path, "127.0.0.1", subject["id"], created["id"])
    assert imported["imported"] == 100
    for question in db.query_all(
        """SELECT q.id, q.difficulty FROM question_bank q
           JOIN exam_request_bank_questions rbq ON rbq.question_id=q.id
           WHERE rbq.request_id=?""",
        (created["id"],),
    ):
        svc.classification_service.set_manual_classification(
            gv, question["id"], question["difficulty"]
        )

    pdt_result = svc.approve(dao, {"request_id": created["id"]}, "127.0.0.1")
    assert pdt_result["status"] == "DA_DUYET"
    assert db.query_one(
        "SELECT COUNT(*) AS count FROM notifications WHERE user_id=? AND action='APPROVE_EXAM_REQUEST'",
        (khoa.user_id,),
    )["count"] == 1

    with pytest.raises(ProtocolError) as redundant_khoa_approval:
        svc.approve(khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert redundant_khoa_approval.value.code == ERR.FORBIDDEN
    assert db.query_one("SELECT status FROM exam_requests WHERE id = ?", (created["id"],))["status"] == "DA_DUYET"

    generated = svc.generate_papers(khoa, {"request_id": created["id"], "so_cau": 25, "so_de": 4}, "127.0.0.1")
    assert generated["status"] == "DA_TAO_DE"
    assert len(generated["papers"]) == 4
    generated_ids = db.query_all(
        """SELECT pq.question_id FROM exam_paper_questions pq
           JOIN exam_papers p ON p.id=pq.paper_id WHERE p.request_id=?""",
        (created["id"],),
    )
    assert len(generated_ids) == len({row["question_id"] for row in generated_ids}) == 100
    assert {paper["version_no"] for paper in generated["papers"]} == {1}
    generation_batch = db.query_one(
        """SELECT id, exam_count, questions_per_exam, generated_by, status
           FROM exam_generation_batches WHERE request_id=? AND version_no=1""",
        (created["id"],),
    )
    assert generation_batch == {
        "id": generation_batch["id"],
        "exam_count": 4,
        "questions_per_exam": 25,
        "generated_by": khoa.user_id,
        "status": "GENERATED",
    }
    batch_questions = db.query_all(
        """SELECT question_id FROM exam_generation_batch_questions
           WHERE batch_id=?""",
        (generation_batch["id"],),
    )
    assert len(batch_questions) == len({item["question_id"] for item in batch_questions}) == 100
    assert db.query_one(
        """SELECT COUNT(*) AS count FROM exam_papers
           WHERE request_id=? AND version_no=1 AND generation_batch_id=?""",
        (created["id"], generation_batch["id"]),
    )["count"] == 4

    unrelated_exam_id = db.execute(
        """INSERT INTO exams
        (subject_id, title, total_questions, duration_minutes, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, 'LOCKED', ?, ?)""",
        (subject["id"], "Unrelated locked exam", 25, 45, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
    )
    with pytest.raises(ProtocolError) as pre_handover:
        scheduling.create_plan(
            _session(db, "khaothi01"),
            {"name": "Premature plan", "subject_id": subject["id"], "request_id": created["id"], "exam_id": unrelated_exam_id},
            "127.0.0.1",
        )
    assert pre_handover.value.code == ERR.INVALID_STATE
    assert db.query_one("SELECT COUNT(*) AS c FROM exam_plans WHERE request_id=?", (created["id"],))["c"] == 0

    svc.submit_papers_for_approval(khoa, {"request_id": created["id"]}, "127.0.0.1")
    svc.return_papers(
        truong_khoa,
        {"request_id": created["id"], "reason": "Cần sửa câu hỏi"},
        "127.0.0.1",
    )
    db.execute(
        """CREATE TRIGGER fail_generation_batch_question
           BEFORE INSERT ON exam_generation_batch_questions
           BEGIN SELECT RAISE(ABORT, 'forced generation failure'); END"""
    )
    with pytest.raises(sqlite3.IntegrityError):
        svc.generate_papers(
            khoa,
            {"request_id": created["id"], "so_cau": 25, "so_de": 4},
            "127.0.0.1",
        )
    assert db.query_one(
        "SELECT COUNT(*) AS count FROM exam_generation_batches WHERE request_id=?",
        (created["id"],),
    )["count"] == 1
    assert db.query_one(
        "SELECT COUNT(*) AS count FROM exam_papers WHERE request_id=? AND version_no=2",
        (created["id"],),
    )["count"] == 0
    assert db.query_one(
        "SELECT status FROM exam_papers WHERE request_id=? AND version_no=1 LIMIT 1",
        (created["id"],),
    )["status"] == "RETURNED_TO_FACULTY"
    db.execute("DROP TRIGGER fail_generation_batch_question")
    regenerated = svc.generate_papers(khoa, {"request_id": created["id"], "so_cau": 25, "so_de": 4}, "127.0.0.1")
    assert len(regenerated["papers"]) == 4
    assert {paper["version_no"] for paper in regenerated["papers"]} == {2}
    old_version = db.query_all(
        "SELECT status, return_reason, version_no FROM exam_papers WHERE request_id=? AND version_no=1",
        (created["id"],),
    )
    assert len(old_version) == 4
    assert all(
        paper == {
            "status": "SUPERSEDED",
            "return_reason": "Cần sửa câu hỏi",
            "version_no": 1,
        }
        for paper in old_version
    )
    assert len(svc.list_papers(khoa, {"request_id": created["id"]})["items"]) == 4
    assert len(svc.list_papers(khoa, {"request_id": created["id"], "include_history": True})["items"]) == 8

    # Đề đã duyệt phải đọc bản chụp bất biến, không đọc nội dung câu hỏi sống.
    preview_paper_id = svc.list_papers(khoa, {"request_id": created["id"]})["items"][0]["id"]
    frozen_preview = svc.preview_paper(khoa, {"paper_id": preview_paper_id})
    snapshot_row = db.query_one(
        """SELECT question_content, options_snapshot, difficulty, correct_order
           FROM exam_paper_questions WHERE paper_id=? ORDER BY position LIMIT 1""",
        (preview_paper_id,),
    )
    assert snapshot_row["question_content"]
    assert snapshot_row["options_snapshot"] not in ("", "[]")
    assert snapshot_row["difficulty"] in ("de", "tb", "kho")
    frozen_question_id = db.query_one(
        "SELECT question_id FROM exam_paper_questions WHERE paper_id=? ORDER BY position LIMIT 1",
        (preview_paper_id,),
    )["question_id"]
    for trigger in (
        "trg_locked_question_content_update",
        "trg_locked_option_update",
    ):
        db.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    db.execute(
        "UPDATE question_bank SET content='NỘI DUNG BỊ SỬA SAU KHI DUYỆT' WHERE id=?",
        (frozen_question_id,),
    )
    db.execute(
        "UPDATE question_options SET content='PHƯƠNG ÁN BỊ SỬA SAU KHI DUYỆT' WHERE question_id=?",
        (frozen_question_id,),
    )
    assert svc.preview_paper(khoa, {"paper_id": preview_paper_id})["questions"] == frozen_preview["questions"]

    with pytest.raises(ProtocolError) as pending:
        svc.send_to_khaothi(khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert pending.value.code == ERR.INVALID_STATE

    submitted = svc.submit_papers_for_approval(khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert submitted["paper_count"] == 4
    assert db.query_one(
        "SELECT COUNT(*) AS count FROM notifications WHERE user_id=? AND action='PAPERS_PENDING_HEAD_APPROVAL'",
        (truong_khoa.user_id,),
    )["count"] == 2
    approved = svc.approve_papers(truong_khoa, {"request_id": created["id"], "comment": "Đạt yêu cầu"}, "127.0.0.1")
    assert approved["approved_papers"] == 4
    assert db.query_one(
        "SELECT COUNT(*) AS count FROM notifications WHERE user_id=? AND action='APPROVE_EXAM_PAPERS'",
        (khoa.user_id,),
    )["count"] == 1

    sent = svc.send_to_khaothi(khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert sent["status"] == "DA_TAO_DE"
    assert sent["handover_state"] == "PENDING"
    assert len(sent["exam_ids"]) == 1
    handed_over_code_content = db.query_one(
        """SELECT ecq.question_content AS content
           FROM exam_code_questions ecq
           JOIN exam_codes ec ON ec.id=ecq.exam_code_id
           JOIN exam_request_papers rp ON rp.exam_id=ec.exam_id AND rp.paper_id=?
           ORDER BY ecq.display_order LIMIT 1""",
        (preview_paper_id,),
    )["content"]
    assert handed_over_code_content == frozen_preview["questions"][0]["content"]
    assert db.query_one(
        "SELECT COUNT(*) AS count FROM notifications WHERE user_id=? AND action='EXAM_HANDOVER_PENDING'",
        (_session(db, "khaothi01").user_id,),
    )["count"] == 1
    assert db.query_one(
        "SELECT handover_state FROM exam_requests WHERE id=?",
        (created["id"],),
    )["handover_state"] == "PENDING"
    with pytest.raises(ProtocolError) as before_receipt:
        scheduling.create_plan(
            _session(db, "khaothi01"),
            {
                "name": "Before receipt",
                "subject_id": subject["id"],
                "request_id": created["id"],
                "exam_id": sent["exam_ids"][0],
            },
            "127.0.0.1",
        )
    assert before_receipt.value.code == ERR.INVALID_STATE
    assert db.query_one(
        "SELECT COUNT(*) AS count FROM exam_plans WHERE request_id=?",
        (created["id"],),
    )["count"] == 0
    assert db.query_one(
        "SELECT handover_state FROM exam_requests WHERE id=?",
        (created["id"],),
    )["handover_state"] == "PENDING"
    with pytest.raises(ProtocolError) as wrong_role_receipt:
        scheduling.accept_handover(truong_khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert wrong_role_receipt.value.code == ERR.FORBIDDEN
    pending_handover = scheduling.list_pending_handovers(_session(db, "khaothi01"))
    assert [item["request_id"] for item in pending_handover["items"]] == [created["id"]]
    assert pending_handover["items"][0]["paper_count"] == 4
    accepted = scheduling.accept_handover(
        _session(db, "khaothi01"), {"request_id": created["id"]}, "127.0.0.1"
    )
    assert accepted["handover_state"] == "RECEIVED"
    assert db.query_one(
        "SELECT COUNT(*) AS count FROM notifications WHERE user_id=? AND action='EXAM_HANDOVER_ACCEPTED'",
        (gv.user_id,),
    )["count"] == 1
    with pytest.raises(ProtocolError) as unrelated:
        scheduling.create_plan(
            _session(db, "khaothi01"),
            {
                "name": "Unrelated paper",
                "subject_id": subject["id"],
                "request_id": created["id"],
                "exam_id": unrelated_exam_id,
            },
            "127.0.0.1",
        )
    assert unrelated.value.code == ERR.INVALID_STATE
    schedulable = scheduling.list_schedulable_papers(_session(db, "khaothi01"))["items"]
    assert len(schedulable) == 1
    assert schedulable[0]["paper_count"] == 4
    assert schedulable[0]["exam_id"] == sent["exam_ids"][0]
    valid_plan = scheduling.create_plan(
        _session(db, "khaothi01"),
        {
            "name": "Approved linked paper",
            "subject_id": subject["id"],
            "request_id": created["id"],
            "exam_id": sent["exam_ids"][0],
        },
        "127.0.0.1",
    )
    plan_row = db.query_one("SELECT request_id, exam_id, duration_minutes FROM exam_plans WHERE id=?", (valid_plan["id"],))
    assert plan_row == {"request_id": created["id"], "exam_id": sent["exam_ids"][0], "duration_minutes": 30}
    assert db.query_all(
        "SELECT duration_minutes FROM exams WHERE id IN (%s)" % ",".join("?" for _ in sent["exam_ids"]),
        tuple(sent["exam_ids"]),
    ) == [{"duration_minutes": 30}]
    assert db.query_one(
        "SELECT handover_state FROM exam_requests WHERE id=?",
        (created["id"],),
    )["handover_state"] == "SCHEDULED"
    assert db.query_one(
        "SELECT status FROM exam_requests WHERE id=?",
        (created["id"],),
    )["status"] == "DA_XEP_LICH"
    with pytest.raises(ProtocolError) as duplicate_plan:
        scheduling.create_plan(
            _session(db, "khaothi01"),
            {
                "name": "Duplicate plan",
                "subject_id": subject["id"],
                "request_id": created["id"],
                "exam_id": sent["exam_ids"][0],
            },
            "127.0.0.1",
        )
    assert duplicate_plan.value.code == ERR.INVALID_STATE
    bridged = db.query_all(
        """SELECT e.id, e.total_questions, ec.code, COUNT(DISTINCT ecq.id) AS mapped_questions
        FROM exam_request_papers rp
        JOIN exam_papers p ON p.id = rp.paper_id
        JOIN exams e ON e.id = rp.exam_id
        JOIN exam_codes ec ON ec.exam_id = e.id
        JOIN exam_code_questions ecq ON ecq.exam_code_id = ec.id
        WHERE p.request_id = ? GROUP BY e.id, ec.id ORDER BY e.id""",
        (created["id"],),
    )
    assert len(bridged) == 4
    assert len({row["id"] for row in bridged}) == 1
    assert all(row["total_questions"] == 25 and row["mapped_questions"] == 25 for row in bridged)
    assert all(
        db.query_one("SELECT COUNT(*) AS c FROM exam_plans WHERE exam_id = ?", (row["id"],))["c"]
        == 1
        for row in bridged
    )
    db.close_all()


def test_head_approval_queue_and_actions_are_scoped_to_assigned_faculty(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "head-scope.db")
    seed_database(db)
    svc = ExamWorkflowService(db, UserService(db, SessionManager()))
    head = _session(db, "truongkhoa01")
    in_scope_lecturer = _session(db, "gv01")
    out_of_scope_lecturer = _session(db, "gv02")
    subject = db.query_one("SELECT id FROM subjects WHERE code='LTM'")
    db.execute("UPDATE lecturers SET faculty='Kinh tế' WHERE user_id=?", (out_of_scope_lecturer.user_id,))

    def create_waiting_request(lecturer: SessionInfo, title: str) -> tuple[int, int]:
        now = "2026-01-01T00:00:00Z"
        request_id = db.execute(
            """INSERT INTO exam_requests (title, subject_id, status, created_by, created_at, updated_at)
               VALUES (?, ?, 'DA_TAO_DE', ?, ?, ?)""",
            (title, subject["id"], lecturer.user_id, now, now),
        )
        paper_id = db.execute(
            """INSERT INTO exam_papers (request_id, paper_no, seed, title, status, created_at)
               VALUES (?, 1, 1, ?, 'PENDING_HEAD_APPROVAL', ?)""",
            (request_id, title, now),
        )
        return request_id, paper_id

    allowed_request_id, _ = create_waiting_request(in_scope_lecturer, "Đề CNTT")
    denied_request_id, denied_paper_id = create_waiting_request(out_of_scope_lecturer, "Đề ngoài Khoa")

    queue = svc.list_pending(head, {"status": "DA_TAO_DE"})["items"]
    assert [row["id"] for row in queue] == [allowed_request_id]
    with pytest.raises(ProtocolError) as denied_queue_status:
        svc.list_pending(head, {"status": "CHO_PDT_DUYET"})
    assert denied_queue_status.value.code == ERR.FORBIDDEN

    with pytest.raises(ProtocolError) as denied_papers:
        svc.list_papers(head, {"request_id": denied_request_id})
    assert denied_papers.value.code == ERR.FORBIDDEN
    with pytest.raises(ProtocolError) as denied_preview:
        svc.preview_paper(head, {"paper_id": denied_paper_id})
    assert denied_preview.value.code == ERR.FORBIDDEN
    with pytest.raises(ProtocolError) as denied_approval:
        svc.approve_papers(head, {"request_id": denied_request_id}, "127.0.0.1")
    assert denied_approval.value.code == ERR.FORBIDDEN
    with pytest.raises(ProtocolError) as denied_return:
        svc.return_papers(head, {"request_id": denied_request_id, "reason": "Ngoài phạm vi"}, "127.0.0.1")
    assert denied_return.value.code == ERR.FORBIDDEN

    db.close_all()


def test_existing_database_migrates_head_faculty_scope_without_losing_users(tmp_path: Path) -> None:
    db_path = tmp_path / "schema-v5.db"
    db = DatabaseManager(db_path)
    seed_database(db)
    user_count = db.query_one("SELECT COUNT(*) AS count FROM users")["count"]
    db.execute(
        """UPDATE users SET role_id=(SELECT id FROM roles WHERE code='ADMIN')
           WHERE username='truongkhoa01'"""
    )
    db.execute("DELETE FROM roles WHERE code='TRUONG_KHOA'")
    db.execute("UPDATE users SET is_head_of_dept=1 WHERE username='gv01'")
    db.execute("DROP TABLE head_faculty_scopes")
    db.execute("ALTER TABLE exam_requests DROP COLUMN handover_state")
    db.execute("ALTER TABLE handover_logs DROP COLUMN received_at")
    db.execute("PRAGMA user_version=2")
    db.close_all()

    migrated = DatabaseManager(db_path)
    migrated.init_schema()
    assert migrated.query_one("PRAGMA user_version")["user_version"] == CURRENT_SCHEMA_VERSION
    assert migrated.query_one(
        "SELECT COUNT(*) AS count FROM sqlite_master WHERE type='table' AND name='head_faculty_scopes'"
    )["count"] == 1
    assert "handover_state" in {
        row["name"] for row in migrated.query_all("PRAGMA table_info(exam_requests)")
    }
    assert "received_at" in {
        row["name"] for row in migrated.query_all("PRAGMA table_info(handover_logs)")
    }
    assert migrated.query_one("SELECT COUNT(*) AS count FROM users")["count"] == user_count
    assert migrated.query_one("SELECT COUNT(*) AS count FROM roles WHERE code='TRUONG_KHOA'")["count"] == 1
    assert migrated.query_one("SELECT COUNT(*) AS count FROM users WHERE is_head_of_dept != 0")["count"] == 0
    assert migrated.query_one(
        """SELECT r.code FROM users u JOIN roles r ON r.id=u.role_id
           WHERE u.username='truongkhoa01'"""
    )["code"] == "ADMIN"
    assert migrated.query_one("PRAGMA integrity_check")["integrity_check"] == "ok"
    migrated.close_all()


def test_admin_can_create_update_and_clear_head_faculty_scope(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "head-scope-admin.db")
    seed_database(db)
    users = UserService(db, SessionManager())
    admin = _session(db, "admin")

    with pytest.raises(ProtocolError) as missing_scope:
        users.create_user(
            admin,
            {"username": "head-empty", "full_name": "No Scope", "role": "TRUONG_KHOA"},
            "127.0.0.1",
        )
    assert missing_scope.value.code == ERR.INVALID_PARAM

    created = users.create_user(
        admin,
        {
            "username": "head-extra",
            "full_name": "Scoped Head",
            "role": "TRUONG_KHOA",
            "faculty_scope": "Công nghệ thông tin, Kinh tế, Công nghệ thông tin",
        },
        "127.0.0.1",
    )
    scoped_user = db.query_one("SELECT id FROM users WHERE id=?", (created["id"],))
    assert db.query_all(
        "SELECT faculty FROM head_faculty_scopes WHERE user_id=? ORDER BY faculty",
        (scoped_user["id"],),
    ) == [{"faculty": "Công nghệ thông tin"}, {"faculty": "Kinh tế"}]

    users.update_user(
        admin,
        {"user_id": created["id"], "faculty_scope": "Kinh tế"},
        "127.0.0.1",
    )
    assert db.query_all(
        "SELECT faculty FROM head_faculty_scopes WHERE user_id=?",
        (created["id"],),
    ) == [{"faculty": "Kinh tế"}]

    users.assign_role(admin, {"user_id": created["id"], "role": "KHOA"}, "127.0.0.1")
    assert db.query_one(
        "SELECT COUNT(*) AS count FROM head_faculty_scopes WHERE user_id=?",
        (created["id"],),
    )["count"] == 0
    db.close_all()


def test_pdt_cannot_approve_request_without_its_question_bank(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "empty-handover.db")
    seed_database(db)
    users = UserService(db, SessionManager())
    svc = ExamWorkflowService(db, users)
    gv = _session(db, "gv01")
    dao = _session(db, "daotao01")
    khoa = _session(db, "khoa01")
    subject = db.query_one("SELECT id FROM subjects WHERE code='LTM'")
    created = svc.create_request(
        gv,
        {
            "title": "Yêu cầu chưa có đề",
            "subject_id": subject["id"],
            "semester": "1",
            "academic_year": "2025-2026",
            "expected_student_count": 30,
        },
        "127.0.0.1",
    )
    with pytest.raises(ProtocolError) as missing_bank:
        svc.approve(dao, {"request_id": created["id"]}, "127.0.0.1")
    assert missing_bank.value.code == ERR.INVALID_STATE
    with pytest.raises(ProtocolError) as exc:
        svc.send_to_khaothi(khoa, {"request_id": created["id"]}, "127.0.0.1")
    assert exc.value.code == ERR.INVALID_STATE
    assert db.query_one(
        "SELECT status FROM exam_requests WHERE id=?",
        (created["id"],),
    )["status"] == "CHO_PDT_DUYET"
    db.close_all()


def test_return_and_resubmit_request(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "return.db")
    seed_database(db)
    users = UserService(db, SessionManager())
    svc = ExamWorkflowService(db, users)
    gv = _session(db, "gv01")
    dao = _session(db, "daotao01")
    subject = db.query_one("SELECT id FROM subjects WHERE code='LTM'")

    created = svc.create_request(
        gv,
        {
            "title": "Yêu cầu trả lại",
            "subject_id": subject["id"],
            "semester": "1",
            "academic_year": "2025-2026",
            "expected_student_count": 30,
        },
        "127.0.0.1",
    )
    returned = svc.return_request(dao, {"request_id": created["id"], "reason": "Thiếu thông tin lớp"}, "127.0.0.1")
    assert returned["status"] == "NHAP"

    mine = svc.list_my_requests(gv)
    assert mine["items"][0]["reject_reason"] == "Thiếu thông tin lớp"

    updated = svc.update_request(
        gv,
        {
            "request_id": created["id"],
            "title": "Yêu cầu đã bổ sung thông tin",
            "subject_id": subject["id"],
            "semester": "2",
            "academic_year": "2026-2027",
            "expected_student_count": 35,
            "expected_question_count": 25,
            "expected_paper_count": 4,
            "duration_minutes": 60,
            "exam_type": "TRAC_NGHIEM",
            "suggested_exam_date": "2026-12-20",
            "suggested_start_time": "09:00",
            "notes": "Đã bổ sung lớp",
        },
        "127.0.0.1",
    )
    assert updated["status"] == "NHAP"
    saved = db.query_one("SELECT * FROM exam_requests WHERE id=?", (created["id"],))
    assert saved["title"] == "Yêu cầu đã bổ sung thông tin"
    assert saved["semester"] == "2" and saved["academic_year"] == "2026-2027"
    assert saved["expected_student_count"] == 35 and saved["duration_minutes"] == 60
    assert saved["reject_reason"] == "Thiếu thông tin lớp"

    with pytest.raises(ProtocolError) as wrong_role:
        svc.update_request(dao, {"request_id": created["id"], "title": "Không được phép"}, "127.0.0.1")
    assert wrong_role.value.code == ERR.FORBIDDEN

    resubmitted = svc.resubmit_request(gv, {"request_id": created["id"]}, "127.0.0.1")
    assert resubmitted["status"] == "CHO_PDT_DUYET"
    assert db.query_one("SELECT reject_reason FROM exam_requests WHERE id=?", (created["id"],))["reject_reason"] == "Thiếu thông tin lớp"
    with pytest.raises(ProtocolError) as edit_after_submit:
        svc.update_request(gv, {"request_id": created["id"], "title": "Late change"}, "127.0.0.1")
    assert edit_after_submit.value.code == ERR.INVALID_STATE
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


def test_exam_request_rejects_missing_or_malformed_required_fields(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "request-fields.db")
    seed_database(db)
    svc = ExamWorkflowService(db, UserService(db, SessionManager()))
    lecturer = _session(db, "gv01")
    subject_id = db.query_one("SELECT id FROM subjects WHERE code='LTM'")["id"]
    valid = {
        "title": "Request fields",
        "subject_id": subject_id,
        "semester": "1",
        "academic_year": "2025-2026",
        "expected_student_count": 30,
    }
    invalid_overrides = (
        {"semester": ""},
        {"academic_year": ""},
        {"expected_student_count": 0},
        {"expected_question_count": "invalid"},
        {"academic_year": "2025-2027"},
        {"suggested_exam_date": "2026-06-15"},
        {"suggested_exam_date": "not-a-date", "suggested_start_time": "25:90"},
    )
    for override in invalid_overrides:
        with pytest.raises(ProtocolError) as invalid:
            svc.create_request(lecturer, {**valid, **override}, "127.0.0.1")
        assert invalid.value.code == ERR.INVALID_PARAM
    assert db.query_one("SELECT COUNT(*) AS count FROM exam_requests")["count"] == 0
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

    owned_request = svc.create_request(
        gv,
        {
            "title": "Yêu cầu riêng",
            "subject_id": selected["id"],
            "semester": "1",
            "academic_year": "2025-2026",
            "expected_student_count": 30,
            "expected_question_count": 25,
            "expected_paper_count": 4,
            "duration_minutes": 45,
        },
        "127.0.0.1",
    )
    with pytest.raises(ProtocolError) as foreign_request:
        svc.import_bank(_session(db, "gv02"), bank_path, "127.0.0.1", selected["id"], owned_request["id"])
    assert foreign_request.value.code == ERR.FORBIDDEN

    with pytest.raises(ProtocolError) as exc:
        svc.import_bank(gv, bank_path, "127.0.0.1", 999999)
    assert exc.value.code == ERR.INVALID_PARAM
    db.close_all()


def test_legacy_exam_papers_migration_preserves_child_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy-papers.db"
    db = DatabaseManager(db_path)
    seed_database(db)
    subject = db.query_one("SELECT id FROM subjects WHERE code='LTM'")
    lecturer = _session(db, "gv01")
    now = "2026-01-01T00:00:00Z"
    request_id = db.execute(
        """INSERT INTO exam_requests (title, subject_id, status, created_by, created_at, updated_at)
           VALUES (?, ?, 'DA_TAO_DE', ?, ?, ?)""",
        ("Legacy paper migration", subject["id"], lecturer.user_id, now, now),
    )
    paper_id = db.execute(
        """INSERT INTO exam_papers
           (request_id, paper_no, version_no, seed, title, status, return_reason, created_at)
           VALUES (?, 1, 1, 7, 'Legacy paper', 'RETURNED_TO_FACULTY', 'Sửa đáp án', ?)""",
        (request_id, now),
    )
    question = db.query_one("SELECT id FROM question_bank WHERE subject_id=? LIMIT 1", (subject["id"],))
    db.execute(
        """INSERT INTO exam_paper_questions (paper_id, question_id, position, option_order, points)
           VALUES (?, ?, 1, '[]', 10)""",
        (paper_id, question["id"]),
    )

    conn = db.get_connection()
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("DROP TABLE exam_papers")
    conn.execute(
        """CREATE TABLE exam_papers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id INTEGER NOT NULL REFERENCES exam_requests(id) ON DELETE CASCADE,
            paper_no INTEGER NOT NULL,
            seed INTEGER NOT NULL,
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'DA_TAO',
            approved_by INTEGER REFERENCES users(id),
            approved_at TEXT,
            return_reason TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(request_id, paper_no)
        )"""
    )
    conn.execute(
        """INSERT INTO exam_papers
           (id, request_id, paper_no, seed, title, status, return_reason, created_at)
           VALUES (?, ?, 1, 7, 'Legacy paper', 'RETURNED_TO_FACULTY', 'Sửa đáp án', ?)""",
        (paper_id, request_id, now),
    )
    conn.execute("PRAGMA user_version=8")
    conn.execute("PRAGMA foreign_keys=ON")
    db.close_all()

    migrated = DatabaseManager(db_path)
    migrated.init_schema()
    paper = migrated.query_one("SELECT * FROM exam_papers WHERE id=?", (paper_id,))
    child = migrated.query_one("SELECT paper_id FROM exam_paper_questions WHERE paper_id=?", (paper_id,))
    assert paper["version_no"] == 1
    assert paper["return_reason"] == "Sửa đáp án"
    assert child["paper_id"] == paper_id
    assert migrated.get_connection().execute("PRAGMA foreign_key_check").fetchall() == []
    assert migrated.get_connection().execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    migrated.close_all()


def test_schema_v15_rows_backfill_snapshot_columns(tmp_path: Path) -> None:
    db_path = tmp_path / "snapshot-migration.db"
    db = DatabaseManager(db_path)
    seed_database(db)
    subject = db.query_one("SELECT id FROM subjects WHERE code='LTM'")
    lecturer = _session(db, "gv01")
    now = "2026-01-01T00:00:00Z"
    request_id = db.execute(
        """INSERT INTO exam_requests (title, subject_id, status, created_by, created_at, updated_at)
           VALUES (?, ?, 'DA_TAO_DE', ?, ?, ?)""",
        ("Snapshot migration", subject["id"], lecturer.user_id, now, now),
    )
    paper_id = db.execute(
        """INSERT INTO exam_papers (request_id, paper_no, version_no, seed, title, status, created_at)
           VALUES (?, 1, 1, 11, 'Legacy snapshot paper', 'APPROVED', ?)""",
        (request_id, now),
    )
    question = db.query_one(
        """SELECT q.id, q.content, q.topic, q.difficulty FROM question_bank q
           WHERE q.subject_id=? AND (SELECT COUNT(*) FROM question_options o WHERE o.question_id=q.id)=4
           ORDER BY q.id LIMIT 1""",
        (subject["id"],),
    )
    assert question is not None
    db.execute(
        """INSERT INTO exam_paper_questions (paper_id, question_id, position, option_order, points)
           VALUES (?, ?, 1, '["A","B","C","D"]', 10)""",
        (paper_id, question["id"]),
    )
    code_question = db.query_one("SELECT id FROM exam_code_questions ORDER BY id LIMIT 1")
    assert code_question is not None

    # Mô phỏng DB v15: bỏ các cột snapshot/thay đổi mật khẩu rồi nâng cấp lại.
    for table, columns in {
        "exam_paper_questions": (
            "question_content",
            "question_topic",
            "difficulty",
            "options_snapshot",
            "correct_order",
        ),
        "exam_code_questions": ("question_content", "question_topic", "options_snapshot"),
        "users": ("must_change_password",),
    }.items():
        for column in columns:
            db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    db.execute("PRAGMA user_version=15")
    db.close_all()

    migrated = DatabaseManager(db_path)
    migrated.init_schema()
    assert migrated.query_one("PRAGMA user_version")["user_version"] == CURRENT_SCHEMA_VERSION

    paper_row = migrated.query_one(
        """SELECT question_content, question_topic, difficulty, options_snapshot, correct_order
           FROM exam_paper_questions WHERE paper_id=? AND question_id=?""",
        (paper_id, question["id"]),
    )
    assert paper_row["question_content"] == question["content"]
    assert paper_row["question_topic"] == question["topic"]
    assert paper_row["difficulty"] == question["difficulty"]
    paper_options = json.loads(paper_row["options_snapshot"])
    assert len(paper_options) == 4
    assert {option["order"] for option in paper_options} == {"A", "B", "C", "D"}
    assert any(option["is_correct"] for option in paper_options)
    assert 1 <= paper_row["correct_order"] <= 4

    code_row = migrated.query_one(
        "SELECT question_content, question_topic, options_snapshot FROM exam_code_questions WHERE id=?",
        (code_question["id"],),
    )
    assert code_row["question_content"]
    assert code_row["question_topic"] is not None
    code_options = json.loads(code_row["options_snapshot"])
    assert len(code_options) == 4
    assert all(option["option_id"] and option["content"] for option in code_options)

    user_columns = {
        row[1] for row in migrated.get_connection().execute("PRAGMA table_info(users)").fetchall()
    }
    assert "must_change_password" in user_columns
    assert migrated.get_connection().execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    migrated.close_all()


def test_legacy_paper_mapping_migration_allows_one_exam_for_many_papers(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy-paper-map.db"
    db = DatabaseManager(db_path)
    seed_database(db)
    subject = db.query_one("SELECT id FROM subjects WHERE code='LTM'")
    lecturer = _session(db, "gv01")
    now = "2026-01-01T00:00:00Z"
    request_id = db.execute(
        """INSERT INTO exam_requests (title, subject_id, status, created_by, created_at, updated_at)
           VALUES (?, ?, 'DA_TAO_DE', ?, ?, ?)""",
        ("Mapping migration", subject["id"], lecturer.user_id, now, now),
    )
    exam_id = db.execute(
        """INSERT INTO exams
           (subject_id, title, total_questions, duration_minutes, status, created_at, updated_at)
           VALUES (?, 'Shared exam', 30, 45, 'LOCKED', ?, ?)""",
        (subject["id"], now, now),
    )
    paper_ids = [
        db.execute(
            """INSERT INTO exam_papers (request_id, paper_no, version_no, seed, title, status, created_at)
               VALUES (?, ?, 1, ?, ?, 'APPROVED', ?)""",
            (request_id, paper_no, paper_no, f"Variant {paper_no}", now),
        )
        for paper_no in (1, 2)
    ]

    conn = db.get_connection()
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute("DROP TABLE exam_request_papers")
    conn.execute(
        """CREATE TABLE exam_request_papers (
            paper_id INTEGER PRIMARY KEY REFERENCES exam_papers(id) ON DELETE CASCADE,
            exam_id INTEGER NOT NULL UNIQUE REFERENCES exams(id)
        )"""
    )
    conn.execute(
        "INSERT INTO exam_request_papers (paper_id, exam_id) VALUES (?, ?)",
        (paper_ids[0], exam_id),
    )
    conn.execute("PRAGMA user_version=9")
    conn.execute("PRAGMA foreign_keys=ON")
    db.close_all()

    migrated = DatabaseManager(db_path)
    migrated.init_schema()
    migrated.execute(
        "INSERT INTO exam_request_papers (paper_id, exam_id) VALUES (?, ?)",
        (paper_ids[1], exam_id),
    )
    assert migrated.query_one(
        "SELECT COUNT(*) AS count FROM exam_request_papers WHERE exam_id=?",
        (exam_id,),
    )["count"] == 2
    assert migrated.get_connection().execute("PRAGMA foreign_key_check").fetchall() == []
    migrated.close_all()


def test_generate_papers_rejects_max_overlap_outside_unit_interval() -> None:
    service = object.__new__(ExamWorkflowService)
    actor = SimpleNamespace(role="KHOA")

    with pytest.raises(ProtocolError) as exc:
        service.generate_papers(
            actor,
            {"request_id": 1, "so_cau": 25, "so_de": 2, "max_overlap": 1.5},
            "127.0.0.1",
        )

    assert exc.value.code == ERR.INVALID_PARAM
