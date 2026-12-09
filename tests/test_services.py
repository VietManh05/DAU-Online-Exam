"""Kiểm thử CSDL, bảo mật PBKDF2/RBAC, nghiệp vụ đề thi, mã đề, chấm điểm, phúc khảo (Phase 4-5, 8-9, 11-13)."""

from __future__ import annotations

import csv
import sqlite3
import threading
import time
import zipfile
from datetime import timedelta
from pathlib import Path

import pytest

from common.constants import MAX_LOGIN_ATTEMPTS_PER_IP, ROLE_GIANG_VIEN, ROLE_KHAO_THI, ROLE_SINH_VIEN
from common.protocol import ACTIONS, ERR, ProtocolError
from common.utils import now_utc
from server.db_manager import DatabaseManager
from server.seed import generate_sample_files, seed_database
from server.services.grading_archive_service import GradingArchiveService
from server.services.exam_execution_service import ExamExecutionService
from server.services.scheduling_security_service import SchedulingSecurityService
from server.services.subject_exam_service import SubjectExamService, calc_quota
from server.services.user_service import UserService, verify_password
from server.session_middleware import SessionInfo, SessionManager


def _make_actor(db: DatabaseManager, username: str) -> SessionInfo:
    row = db.query_one(
        "SELECT u.*, r.code AS role_code FROM users u JOIN roles r ON r.id = u.role_id WHERE u.username = ?",
        (username,),
    )
    return SessionInfo(
        token="test-tok",
        user_id=row["id"],
        username=row["username"],
        full_name=row["full_name"],
        role=row["role_code"],
        is_head_of_dept=bool(row["is_head_of_dept"]),
        conn_id="test-conn",
        ip_addr="127.0.0.1",
        expires_at=time.time() + 3600,
    )


def _create_received_request_exam(
    db: DatabaseManager,
    title: str,
    duration_minutes: int = 30,
    expected_candidates: int = 30,
) -> dict[str, int]:
    now = now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
    subject_id = db.query_one("SELECT id FROM subjects WHERE code='LTM'")["id"]
    lecturer_id = db.query_one("SELECT id FROM users WHERE username='gv01'")["id"]
    head_id = db.query_one("SELECT id FROM users WHERE username='truongkhoa01'")["id"]
    office_id = db.query_one("SELECT id FROM users WHERE username='khaothi01'")["id"]
    request_id = db.execute(
        """INSERT INTO exam_requests
           (title, subject_id, status, handover_state, created_by, pdt_by, khoa_by,
            expected_student_count, duration_minutes, created_at, updated_at)
           VALUES (?, ?, 'DA_TAO_DE', 'RECEIVED', ?, ?, ?, ?, ?, ?, ?)""",
        (title, subject_id, lecturer_id, head_id, head_id, expected_candidates, duration_minutes, now, now),
    )
    exam_id = db.execute(
        """INSERT INTO exams
           (subject_id, title, total_questions, duration_minutes, status, created_by,
            approved_by, created_at, updated_at)
           VALUES (?, ?, 1, ?, 'LOCKED', ?, ?, ?, ?)""",
        (subject_id, title, duration_minutes, lecturer_id, head_id, now, now),
    )
    paper_id = db.execute(
        """INSERT INTO exam_papers
           (request_id, paper_no, seed, title, status, approved_by, approved_at, created_at)
           VALUES (?, 1, 1, ?, 'APPROVED', ?, ?, ?)""",
        (request_id, title, head_id, now, now),
    )
    db.execute(
        "INSERT INTO exam_request_papers (paper_id, exam_id) VALUES (?, ?)",
        (paper_id, exam_id),
    )
    db.execute(
        """INSERT INTO handover_logs
           (exam_id, from_user_id, to_user_id, note, handed_over_at, received_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (exam_id, head_id, office_id, title, now, now),
    )
    return {"request_id": request_id, "subject_id": subject_id, "exam_id": exam_id}


def test_db_20_concurrent_threads_and_backup(tmp_path: Path) -> None:
    """Task 4.2 & 4.6: 20 thread ghi đồng thời không bị database is locked + backup SQLite đọc được."""
    db = DatabaseManager(tmp_path / "conc.db")
    seed_database(db)
    errors: list[Exception] = []

    def _worker(idx: int) -> None:
        try:
            for j in range(15):
                db.execute(
                    "INSERT INTO audit_logs (user_id, username, ip_addr, action, target_type, target_id, detail, created_at) VALUES (NULL, ?, '127.0.0.1', 'TEST_WRITE', 't', ?, 'ok', '2026-01-01T00:00:00Z')",
                    (f"th_{idx}", str(j)),
                )
        except Exception as exc:
            errors.append(exc)
        finally:
            db.close_thread_connection()

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15.0)

    assert not errors
    cnt = db.query_one("SELECT COUNT(*) AS c FROM audit_logs WHERE action = 'TEST_WRITE'")["c"]
    assert cnt == 300

    bkp_path = db.backup_to(backups_dir=tmp_path / "backups", keep=3)
    assert bkp_path.exists()
    bconn = sqlite3.connect(str(bkp_path))
    assert bconn.execute("SELECT COUNT(*) FROM users").fetchone()[0] >= 35
    bconn.close()
    db.close_all()


def test_security_pbkdf2_lockout_sqli_rbac(tmp_path: Path) -> None:
    """Task 4.5, 5.1-5.4, 13.5: Băm PBKDF2, chống SQLi, khóa sau 5 lần sai, RBAC."""
    db_path = tmp_path / "sec.db"
    db = DatabaseManager(db_path)
    seed_database(db)
    sessions = SessionManager()
    user_svc = UserService(db, sessions)

    # 1. Không lưu mật khẩu thô
    row = db.query_one("SELECT password_hash FROM users WHERE username = 'sv001'")
    assert row["password_hash"] != "123456"
    assert "$" in row["password_hash"]
    assert verify_password("123456", row["password_hash"])

    # 2. Chống SQL Injection
    with pytest.raises(ProtocolError) as e_sqli:
        user_svc.login({"username": "' OR 1=1 --", "password": "x"}, "c1", "10.0.0.1")
    assert e_sqli.value.code == ERR.INVALID_CREDENTIALS

    # 3. Khóa tạm sau 5 lần sai -> lần thứ 6 báo ACCOUNT_LOCKED
    for _ in range(5):
        with pytest.raises(ProtocolError) as e_bad:
            user_svc.login({"username": "sv001", "password": "wrong"}, "c1", "10.0.0.2")
        assert e_bad.value.code == ERR.INVALID_CREDENTIALS

    with pytest.raises(ProtocolError) as e_lock:
        user_svc.login({"username": "sv001", "password": "123456"}, "c1", "10.0.0.2")
    assert e_lock.value.code == ERR.ACCOUNT_LOCKED
    db.close_all()
    db = DatabaseManager(db_path)
    db.init_schema()
    restarted_user_service = UserService(db, sessions)
    with pytest.raises(ProtocolError) as persisted_lockout:
        restarted_user_service.login({"username": "sv001", "password": "123456"}, "c2", "10.0.0.2")
    assert persisted_lockout.value.code == ERR.ACCOUNT_LOCKED

    # A spray from one shared IP must not lock out unrelated usernames.
    shared_ip = "10.0.0.99"
    for attempt in range(MAX_LOGIN_ATTEMPTS_PER_IP):
        with pytest.raises(ProtocolError) as e_spray:
            restarted_user_service.login(
                {"username": f"spray-{attempt}", "password": "wrong"},
                "spray-conn",
                shared_ip,
            )
        assert e_spray.value.code == ERR.INVALID_CREDENTIALS
    unrelated, _ = restarted_user_service.login(
        {"username": "sv002", "password": "123456"}, "shared-ip-user", shared_ip
    )
    assert unrelated["user"]["username"] == "sv002"

    # 4. RBAC: chưa đăng nhập -> 1002; sinh viên duyệt đề -> 1003; GV thường duyệt đề -> 1003
    with pytest.raises(ProtocolError) as e_unauth:
        sessions.authenticate_and_authorize(ACTIONS.EXAM_APPROVE, None, "127.0.0.1")
    assert e_unauth.value.code == ERR.UNAUTHENTICATED

    sv_login, _ = user_svc.login({"username": "sv002", "password": "123456"}, "c2", "10.0.0.3")
    with pytest.raises(ProtocolError) as e_rb1:
        sessions.authenticate_and_authorize(ACTIONS.EXAM_APPROVE, sv_login["token"], "10.0.0.3")
    assert e_rb1.value.code == ERR.FORBIDDEN

    gv2_login, _ = user_svc.login({"username": "gv02", "password": "123456"}, "c3", "10.0.0.4")
    with pytest.raises(ProtocolError) as e_rb2:
        sessions.authenticate_and_authorize(ACTIONS.EXAM_APPROVE, gv2_login["token"], "10.0.0.4")
    assert e_rb2.value.code == ERR.FORBIDDEN

    db.close_all()


def test_admin_user_update_preserves_omitted_faculty(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "user-faculty.db")
    seed_database(db)
    users = UserService(db, SessionManager())
    admin = _make_actor(db, "admin")
    lecturer = _make_actor(db, "gv01")

    before = db.query_one("SELECT faculty FROM lecturers WHERE user_id=?", (lecturer.user_id,))
    assert before and before["faculty"]
    users.update_user(
        admin,
        {"user_id": lecturer.user_id, "full_name": "Updated lecturer", "email": "updated@example.edu"},
        "127.0.0.1",
    )
    after = db.query_one("SELECT faculty FROM lecturers WHERE user_id=?", (lecturer.user_id,))
    assert after == before

    users.update_user(
        admin,
        {"user_id": lecturer.user_id, "faculty": "Khoa mới"},
        "127.0.0.1",
    )
    assert db.query_one("SELECT faculty FROM lecturers WHERE user_id=?", (lecturer.user_id,)) == {
        "faculty": "Khoa mới"
    }
    db.close_all()


def test_calc_quota_and_import_1000_questions_fast(tmp_path: Path) -> None:
    """Task 8.3 & 8.6: calc_quota chuẩn 50/30/20 (1000 lần) & nhập 1000 câu < 5 giây."""
    assert calc_quota(50) == {"de": 25, "tb": 15, "kho": 10}
    assert calc_quota(30) == {"de": 15, "tb": 9, "kho": 6}
    for n in range(1, 1001):
        q = calc_quota(n)
        assert q["de"] + q["tb"] + q["kho"] == n
        assert q["de"] >= q["tb"] >= q["kho"]

    db = DatabaseManager(tmp_path / "imp.db")
    seed_database(db)
    sessions = SessionManager()
    user_svc = UserService(db, sessions)
    subj_exam = SubjectExamService(db, user_svc)
    gv01 = _make_actor(db, "gv01")
    admin = _make_actor(db, "admin")

    csv_path = tmp_path / "1000_q.csv"
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["STT", "Câu hỏi", "A", "B", "C", "D", "Đáp án đúng", "Mức độ"])
        for i in range(1, 1001):
            diff = "Dễ" if i <= 500 else ("TB" if i <= 800 else "Khó")
            w.writerow([i, f"Câu hỏi hiệu năng số {i}", "A1", "B1", "C1", "D1", "A", diff])

    t0 = time.perf_counter()
    res = subj_exam.import_questions_from_file(csv_path, subject_id=1, actor_id=gv01.user_id)
    elapsed = time.perf_counter() - t0
    assert res["imported"] == 1000
    assert res["error_count"] == 0
    assert elapsed < 5.0

    # Nhập lại -> phát hiện 100% trùng
    res_dup = subj_exam.import_questions_from_file(csv_path, subject_id=1, actor_id=gv01.user_id)
    assert res_dup["skipped_duplicates"] == 1000

    # Không được tạo đề mới ngoài luồng yêu cầu đã được duyệt.
    exams_before = db.query_one("SELECT COUNT(*) AS count FROM exams")["count"]
    with pytest.raises(ProtocolError) as direct_create:
        subj_exam.create_exam(
            admin,
            {"subject_id": 1, "title": "Đề ngoài quy trình", "total_questions": 50},
            "127.0.0.1",
        )
    assert direct_create.value.code == ERR.FORBIDDEN
    assert db.query_one("SELECT COUNT(*) AS count FROM exams")["count"] == exams_before

    db.close_all()


def test_exam_lifecycle_codes_handover_conflict_and_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Task 8.8, 9.2-9.6, 11.4-11.6, 12.3: Vòng đời đề, sinh mã đề, chống trùng ca thi, phúc khảo & archive."""
    db = DatabaseManager(tmp_path / "life.db")
    seed_database(db)
    generate_sample_files(tmp_path / "samples")
    sessions = SessionManager()
    user_svc = UserService(db, sessions)
    subj_exam = SubjectExamService(db, user_svc)
    sched = SchedulingSecurityService(db, user_svc)
    grad = GradingArchiveService(db, user_svc)
    execution = ExamExecutionService(db, user_svc)
    monkeypatch.setattr("server.services.grading_archive_service.ARCHIVES_DIR", tmp_path / "archives")

    gv01 = _make_actor(db, "gv01")
    admin = _make_actor(db, "admin")
    truong_khoa = _make_actor(db, "truongkhoa01")
    kt01 = _make_actor(db, "khaothi01")

    # 1. Tạo câu hỏi có đáp án "Cả A và B đều đúng" để kiểm tra không đảo đáp án
    q_fixed = subj_exam.create_question(
        gv01,
        {
            "subject_id": 1,
            "topic": "Đặc biệt",
            "difficulty": "de",
            "content": "Câu đặc biệt kiểm tra giữ thứ tự đáp án?",
            "options": ["Ý 1 đúng", "Ý 2 đúng", "Cả A và B đều đúng", "Tất cả đều sai"],
            "correct_option": 3,
        },
        "127.0.0.1",
    )
    assert q_fixed["id"] > 0

    with pytest.raises(ProtocolError) as direct_create:
        subj_exam.create_exam(
            admin,
            {"subject_id": 1, "title": "Đề ngoài quy trình", "total_questions": 20},
            "127.0.0.1",
        )
    assert direct_create.value.code == ERR.FORBIDDEN
    with pytest.raises(ProtocolError) as direct_submit:
        subj_exam.submit_review(admin, {"exam_id": 1}, "127.0.0.1")
    assert direct_submit.value.code == ERR.FORBIDDEN
    ex = db.query_one("SELECT id FROM exams WHERE status='LOCKED' ORDER BY id LIMIT 1")
    assert ex
    with pytest.raises(ProtocolError) as direct_update:
        subj_exam.update_exam(admin, {"exam_id": ex["id"], "title": "Sửa trực tiếp"}, "127.0.0.1")
    assert direct_update.value.code == ERR.FORBIDDEN

    # 3. Sinh mã đề & kiểm tra danh sách trùng ca thi
    codes_res = sched.generate_codes(kt01, {"exam_id": ex["id"], "count": 3}, "127.0.0.1")
    assert len(codes_res["codes"]) == 3

    # Trùng lịch với ca 1 đã seed cho sv001 (scheduled_at trùng nhau)
    pl1 = db.query_one("SELECT scheduled_at FROM exam_plans WHERE id = 1")
    conflict_link = _create_received_request_exam(db, "Kế hoạch trùng giờ")
    pl2 = sched.create_plan(
        kt01,
        {
            "name": "Kế hoạch trùng giờ",
            **conflict_link,
            "scheduled_at": pl1["scheduled_at"],
            "duration_minutes": 30,
        },
        "127.0.0.1",
    )
    rm2 = sched.assign_room(kt01, {"plan_id": pl2["id"], "room_name": "PM-305", "session_name": "Ca trùng"}, "127.0.0.1")
    occupied_room = db.query_one("SELECT room_name FROM exam_rooms WHERE plan_id=1")["room_name"]
    with pytest.raises(ProtocolError) as e_room:
        sched.assign_room(kt01, {"plan_id": pl2["id"], "room_name": occupied_room, "session_name": "Ca trùng phòng"}, "127.0.0.1")
    assert e_room.value.code == ERR.SCHEDULE_CONFLICT
    gt01 = db.query_one("SELECT id FROM users WHERE username='gt01'")
    with pytest.raises(ProtocolError) as e_proctor:
        sched.assign_proctor(kt01, {"exam_session_id": rm2["session_id"], "proctor_id": gt01["id"]}, "127.0.0.1")
    assert e_proctor.value.code == ERR.SCHEDULE_CONFLICT
    with pytest.raises(ProtocolError) as e_conf:
        sched.import_candidates(kt01, {"exam_session_id": rm2["session_id"], "usernames": ["sv001"]}, "127.0.0.1")
    assert e_conf.value.code == ERR.SCHEDULE_CONFLICT

    race_time = (now_utc() + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    room_race_plans = []
    for i in range(2):
        link = _create_received_request_exam(db, f"Room race {i}")
        room_race_plans.append(
            sched.create_plan(
                kt01,
                {
                    "name": f"Room race {i}",
                    **link,
                    "scheduled_at": race_time,
                    "duration_minutes": 30,
                },
                "127.0.0.1",
            )
        )
    room_barrier = threading.Barrier(2)
    room_outcomes: list[object] = []
    outcome_lock = threading.Lock()

    def assign_same_room(plan_id: int) -> None:
        room_barrier.wait()
        try:
            sched.assign_room(kt01, {"plan_id": plan_id, "room_name": "RACE-ROOM"}, "127.0.0.1")
            outcome: object = None
        except ProtocolError as exc:
            outcome = exc.code
        with outcome_lock:
            room_outcomes.append(outcome)

    room_threads = [
        threading.Thread(target=assign_same_room, args=(plan["id"],))
        for plan in room_race_plans
    ]
    for worker in room_threads:
        worker.start()
    for worker in room_threads:
        worker.join()
    assert room_outcomes.count(None) == 1
    assert room_outcomes.count(ERR.SCHEDULE_CONFLICT) == 1

    proctor_race_plans = []
    for i in range(2):
        link = _create_received_request_exam(db, f"Proctor race {i}")
        proctor_race_plans.append(
            sched.create_plan(
                kt01,
                {
                    "name": f"Proctor race {i}",
                    **link,
                    "scheduled_at": race_time,
                    "duration_minutes": 30,
                },
                "127.0.0.1",
            )
        )
    proctor_race_sessions = [
        sched.assign_room(kt01, {"plan_id": plan["id"], "room_name": f"RACE-PROCTOR-{i}"}, "127.0.0.1")
        for i, plan in enumerate(proctor_race_plans)
    ]
    gt01_id = db.query_one("SELECT id FROM users WHERE username='gt01'")["id"]
    proctor_barrier = threading.Barrier(2)
    proctor_outcomes: list[object] = []

    def assign_same_proctor(session_id: int) -> None:
        proctor_barrier.wait()
        try:
            sched.assign_proctor(kt01, {"exam_session_id": session_id, "proctor_id": gt01_id}, "127.0.0.1")
            outcome: object = None
        except ProtocolError as exc:
            outcome = exc.code
        with outcome_lock:
            proctor_outcomes.append(outcome)

    proctor_threads = [
        threading.Thread(target=assign_same_proctor, args=(session["session_id"],))
        for session in proctor_race_sessions
    ]
    for worker in proctor_threads:
        worker.start()
    for worker in proctor_threads:
        worker.join()
    assert proctor_outcomes.count(None) == 1
    assert proctor_outcomes.count(ERR.SCHEDULE_CONFLICT) == 1
    conflict_plan = _create_received_request_exam(db, "Room assign proctor conflict")
    conflict_plan_row = sched.create_plan(
        kt01,
        {"name": "Room assign proctor conflict", **conflict_plan, "scheduled_at": race_time, "duration_minutes": 30},
        "127.0.0.1",
    )
    with pytest.raises(ProtocolError) as room_proctor_conflict:
        sched.assign_room(
            kt01,
            {
                "plan_id": conflict_plan_row["id"],
                "room_name": "ROOM-ASSIGN-PROCTOR-CONFLICT",
                "proctor_id": gt01_id,
            },
            "127.0.0.1",
        )
    assert room_proctor_conflict.value.code == ERR.SCHEDULE_CONFLICT

    capacity_link = _create_received_request_exam(
        db, "Candidate capacity race", expected_candidates=4
    )
    capacity_plan = sched.create_plan(
        kt01,
        {
            "name": "Candidate capacity race",
            **capacity_link,
            "scheduled_at": race_time,
            "duration_minutes": 30,
        },
        "127.0.0.1",
    )
    capacity_session = sched.assign_room(
        kt01,
        {
            "plan_id": capacity_plan["id"],
            "room_name": "CANDIDATE-CAPACITY-RACE",
            "capacity": 2,
        },
        "127.0.0.1",
    )
    candidate_barrier = threading.Barrier(2)
    candidate_outcomes: list[object] = []

    def import_two_candidates(usernames: list[str]) -> None:
        candidate_barrier.wait()
        try:
            sched.import_candidates(
                kt01,
                {"exam_session_id": capacity_session["session_id"], "usernames": usernames},
                "127.0.0.1",
            )
            outcome: object = None
        except ProtocolError as exc:
            outcome = exc.code
        with outcome_lock:
            candidate_outcomes.append(outcome)

    candidate_threads = [
        threading.Thread(target=import_two_candidates, args=(["sv001", "sv002"],)),
        threading.Thread(target=import_two_candidates, args=(["sv003", "sv004"],)),
    ]
    for worker in candidate_threads:
        worker.start()
    for worker in candidate_threads:
        worker.join()
    assert candidate_outcomes.count(None) == 1
    assert candidate_outcomes.count(ERR.INVALID_STATE) == 1
    assert db.query_one(
        "SELECT COUNT(*) AS count FROM exam_registrations WHERE exam_session_id=?",
        (capacity_session["session_id"],),
    )["count"] == 2

    unassigned_proctor = SessionInfo(
        "unassigned-token",
        -1,
        "gt02",
        "Giám thị chưa được phân công",
        "GIAM_THI",
        False,
        "test",
        "127.0.0.1",
        time.time() + 3600,
    )
    with pytest.raises(ProtocolError) as unassigned_incident:
        execution.log_incident(
            unassigned_proctor,
            {"exam_session_id": 1, "description": "Unassigned attempt"},
            "127.0.0.1",
        )
    assert unassigned_incident.value.code == ERR.FORBIDDEN
    with pytest.raises(ProtocolError) as khaothi_close:
        execution.close_session(kt01, {"exam_session_id": 1}, "127.0.0.1")
    assert khaothi_close.value.code == ERR.FORBIDDEN
    with pytest.raises(ProtocolError) as archive_pending:
        grad.build_archive(kt01, {"exam_session_id": 1}, "127.0.0.1")
    assert archive_pending.value.code == ERR.INVALID_STATE

    # 4. Đóng ca trước khi đóng gói hồ sơ ca 1 (.zip + manifest SHA-256)
    execution.close_session(_make_actor(db, "gt01"), {"exam_session_id": 1}, "127.0.0.1")
    arch = grad.build_archive(kt01, {"exam_session_id": 1}, "127.0.0.1")
    arch_path = Path(arch["archive_path"])
    assert arch_path.exists()
    with zipfile.ZipFile(arch_path, "r") as zf:
        names = set(zf.namelist())
        assert {"session.json", "submissions.json", "results.json", "manifest.json"}.issubset(names)

    with pytest.raises(ProtocolError) as e_publish:
        grad.publish_results(kt01, {"exam_session_id": 1, "publish": True}, "127.0.0.1")
    assert e_publish.value.code == ERR.INVALID_STATE

    db.close_all()
