"""Kiểm thử end-to-end qua TCP Socket cho toàn bộ luồng nghiệp vụ mới của 6 vai trò."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from openpyxl import Workbook
import pytest

from client.socket_client import ClientError, SocketClient
from tests.socket_test_support import login_test
from common.constants import SAMPLES_DIR
from common.protocol import ACTIONS, ERR
from common.utils import now_utc
from server.db_manager import DatabaseManager
from server.seed import generate_sample_files, seed_database
from server.socket_server import SocketServer


def _make_level_xlsx(path: Path, prefix: str, count: int, with_diff_col: bool = False) -> None:
    wb = Workbook()
    ws = wb.active
    if with_diff_col:
        ws.append(["STT", "Câu hỏi", "A", "B", "C", "D", "Đáp án đúng", "Mức độ"])
    else:
        ws.append(["STT", "Câu hỏi", "A", "B", "C", "D", "Đáp án đúng"])
    for i in range(1, count + 1):
        row = [i, f"{prefix} câu số {i}", "Đáp án đúng A", "Nhiễu B", "Nhiễu C", "Nhiễu D", "A"]
        if with_diff_col:
            row.append("Dễ")
        ws.append(row)
    wb.save(path)


def test_full_role_workflows_over_tcp(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "new_flow.db")
    seed_database(db)
    generate_sample_files(tmp_path / "samples")
    proctor_record = db.query_one("SELECT password_hash, role_id FROM users WHERE username='gt01'")
    now = now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
    proctor_id = db.execute(
        """INSERT INTO users
           (username, password_hash, full_name, email, role_id, is_head_of_dept, is_active, created_at, updated_at)
           VALUES ('gt99', ?, 'Giám thị kiểm thử', 'gt99-test@dau.edu.vn', ?, 0, 1, ?, ?)""",
        (proctor_record["password_hash"], proctor_record["role_id"], now, now),
    )
    student_record = db.query_one("SELECT password_hash, role_id FROM users WHERE username='sv001'")
    for username, student_code in (("sv998", "2199998"), ("sv997", "2199997")):
        student_id = db.execute(
            """INSERT INTO users
               (username, password_hash, full_name, email, role_id, is_head_of_dept, is_active, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, 0, 1, ?, ?)""",
            (username, student_record["password_hash"], username, f"{username}@dau.edu.vn", student_record["role_id"], now, now),
        )
        db.execute(
            "INSERT INTO students (user_id, student_code, class_name, faculty) VALUES (?, ?, 'E2E', 'Công nghệ thông tin')",
            (student_id, student_code),
        )
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()

    try:
        # 1. ADMIN mới: giám sát Client - Server & quản lý tài khoản
        c_admin = SocketClient()
        c_admin.connect("127.0.0.1", srv.port)
        login_test(c_admin, "admin", "123456")
        cs_status = c_admin.request(ACTIONS.CLIENT_SERVER_STATUS, {})
        assert cs_status["client_count"] >= 1
        assert any(cl["username"] == "admin" for cl in cs_status["clients"])

        # 2. Phòng Đào tạo: nhập file Excel Giảng viên & tải file Excel mẫu
        c_pdt = SocketClient()
        c_pdt.connect("127.0.0.1", srv.port)
        login_test(c_pdt, "daotao01", "123456")

        gv_xlsx = tmp_path / "gv_import.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.append(["STT", "Mã GV", "Họ tên", "Bộ môn", "Khoa", "Email"])
        ws.append([1, "GV901", "TS. Lê Văn Mới", "Kỹ thuật phần mềm", "Công nghệ thông tin", "gv901@dau.edu.vn"])
        wb.save(gv_xlsx)
        imp_gv = c_pdt.upload_file(str(gv_xlsx), purpose="LECTURER_IMPORT")
        assert imp_gv["imported"] == 1

        # PĐT không được sửa/xóa ADMIN
        admin_row = db.query_one("SELECT id FROM users WHERE username = 'admin'")
        with pytest.raises(ClientError) as exc_forbid:
            c_pdt.request(ACTIONS.USER_DELETE, {"user_id": admin_row["id"]})
        assert exc_forbid.value.code == ERR.FORBIDDEN

        # Tải file Excel mẫu từ server
        dl_sample = tmp_path / "downloaded_gv_sample.xlsx"
        c_pdt.download_report(ACTIONS.DOWNLOAD_SAMPLE_FILE, {"file_name": "giang_vien_mau.xlsx"}, str(dl_sample))
        assert dl_sample.exists() and dl_sample.stat().st_size > 0

        # 3. Giảng viên mới đăng nhập, đẩy câu hỏi trực tiếp & đăng ký kỳ thi đủ trường
        c_gv = SocketClient()
        c_gv.connect("127.0.0.1", srv.port)
        login_test(c_gv, "gv901", "123456")

        # Khoa tạo môn học gắn cho GV901
        c_khoa = SocketClient()
        c_khoa.connect("127.0.0.1", srv.port)
        login_test(c_khoa, "khoa", "123456")
        gv901_row = db.query_one("SELECT id FROM users WHERE username = 'gv901'")
        subj = c_khoa.request(
            ACTIONS.SUBJECT_CREATE,
            {"code": "KTPM", "name": "Kiểm thử phần mềm", "credits": 3, "lecturer_id": gv901_row["id"]},
        )
        subj_id = subj["id"]

        # GV gửi yêu cầu kèm ngân hàng câu hỏi -> PĐT duyệt
        reg = c_gv.request(
            ACTIONS.CREATE_EXAM_REQUEST,
            {
                "subject_id": subj_id,
                "title": "Thi cuối kỳ KTPM",
                "semester": "1",
                "academic_year": "2026-2027",
                "expected_student_count": 2,
                "expected_question_count": 25,
                "expected_paper_count": 2,
                "duration_minutes": 45,
                "suggested_exam_date": "2026-12-25",
                "suggested_start_time": "08:00",
            },
        )
        assert reg["status"] == "CHO_PDT_DUYET"
        gv_q_file = tmp_path / "gv_request_bank.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.append(["STT", "Nội dung", "A", "B", "C", "D", "Đáp án đúng", "Mức độ"])
        for i in range(1, 51):
            difficulty = "Dễ" if i <= 26 else ("TB" if i <= 40 else "Khó")
            ws.append([i, f"Câu KTPM {i}", "Đúng", "Sai B", "Sai C", "Sai D", "A", difficulty])
        wb.save(gv_q_file)
        bank = c_gv.upload_file(
            str(gv_q_file),
            purpose="UPLOAD_BANK",
            params={"subject_id": subj_id, "request_id": reg["id"]},
        )
        assert bank["verified"] is True and bank["imported"] == 50
        for question in db.query_all(
            """SELECT q.id, q.difficulty FROM question_bank q
               JOIN exam_request_bank_questions rbq ON rbq.question_id=q.id
               WHERE rbq.request_id=?""",
            (reg["id"],),
        ):
            c_gv.request(
                ACTIONS.QUESTION_CLASSIFICATION_MANUAL_SET,
                {"question_id": question["id"], "confirmed_difficulty": question["difficulty"]},
            )
        c_pdt.request(ACTIONS.APPROVE_EXAM, {"request_id": reg["id"]})

        # Khoa tạo đề từ ngân hàng đã gắn với yêu cầu, Trưởng Khoa duyệt và khóa phiên bản.
        generated = c_khoa.request(
            ACTIONS.GENERATE_PAPERS,
            {"request_id": reg["id"], "so_cau": 25, "so_de": 2},
        )
        assert generated["status"] == "DA_TAO_DE"
        assert len(generated["papers"]) == 2
        c_khoa.request(ACTIONS.SUBMIT_PAPERS_FOR_APPROVAL, {"request_id": reg["id"]})
        c_khoa.logout()
        login_test(c_khoa, "truongkhoa01", "123456")
        approved = c_khoa.request(ACTIONS.APPROVE_PAPERS, {"request_id": reg["id"], "comment": "Đạt yêu cầu"})
        assert approved["approved_papers"] == 2
        c_khoa.logout()
        login_test(c_khoa, "khoa", "123456")
        c_khoa.request(ACTIONS.SEND_TO_KHAOTHI, {"request_id": reg["id"]})

        # Khảo thí nhận bộ đề đã khóa và lập lịch gắn đúng yêu cầu.
        c_kt = SocketClient()
        c_kt.connect("127.0.0.1", srv.port)
        login_test(c_kt, "khaothi01", "123456")
        c_kt.request(ACTIONS.HANDOVER_ACCEPT, {"request_id": reg["id"]})
        paper = next(
            item
            for item in c_kt.request(ACTIONS.SCHEDULABLE_PAPERS_LIST, {})["items"]
            if item["request_id"] == reg["id"]
        )

        plan = c_kt.request(
            ACTIONS.PLAN_CREATE,
            {
                "name": "Kỳ thi Cuối kỳ KTPM",
                "subject_id": subj_id,
                "request_id": reg["id"],
                "exam_id": paper["exam_id"],
                "scheduled_at": (now_utc() - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "duration_minutes": paper["duration_minutes"],
                "expected_candidates": 2,
            },
        )
        room_res = c_kt.request(
            ACTIONS.ROOM_ASSIGN,
            {
                "plan_id": plan["id"],
                "room_name": "PM-401",
                "session_name": "Ca KTPM - PM401",
                "capacity": 40,
                "proctor_id": proctor_id,
            },
        )
        session_id = room_res["session_id"]
        candidates = c_kt.request(
            ACTIONS.CANDIDATE_IMPORT,
            {"exam_session_id": session_id, "usernames": ["sv998", "sv997"]},
        )
        assert candidates["added"] == 2
        c_kt.request(ACTIONS.ASSIGN_EXAM_CODES, {"exam_session_id": session_id})

        # 6. Chỉ sau khi Giám thị mở ca, sinh viên mới được bắt đầu bài thi.
        c_gt = SocketClient()
        c_gt.connect("127.0.0.1", srv.port)
        login_test(c_gt, "gt99", "123456")
        c_gt.request(ACTIONS.SESSION_OPEN, {"exam_session_id": session_id})

        c_sv1 = SocketClient()
        c_sv1.connect("127.0.0.1", srv.port)
        login_test(c_sv1, "sv998", "123456")

        my_exams = c_sv1.request(ACTIONS.LIST_MY_EXAMS, {})
        target = next(it for it in my_exams["items"] if it["exam_session_id"] == session_id)
        assert target["session_status"] == "OPEN"

        # Vào thi sau khi được Giám thị cho phép; đề được xáo trộn theo từng SV.
        join1 = c_sv1.request(ACTIONS.JOIN_EXAM, {"exam_session_id": session_id})
        paper1 = c_sv1.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": session_id})
        assert len(paper1["questions"]) == 25
        assert all(len(q["options"]) == 4 for q in paper1["questions"])

        # SV2 vào thi cùng ca -> nhận thứ tự câu xáo trộn riêng
        c_sv2 = SocketClient()
        c_sv2.connect("127.0.0.1", srv.port)
        login_test(c_sv2, "sv997", "123456")
        join2 = c_sv2.request(ACTIONS.JOIN_EXAM, {"exam_session_id": session_id})
        paper2 = c_sv2.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": session_id})
        assert join1["exam_code"] != join2["exam_code"]
        q_order1 = [q["question_id"] for q in paper1["questions"]]
        q_order2 = [q["question_id"] for q in paper2["questions"]]
        assert q_order1 != q_order2

        # SV1 chọn đáp án và nộp bài
        first_q = paper1["questions"][0]
        c_sv1.request(
            ACTIONS.SAVE_ANSWER,
            {"exam_session_id": session_id, "question_id": first_q["question_id"], "option_id": first_q["options"][0]["option_id"], "seq": 1},
        )
        sub1 = c_sv1.request(ACTIONS.SUBMIT_EXAM, {"exam_session_id": session_id, "answers": []})
        assert sub1["status"] == "SUBMITTED"

        for cl in (c_admin, c_pdt, c_gv, c_khoa, c_kt, c_gt, c_sv1, c_sv2):
            cl.disconnect()
    finally:
        srv.stop()
        db.close_all()
