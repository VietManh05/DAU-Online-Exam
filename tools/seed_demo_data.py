"""Tạo bộ dữ liệu demo đầy đủ cho DAU Online Exam.

Khác với ``python -m server.seed`` (dữ liệu nền tối thiểu, tài khoản mật khẩu
``123456`` bị bắt đổi ngay lần đăng nhập đầu), script này:

1. (Tuỳ chọn) sao lưu và tạo lại CSDL sạch.
2. Seed tài khoản, học phần, ngân hàng câu hỏi như bản seed chuẩn.
3. Đặt mật khẩu demo thống nhất và tắt cờ ``must_change_password`` để đăng nhập
   là dùng được ngay.
4. Dựng sẵn luồng nghiệp vụ mới: yêu cầu thi -> duyệt -> tạo đề -> Trưởng Khoa
   duyệt -> bàn giao Khảo thí -> lập lịch -> phòng/ca thi -> thí sinh -> mã đề
   -> khoá cấu hình. Kèm 2 yêu cầu ở trạng thái chờ để demo màn hình duyệt.

Cách dùng::

    python tools/seed_demo_data.py --reset

Mật khẩu demo mặc định: ``Dau@12345`` (đổi bằng ``--password``).
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.constants import (  # noqa: E402
    BACKUPS_DIR,
    DB_PATH,
    ROLE_DAO_TAO,
    ROLE_GIAM_THI,
    ROLE_GIANG_VIEN,
    ROLE_KHAO_THI,
    ROLE_KHOA,
    ROLE_TRUONG_KHOA,
    SAMPLES_DIR,
)
from common.utils import now_iso, now_utc  # noqa: E402
from server.db_manager import DatabaseManager  # noqa: E402
from server.seed import generate_sample_files, seed_database  # noqa: E402
from server.services.exam_workflow_service import ExamWorkflowService  # noqa: E402
from server.services.scheduling_security_service import SchedulingSecurityService  # noqa: E402
from server.services.user_service import UserService, hash_password  # noqa: E402
from server.session_middleware import SessionInfo, SessionManager  # noqa: E402

DEMO_PASSWORD = "Dau@12345"
DEMO_MARK = "[DEMO]"
DEMO_PLAN_NAME = "Kỳ thi Demo Lập trình mạng - DAU"
DEMO_SESSION_NAME = "Ca 1 - Phòng PM-301 (Demo sẵn sàng)"
DEMO_ROOM_NAME = "Phòng máy PM-301"
DEMO_STUDENTS = [f"sv{i:03d}" for i in range(1, 11)]


def _demo_scheduled_at() -> str:
    return (now_utc() + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _backup_and_reset(db_path: Path) -> Path:
    """Sao lưu các file CSDL hiện tại rồi xoá để tạo CSDL mới."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_dir = BACKUPS_DIR / f"demo_reset_{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    moved: list[str] = []
    for suffix in ("", "-wal", "-shm"):
        source = Path(str(db_path) + suffix)
        if source.exists():
            shutil.move(str(source), str(backup_dir / source.name))
            moved.append(source.name)
    if moved:
        print(f"  Đã sao lưu CSDL cũ vào: {backup_dir} ({', '.join(moved)})")
    else:
        print("  Chưa có CSDL cũ để sao lưu.")
    return backup_dir


def _actor(row: dict, role: str) -> SessionInfo:
    return SessionInfo(
        token=f"demo-{row['username']}",
        user_id=int(row["id"]),
        username=str(row["username"]),
        full_name=str(row["full_name"]),
        role=role,
        is_head_of_dept=bool(row.get("is_head_of_dept", 0)),
        conn_id=f"demo-{row['username']}",
        ip_addr="127.0.0.1",
        expires_at=time.time() + 4 * 3600,
    )


def _get_user(db: DatabaseManager, username: str) -> dict:
    row = db.query_one("SELECT * FROM users WHERE username = ?", (username,))
    if not row:
        raise RuntimeError(f"Không tìm thấy tài khoản seed: {username}")
    return row


def _reset_demo_passwords(db: DatabaseManager, password: str) -> None:
    """Đặt mật khẩu demo và bỏ cờ bắt đổi mật khẩu cho toàn bộ tài khoản seed."""
    pw_hash = hash_password(password)
    now = now_iso()
    with db.transaction() as conn:
        conn.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 0, updated_at = ?",
            (pw_hash, now),
        )


def _remove_legacy_plan(db: DatabaseManager) -> None:
    """Xoá ca thi legacy của seed để dành phòng/giám thị cho ca demo mới."""
    plans = db.query_all("SELECT id FROM exam_plans WHERE name LIKE 'Kỳ thi Demo%'")
    for plan in plans:
        sessions = db.query_all("SELECT id FROM exam_sessions WHERE plan_id = ?", (plan["id"],))
        for sess in sessions:
            db.execute("DELETE FROM exam_registrations WHERE exam_session_id = ?", (sess["id"],))
            db.execute("DELETE FROM incidents WHERE exam_session_id = ?", (sess["id"],))
        db.execute("DELETE FROM exam_sessions WHERE plan_id = ?", (plan["id"],))
        db.execute("DELETE FROM exam_rooms WHERE plan_id = ?", (plan["id"],))
        db.execute("DELETE FROM exam_plans WHERE id = ?", (plan["id"],))
    if plans:
        print(f"  Đã dọn {len(plans)} kế hoạch legacy của seed.")


def _link_and_classify(
    db: DatabaseManager,
    workflow: ExamWorkflowService,
    gv_actor: SessionInfo,
    request_id: int,
    subject_id: int,
    quotas: dict[str, int],
) -> list[int]:
    """Liên kết câu hỏi vào yêu cầu và xác nhận độ khó (không gọi AI)."""
    linked: list[int] = []
    for difficulty, quota in quotas.items():
        rows = db.query_all(
            "SELECT id FROM question_bank WHERE subject_id = ? AND difficulty = ? "
            "AND is_active = 1 ORDER BY id LIMIT ?",
            (subject_id, difficulty, quota),
        )
        if len(rows) < quota:
            raise RuntimeError(
                f"Ngân hàng câu hỏi thiếu câu {difficulty}: cần {quota}, có {len(rows)}"
            )
        for row in rows:
            db.execute(
                "INSERT OR IGNORE INTO exam_request_bank_questions (request_id, question_id) "
                "VALUES (?, ?)",
                (request_id, row["id"]),
            )
            linked.append(int(row["id"]))
    for question_id in linked:
        row = db.query_one(
            "SELECT q.difficulty FROM question_bank q WHERE q.id = ?",
            (question_id,),
        )
        workflow.classification_service.review(
            gv_actor,
            {"question_id": question_id, "confirmed_difficulty": row["difficulty"]},
        )
    return linked


def _create_request(
    db: DatabaseManager,
    workflow: ExamWorkflowService,
    gv_actor: SessionInfo,
    title: str,
    subject_id: int,
    duration: int,
    suggested_date: str,
    suggested_time: str,
    question_count: int,
    paper_count: int,
) -> int:
    existing = db.query_one("SELECT id FROM exam_requests WHERE title = ?", (title,))
    if existing:
        print(f"  Yêu cầu đã tồn tại, bỏ qua tạo mới: {title}")
        return int(existing["id"])
    result = workflow.create_request(
        gv_actor,
        {
            "title": title,
            "subject_id": subject_id,
            "semester": "1",
            "academic_year": "2026-2027",
            "expected_student_count": 10,
            "expected_question_count": question_count,
            "expected_paper_count": paper_count,
            "duration_minutes": duration,
            "exam_type": "TRAC_NGHIEM",
            "suggested_exam_date": suggested_date,
            "suggested_start_time": suggested_time,
            "room_name": "PM-301",
            "class_name": "21CT1",
            "faculty": "Công nghệ thông tin",
            "notes": "Dữ liệu mẫu tạo bởi tools/seed_demo_data.py",
        },
        "127.0.0.1",
    )
    return int(result["id"])


def build_demo_data(db: DatabaseManager, password: str) -> dict[str, int]:
    now = now_iso()
    seed_database(db)
    _reset_demo_passwords(db, password)
    _remove_legacy_plan(db)

    subject = db.query_one("SELECT id, code, name FROM subjects WHERE code = 'LTM'")
    if not subject:
        raise RuntimeError("Không tìm thấy học phần LTM sau khi seed")
    subject_id = int(subject["id"])

    sessions = SessionManager()
    user_service = UserService(db, sessions)
    workflow = ExamWorkflowService(db, user_service)
    scheduling = SchedulingSecurityService(db, user_service)

    gv = _actor(_get_user(db, "gv01"), ROLE_GIANG_VIEN)
    pdt = _actor(_get_user(db, "daotao01"), ROLE_DAO_TAO)
    khoa = _actor(_get_user(db, "khoa01"), ROLE_KHOA)
    head = _actor(_get_user(db, "truongkhoa01"), ROLE_TRUONG_KHOA)
    khaothi = _actor(_get_user(db, "khaothi01"), ROLE_KHAO_THI)
    gt = _actor(_get_user(db, "gt01"), ROLE_GIAM_THI)

    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    day_after = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")

    print("  Tạo 3 yêu cầu thi demo...")
    req_main = _create_request(
        db, workflow, gv,
        f"{DEMO_MARK} Lập trình mạng - Ca thi mẫu",
        subject_id, 30, tomorrow, "08:00", 25, 2,
    )
    req_head = _create_request(
        db, workflow, gv,
        f"{DEMO_MARK} Lập trình mạng - Chờ Trưởng Khoa duyệt",
        subject_id, 45, tomorrow, "14:00", 25, 2,
    )
    req_pdt = _create_request(
        db, workflow, gv,
        f"{DEMO_MARK} Lập trình mạng - Chờ Phòng Đào tạo duyệt",
        subject_id, 45, day_after, "09:00", 25, 2,
    )

    quotas = {"de": 60, "tb": 40, "kho": 20}
    for request_id in (req_main, req_head, req_pdt):
        count = db.query_one(
            "SELECT COUNT(*) AS cnt FROM exam_request_bank_questions WHERE request_id = ?",
            (request_id,),
        )["cnt"]
        if count < 100:
            _link_and_classify(db, workflow, gv, request_id, subject_id, quotas)
    print("  Đã liên kết 120 câu hỏi và xác nhận độ khó cho từng yêu cầu.")

    # --- Yêu cầu chờ Phòng Đào tạo duyệt (giữ nguyên) ---------------------
    req_pdt_status = db.query_one(
        "SELECT status FROM exam_requests WHERE id = ?", (req_pdt,)
    )["status"]
    print(f"  Yêu cầu chờ PĐT duyệt: #{req_pdt} ({req_pdt_status})")

    # --- Yêu cầu chờ Trưởng Khoa duyệt đề --------------------------------
    if db.query_one("SELECT status FROM exam_requests WHERE id = ?", (req_head,))["status"] == "CHO_PDT_DUYET":
        workflow.approve(pdt, {"request_id": req_head}, "127.0.0.1")
    if db.query_one("SELECT status FROM exam_requests WHERE id = ?", (req_head,))["status"] == "DA_DUYET":
        workflow.generate_papers(
            khoa, {"request_id": req_head, "so_cau": 25, "so_de": 2}, "127.0.0.1"
        )
    if db.query_one("SELECT status FROM exam_requests WHERE id = ?", (req_head,))["status"] == "DA_TAO_DE":
        has_pending = db.query_one(
            "SELECT COUNT(*) AS cnt FROM exam_papers WHERE request_id = ? "
            "AND status = 'PENDING_HEAD_APPROVAL'",
            (req_head,),
        )["cnt"]
        if not has_pending:
            workflow.submit_papers_for_approval(
                khoa, {"request_id": req_head}, "127.0.0.1"
            )
    print(f"  Yêu cầu chờ Trưởng Khoa duyệt: #{req_head}")

    # --- Yêu cầu chạy trọn luồng tới ca thi ------------------------------
    status = db.query_one("SELECT status FROM exam_requests WHERE id = ?", (req_main,))["status"]
    if status == "CHO_PDT_DUYET":
        workflow.approve(pdt, {"request_id": req_main}, "127.0.0.1")
    status = db.query_one("SELECT status FROM exam_requests WHERE id = ?", (req_main,))["status"]
    if status == "DA_DUYET":
        workflow.generate_papers(
            khoa, {"request_id": req_main, "so_cau": 25, "so_de": 2}, "127.0.0.1"
        )
    status = db.query_one("SELECT status FROM exam_requests WHERE id = ?", (req_main,))["status"]
    if status == "DA_TAO_DE":
        pending = db.query_one(
            "SELECT COUNT(*) AS cnt FROM exam_papers WHERE request_id = ? "
            "AND status = 'PENDING_HEAD_APPROVAL'",
            (req_main,),
        )["cnt"]
        if pending:
            workflow.submit_papers_for_approval(khoa, {"request_id": req_main}, "127.0.0.1")
        approved = db.query_one(
            "SELECT COUNT(*) AS cnt FROM exam_papers WHERE request_id = ? AND status = 'APPROVED'",
            (req_main,),
        )["cnt"]
        if not approved:
            workflow.approve_papers(head, {"request_id": req_main, "comment": "Duyệt bộ đề demo"}, "127.0.0.1")
    state = db.query_one(
        "SELECT status, handover_state FROM exam_requests WHERE id = ?", (req_main,)
    )
    if state["status"] == "DA_TAO_DE" and state["handover_state"] == "NOT_SENT":
        sent = workflow.send_to_khaothi(khoa, {"request_id": req_main}, "127.0.0.1")
        exam_id = int(sent["exam_ids"][0])
        scheduling.accept_handover(khaothi, {"request_id": req_main}, "127.0.0.1")
    else:
        linked = db.query_one(
            "SELECT rp.exam_id FROM exam_request_papers rp "
            "JOIN exam_papers p ON p.id = rp.paper_id WHERE p.request_id = ? LIMIT 1",
            (req_main,),
        )
        exam_id = int(linked["exam_id"]) if linked else 0
        if db.query_one(
            "SELECT handover_state FROM exam_requests WHERE id = ?", (req_main,)
        )["handover_state"] == "PENDING":
            scheduling.accept_handover(khaothi, {"request_id": req_main}, "127.0.0.1")

    if not exam_id:
        raise RuntimeError("Không xác định được đề thi đã bàn giao cho yêu cầu chính")

    plan = db.query_one("SELECT id FROM exam_plans WHERE request_id = ?", (req_main,))
    if plan:
        plan_id = int(plan["id"])
    else:
        planned_at = _demo_scheduled_at()
        created_plan = scheduling.create_plan(
            khaothi,
            {
                "name": DEMO_PLAN_NAME,
                "subject_id": subject_id,
                "exam_id": exam_id,
                "request_id": req_main,
                "scheduled_at": planned_at,
                "duration_minutes": 30,
                "expected_candidates": len(DEMO_STUDENTS),
            },
            "127.0.0.1",
        )
        plan_id = int(created_plan["id"])
    print(f"  Kế hoạch thi demo: #{plan_id} - {DEMO_PLAN_NAME}")

    gt_user = _get_user(db, "gt01")
    session = db.query_one(
        "SELECT id FROM exam_sessions WHERE plan_id = ? AND session_name = ?",
        (plan_id, DEMO_SESSION_NAME),
    )
    if session:
        session_id = int(session["id"])
    else:
        room = scheduling.assign_room(
            khaothi,
            {
                "plan_id": plan_id,
                "room_name": DEMO_ROOM_NAME,
                "capacity": 40,
                "session_name": DEMO_SESSION_NAME,
                "proctor_id": int(gt_user["id"]),
            },
            "127.0.0.1",
        )
        session_id = int(room["session_id"])
    print(f"  Ca thi demo: #{session_id} - {DEMO_SESSION_NAME} (giám thị gt01)")

    registered = db.query_one(
        "SELECT COUNT(*) AS cnt FROM exam_registrations WHERE exam_session_id = ?",
        (session_id,),
    )["cnt"]
    if registered < len(DEMO_STUDENTS):
        scheduling.import_candidates(
            khaothi,
            {"exam_session_id": session_id, "usernames": DEMO_STUDENTS},
            "127.0.0.1",
        )
    scheduling.assign_exam_codes(
        khaothi, {"exam_session_id": session_id, "mode": "sequential"}, "127.0.0.1"
    )
    scheduling.lock_session_config(khaothi, {"exam_session_id": session_id}, "127.0.0.1")

    return {
        "request_main": req_main,
        "request_head": req_head,
        "request_pdt": req_pdt,
        "plan_id": plan_id,
        "session_id": session_id,
        "exam_id": exam_id,
    }


def _print_summary(db: DatabaseManager, result: dict[str, int], password: str) -> None:
    counts = {}
    for table in (
        "users",
        "subjects",
        "question_bank",
        "exam_requests",
        "exam_papers",
        "exam_plans",
        "exam_sessions",
        "exam_registrations",
        "exam_codes",
        "question_classifications",
    ):
        counts[table] = db.query_one(f"SELECT COUNT(*) AS cnt FROM {table}")["cnt"]
    print("\n=== DỮ LIỆU DEMO ĐÃ SẴN SÀNG ===")
    print(f"  Tài khoản: {counts['users']}  |  Học phần: {counts['subjects']}  |  Câu hỏi: {counts['question_bank']}")
    print(
        f"  Yêu cầu thi: {counts['exam_requests']}  |  Bộ đề: {counts['exam_papers']}  |  "
        f"Đã phân loại: {counts['question_classifications']}"
    )
    print(
        f"  Kế hoạch: {counts['exam_plans']}  |  Ca thi: {counts['exam_sessions']}  |  "
        f"Thí sinh trong ca: {counts['exam_registrations']}  |  Mã đề: {counts['exam_codes']}"
    )
    print("\n  Yêu cầu chính (đã tới ca thi): #%d" % result["request_main"])
    print("  Yêu cầu chờ Trưởng Khoa duyệt đề: #%d" % result["request_head"])
    print("  Yêu cầu chờ Phòng Đào tạo duyệt: #%d" % result["request_pdt"])
    print("  Ca thi mẫu: #%d (PENDING, đã khóa cấu hình, sẵn sàng cho gt01 mở)" % result["session_id"])
    print("\n  Mật khẩu demo cho TẤT CẢ tài khoản seed: %s" % password)
    print("  Đăng nhập nhanh: admin | daotao01 | khoa01 | truongkhoa01 | khaothi01 | gv01 | gt01 | sv001..sv030")
    print("  Gợi ý: dùng gt01 để mở ca, sv001..sv010 để thi, các vai trò còn lại để xem luồng duyệt.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tạo dữ liệu demo đầy đủ cho DAU Online Exam")
    parser.add_argument("--db", default=str(DB_PATH), help="Đường dẫn CSDL (mặc định data/exam.db)")
    parser.add_argument("--reset", action="store_true", help="Sao lưu và tạo lại CSDL sạch trước khi seed")
    parser.add_argument("--password", default=DEMO_PASSWORD, help="Mật khẩu demo dùng chung")
    args = parser.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

    db_path = Path(args.db)
    if args.reset:
        print(f"Tạo lại CSDL demo: {db_path}")
        _backup_and_reset(db_path)
    else:
        print(f"Cập nhật CSDL demo (không xoá dữ liệu): {db_path}")

    db = DatabaseManager(db_path)
    try:
        result = build_demo_data(db, args.password)
        generate_sample_files(SAMPLES_DIR)
        _print_summary(db, result, args.password)
    finally:
        db.close_all()
    print(f"\nFile mẫu import: {SAMPLES_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
