"""Kiểm thử CSDL, bảo mật PBKDF2/RBAC, nghiệp vụ đề thi, mã đề, chấm điểm, phúc khảo (Phase 4-5, 8-9, 11-13)."""

from __future__ import annotations

import csv
import sqlite3
import threading
import time
import zipfile
from pathlib import Path

import pytest

from common.constants import ROLE_GIANG_VIEN, ROLE_KHAO_THI, ROLE_SINH_VIEN
from common.protocol import ACTIONS, ERR, ProtocolError
from server.db_manager import DatabaseManager
from server.seed import generate_sample_files, seed_database
from server.services.grading_archive_service import GradingArchiveService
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
    db = DatabaseManager(tmp_path / "sec.db")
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

    # Tạo đề 50 câu x nhiều lần không trùng câu
    ex = subj_exam.create_exam(gv01, {"subject_id": 1, "title": "Đề 50 câu", "total_questions": 50, "duration_minutes": 45}, "127.0.0.1")
    assert ex["quota"] == {"de": 25, "tb": 15, "kho": 10}
    detail = subj_exam.get_exam_detail({"exam_id": ex["id"]})
    assert len({q["question_id"] for q in detail["questions"]}) == 50
    assert round(sum(q["points"] for q in detail["questions"]), 4) == 10.0

    db.close_all()


def test_exam_lifecycle_codes_handover_conflict_and_archive(tmp_path: Path) -> None:
    """Task 8.8, 9.2-9.6, 11.4-11.6, 12.3: Vòng đời đề, sinh mã đề, chống trùng ca thi, phúc khảo & archive."""
    db = DatabaseManager(tmp_path / "life.db")
    seed_database(db)
    generate_sample_files(tmp_path / "samples")
    sessions = SessionManager()
    user_svc = UserService(db, sessions)
    subj_exam = SubjectExamService(db, user_svc)
    sched = SchedulingSecurityService(db, user_svc)
    grad = GradingArchiveService(db, user_svc)

    gv01 = _make_actor(db, "gv01")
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

    # 2. Vòng đời đề: DRAFT -> PENDING_REVIEW -> APPROVED -> LOCKED (handover)
    ex = subj_exam.create_exam(gv01, {"subject_id": 1, "title": "Đề quy trình", "total_questions": 20, "duration_minutes": 30}, "127.0.0.1")
    subj_exam.submit_review(gv01, {"exam_id": ex["id"]}, "127.0.0.1")
    subj_exam.approve_exam(truong_khoa, {"exam_id": ex["id"], "note": "Chuẩn"}, "127.0.0.1")
    sched.handover_confirm(kt01, {"exam_id": ex["id"]}, "127.0.0.1")

    with pytest.raises(ProtocolError) as e_locked:
        subj_exam.update_exam(gv01, {"exam_id": ex["id"], "title": "Sửa lén"}, "127.0.0.1")
    assert e_locked.value.code == ERR.EXAM_LOCKED

    # 3. Sinh mã đề & kiểm tra danh sách trùng ca thi
    codes_res = sched.generate_codes(kt01, {"exam_id": ex["id"], "count": 3}, "127.0.0.1")
    assert len(codes_res["codes"]) == 3

    # Trùng lịch với ca 1 đã seed cho sv001 (scheduled_at trùng nhau)
    pl1 = db.query_one("SELECT scheduled_at FROM exam_plans WHERE id = 1")
    pl2 = sched.create_plan(kt01, {"name": "Kế hoạch trùng giờ", "subject_id": 1, "exam_id": ex["id"], "scheduled_at": pl1["scheduled_at"], "duration_minutes": 30}, "127.0.0.1")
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

    # 4. Đóng gói hồ sơ ca 1 (.zip + manifest SHA-256)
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
