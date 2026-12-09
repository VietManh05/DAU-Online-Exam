"""Kiểm thử tích hợp Client-Server: làm đến đâu lưu đến đấy, mất mạng/khôi phục, nộp trùng & tự thu bài (Phase 10 & 13)."""

from __future__ import annotations

import csv
import json
import queue
import subprocess
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest

from common.constants import LATE_ENTRY_MINUTES, LATE_OPEN_MINUTES
from common.protocol import ACTIONS, ERR
from common.utils import now_utc, parse_iso
from server.db_manager import DatabaseManager
from server.services.exam_execution_service import ExamExecutionService
from server.services.user_service import UserService
from server.session_middleware import SessionInfo, SessionManager
from server.scheduler import ServerScheduler
from server.seed import seed_database
from server.socket_server import SocketServer
from client.local_queue import PendingAnswerQueue
from client.socket_client import ClientError, SocketClient
from tests.socket_test_support import login_test
from tools.seed_demo_data import DEMO_SESSION_NAME, build_demo_data


def test_demo_seed_schedules_session_in_utc_and_proctor_can_open(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "demo-seed.db")
    try:
        build_demo_data(db, "Dau@12345")
        demo_session = db.query_one(
            "SELECT id, plan_id FROM exam_sessions WHERE session_name = ?",
            (DEMO_SESSION_NAME,),
        )
        assert demo_session is not None

        # Simulate the old local-time-as-UTC schedule, then rerun the demo seed.
        stale_schedule = (now_utc() + timedelta(hours=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        db.execute(
            "UPDATE exam_plans SET scheduled_at = ? WHERE id = ?",
            (stale_schedule, demo_session["plan_id"]),
        )
        build_demo_data(db, "Dau@12345")

        demo_session = db.query_one(
            "SELECT id, plan_id FROM exam_sessions WHERE session_name = ?",
            (DEMO_SESSION_NAME,),
        )
        scheduled_at = parse_iso(
            db.query_one(
                "SELECT scheduled_at FROM exam_plans WHERE id = ?",
                (demo_session["plan_id"],),
            )["scheduled_at"]
        )
        assert now_utc() - timedelta(minutes=15) <= scheduled_at <= now_utc() + timedelta(minutes=15)

        proctor = db.query_one(
            """SELECT u.id, u.username, u.full_name, r.code AS role
               FROM users u JOIN roles r ON r.id = u.role_id
               WHERE u.username = 'gt01'"""
        )
        actor = SessionInfo(
            token="demo-proctor",
            user_id=proctor["id"],
            username=proctor["username"],
            full_name=proctor["full_name"],
            role=proctor["role"],
            is_head_of_dept=False,
            conn_id="demo-proctor",
            ip_addr="127.0.0.1",
            expires_at=now_utc().timestamp() + 3600,
        )
        service = ExamExecutionService(db, UserService(db, SessionManager()))
        opened = service.open_session(
            actor, {"exam_session_id": demo_session["id"]}, "127.0.0.1"
        )
        assert opened["status"] == "OPEN"
    finally:
        db.close_all()


def test_waiting_room_blocks_paper_before_proctor_open(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "waiting.db")
    seed_database(db)
    proctor_record = db.query_one("SELECT password_hash, role_id FROM users WHERE username='gt01'")
    now = now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
    db.execute(
        """INSERT INTO users
        (username, password_hash, full_name, email, role_id, is_head_of_dept, is_active, created_at, updated_at)
        VALUES ('gt02', ?, 'Unassigned Proctor', 'gt02-test@dau.edu.vn', ?, 0, 1, ?, ?)""",
        (proctor_record["password_hash"], proctor_record["role_id"], now, now),
    )
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()
    proctor = SocketClient()
    unassigned_proctor = SocketClient()
    student = SocketClient()
    try:
        unassigned_proctor.connect("127.0.0.1", srv.port)
        login_test(unassigned_proctor, "gt02", "123456")
        forged_list = unassigned_proctor.request(ACTIONS.SESSION_LIST, {"proctor_id": 1})
        assert forged_list["items"] == []
        with pytest.raises(ClientError) as unassigned_status:
            unassigned_proctor.request(ACTIONS.SESSION_STATUS, {"exam_session_id": 1})
        assert unassigned_status.value.code == ERR.FORBIDDEN
        with pytest.raises(ClientError) as unassigned:
            unassigned_proctor.request(ACTIONS.SESSION_OPEN, {"exam_session_id": 1})
        assert unassigned.value.code == ERR.FORBIDDEN

        proctor.connect("127.0.0.1", srv.port)
        login_test(proctor, "gt01")
        student.connect("127.0.0.1", srv.port)
        login_test(student, "sv001")

        waiting = student.request(ACTIONS.JOIN_WAITING_ROOM, {"exam_session_id": 1})
        assert waiting["status"] == "PENDING"
        assert waiting["can_start"] is False

        with pytest.raises(ClientError) as paper_error:
            student.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": 1})
        assert paper_error.value.code == ERR.INVALID_STATE

        for action in (ACTIONS.JOIN_EXAM, ACTIONS.START_EXAM):
            with pytest.raises(ClientError) as start_error:
                student.request(action, {"exam_session_id": 1})
            assert start_error.value.code == ERR.INVALID_STATE
        assert db.query_one("SELECT status FROM exam_sessions WHERE id=1")["status"] == "PENDING"
        assert db.query_one(
            "SELECT COUNT(*) AS count FROM submissions WHERE exam_session_id=1 AND student_id=?",
            (db.query_one("SELECT id FROM users WHERE username='sv001'")["id"],),
        )["count"] == 0

        proctor.request(ACTIONS.SESSION_OPEN, {"exam_session_id": 1})
        waiting_open = student.request(ACTIONS.JOIN_WAITING_ROOM, {"exam_session_id": 1})
        assert waiting_open["status"] == "OPEN"
        assert waiting_open["can_start"] is True
        started = student.request(ACTIONS.START_EXAM, {"exam_session_id": 1})
        assert started["submission_id"] > 0
    finally:
        proctor.disconnect()
        unassigned_proctor.disconnect()
        student.disconnect()
        srv.stop()
        db.close_all()


def test_delayed_proctor_open_uses_actual_open_time_for_late_entry(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "late-open.db")
    seed_database(db)
    grace_offset = LATE_ENTRY_MINUTES + 5
    assert grace_offset < LATE_OPEN_MINUTES
    scheduled_at = (now_utc() - timedelta(minutes=grace_offset)).strftime("%Y-%m-%dT%H:%M:%SZ")
    db.execute(
        "UPDATE exam_plans SET scheduled_at=? WHERE id=(SELECT plan_id FROM exam_sessions WHERE id=1)",
        (scheduled_at,),
    )
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()
    proctor = SocketClient()
    student = SocketClient()
    try:
        proctor.connect("127.0.0.1", srv.port)
        login_test(proctor, "gt01", "123456")
        proctor.request(ACTIONS.SESSION_OPEN, {"exam_session_id": 1})
        actual_open = parse_iso(db.query_one("SELECT opened_at FROM exam_sessions WHERE id=1")["opened_at"])
        assert actual_open > parse_iso(scheduled_at) + timedelta(minutes=LATE_ENTRY_MINUTES)

        student.connect("127.0.0.1", srv.port)
        login_test(student, "sv001", "123456")
        joined = student.request(ACTIONS.JOIN_EXAM, {"exam_session_id": 1})
        assert joined["resumed"] is False
    finally:
        proctor.disconnect()
        student.disconnect()
        srv.stop()
        db.close_all()


def test_head_approval_queue_is_available_over_tcp_and_scoped(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "head-queue.db")
    seed_database(db)
    head_id = db.query_one("SELECT id FROM users WHERE username='truongkhoa01'")["id"]
    gv01_id = db.query_one("SELECT id FROM users WHERE username='gv01'")["id"]
    gv02_id = db.query_one("SELECT id FROM users WHERE username='gv02'")["id"]
    subject_id = db.query_one("SELECT id FROM subjects WHERE code='LTM'")["id"]
    db.execute("UPDATE lecturers SET faculty='Kinh tế' WHERE user_id=?", (gv02_id,))

    def create_request(owner_id: int, title: str) -> tuple[int, int]:
        now = now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
        request_id = db.execute(
            """INSERT INTO exam_requests (title, subject_id, status, created_by, created_at, updated_at)
               VALUES (?, ?, 'DA_TAO_DE', ?, ?, ?)""",
            (title, subject_id, owner_id, now, now),
        )
        paper_id = db.execute(
            """INSERT INTO exam_papers (request_id, paper_no, seed, title, status, created_at)
               VALUES (?, 1, 1, ?, 'PENDING_HEAD_APPROVAL', ?)""",
            (request_id, title, now),
        )
        return request_id, paper_id

    allowed_request_id, allowed_paper_id = create_request(gv01_id, "Đề trong Khoa")
    denied_request_id, _ = create_request(gv02_id, "Đề ngoài Khoa")
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()
    head = SocketClient()
    try:
        head.connect("127.0.0.1", srv.port)
        login_test(head, "truongkhoa01", "123456")

        queue = head.request(ACTIONS.LIST_PENDING_EXAMS, {"status": "DA_TAO_DE"})
        assert [row["id"] for row in queue["items"]] == [allowed_request_id]
        papers = head.request(ACTIONS.LIST_PAPERS, {"request_id": allowed_request_id})
        assert [paper["id"] for paper in papers["items"]] == [allowed_paper_id]
        preview = head.request(ACTIONS.PREVIEW_PAPER, {"paper_id": allowed_paper_id})
        assert preview["paper"]["id"] == allowed_paper_id

        with pytest.raises(ClientError) as out_of_scope:
            head.request(ACTIONS.APPROVE_PAPERS, {"request_id": denied_request_id})
        assert out_of_scope.value.code == ERR.FORBIDDEN
        approved = head.request(ACTIONS.APPROVE_PAPERS, {"request_id": allowed_request_id})
        assert approved["approved_papers"] == 1
    finally:
        head.disconnect()
        srv.stop()
        db.close_all()


def test_khaothi_accepts_request_handover_over_tcp(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "handover-receipt.db")
    seed_database(db)
    owner_id = db.query_one("SELECT id FROM users WHERE username='khoa01'")["id"]
    recipient_id = db.query_one("SELECT id FROM users WHERE username='khaothi01'")["id"]
    subject_id = db.query_one("SELECT id FROM subjects WHERE code='LTM'")["id"]
    now = now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
    request_id = db.execute(
        """INSERT INTO exam_requests
           (title, subject_id, status, handover_state, created_by, created_at, updated_at)
           VALUES ('Bàn giao TCP', ?, 'DA_XEP_LICH', 'PENDING', ?, ?, ?)""",
        (subject_id, owner_id, now, now),
    )
    exam_id = db.execute(
        """INSERT INTO exams
           (subject_id, title, total_questions, duration_minutes, status, created_by, approved_by, created_at, updated_at)
           VALUES (?, 'Đề bàn giao', 1, 45, 'LOCKED', ?, ?, ?, ?)""",
        (subject_id, owner_id, owner_id, now, now),
    )
    paper_id = db.execute(
        """INSERT INTO exam_papers
           (request_id, paper_no, seed, title, status, approved_by, approved_at, created_at)
           VALUES (?, 1, 1, 'Đề bàn giao', 'APPROVED', ?, ?, ?)""",
        (request_id, owner_id, now, now),
    )
    db.execute(
        "INSERT INTO exam_request_papers (paper_id, exam_id) VALUES (?, ?)",
        (paper_id, exam_id),
    )
    db.execute(
        """INSERT INTO handover_logs (exam_id, from_user_id, to_user_id, note, handed_over_at)
           VALUES (?, ?, ?, 'Bàn giao TCP', ?)""",
        (exam_id, owner_id, recipient_id, now),
    )

    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()
    khaothi = SocketClient()
    try:
        khaothi.connect("127.0.0.1", srv.port)
        login_test(khaothi, "khaothi01", "123456")
        pending = khaothi.request(ACTIONS.HANDOVER_LIST, {})
        assert [item["request_id"] for item in pending["items"]] == [request_id]

        accepted = khaothi.request(ACTIONS.HANDOVER_ACCEPT, {"request_id": request_id})
        assert accepted["handover_state"] == "RECEIVED"
        assert db.query_one(
            "SELECT handover_state FROM exam_requests WHERE id=?",
            (request_id,),
        )["handover_state"] == "RECEIVED"
        assert db.query_one(
            "SELECT received_at FROM handover_logs WHERE exam_id=?",
            (exam_id,),
        )["received_at"]
        schedulable = khaothi.request(ACTIONS.SCHEDULABLE_PAPERS_LIST, {})
        assert [item["paper_id"] for item in schedulable["items"]] == [paper_id]
        plan = khaothi.request(
            ACTIONS.PLAN_CREATE,
            {
                "name": "TCP request-linked schedule",
                "subject_id": subject_id,
                "request_id": request_id,
                "exam_id": exam_id,
                "scheduled_at": now,
                "duration_minutes": 45,
                "expected_candidates": 1,
            },
        )
        assert plan["duration_minutes"] == 45
        assert db.query_one(
            "SELECT handover_state FROM exam_requests WHERE id=?",
            (request_id,),
        )["handover_state"] == "SCHEDULED"
        assert khaothi.request(ACTIONS.SCHEDULABLE_PAPERS_LIST, {})["items"] == []
        with pytest.raises(ClientError) as duplicate_plan:
            khaothi.request(
                ACTIONS.PLAN_CREATE,
                {
                    "name": "Duplicate TCP schedule",
                    "subject_id": subject_id,
                    "request_id": request_id,
                    "exam_id": exam_id,
                    "scheduled_at": now,
                    "duration_minutes": 45,
                    "expected_candidates": 1,
                },
            )
        assert duplicate_plan.value.code == ERR.INVALID_STATE

        with pytest.raises(ClientError) as duplicate:
            khaothi.request(ACTIONS.HANDOVER_ACCEPT, {"request_id": request_id})
        assert duplicate.value.code == ERR.INVALID_STATE
    finally:
        khaothi.disconnect()
        srv.stop()
        db.close_all()


def test_legacy_direct_exam_commands_are_denied_over_tcp(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "legacy-direct-denied.db")
    seed_database(db)
    before = db.query_one("SELECT COUNT(*) AS count FROM exams")["count"]
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()
    lecturer = SocketClient()
    try:
        lecturer.connect("127.0.0.1", srv.port)
        login_test(lecturer, "gv01", "123456")
        for action, payload in (
            (ACTIONS.EXAM_CREATE, {"subject_id": 1, "title": "Bypass", "total_questions": 10}),
            (ACTIONS.EXAM_UPDATE, {"exam_id": 1, "title": "Bypass"}),
            (ACTIONS.EXAM_SUBMIT_REVIEW, {"exam_id": 1}),
            (ACTIONS.HANDOVER_CONFIRM, {"exam_id": 1}),
        ):
            with pytest.raises(ClientError) as denied:
                lecturer.request(action, payload)
            assert denied.value.code == ERR.FORBIDDEN

        lecturer.logout()
        login_test(lecturer, "admin", "123456")
        for action, payload in (
            (ACTIONS.EXAM_CREATE, {"subject_id": 1, "title": "Admin bypass", "total_questions": 10}),
            (ACTIONS.EXAM_UPDATE, {"exam_id": 1, "title": "Admin bypass"}),
            (ACTIONS.EXAM_SUBMIT_REVIEW, {"exam_id": 1}),
            (ACTIONS.EXAM_APPROVE, {"exam_id": 1}),
            (ACTIONS.EXAM_REJECT, {"exam_id": 1}),
            (ACTIONS.HANDOVER_CONFIRM, {"exam_id": 1}),
        ):
            with pytest.raises(ClientError) as denied:
                lecturer.request(action, payload)
            assert denied.value.code == ERR.FORBIDDEN
        assert db.query_one("SELECT COUNT(*) AS count FROM exams")["count"] == before
    finally:
        lecturer.disconnect()
        srv.stop()
        db.close_all()


def test_legacy_direct_exam_and_plan_routes_are_retired_over_tcp(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "approved-plan.db")
    seed_database(db)
    before = db.query_one("SELECT COUNT(*) AS count FROM exam_plans")["count"]
    exams_before = db.query_one("SELECT COUNT(*) AS count FROM exams")["count"]
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()
    client = SocketClient()
    try:
        client.connect("127.0.0.1", srv.port)
        login_test(client, "khoa01", "123456")

        for action, payload in (
            (ACTIONS.GENERATE_SUBJECT_EXAMS, {"subject_id": 1}),
            (ACTIONS.SUBMIT_EXAM_TO_PDT, {"exam_id": 1}),
            (ACTIONS.IMPORT_THREE_LEVEL_BANK, {"subject_id": 1}),
            (ACTIONS.PLAN_CREATE, {"name": "Lịch không gắn yêu cầu", "subject_id": 1, "exam_id": 1}),
            (ACTIONS.GENERATE_CODES, {"exam_id": 1}),
        ):
            with pytest.raises(ClientError) as denied:
                client.request(action, payload)
            assert denied.value.code == ERR.FORBIDDEN

        client.logout()
        login_test(client, "daotao01", "123456")
        for action, payload in (
            (ACTIONS.APPROVE_SUBJECT_EXAM, {"exam_id": 1}),
            (ACTIONS.RETURN_SUBJECT_EXAM, {"exam_id": 1, "reason": "Không phù hợp"}),
        ):
            with pytest.raises(ClientError) as denied:
                client.request(action, payload)
            assert denied.value.code == ERR.FORBIDDEN

        client.logout()
        login_test(client, "khaothi01", "123456")
        with pytest.raises(ClientError) as unlinked_plan:
            client.request(
                ACTIONS.PLAN_CREATE,
                {"name": "Lịch không gắn yêu cầu", "subject_id": 1, "exam_id": 1},
            )
        assert unlinked_plan.value.code == ERR.INVALID_PARAM

        client.logout()
        login_test(client, "sv001", "123456")
        for action, payload in (
            (ACTIONS.PLAN_CREATE, {"name": "SV tạo lịch", "subject_id": 1}),
            (ACTIONS.GENERATE_SUBJECT_EXAMS, {"subject_id": 1}),
            (ACTIONS.SUBMIT_EXAM_TO_PDT, {"exam_id": 1}),
            (ACTIONS.QUESTION_IMPORT_FILE, {"subject_id": 1}),
            (ACTIONS.GENERATE_CODES, {"exam_id": 1}),
        ):
            with pytest.raises(ClientError) as denied:
                client.request(action, payload)
            assert denied.value.code == ERR.FORBIDDEN
        assert db.query_one("SELECT COUNT(*) AS count FROM exam_plans")["count"] == before
        assert db.query_one("SELECT COUNT(*) AS count FROM exams")["count"] == exams_before
    finally:
        client.disconnect()
        srv.stop()
        db.close_all()


def test_full_exam_request_to_published_result_over_tcp(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "full-exam-e2e.db")
    seed_database(db)
    subject_id = db.query_one("SELECT id FROM subjects WHERE code='LTM'")["id"]
    owner_id = db.query_one("SELECT id FROM users WHERE username='khoa01'")["id"]
    proctor_record = db.query_one("SELECT password_hash, role_id FROM users WHERE username='gt01'")
    created_at = now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
    db.execute(
        """INSERT INTO users
        (username, password_hash, full_name, email, role_id, is_head_of_dept, is_active, created_at, updated_at)
        VALUES ('gt02', ?, 'Giám thị E2E', 'gt02-e2e@dau.edu.vn', ?, 0, 1, ?, ?)""",
        (proctor_record["password_hash"], proctor_record["role_id"], created_at, created_at),
    )
    student_record = db.query_one("SELECT password_hash, role_id FROM users WHERE username='sv001'")
    student_id = db.execute(
        """INSERT INTO users
        (username, password_hash, full_name, email, role_id, is_head_of_dept, is_active, created_at, updated_at)
        VALUES ('sv999', ?, 'Sinh viên E2E', 'sv999-e2e@dau.edu.vn', ?, 0, 1, ?, ?)""",
        (student_record["password_hash"], student_record["role_id"], created_at, created_at),
    )
    db.execute(
        "INSERT INTO students (user_id, student_code, class_name, faculty) VALUES (?, '2199999', 'E2E', 'CNTT')",
        (student_id,),
    )
    bank_path = tmp_path / "e2e-bank.csv"
    with bank_path.open("w", encoding="utf-8-sig", newline="") as bank_file:
        writer = csv.writer(bank_file)
        writer.writerow(["STT", "Nội dung", "A", "B", "C", "D", "Đáp án đúng", "Mức độ"])
        for i in range(1, 51):
            difficulty = "Dễ" if i <= 26 else ("TB" if i <= 40 else "Khó")
            writer.writerow(
                [i, f"Câu E2E {i}", "Đúng", "Sai B", "Sai C", "Sai D", "A", difficulty]
            )

    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()
    staff = SocketClient()
    student = SocketClient()
    try:
        staff.connect("127.0.0.1", srv.port)
        login_test(staff, "gv01", "123456")
        request = staff.request(
            ACTIONS.CREATE_EXAM_REQUEST,
            {
                "subject_id": subject_id,
                "title": "Thi E2E toàn luồng",
                "semester": "2",
                "academic_year": "2025-2026",
                "expected_student_count": 1,
                "expected_question_count": 25,
                "expected_paper_count": 2,
                "duration_minutes": 45,
            },
        )
        imported = staff.upload_file(
            bank_path,
            purpose="UPLOAD_BANK",
            params={"subject_id": subject_id, "request_id": request["id"]},
        )
        assert imported["verified"] is True
        assert imported["imported"] == 50
        for question in db.query_all(
            """SELECT q.id, q.difficulty FROM question_bank q
               JOIN exam_request_bank_questions rbq ON rbq.question_id=q.id
               WHERE rbq.request_id=?""",
            (request["id"],),
        ):
            staff.request(
                ACTIONS.QUESTION_CLASSIFICATION_MANUAL_SET,
                {"question_id": question["id"], "confirmed_difficulty": question["difficulty"]},
            )
        staff.logout()

        login_test(staff, "daotao01", "123456")
        staff.request(ACTIONS.APPROVE_EXAM, {"request_id": request["id"]})
        staff.logout()

        login_test(staff, "khoa01", "123456")
        staff.request(
            ACTIONS.GENERATE_PAPERS,
            {"request_id": request["id"], "so_cau": 25, "so_de": 2},
        )
        staff.request(ACTIONS.SUBMIT_PAPERS_FOR_APPROVAL, {"request_id": request["id"]})
        staff.logout()

        login_test(staff, "truongkhoa01", "123456")
        staff.request(ACTIONS.APPROVE_PAPERS, {"request_id": request["id"], "comment": "Đạt yêu cầu"})
        staff.logout()

        login_test(staff, "khoa01", "123456")
        staff.request(ACTIONS.SEND_TO_KHAOTHI, {"request_id": request["id"]})
        staff.logout()

        login_test(staff, "khaothi01", "123456")
        staff.request(ACTIONS.HANDOVER_ACCEPT, {"request_id": request["id"]})
        paper = next(
            item
            for item in staff.request(ACTIONS.SCHEDULABLE_PAPERS_LIST, {})["items"]
            if item["request_id"] == request["id"]
        )
        variants = db.query_all(
            "SELECT code FROM exam_codes WHERE exam_id=? ORDER BY code",
            (paper["exam_id"],),
        )
        assert [variant["code"] for variant in variants] == ["P01", "P02"]
        plan = staff.request(
            ACTIONS.PLAN_CREATE,
            {
                "name": "Kế hoạch thi E2E",
                "subject_id": subject_id,
                "request_id": request["id"],
                "exam_id": paper["exam_id"],
                "scheduled_at": (now_utc() - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "duration_minutes": paper["duration_minutes"],
                "expected_candidates": 1,
            },
        )
        unrelated_exam_id = db.execute(
            """INSERT INTO exams
               (subject_id, title, total_questions, duration_minutes, status, created_by, approved_by, created_at, updated_at)
               VALUES (?, 'Đề khác cùng học phần', 30, 45, 'APPROVED', ?, ?, ?, ?)""",
            (subject_id, owner_id, owner_id, created_at, created_at),
        )
        with pytest.raises(ClientError) as changed_exam:
            staff.request(
                ACTIONS.ROOM_ASSIGN,
                {
                    "plan_id": plan["id"],
                    "room_name": "E2E-WRONG",
                    "session_name": "Ca thi sai đề",
                    "capacity": 10,
                    "exam_id": unrelated_exam_id,
                },
            )
        assert changed_exam.value.code == ERR.INVALID_STATE
        room = staff.request(
            ACTIONS.ROOM_ASSIGN,
            {"plan_id": plan["id"], "room_name": "E2E-01", "session_name": "Ca thi E2E", "capacity": 10},
        )
        session_id = room["session_id"]
        proctor_id = db.query_one("SELECT id FROM users WHERE username='gt02'")["id"]
        staff.request(
            ACTIONS.PROCTOR_ASSIGN,
            {"exam_session_id": session_id, "proctor_id": proctor_id},
        )
        staff.request(
            ACTIONS.CANDIDATE_IMPORT,
            {"exam_session_id": session_id, "usernames": ["sv999"]},
        )
        staff.request(ACTIONS.ASSIGN_EXAM_CODES, {"exam_session_id": session_id})
        staff.logout()

        login_test(staff, "gt02", "123456")
        staff.request(ACTIONS.SESSION_OPEN, {"exam_session_id": session_id})
        staff.logout()

        student.connect("127.0.0.1", srv.port)
        login_test(student, "sv999", "123456")
        joined = student.request(ACTIONS.JOIN_EXAM, {"exam_session_id": session_id})
        assert joined["resumed"] is False
        exam_paper = student.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": session_id})
        assert len(exam_paper["questions"]) == 25
        for seq, question in enumerate(exam_paper["questions"], start=1):
            student.request(
                ACTIONS.SAVE_ANSWER,
                {
                    "exam_session_id": session_id,
                    "question_id": question["question_id"],
                    "option_id": question["options"][0]["option_id"],
                    "seq": seq,
                },
            )
        student.request(ACTIONS.SUBMIT_EXAM, {"exam_session_id": session_id})
        assert db.query_one(
            "SELECT COUNT(*) AS count FROM results WHERE exam_session_id=?",
            (session_id,),
        )["count"] == 1
        with pytest.raises(ClientError) as pending_results:
            student.request(ACTIONS.GET_RESULT, {"exam_session_id": session_id})
        assert pending_results.value.code == ERR.FORBIDDEN
        student.disconnect()

        staff.connect("127.0.0.1", srv.port)
        login_test(staff, "khaothi01", "123456")
        staff.request(ACTIONS.APPROVE_RESULTS, {"exam_session_id": session_id})
        staff.request(ACTIONS.PUBLISH_RESULTS, {"exam_session_id": session_id, "publish": True})
        staff.logout()

        student.connect("127.0.0.1", srv.port)
        login_test(student, "sv999", "123456")
        result = student.request(ACTIONS.GET_RESULT, {"exam_session_id": session_id})
        assert result["published"] == 1
        assert len(result["details"]) == 25
    finally:
        staff.disconnect()
        student.disconnect()
        srv.stop()
        db.close_all()


def test_returned_request_can_be_edited_and_resubmitted_over_tcp(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "request-edit.db")
    seed_database(db)
    assert db.query_one(
        "SELECT r.code FROM users u JOIN roles r ON r.id=u.role_id WHERE u.username='gv02'"
    )["code"] == "GIANG_VIEN"
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()
    lecturer = SocketClient()
    other_lecturer = SocketClient()
    dao = SocketClient()
    try:
        lecturer.connect("127.0.0.1", srv.port)
        login_test(lecturer, "gv01", "123456")
        subject_id = db.query_one("SELECT id FROM subjects WHERE code='LTM'")["id"]
        created = lecturer.request(
            ACTIONS.CREATE_EXAM_REQUEST,
            {
                "title": "Request before return",
                "subject_id": subject_id,
                "semester": "1",
                "academic_year": "2025-2026",
                "expected_student_count": 30,
            },
        )

        dao.connect("127.0.0.1", srv.port)
        login_test(dao, "daotao01", "123456")
        dao.request(
            ACTIONS.RETURN_EXAM_REQUEST,
            {"request_id": created["id"], "reason": "Bổ sung thông tin lớp"},
        )

        payload = {
            "request_id": created["id"],
            "title": "Request corrected",
            "subject_id": subject_id,
            "semester": "2",
            "academic_year": "2026-2027",
            "expected_student_count": 35,
            "expected_question_count": 25,
            "expected_paper_count": 4,
            "duration_minutes": 60,
            "exam_type": "TRAC_NGHIEM",
            "suggested_exam_date": "2026-12-20",
            "suggested_start_time": "09:00",
            "notes": "Thông tin đã chỉnh sửa",
        }
        lecturer.request(ACTIONS.UPDATE_EXAM_REQUEST, payload)

        other_lecturer.connect("127.0.0.1", srv.port)
        login_test(other_lecturer, "gv02", "123456")
        with pytest.raises(ClientError) as wrong_owner:
            other_lecturer.request(ACTIONS.UPDATE_EXAM_REQUEST, payload)
        assert wrong_owner.value.code == ERR.FORBIDDEN

        resubmitted = lecturer.request(
            ACTIONS.RESUBMIT_EXAM_REQUEST,
            {"request_id": created["id"]},
        )
        assert resubmitted["status"] == "CHO_PDT_DUYET"
        saved = db.query_one("SELECT * FROM exam_requests WHERE id=?", (created["id"],))
        assert saved["title"] == "Request corrected"
        assert saved["semester"] == "2" and saved["academic_year"] == "2026-2027"
        assert saved["expected_student_count"] == 35 and saved["duration_minutes"] == 60
        assert saved["reject_reason"] == "Bổ sung thông tin lớp"
    finally:
        lecturer.disconnect()
        other_lecturer.disconnect()
        dao.disconnect()
        srv.stop()
        db.close_all()


def test_save_answer_crash_recovery_idempotent_submit_and_no_answer_leak(tmp_path: Path) -> None:
    """Task 10.3-10.11, 13.2a, 13.4, 13.5: Không lộ đáp án đúng, lưu từng câu, tắt Client mở lại còn đủ, nộp trùng chỉ 1 bản ghi."""
    db = DatabaseManager(tmp_path / "flow.db")
    seed_database(db)
    db.execute("UPDATE exam_sessions SET results_published=0 WHERE id=1")
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()

    c_gt = SocketClient()
    c_sv1 = SocketClient()
    c_sv2 = SocketClient()
    c_gv = SocketClient()

    try:
        # Giám thị mở ca 1
        c_gt.connect("127.0.0.1", srv.port)
        login_test(c_gt, "gt01", "123456")
        open_res = c_gt.request(ACTIONS.SESSION_OPEN, {"exam_session_id": 1})
        assert open_res["status"] == "OPEN"

        # Sinh viên sv001 vào thi và lấy đề
        c_sv1.connect("127.0.0.1", srv.port)
        login_test(c_sv1, "sv001", "123456")
        join1 = c_sv1.request(ACTIONS.JOIN_EXAM, {"exam_session_id": 1})
        paper1 = c_sv1.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": 1})

        # Kiểm tra tuyệt đối không chứa is_correct / correct_option_id trong gói tin đề thi
        raw_paper_json = json.dumps(paper1)
        assert "is_correct" not in raw_paper_json
        assert "correct_option_id" not in raw_paper_json
        questions = paper1["questions"]
        assert len(questions) == 20

        # Nội dung đề đã giao phải lấy từ bản chụp, không đọc câu hỏi/phương án sống.
        frozen_questions = json.loads(json.dumps(questions))
        first_frozen = frozen_questions[0]
        for trigger in (
            "trg_locked_question_content_update",
            "trg_locked_option_update",
        ):
            db.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        db.execute(
            "UPDATE question_bank SET content='NỘI DUNG BỊ SỬA KHI ĐANG THI' WHERE id=?",
            (first_frozen["question_id"],),
        )
        db.execute(
            "UPDATE question_options SET content='PHƯƠNG ÁN BỊ SỬA KHI ĐANG THI' WHERE question_id=?",
            (first_frozen["question_id"],),
        )
        paper_after_mutation = c_sv1.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": 1})
        assert paper_after_mutation["questions"] == frozen_questions
        assert "NỘI DUNG BỊ SỬA KHI ĐANG THI" not in json.dumps(paper_after_mutation, ensure_ascii=False)

        # Chọn và lưu ngay 10 câu (Task 10.4) + đánh dấu phân vân 1 câu (10.10)
        chosen: dict[int, int] = {}
        for idx in range(10):
            q = questions[idx]
            opt_id = q["options"][0]["option_id"]
            chosen[q["question_id"]] = opt_id
            ack = c_sv1.request(
                ACTIONS.SAVE_ANSWER,
                {"exam_session_id": 1, "question_id": q["question_id"], "option_id": opt_id, "seq": idx + 1},
            )
            assert ack["saved_seq"] == idx + 1
        c_sv1.request(
            ACTIONS.FLAG_QUESTION,
            {"exam_session_id": 1, "question_id": questions[0]["question_id"], "is_flagged": True, "seq": 11},
        )

        # Kiểm tra DB Server đã có đủ 10 đáp án ngay lập tức
        saved_db = db.query_all(
            "SELECT question_id, selected_option_id, is_flagged FROM submission_answers WHERE submission_id = ?",
            (join1["submission_id"],),
        )
        assert len(saved_db) == 10

        # Kịch bản tắt hẳn Client đột ngột rồi đăng nhập lại trên Client mới (Task 10.8 / 13.2a)
        c_sv1.disconnect()

        c_sv1_reopen = SocketClient()
        c_sv1_reopen.connect("127.0.0.1", srv.port)
        login_test(c_sv1_reopen, "sv001", "123456")
        join_again = c_sv1_reopen.request(ACTIONS.JOIN_EXAM, {"exam_session_id": 1})
        assert join_again["resumed"] is True
        assert join_again["last_seq"] == 11
        restored_map = {a["question_id"]: a for a in join_again["saved_answers"]}
        for qid, opt_id in chosen.items():
            assert restored_map[qid]["option_id"] == opt_id
        assert restored_map[questions[0]["question_id"]]["is_flagged"] == 1

        # Sinh viên khác cố xem điểm của sv001 -> bị chặn 1003
        c_sv2.connect("127.0.0.1", srv.port)
        login_test(c_sv2, "sv002", "123456")
        with pytest.raises(ClientError) as e_other:
            c_sv2.request(ACTIONS.GET_RESULT, {"exam_session_id": 1, "student_id": 7})
        assert e_other.value.code == ERR.FORBIDDEN

        # Nộp bài đồng thời / liên tiếp 10 lần -> chỉ có 1 bản ghi results (Task 10.11 / 13.4)
        results_list = []
        for _ in range(10):
            r = c_sv1_reopen.request(ACTIONS.SUBMIT_EXAM, {"exam_session_id": 1})
            results_list.append(r)
        assert results_list[0]["already_submitted"] is False
        assert all(x["already_submitted"] is True for x in results_list[1:])
        assert len({x["result_id"] for x in results_list}) == 1
        cnt_res = db.query_one("SELECT COUNT(*) AS c FROM results WHERE submission_id = ?", (join1["submission_id"],))["c"]
        assert cnt_res == 1
        with pytest.raises(ClientError) as unpublished_result:
            c_sv1_reopen.request(ACTIONS.GET_RESULT, {"exam_session_id": 1})
        assert unpublished_result.value.code == ERR.FORBIDDEN

        c_gt_kt = SocketClient()
        c_gt_kt.connect("127.0.0.1", srv.port)
        login_test(c_gt_kt, "khaothi01", "123456")
        office_results = c_gt_kt.request(ACTIONS.GET_RESULT, {"exam_session_id": 1})
        assert [item["id"] for item in office_results["items"]] == [results_list[0]["result_id"]]
        with pytest.raises(ClientError) as publish_before_approval:
            c_gt_kt.request(ACTIONS.PUBLISH_RESULTS, {"exam_session_id": 1, "publish": True})
        assert publish_before_approval.value.code == ERR.INVALID_STATE
        approved = c_gt_kt.request(ACTIONS.APPROVE_RESULTS, {"exam_session_id": 1})
        assert approved["approved"] is True
        published = c_gt_kt.request(ACTIONS.PUBLISH_RESULTS, {"exam_session_id": 1, "publish": True})
        assert published["published"] is True
        student_result = c_sv1_reopen.request(ACTIONS.GET_RESULT, {"exam_session_id": 1})
        assert student_result["published"] == 1
        assert student_result["details"]
        assert all("correct_option_id" in item for item in student_result["details"])

        # Giảng viên không được truy vấn kết quả tùy ý hoặc thống kê theo session ID.
        c_gv.connect("127.0.0.1", srv.port)
        login_test(c_gv, "gv01", "123456")
        with pytest.raises(ClientError) as lecturer_result:
            c_gv.request(ACTIONS.GET_RESULT, {"exam_session_id": 1, "student_id": 7})
        assert lecturer_result.value.code == ERR.FORBIDDEN
        with pytest.raises(ClientError) as lecturer_stats:
            c_gv.request(ACTIONS.STATS_SCORE, {"exam_session_id": 1})
        assert lecturer_stats.value.code == ERR.FORBIDDEN

        # Gửi phúc khảo và kiểm tra lưu vết điều chỉnh điểm
        rev = c_sv1_reopen.request(ACTIONS.REVIEW_REQUEST, {"result_id": results_list[0]["result_id"], "reason": "Kiểm tra lại câu 1"})
        with pytest.raises(ClientError) as lecturer_review:
            c_gv.request(
                ACTIONS.REVIEW_PROCESS,
                {
                    "review_request_id": rev["id"],
                    "decision": "APPROVED",
                    "new_score": 10.0,
                    "resolution_note": "Không được phép",
                },
            )
        assert lecturer_review.value.code == ERR.FORBIDDEN
        proc = c_gt_kt.request(
            ACTIONS.REVIEW_PROCESS,
            {"review_request_id": rev["id"], "decision": "APPROVED", "new_score": 8.5, "resolution_note": "Cộng 0.5"},
        )
        assert proc["new_score"] == 8.5
        hist = db.query_one("SELECT * FROM review_history WHERE review_request_id = ?", (rev["id"],))
        assert hist is not None and hist["new_score"] == 8.5

        c_gt_kt.disconnect()
        c_sv1_reopen.disconnect()
    finally:
        c_gt.disconnect()
        c_sv1.disconnect()
        c_sv2.disconnect()
        c_gv.disconnect()
        srv.stop()
        db.close_all()


def test_server_process_restart_recovers_acknowledged_exam_attempt(tmp_path: Path) -> None:
    """A fresh OS process recovers the same acknowledged attempt and deadline."""
    db_path = tmp_path / "restart-recovery.db"
    db = DatabaseManager(db_path)
    seed_database(db)
    db.close_all()

    worker = "\n".join(
        (
            "import sys",
            "from pathlib import Path",
            "from server.db_manager import DatabaseManager",
            "from server.socket_server import SocketServer",
            "db = DatabaseManager(Path(sys.argv[1]))",
            "server = SocketServer(db=db, host='127.0.0.1', port=0)",
            "server.start()",
            "print(f'READY:{server.port}', flush=True)",
            "sys.stdin.readline()",
            "server.stop()",
            "db.close_all()",
        )
    )

    def start_server_process() -> tuple[subprocess.Popen[str], int]:
        process = subprocess.Popen(
            [sys.executable, "-u", "-c", worker, str(db_path)],
            cwd=Path(__file__).resolve().parents[1],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        assert process.stdout is not None
        ready: queue.Queue[str] = queue.Queue()
        threading.Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
        try:
            line = ready.get(timeout=15).strip()
        except queue.Empty as exc:
            process.terminate()
            process.wait(timeout=5)
            raise RuntimeError("Server subprocess did not report readiness") from exc
        if not line.startswith("READY:"):
            process.terminate()
            process.wait(timeout=5)
            raise RuntimeError(f"Server subprocess failed to start: {line}")
        return process, int(line.partition(":")[2])

    first_process, first_port = start_server_process()
    proctor = SocketClient()
    student = SocketClient()
    resumed_client = SocketClient()
    restarted_process: subprocess.Popen[str] | None = None
    try:
        proctor.connect("127.0.0.1", first_port)
        login_test(proctor, "gt01", "123456")
        proctor.request(
            ACTIONS.CHANGE_PASSWORD,
            {"old_password": "test-gt01-pass", "new_password": "restart-proctor-pass"},
        )
        proctor.request(ACTIONS.SESSION_OPEN, {"exam_session_id": 1})
        student.connect("127.0.0.1", first_port)
        login_test(student, "sv001", "123456")
        student.request(
            ACTIONS.CHANGE_PASSWORD,
            {"old_password": "test-sv001-pass", "new_password": "restart-student-pass"},
        )
        initial = student.request(ACTIONS.JOIN_EXAM, {"exam_session_id": 1})
        paper = student.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": 1})
        question = paper["questions"][0]
        answer = student.request(
            ACTIONS.SAVE_ANSWER,
            {
                "exam_session_id": 1,
                "question_id": question["question_id"],
                "option_id": question["options"][0]["option_id"],
                "seq": 1,
            },
        )
        assert answer["saved_seq"] == 1
        saved_deadline = db.query_one("SELECT end_at FROM exam_sessions WHERE id=1")["end_at"]
        student.disconnect()
        proctor.disconnect()

        first_process.terminate()
        first_process.wait(timeout=10)
        restarted_process, restarted_port = start_server_process()

        resumed_client.connect("127.0.0.1", restarted_port)
        resumed_client.login("sv001", "restart-student-pass")
        resumed = resumed_client.request(ACTIONS.JOIN_EXAM, {"exam_session_id": 1})
        assert resumed["resumed"] is True
        assert resumed["submission_id"] == initial["submission_id"]
        assert resumed["last_seq"] == 1
        assert len(resumed["saved_answers"]) == 1
        assert resumed["saved_answers"][0]["question_id"] == question["question_id"]
        assert resumed["saved_answers"][0]["option_id"] == question["options"][0]["option_id"]
        assert resumed["saved_answers"][0]["seq"] == 1
        assert 0 < resumed["remaining_sec"] <= initial["remaining_sec"]
        recovered_db = DatabaseManager(db_path)
        restored_deadline = recovered_db.query_one("SELECT end_at FROM exam_sessions WHERE id=1")["end_at"]
        assert restored_deadline == saved_deadline
        recovered_db.close_all()
    finally:
        proctor.disconnect()
        student.disconnect()
        resumed_client.disconnect()
        for process in (first_process, restarted_process):
            if process is not None and process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


def test_offline_queue_sync_and_scheduler_auto_submit(tmp_path: Path) -> None:
    """Task 10.5, 10.7, 10.12, 13.2b-c: Rút mạng lưu vào hàng đợi -> nối lại đồng bộ đủ; hết giờ Server tự thu."""
    db = DatabaseManager(tmp_path / "auto.db")
    seed_database(db)
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    scheduler = ServerScheduler(srv)
    srv.start()
    scheduler.start()

    c_gt = SocketClient()
    c_sv = SocketClient()
    pushed_events: list[tuple[str, dict]] = []
    c_sv.on_push = lambda act, data: pushed_events.append((act, data))

    try:
        c_gt.connect("127.0.0.1", srv.port)
        login_test(c_gt, "gt01", "123456")
        c_gt.request(ACTIONS.SESSION_OPEN, {"exam_session_id": 1})

        c_sv.connect("127.0.0.1", srv.port)
        login_test(c_sv, "sv003", "123456")
        join_res = c_sv.request(ACTIONS.JOIN_EXAM, {"exam_session_id": 1})
        paper = c_sv.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": 1})
        qs = paper["questions"]

        q_worker = PendingAnswerQueue(
            client=c_sv,
            username="sv003",
            session_id=1,
            initial_seq=join_res["last_seq"],
            queue_dir=tmp_path / "qdir",
        )
        q_worker.start()

        # Giả lập mất kết nối mạng: đóng socket tạm thời, chọn 5 câu vào hàng đợi cục bộ
        c_sv.auto_reconnect = False
        c_sv._close_socket_only()
        assert not c_sv.is_connected

        for i in range(5):
            q_worker.enqueue_answer(qs[i]["question_id"], qs[i]["options"][1]["option_id"])
        assert q_worker.pending_count() == 5

        # Nối lại mạng -> hàng đợi tự gửi + SYNC_ANSWERS đồng bộ đủ 5 câu lên Server
        c_sv.auto_reconnect = True
        c_sv.connect("127.0.0.1", srv.port)
        login_test(c_sv, "sv003", "123456")
        q_worker.flush_pending_now()
        sync_res = q_worker.sync_now()
        assert q_worker.pending_count() == 0
        assert len(sync_res["answers"]) == 5

        # Cho ca thi hết giờ ngay lập tức trên Server -> Scheduler tự thu bài & đẩy FORCE_SUBMIT
        past_iso = (now_utc() - timedelta(seconds=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        db.execute("UPDATE exam_sessions SET end_at = ? WHERE id = 1", (past_iso,))

        deadline = time.time() + 5.0
        sub_row = None
        while time.time() < deadline:
            sub_row = db.query_one("SELECT status FROM submissions WHERE id = ?", (join_res["submission_id"],))
            if sub_row and sub_row["status"] == "AUTO_SUBMITTED":
                break
            time.sleep(0.2)

        assert sub_row is not None and sub_row["status"] == "AUTO_SUBMITTED"
        res_row = db.query_one("SELECT * FROM results WHERE submission_id = ?", (join_res["submission_id"],))
        assert res_row is not None

        q_worker.stop(remove_file=True)
    finally:
        c_gt.disconnect()
        c_sv.disconnect()
        scheduler.stop()
        srv.stop()
        db.close_all()
