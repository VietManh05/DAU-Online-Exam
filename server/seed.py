"""Khởi tạo dữ liệu mẫu chuẩn cho Demo và Kiểm thử (Task 4.4 & 8.2)."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import docx
import openpyxl

from common.constants import (
    ALL_ROLES,
    DB_PATH,
    ROLE_ADMIN,
    ROLE_DAO_TAO,
    ROLE_GIAM_THI,
    ROLE_GIANG_VIEN,
    ROLE_KHOA,
    ROLE_TRUONG_KHOA,
    ROLE_KHAO_THI,
    ROLE_SINH_VIEN,
    SAMPLES_DIR,
)
from common.utils import normalize_question_text, now_iso
from server.db_manager import DatabaseManager
from server.services.subject_exam_service import calc_quota, fisher_yates_shuffle
from server.services.user_service import hash_password

ROLE_NAMES = {
    ROLE_ADMIN: "Quản trị hệ thống",
    ROLE_DAO_TAO: "Phòng Đào tạo",
    ROLE_KHOA: "Khoa",
    ROLE_TRUONG_KHOA: "Trưởng Khoa",
    ROLE_KHAO_THI: "Phòng Khảo thí",
    ROLE_GIANG_VIEN: "Giảng viên",
    ROLE_GIAM_THI: "Giám thị coi thi",
    ROLE_SINH_VIEN: "Sinh viên",
}


def generate_sample_files(samples_dir: Path = SAMPLES_DIR) -> None:
    """Tạo bộ file mẫu (.xlsx, .csv, .docx) 15 câu hỏi để demo gửi file qua TCP socket."""
    samples_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for i in range(1, 16):
        diff = "Dễ" if i <= 7 else ("TB" if i <= 12 else "Khó")
        ans = ["A", "B", "C", "D"][(i - 1) % 4]
        rows.append([
            i,
            f"Câu mẫu nhập file số {i}: Giao thức TCP đảm bảo truyền dữ liệu ở tầng nào của mô hình OSI?",
            "Tầng Giao vận (Transport)" if ans == "A" else "Tầng Vật lý (Physical)",
            "Tầng Giao vận (Transport)" if ans == "B" else "Tầng Liên kết dữ liệu",
            "Tầng Giao vận (Transport)" if ans == "C" else "Tầng Mạng (Network)",
            "Tầng Giao vận (Transport)" if ans == "D" else "Tầng Ứng dụng (Application)",
            ans,
            diff,
            "TCP/IP",
        ])

    # 1. XLSX 15 câu
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "CauHoiMau"
    ws.append(["STT", "Câu hỏi", "A", "B", "C", "D", "Đáp án đúng", "Mức độ", "Chủ đề"])
    for r in rows:
        ws.append(r)
    wb.save(samples_dir / "cau_hoi_mau_15.xlsx")

    # 2. CSV 15 câu
    with open(samples_dir / "cau_hoi_mau_15.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["STT", "Câu hỏi", "A", "B", "C", "D", "Đáp án đúng", "Mức độ", "Chủ đề"])
        w.writerows(rows)

    # 3. DOCX dạng bảng 15 câu
    doc_tbl = docx.Document()
    doc_tbl.add_heading("Ngân hàng câu hỏi mẫu (15 câu - Bảng)", level=1)
    tbl = doc_tbl.add_table(rows=1, cols=9)
    hdr = tbl.rows[0].cells
    for idx, text in enumerate(["STT", "Câu hỏi", "A", "B", "C", "D", "Đáp án đúng", "Mức độ", "Chủ đề"]):
        hdr[idx].text = text
    for r in rows:
        cells = tbl.add_row().cells
        for idx, val in enumerate(r):
            cells[idx].text = str(val)
    doc_tbl.save(samples_dir / "cau_hoi_mau_15_bang.docx")

    # 4. DOCX dạng văn bản 15 câu
    doc_txt = docx.Document()
    doc_txt.add_heading("Ngân hàng câu hỏi mẫu (15 câu - Văn bản)", level=1)
    for r in rows:
        doc_txt.add_paragraph(f"Câu {r[0]}. {r[1]}")
        doc_txt.add_paragraph(f"A. {r[2]}")
        doc_txt.add_paragraph(f"B. {r[3]}")
        doc_txt.add_paragraph(f"C. {r[4]}")
        doc_txt.add_paragraph(f"D. {r[5]}")
        doc_txt.add_paragraph(f"Đáp án: {r[6]}")
        doc_txt.add_paragraph(f"Mức độ: {r[7]}")
        doc_txt.add_paragraph("")
    doc_txt.save(samples_dir / "cau_hoi_mau_15_vanban.docx")

    # 5. CSV & XLSX sinh viên mẫu
    sv_rows = [
        [idx, f"21512290{idx:02d}", f"Sinh viên Nhập File {idx:02d}", "21CT1", "CNTT", f"svnhap{idx:02d}@dau.edu.vn"]
        for idx in range(1, 6)
    ]
    with open(samples_dir / "sinh_vien_mau.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["STT", "Mã SV", "Họ tên", "Lớp", "Khoa", "Email"])
        w.writerows(sv_rows)

    wb_sv = openpyxl.Workbook()
    ws_sv = wb_sv.active
    ws_sv.title = "SinhVienMau"
    ws_sv.append(["STT", "Mã SV", "Họ tên", "Lớp", "Khoa", "Email"])
    for sr in sv_rows:
        ws_sv.append(sr)
    wb_sv.save(samples_dir / "sinh_vien_mau.xlsx")

    # 6. XLSX giảng viên mẫu
    wb_gv = openpyxl.Workbook()
    ws_gv = wb_gv.active
    ws_gv.title = "GiangVienMau"
    ws_gv.append(["STT", "Mã GV", "Họ tên", "Bộ môn", "Khoa", "Email"])
    for idx in range(1, 4):
        ws_gv.append([idx, f"GV10{idx}", f"Giảng viên Nhập File {idx:02d}", "Mạng máy tính", "Công nghệ thông tin", f"gvnhap{idx:02d}@dau.edu.vn"])
    wb_gv.save(samples_dir / "giang_vien_mau.xlsx")

    # 7. 3 file Excel mẫu theo 3 mức độ (Dễ / Vừa / Khó) cho Khoa
    for fname, label, count in (
        ("cau_hoi_de_mau.xlsx", "Dễ", 15),
        ("cau_hoi_vua_mau.xlsx", "TB", 10),
        ("cau_hoi_kho_mau.xlsx", "Khó", 5),
    ):
        wb_lvl = openpyxl.Workbook()
        ws_lvl = wb_lvl.active
        ws_lvl.title = label
        ws_lvl.append(["STT", "Câu hỏi", "A", "B", "C", "D", "Đáp án đúng", "Mức độ"])
        for i in range(1, count + 1):
            ans = ["A", "B", "C", "D"][(i - 1) % 4]
            ws_lvl.append([
                i,
                f"Câu {label} mẫu số {i}: Giao thức nào hoạt động ổn định theo hướng kết nối?",
                "TCP" if ans == "A" else "UDP",
                "TCP" if ans == "B" else "ICMP",
                "TCP" if ans == "C" else "ARP",
                "TCP" if ans == "D" else "RIP",
                ans,
                label,
            ])
        wb_lvl.save(samples_dir / fname)


def seed_database(db: DatabaseManager) -> None:
    """Nạp dữ liệu khởi tạo (idempotent) vào SQLite."""
    db.init_schema()
    now = now_iso()
    pw_hash = hash_password("123456")

    with db.transaction() as conn:
        # 1. 6 vai trò
        for code in ALL_ROLES:
            conn.execute(
                "INSERT OR IGNORE INTO roles (code, name, description) VALUES (?, ?, ?)",
                (code, ROLE_NAMES[code], ROLE_NAMES[code]),
            )

        role_map = {r["code"]: r["id"] for r in conn.execute("SELECT id, code FROM roles").fetchall()}

        # 2. Tài khoản cán bộ + giảng viên + giám thị
        staff = [
            ("admin", "Quản trị viên Hệ thống", "admin@dau.edu.vn", ROLE_ADMIN, 0),
            ("daotao01", "Cán bộ Phòng Đào tạo", "daotao01@dau.edu.vn", ROLE_DAO_TAO, 0),
            ("khoa", "Cán bộ Khoa", "khoa@dau.edu.vn", ROLE_KHOA, 0),
            ("khoa01", "Cán bộ Khoa CNTT", "khoa01@dau.edu.vn", ROLE_KHOA, 0),
            ("truongkhoa01", "Trưởng Khoa Công nghệ thông tin", "truongkhoa01@dau.edu.vn", ROLE_TRUONG_KHOA, 0),
            ("khaothi01", "Cán bộ Phòng Khảo thí", "khaothi01@dau.edu.vn", ROLE_KHAO_THI, 0),
            ("gv01", "TS. Nguyễn Văn Giảng", "gv01@dau.edu.vn", ROLE_GIANG_VIEN, 0),
            ("gv02", "ThS. Trần Thị Lan", "gv02@dau.edu.vn", ROLE_GIANG_VIEN, 0),
            ("gt01", "Giám thị Lê Minh Tâm", "gt01@dau.edu.vn", ROLE_GIAM_THI, 0),
        ]
        for uname, fname, email, rcode, is_head in staff:
            conn.execute(
                """
                INSERT OR IGNORE INTO users
                    (username, password_hash, full_name, email, role_id, is_head_of_dept, is_active,
                     must_change_password, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, 1, ?, ?)
                """,
                (uname, pw_hash, fname, email, role_map[rcode], is_head, now, now),
            )
            if rcode == ROLE_GIANG_VIEN:
                u = conn.execute("SELECT id FROM users WHERE username = ?", (uname,)).fetchone()
                conn.execute(
                    "INSERT OR IGNORE INTO lecturers (user_id, lecturer_code, department, faculty) VALUES (?, ?, ?, ?)",
                    (u["id"], uname.upper(), "Mạng máy tính", "Công nghệ thông tin"),
                )

        head = conn.execute("SELECT id FROM users WHERE username='truongkhoa01'").fetchone()
        if head:
            conn.execute(
                "INSERT OR IGNORE INTO head_faculty_scopes (user_id, faculty) VALUES (?, ?)",
                (head["id"], "Công nghệ thông tin"),
            )

        # 3. 30 sinh viên sv001..sv030
        for i in range(1, 31):
            uname = f"sv{i:03d}"
            scode = f"2151220{i:03d}"
            cls = "21CT1" if i <= 15 else "21CT2"
            conn.execute(
                """
                INSERT OR IGNORE INTO users
                    (username, password_hash, full_name, email, role_id, is_head_of_dept, is_active,
                     must_change_password, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 0, 1, 1, ?, ?)
                """,
                (uname, pw_hash, f"Sinh viên DAU {i:03d}", f"{uname}@dau.edu.vn", role_map[ROLE_SINH_VIEN], now, now),
            )
            u = conn.execute("SELECT id FROM users WHERE username = ?", (uname,)).fetchone()
            conn.execute(
                "INSERT OR IGNORE INTO students (user_id, student_code, class_name, faculty) VALUES (?, ?, ?, ?)",
                (u["id"], scode, cls, "Công nghệ thông tin"),
            )

        gv01_id = conn.execute("SELECT id FROM users WHERE username = 'gv01'").fetchone()["id"]
        gv02_id = conn.execute("SELECT id FROM users WHERE username = 'gv02'").fetchone()["id"]

        # 4. 2 học phần gắn theo giảng viên
        subjects = [
            ("LTM", "Lập trình mạng", 3, "Socket TCP/UDP, đa luồng, giao thức tầng ứng dụng", gv01_id, "Mạng máy tính", "Công nghệ thông tin"),
            ("CSDL", "Hệ quản trị Cơ sở dữ liệu", 3, "SQL, Transaction, WAL, lập chỉ mục", gv02_id, "Hệ thống thông tin", "Công nghệ thông tin"),
        ]
        for code, name, credits, desc, lid, dept, fac in subjects:
            conn.execute(
                "INSERT OR IGNORE INTO subjects (code, name, credits, description, lecturer_id, department, faculty, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (code, name, credits, desc, lid, dept, fac, now),
            )
            conn.execute(
                "UPDATE subjects SET lecturer_id = COALESCE(lecturer_id, ?), department = CASE WHEN department='' THEN ? ELSE department END, faculty = CASE WHEN faculty='' THEN ? ELSE faculty END WHERE code = ?",
                (lid, dept, fac, code),
            )

        subj_ltm = conn.execute("SELECT id FROM subjects WHERE code = 'LTM'").fetchone()["id"]
        subj_csdl = conn.execute("SELECT id FROM subjects WHERE code = 'CSDL'").fetchone()["id"]
        kt01_id = conn.execute("SELECT id FROM users WHERE username = 'khaothi01'").fetchone()["id"]
        gt01_id = conn.execute("SELECT id FROM users WHERE username = 'gt01'").fetchone()["id"]

        # 5. 1000 câu hỏi mẫu cho LTM (500 dễ / 300 TB / 200 khó)
        existing_ltm = conn.execute("SELECT COUNT(*) AS cnt FROM question_bank WHERE subject_id = ?", (subj_ltm,)).fetchone()["cnt"]
        if existing_ltm == 0:
            ltm_topics = ["TCP Socket", "Framing gói tin", "Đa luồng", "SQLite WAL", "An toàn mạng"]
            specs = [("de", 500)] + [("tb", 300)] + [("kho", 200)]
            q_num = 1
            for diff, count in specs:
                for _ in range(count):
                    topic = ltm_topics[(q_num - 1) % len(ltm_topics)]
                    content = (
                        f"[LTM-{diff.upper()}-{q_num:03d}] Trong lập trình mạng ({topic}), "
                        f"phương án nào mô tả đúng nguyên lý hoạt động chuẩn của hệ thống Client-Server?"
                    )
                    cur = conn.execute(
                        """
                        INSERT INTO question_bank
                            (subject_id, topic, difficulty, content, normalized_content, created_by, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (subj_ltm, topic, diff, content, normalize_question_text(content), gv01_id, now, now),
                    )
                    qid = cur.lastrowid
                    correct_ord = ((q_num - 1) % 4) + 1
                    opts = [
                        f"Đáp án chuẩn xác về {topic} (câu {q_num})" if k == correct_ord else f"Phương án gây nhiễu {k} cho câu {q_num}"
                        for k in range(1, 5)
                    ]
                    for idx, opt_text in enumerate(opts, start=1):
                        conn.execute(
                            "INSERT INTO question_options (question_id, option_order, content, is_correct) VALUES (?, ?, ?, ?)",
                            (qid, idx, opt_text, 1 if idx == correct_ord else 0),
                        )
                    q_num += 1

        # 60 câu cho CSDL
        existing_csdl = conn.execute("SELECT COUNT(*) AS cnt FROM question_bank WHERE subject_id = ?", (subj_csdl,)).fetchone()["cnt"]
        if existing_csdl == 0:
            q_num = 1
            for diff, count in [("de", 30), ("tb", 18), ("kho", 12)]:
                for _ in range(count):
                    content = f"[CSDL-{diff.upper()}-{q_num:03d}] Đặc tính ACID và chế độ WAL trong SQLite đảm bảo điều gì?"
                    cur = conn.execute(
                        """
                        INSERT INTO question_bank
                            (subject_id, topic, difficulty, content, normalized_content, created_by, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (subj_csdl, "Transaction & WAL", diff, content, normalize_question_text(content), gv01_id, now, now),
                    )
                    qid = cur.lastrowid
                    correct_ord = ((q_num - 1) % 4) + 1
                    for idx in range(1, 5):
                        txt = f"Đảm bảo toàn vẹn giao dịch (đúng - {q_num})" if idx == correct_ord else f"Phương án sai {idx} ({q_num})"
                        conn.execute(
                            "INSERT INTO question_options (question_id, option_order, content, is_correct) VALUES (?, ?, ?, ?)",
                            (qid, idx, txt, 1 if idx == correct_ord else 0),
                        )
                    q_num += 1

        # 6. Tạo 1 đề thi mẫu 20 câu (10 dễ / 6 TB / 4 khó) đã duyệt + 2 mã đề + 1 ca thi PENDING sẵn sàng cho demo nhanh
        existing_plan = conn.execute("SELECT id FROM exam_plans LIMIT 1").fetchone()
        if not existing_plan:
            quota = calc_quota(20)
            selected_ids: list[int] = []
            for diff in ("de", "tb", "kho"):
                pool = conn.execute(
                    "SELECT id FROM question_bank WHERE subject_id = ? AND difficulty = ? LIMIT ?",
                    (subj_ltm, diff, quota[diff]),
                ).fetchall()
                selected_ids.extend([r["id"] for r in pool])

            cur_ex = conn.execute(
                """
                INSERT INTO exams (subject_id, title, total_questions, duration_minutes,
                                   easy_count, medium_count, hard_count, status, version_no,
                                   created_by, approved_by, review_note, created_at, updated_at)
                VALUES (?, ?, 20, 30, ?, ?, ?, 'LOCKED', 1, ?, ?, 'Đã duyệt & bàn giao mẫu', ?, ?)
                """,
                (subj_ltm, "Đề thi mẫu Lập trình mạng (20 câu)", quota["de"], quota["tb"], quota["kho"], gv01_id, gv01_id, now, now),
            )
            exam_id = cur_ex.lastrowid
            for pos, qid in enumerate(selected_ids, start=1):
                conn.execute(
                    "INSERT INTO exam_questions (exam_id, question_id, position, points) VALUES (?, ?, ?, ?)",
                    (exam_id, qid, pos, 0.5),
                )
            conn.execute(
                "INSERT INTO handover_logs (exam_id, from_user_id, to_user_id, note, handed_over_at) VALUES (?, ?, ?, ?, ?)",
                (exam_id, gv01_id, kt01_id, "Bàn giao dữ liệu seed mẫu", now),
            )

            # Sinh 2 mã đề 101, 102
            code_ids: list[int] = []
            for code_str in ("101", "102"):
                cur_c = conn.execute(
                    "INSERT INTO exam_codes (exam_id, code, created_by, created_at) VALUES (?, ?, ?, ?)",
                    (exam_id, code_str, kt01_id, now),
                )
                ec_id = cur_c.lastrowid
                code_ids.append(ec_id)
                for disp, qid in enumerate(fisher_yates_shuffle(selected_ids), start=1):
                    opts = conn.execute(
                        "SELECT id, is_correct, content FROM question_options WHERE question_id = ? ORDER BY option_order",
                        (qid,),
                    ).fetchall()
                    question_row = conn.execute(
                        "SELECT content, topic FROM question_bank WHERE id=?",
                        (qid,),
                    ).fetchone()
                    correct_opt = next(o["id"] for o in opts if o["is_correct"] == 1)
                    shuffled_opts = [o["id"] for o in fisher_yates_shuffle(list(opts))]
                    options_by_id = {int(o["id"]): o for o in opts}
                    options_snapshot = [
                        {
                            "option_id": int(option_id),
                            "content": str(options_by_id[int(option_id)]["content"]),
                        }
                        for option_id in shuffled_opts
                    ]
                    conn.execute(
                        """
                        INSERT INTO exam_code_questions
                            (exam_code_id, question_id, display_order, option_order_json, correct_option_id, points,
                             question_content, question_topic, options_snapshot)
                        VALUES (?, ?, ?, ?, ?, 0.5, ?, ?, ?)
                        """,
                        (
                            ec_id, qid, disp, json.dumps(shuffled_opts), correct_opt,
                            question_row["content"] if question_row else "",
                            question_row["topic"] if question_row else "",
                            json.dumps(options_snapshot, ensure_ascii=False),
                        ),
                    )

            cur_pl = conn.execute(
                """
                INSERT INTO exam_plans (name, subject_id, exam_id, scheduled_at, duration_minutes, expected_candidates, status, created_by, created_at)
                VALUES (?, ?, ?, ?, 30, 10, 'READY', ?, ?)
                """,
                ("Kỳ thi Demo Lập trình mạng - DAU", subj_ltm, exam_id, now, kt01_id, now),
            )
            plan_id = cur_pl.lastrowid
            cur_rm = conn.execute(
                "INSERT INTO exam_rooms (plan_id, room_name, capacity) VALUES (?, 'Phòng máy PM-301', 40)",
                (plan_id,),
            )
            room_id = cur_rm.lastrowid
            cur_ss = conn.execute(
                """
                INSERT INTO exam_sessions (plan_id, room_id, session_name, proctor_id, status, config_locked, results_published, created_at)
                VALUES (?, ?, 'Ca 1 - Phòng PM-301 (Demo sẵn sàng)', ?, 'PENDING', 1, 0, ?)
                """,
                (plan_id, room_id, gt01_id, now),
            )
            session_id = cur_ss.lastrowid

            # Gán sv001..sv010 vào ca thi mẫu
            for idx in range(1, 11):
                sv = conn.execute("SELECT id FROM users WHERE username = ?", (f"sv{idx:03d}",)).fetchone()
                ec_id = code_ids[(idx - 1) % len(code_ids)]
                conn.execute(
                    """
                    INSERT INTO exam_registrations (exam_session_id, student_id, seat_no, exam_code_id, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (session_id, sv["id"], idx, ec_id, now),
                )


def main() -> int:
    db = DatabaseManager(DB_PATH)
    seed_database(db)
    generate_sample_files(SAMPLES_DIR)
    db.close_all()
    print(f"Đã khởi tạo CSDL mẫu thành công tại: {DB_PATH}")
    print(f"Đã tạo các file mẫu import tại: {SAMPLES_DIR}")
    print("Tài khoản demo (mật khẩu chung: 123456):")
    print("  admin / daotao01 / khoa01 / truongkhoa01 / khaothi01 / gv01 / gv02 / gt01 / sv001..sv030")
    return 0


if __name__ == "__main__":
    sys.exit(main())
