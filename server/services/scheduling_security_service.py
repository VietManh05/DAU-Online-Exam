"""Dịch vụ lập kế hoạch, phòng thi, danh sách thí sinh, bàn giao đề và sinh mã đề (SUB-04, SUB-05)."""

from __future__ import annotations

import json
import logging
import re
from datetime import timedelta
from typing import Any

from common.constants import ROLE_GIAM_THI, ROLE_KHAO_THI
from common.protocol import ERR, ProtocolError
from common.utils import now_iso, parse_iso
from server.db_manager import DatabaseManager
from server.services.subject_exam_service import fisher_yates_shuffle
from server.services.user_service import UserService
from server.session_middleware import SessionInfo

logger = logging.getLogger("dau.server.scheduling")

_NO_SHUFFLE_OPTION_RE = re.compile(
    r"(cả\s+(a|b|c|2|3|hai|ba)|tất\s+cả\s+(đều\s+đúng|đều\s+sai|các\s+(đáp\s+án|phương\s+án|câu))|all\s+of\s+the\s+above|none\s+of\s+the\s+above)",
    re.IGNORECASE,
)


def _should_keep_option_order(options: list[dict[str, Any]]) -> bool:
    """Không đảo thứ tự đáp án nếu có phương án phụ thuộc vị trí như 'Cả A và B đúng'."""
    return any(_NO_SHUFFLE_OPTION_RE.search(opt["content"]) for opt in options)


class SchedulingSecurityService:
    """Quản lý kế hoạch, phòng/ca thi, thí sinh, bàn giao đề, sinh mã đề và khóa cấu hình."""

    def __init__(self, db: DatabaseManager, user_service: UserService) -> None:
        self.db = db
        self.user_service = user_service

    def create_plan(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        name = str(data.get("name", "")).strip()
        subject_id = int(data.get("subject_id", 0))
        exam_id = data.get("exam_id")
        scheduled_at = str(data.get("scheduled_at", "")).strip() or now_iso()
        duration = int(data.get("duration_minutes", 60))
        expected = int(data.get("expected_candidates", 30))
        request_id = data.get("request_id")
        if request_id is not None:
            request_id = int(request_id)
            request = self.db.query_one("SELECT id, subject_id, status FROM exam_requests WHERE id=?", (request_id,))
            if not request:
                raise ProtocolError(ERR.INVALID_PARAM, "Yêu cầu thi không tồn tại")
            if request["subject_id"] != subject_id:
                raise ProtocolError(ERR.INVALID_PARAM, "Yêu cầu thi không thuộc học phần đã chọn")
            if request["status"] not in ("DA_XEP_LICH", "DA_TAO_DE"):
                raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu thi chưa ở trạng thái cho phép xếp lịch")

        if not name or subject_id <= 0 or duration <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu tên kế hoạch, học phần hoặc thời lượng")
        if not self.db.query_one("SELECT id FROM subjects WHERE id = ?", (subject_id,)):
            raise ProtocolError(ERR.INVALID_PARAM, "Học phần không tồn tại")

        if exam_id is not None:
            exam_id = int(exam_id)
            exam = self.db.query_one("SELECT id, subject_id, status FROM exams WHERE id = ?", (exam_id,))
            if not exam:
                raise ProtocolError(ERR.INVALID_PARAM, "Đề thi không tồn tại")
            if exam["subject_id"] != subject_id:
                raise ProtocolError(ERR.INVALID_PARAM, "Đề thi không thuộc học phần đã chọn")
            if exam["status"] not in ("APPROVED", "LOCKED"):
                raise ProtocolError(ERR.INVALID_STATE, "Chỉ gắn được đề đã duyệt hoặc đã khóa vào kế hoạch")

        try:
            # Chuẩn hóa định dạng thời gian
            scheduled_norm = parse_iso(scheduled_at.replace(" ", "T")).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError as exc:
            raise ProtocolError(ERR.INVALID_PARAM, f"Thời gian lịch thi không hợp lệ: {scheduled_at}") from exc

        pid = self.db.execute(
            """
            INSERT INTO exam_plans (name, subject_id, exam_id, request_id, scheduled_at, duration_minutes, expected_candidates, status, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'PLANNED', ?, ?)
            """,
            (name, subject_id, exam_id, request_id, scheduled_norm, duration, expected, actor.user_id, now_iso()),
        )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "PLAN_CREATE", "plan", str(pid), name)
        return {"id": pid, "name": name, "scheduled_at": scheduled_norm, "duration_minutes": duration}

    def list_plans(self, data: dict[str, Any]) -> dict[str, Any]:
        rows = self.db.query_all(
            """
            SELECT p.*, s.code AS subject_code, s.name AS subject_name,
                   e.title AS exam_title, e.status AS exam_status,
                   (SELECT COUNT(*) FROM exam_sessions es WHERE es.plan_id = p.id) AS session_count
            FROM exam_plans p
            JOIN subjects s ON s.id = p.subject_id
            LEFT JOIN exams e ON e.id = p.exam_id
            ORDER BY p.id DESC
            """
        )
        return {"items": rows}

    def assign_room(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Tạo phòng thi và ca thi thuộc kế hoạch."""
        plan_id = int(data.get("plan_id", 0))
        room_name = str(data.get("room_name", "")).strip()
        capacity = int(data.get("capacity", 40))
        session_name = str(data.get("session_name", "")).strip() or f"Ca thi - {room_name}"
        proctor_id = data.get("proctor_id")

        plan = self.db.query_one("SELECT * FROM exam_plans WHERE id = ?", (plan_id,))
        if not plan:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy kế hoạch thi")
        if not room_name or capacity <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Tên phòng hoặc sức chứa không hợp lệ")

        target_start = parse_iso(plan["scheduled_at"])
        target_end = target_start + timedelta(minutes=plan["duration_minutes"])
        occupied = self.db.query_all(
            """
            SELECT es.id, es.session_name, p.scheduled_at, p.duration_minutes
            FROM exam_rooms er
            JOIN exam_sessions es ON es.room_id = er.id
            JOIN exam_plans p ON p.id = es.plan_id
            WHERE er.room_name = ? AND es.status IN ('PENDING', 'OPEN')
            """,
            (room_name,),
        )
        for session in occupied:
            other_start = parse_iso(session["scheduled_at"])
            other_end = other_start + timedelta(minutes=session["duration_minutes"])
            if target_start < other_end and other_start < target_end:
                raise ProtocolError(ERR.SCHEDULE_CONFLICT, f"Phòng '{room_name}' đã có ca '{session['session_name']}' trùng giờ")

        if proctor_id is not None:
            proctor_id = int(proctor_id)
            p_user = self.db.query_one(
                "SELECT u.id, r.code AS role_code FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = ?",
                (proctor_id,),
            )
            if not p_user or p_user["role_code"] != ROLE_GIAM_THI:
                raise ProtocolError(ERR.INVALID_PARAM, "Người được phân công không có vai trò Giám thị")

        now = now_iso()
        with self.db.transaction() as conn:
            room = conn.execute(
                "SELECT id FROM exam_rooms WHERE plan_id = ? AND room_name = ?",
                (plan_id, room_name),
            ).fetchone()
            if room:
                room_id = room["id"]
                conn.execute("UPDATE exam_rooms SET capacity = ? WHERE id = ?", (capacity, room_id))
            else:
                cur = conn.execute(
                    "INSERT INTO exam_rooms (plan_id, room_name, capacity) VALUES (?, ?, ?)",
                    (plan_id, room_name, capacity),
                )
                room_id = cur.lastrowid

            cur_s = conn.execute(
                """
                INSERT INTO exam_sessions (plan_id, room_id, session_name, proctor_id, status, created_at)
                VALUES (?, ?, ?, ?, 'PENDING', ?)
                """,
                (plan_id, room_id, session_name, proctor_id, now),
            )
            session_id = cur_s.lastrowid

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "ROOM_ASSIGN", "session", str(session_id),
            f"plan={plan_id}, room={room_name}",
        )
        return {"room_id": room_id, "session_id": session_id, "session_name": session_name}

    def list_sessions(self, data: dict[str, Any]) -> dict[str, Any]:
        plan_id = data.get("plan_id")
        proctor_id = data.get("proctor_id")
        where = ["1=1"]
        params: list[Any] = []
        if plan_id:
            where.append("es.plan_id = ?")
            params.append(int(plan_id))
        if proctor_id:
            where.append("es.proctor_id = ?")
            params.append(int(proctor_id))

        rows = self.db.query_all(
            f"""
            SELECT es.*, p.name AS plan_name, p.scheduled_at, p.duration_minutes, p.exam_id,
                   s.code AS subject_code, s.name AS subject_name,
                   er.room_name, er.capacity,
                   u.full_name AS proctor_name,
                   (SELECT COUNT(*) FROM exam_registrations reg WHERE reg.exam_session_id = es.id) AS candidate_count
            FROM exam_sessions es
            JOIN exam_plans p ON p.id = es.plan_id
            JOIN subjects s ON s.id = p.subject_id
            JOIN exam_rooms er ON er.id = es.room_id
            LEFT JOIN users u ON u.id = es.proctor_id
            WHERE {' AND '.join(where)}
            ORDER BY es.id DESC
            """,
            tuple(params),
        )
        return {"items": rows}

    def assign_proctor(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        session_id = int(data.get("exam_session_id", 0))
        proctor_id = int(data.get("proctor_id", 0))
        sess_row = self.db.query_one("SELECT * FROM exam_sessions WHERE id = ?", (session_id,))
        if not sess_row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
        if sess_row["config_locked"]:
            raise ProtocolError(ERR.EXAM_LOCKED, "Cấu hình ca thi đã khóa")
        p_user = self.db.query_one(
            "SELECT u.id, u.full_name, r.code AS role_code FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = ?",
            (proctor_id,),
        )
        if not p_user or p_user["role_code"] != ROLE_GIAM_THI:
            raise ProtocolError(ERR.INVALID_PARAM, "Tài khoản không phải Giám thị")
        target = self.db.query_one(
            "SELECT p.scheduled_at, p.duration_minutes FROM exam_sessions es JOIN exam_plans p ON p.id=es.plan_id WHERE es.id=?",
            (session_id,),
        )
        target_start = parse_iso(target["scheduled_at"])
        target_end = target_start + timedelta(minutes=target["duration_minutes"])
        conflicts = self.db.query_all(
            """
            SELECT es.id, es.session_name, p.scheduled_at, p.duration_minutes
            FROM exam_sessions es
            JOIN exam_plans p ON p.id=es.plan_id
            WHERE es.proctor_id=? AND es.id != ? AND es.status IN ('PENDING','OPEN')
            """,
            (proctor_id, session_id),
        )
        for session in conflicts:
            other_start = parse_iso(session["scheduled_at"])
            other_end = other_start + timedelta(minutes=session["duration_minutes"])
            if target_start < other_end and other_start < target_end:
                raise ProtocolError(ERR.SCHEDULE_CONFLICT, f"Giám thị đã có ca '{session['session_name']}' trùng giờ")
        self.db.execute("UPDATE exam_sessions SET proctor_id = ? WHERE id = ?", (proctor_id, session_id))
        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "PROCTOR_ASSIGN", "session", str(session_id),
            f"Giám thị: {p_user['full_name']}",
        )
        return {"exam_session_id": session_id, "proctor_id": proctor_id, "proctor_name": p_user["full_name"]}

    def import_candidates(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Gán danh sách sinh viên vào phòng/ca thi, chống trùng lịch ca thi."""
        session_id = int(data.get("exam_session_id", 0))
        student_ids = data.get("student_ids") or []
        student_usernames = data.get("usernames") or []

        session_info = self.db.query_one(
            """
            SELECT es.*, p.scheduled_at, p.duration_minutes, er.capacity
            FROM exam_sessions es
            JOIN exam_plans p ON p.id = es.plan_id
            JOIN exam_rooms er ON er.id = es.room_id
            WHERE es.id = ?
            """,
            (session_id,),
        )
        if not session_info:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
        if session_info["config_locked"]:
            raise ProtocolError(ERR.EXAM_LOCKED, "Ca thi đã khóa danh sách, không thể thay đổi thí sinh")

        resolved_ids: list[int] = [int(x) for x in student_ids]
        for uname in student_usernames:
            u = self.db.query_one("SELECT id FROM users WHERE username = ?", (str(uname).strip(),))
            if not u:
                raise ProtocolError(ERR.INVALID_PARAM, f"Không tìm thấy sinh viên '{uname}'")
            resolved_ids.append(u["id"])

        if not resolved_ids:
            raise ProtocolError(ERR.INVALID_PARAM, "Danh sách sinh viên trống")

        # Kiểm tra sức chứa phòng
        existing_cnt = self.db.query_one(
            "SELECT COUNT(*) AS cnt FROM exam_registrations WHERE exam_session_id = ?",
            (session_id,),
        )["cnt"]
        if existing_cnt + len(resolved_ids) > session_info["capacity"]:
            raise ProtocolError(
                ERR.INVALID_STATE,
                f"Vượt quá sức chứa phòng ({session_info['capacity']} chỗ)",
            )

        target_start = parse_iso(session_info["scheduled_at"])
        target_end = target_start + timedelta(minutes=session_info["duration_minutes"])

        added = 0
        now = now_iso()
        with self.db.transaction() as conn:
            max_seat_row = conn.execute(
                "SELECT COALESCE(MAX(seat_no), 0) AS m FROM exam_registrations WHERE exam_session_id = ?",
                (session_id,),
            ).fetchone()
            seat = max_seat_row["m"]

            for sid in resolved_ids:
                u = conn.execute(
                    "SELECT u.id, u.username, r.code AS role_code FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = ?",
                    (sid,),
                ).fetchone()
                if not u or u["role_code"] != "SINH_VIEN":
                    raise ProtocolError(ERR.INVALID_PARAM, f"User ID={sid} không phải sinh viên")

                already = conn.execute(
                    "SELECT id FROM exam_registrations WHERE exam_session_id = ? AND student_id = ?",
                    (session_id, sid),
                ).fetchone()
                if already:
                    continue

                # Kiểm tra trùng lịch ca thi khác của sinh viên
                other_sessions = conn.execute(
                    """
                    SELECT es.id, es.session_name, p.scheduled_at, p.duration_minutes
                    FROM exam_registrations reg
                    JOIN exam_sessions es ON es.id = reg.exam_session_id
                    JOIN exam_plans p ON p.id = es.plan_id
                    WHERE reg.student_id = ? AND es.id != ? AND es.status IN ('PENDING', 'OPEN')
                    """,
                    (sid, session_id),
                ).fetchall()
                for osess in other_sessions:
                    o_start = parse_iso(osess["scheduled_at"])
                    o_end = o_start + timedelta(minutes=osess["duration_minutes"])
                    if target_start < o_end and o_start < target_end:
                        raise ProtocolError(
                            ERR.SCHEDULE_CONFLICT,
                            f"Sinh viên {u['username']} bị trùng lịch với ca '{osess['session_name']}'",
                        )

                seat += 1
                conn.execute(
                    """
                    INSERT INTO exam_registrations (exam_session_id, student_id, seat_no, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (session_id, sid, seat, now),
                )
                added += 1

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "CANDIDATE_IMPORT", "session", str(session_id),
            f"Thêm {added} thí sinh",
        )
        return {"exam_session_id": session_id, "added": added}

    def handover_confirm(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Bàn giao đề thi đã duyệt sang Khảo thí và khóa đề gốc."""
        exam_id = int(data.get("exam_id", 0))
        to_user_id = data.get("to_user_id")
        note = str(data.get("note", "Bàn giao đề thi chính thức")).strip()

        exam = self.db.query_one("SELECT * FROM exams WHERE id = ?", (exam_id,))
        if not exam:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề thi")
        if exam["status"] != "APPROVED":
            raise ProtocolError(ERR.INVALID_STATE, f"Chỉ bàn giao đề ở trạng thái APPROVED (hiện tại: {exam['status']})")

        if to_user_id is None:
            if actor.role == ROLE_KHAO_THI:
                to_user_id = actor.user_id
            else:
                kt = self.db.query_one(
                    "SELECT u.id FROM users u JOIN roles r ON r.id = u.role_id WHERE r.code = ? LIMIT 1",
                    (ROLE_KHAO_THI,),
                )
                if not kt:
                    raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy cán bộ Khảo thí nhận bàn giao")
                to_user_id = kt["id"]
        else:
            to_user_id = int(to_user_id)

        from_user_id = int(data.get("from_user_id") or exam["created_by"] or actor.user_id)
        now = now_iso()

        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO handover_logs (exam_id, from_user_id, to_user_id, note, handed_over_at) VALUES (?, ?, ?, ?, ?)",
                (exam_id, from_user_id, to_user_id, note, now),
            )
            conn.execute("UPDATE exams SET status='LOCKED', updated_at=? WHERE id=?", (now, exam_id))

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "HANDOVER_CONFIRM", "exam", str(exam_id),
            f"Bàn giao from={from_user_id} -> to={to_user_id}, khóa đề",
        )
        return {"exam_id": exam_id, "status": "LOCKED", "handed_over_at": now}

    def generate_codes(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Sinh n mã đề trộn thứ tự câu + thứ tự đáp án, lưu ánh xạ đáp án đúng theo mã đề."""
        exam_id = int(data.get("exam_id", 0))
        count = int(data.get("count", 4))
        if exam_id <= 0 or count <= 0 or count > 50:
            raise ProtocolError(ERR.INVALID_PARAM, "Số mã đề phải từ 1 đến 50")

        exam = self.db.query_one("SELECT * FROM exams WHERE id = ?", (exam_id,))
        if not exam:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề thi")
        if exam["status"] not in ("APPROVED", "LOCKED"):
            raise ProtocolError(ERR.INVALID_STATE, "Chỉ sinh mã đề từ đề đã duyệt hoặc đã khóa")

        base_questions = self.db.query_all(
            "SELECT question_id, points FROM exam_questions WHERE exam_id = ? ORDER BY position",
            (exam_id,),
        )
        if not base_questions:
            raise ProtocolError(ERR.INVALID_STATE, "Đề thi chưa có câu hỏi")

        q_ids = [r["question_id"] for r in base_questions]
        placeholders = ",".join("?" for _ in q_ids)
        opt_rows = self.db.query_all(
            f"SELECT * FROM question_options WHERE question_id IN ({placeholders}) ORDER BY question_id, option_order",
            tuple(q_ids),
        )
        opts_by_q: dict[int, list[dict[str, Any]]] = {}
        for o in opt_rows:
            opts_by_q.setdefault(o["question_id"], []).append(o)

        existing_codes = self.db.query_all("SELECT code FROM exam_codes WHERE exam_id = ?", (exam_id,))
        used_codes = {r["code"] for r in existing_codes}

        created_codes: list[dict[str, Any]] = []
        now = now_iso()
        next_num = 101

        with self.db.transaction() as conn:
            for _ in range(count):
                while str(next_num) in used_codes:
                    next_num += 1
                code_str = str(next_num)
                used_codes.add(code_str)

                cur = conn.execute(
                    "INSERT INTO exam_codes (exam_id, code, created_by, created_at) VALUES (?, ?, ?, ?)",
                    (exam_id, code_str, actor.user_id, now),
                )
                ec_id = cur.lastrowid

                shuffled_qs = fisher_yates_shuffle(base_questions)
                for disp_idx, qitem in enumerate(shuffled_qs, start=1):
                    qid = qitem["question_id"]
                    opts = opts_by_q[qid]
                    correct_opt = next((o["id"] for o in opts if o["is_correct"] == 1), None)
                    if correct_opt is None:
                        raise ProtocolError(ERR.SERVER_ERROR, f"Câu hỏi ID={qid} thiếu đáp án đúng")

                    if _should_keep_option_order(opts):
                        ordered_opt_ids = [o["id"] for o in opts]
                    else:
                        ordered_opt_ids = [o["id"] for o in fisher_yates_shuffle(opts)]

                    conn.execute(
                        """
                        INSERT INTO exam_code_questions
                            (exam_code_id, question_id, display_order, option_order_json, correct_option_id, points)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (ec_id, qid, disp_idx, json.dumps(ordered_opt_ids), correct_opt, qitem["points"]),
                    )
                created_codes.append({"id": ec_id, "code": code_str})

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "GENERATE_CODES", "exam", str(exam_id),
            f"Sinh {len(created_codes)} mã đề: {[c['code'] for c in created_codes]}",
        )
        return {"exam_id": exam_id, "codes": created_codes}

    def assign_exam_codes(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Gán mã đề cho thí sinh trong ca thi (hai thí sinh ngồi cạnh khác mã đề nếu có >=2 mã)."""
        session_id = int(data.get("exam_session_id", 0))
        mode = str(data.get("mode", "sequential")).strip().lower()

        sess = self.db.query_one(
            """
            SELECT es.*, p.exam_id
            FROM exam_sessions es JOIN exam_plans p ON p.id = es.plan_id
            WHERE es.id = ?
            """,
            (session_id,),
        )
        if not sess:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
        if sess["config_locked"]:
            raise ProtocolError(ERR.EXAM_LOCKED, "Cấu hình ca thi đã bị khóa")
        if not sess["exam_id"]:
            raise ProtocolError(ERR.INVALID_STATE, "Kế hoạch thi chưa gắn đề thi")

        codes = self.db.query_all(
            "SELECT id, code FROM exam_codes WHERE exam_id = ? ORDER BY id ASC",
            (sess["exam_id"],),
        )
        if not codes:
            raise ProtocolError(ERR.INVALID_STATE, "Đề thi chưa có mã đề nào, hãy sinh mã đề trước")

        regs = self.db.query_all(
            "SELECT id, student_id, seat_no FROM exam_registrations WHERE exam_session_id = ? ORDER BY seat_no ASC, id ASC",
            (session_id,),
        )
        if not regs:
            raise ProtocolError(ERR.INVALID_STATE, "Ca thi chưa có thí sinh nào")

        if mode == "random" and len(codes) >= 2:
            # Trộn mã đề nhưng đảm bảo hai thí sinh liên tiếp khác mã
            assigned_ids: list[int] = []
            prev_id = None
            for _ in regs:
                choices = [c["id"] for c in codes if c["id"] != prev_id]
                chosen = fisher_yates_shuffle(choices)[0]
                assigned_ids.append(chosen)
                prev_id = chosen
        else:
            assigned_ids = [codes[idx % len(codes)]["id"] for idx in range(len(regs))]

        with self.db.transaction() as conn:
            for reg, ec_id in zip(regs, assigned_ids):
                conn.execute(
                    "UPDATE exam_registrations SET exam_code_id = ? WHERE id = ?",
                    (ec_id, reg["id"]),
                )

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "ASSIGN_EXAM_CODES", "session", str(session_id),
            f"Gán mã đề cho {len(regs)} thí sinh (mode={mode})",
        )
        return {"exam_session_id": session_id, "assigned_count": len(regs)}

    def lock_session_config(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Khóa cấu hình ca thi trước giờ thi."""
        session_id = int(data.get("exam_session_id", 0))
        sess = self.db.query_one(
            """
            SELECT es.*, p.exam_id
            FROM exam_sessions es JOIN exam_plans p ON p.id = es.plan_id
            WHERE es.id = ?
            """,
            (session_id,),
        )
        if not sess:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
        if not sess["exam_id"]:
            raise ProtocolError(ERR.INVALID_STATE, "Chưa gắn đề thi cho kế hoạch")
        unassigned = self.db.query_one(
            "SELECT COUNT(*) AS cnt FROM exam_registrations WHERE exam_session_id = ? AND exam_code_id IS NULL",
            (session_id,),
        )
        reg_cnt = self.db.query_one(
            "SELECT COUNT(*) AS cnt FROM exam_registrations WHERE exam_session_id = ?",
            (session_id,),
        )["cnt"]
        if reg_cnt == 0:
            raise ProtocolError(ERR.INVALID_STATE, "Ca thi chưa có thí sinh")
        if unassigned and unassigned["cnt"] > 0:
            raise ProtocolError(ERR.INVALID_STATE, "Vẫn còn thí sinh chưa được gán mã đề")

        self.db.execute("UPDATE exam_sessions SET config_locked = 1 WHERE id = ?", (session_id,))
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "LOCK_SESSION_CONFIG", "session", str(session_id), "")
        return {"exam_session_id": session_id, "config_locked": True}
