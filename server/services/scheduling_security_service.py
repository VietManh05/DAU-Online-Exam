"""Dịch vụ lập kế hoạch, phòng thi, danh sách thí sinh, bàn giao đề và sinh mã đề (SUB-04, SUB-05)."""

from __future__ import annotations

import json
import logging
import re
from datetime import timedelta
from typing import Any

from common.constants import ROLE_ADMIN, ROLE_DAO_TAO, ROLE_GIAM_THI, ROLE_KHAO_THI, ROLE_SINH_VIEN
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

    @staticmethod
    def _ensure_proctor_available(
        conn: Any,
        proctor_id: int,
        target_start: Any,
        target_end: Any,
        exclude_session_id: int | None = None,
    ) -> None:
        query = """
            SELECT es.id, es.session_name, p.scheduled_at, p.duration_minutes
            FROM exam_sessions es
            JOIN exam_plans p ON p.id=es.plan_id
            WHERE es.proctor_id=? AND es.status IN ('PENDING','OPEN')
        """
        params: list[Any] = [proctor_id]
        if exclude_session_id is not None:
            query += " AND es.id != ?"
            params.append(exclude_session_id)
        for session in conn.execute(query, tuple(params)).fetchall():
            other_start = parse_iso(session["scheduled_at"])
            other_end = other_start + timedelta(minutes=session["duration_minutes"])
            if target_start < other_end and other_start < target_end:
                raise ProtocolError(
                    ERR.SCHEDULE_CONFLICT,
                    f"Giám thị đã có ca '{session['session_name']}' trùng giờ",
                )

    def list_pending_handovers(self, actor: SessionInfo) -> dict[str, Any]:
        if actor.role != ROLE_KHAO_THI:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Khảo thí được xem bàn giao đề")
        rows = self.db.query_all(
            """SELECT r.id AS request_id, r.title, s.code AS subject_code, s.name AS subject_name,
                      COUNT(DISTINCT p.id) AS paper_count, MIN(h.handed_over_at) AS handed_over_at
               FROM exam_requests r
               JOIN subjects s ON s.id=r.subject_id
               JOIN exam_papers p ON p.request_id=r.id
               JOIN exam_request_papers rp ON rp.paper_id=p.id
               JOIN handover_logs h ON h.exam_id=rp.exam_id
               WHERE r.handover_state='PENDING' AND h.to_user_id=? AND h.received_at IS NULL
               GROUP BY r.id, r.title, s.code, s.name
               ORDER BY r.id DESC""",
            (actor.user_id,),
        )
        return {"items": rows}

    def list_schedulable_papers(self, actor: SessionInfo) -> dict[str, Any]:
        if actor.role != ROLE_KHAO_THI:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Khảo thí được xem đề chờ xếp lịch")
        rows = self.db.query_all(
            """SELECT r.id AS request_id, r.title AS request_title, r.subject_id,
                      r.duration_minutes, r.expected_student_count, MIN(p.id) AS paper_id,
                      GROUP_CONCAT(p.title, ', ') AS paper_title,
                      COUNT(DISTINCT p.id) AS paper_count, rp.exam_id,
                      s.code AS subject_code, s.name AS subject_name
               FROM exam_requests r
               JOIN subjects s ON s.id=r.subject_id
               JOIN exam_papers p ON p.request_id=r.id AND p.status='APPROVED'
               JOIN exam_request_papers rp ON rp.paper_id=p.id
               JOIN handover_logs h ON h.exam_id=rp.exam_id
               WHERE r.handover_state IN ('RECEIVED','SCHEDULED')
                 AND h.to_user_id=? AND h.received_at IS NOT NULL
                 AND NOT EXISTS (SELECT 1 FROM exam_plans ep WHERE ep.exam_id=rp.exam_id)
               GROUP BY r.id, r.title, r.subject_id, r.duration_minutes,
                        r.expected_student_count, rp.exam_id, s.code, s.name
               ORDER BY r.id DESC, p.paper_no""",
            (actor.user_id,),
        )
        return {"items": rows}

    def accept_handover(
        self,
        actor: SessionInfo,
        data: dict[str, Any],
        ip_addr: str,
    ) -> dict[str, Any]:
        if actor.role != ROLE_KHAO_THI:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Khảo thí được xác nhận nhận bàn giao")
        request_id = int(data.get("request_id", 0))
        if request_id <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Yêu cầu thi không hợp lệ")
        now = now_iso()
        with self.db.transaction() as conn:
            request = conn.execute(
                "SELECT handover_state, created_by, title FROM exam_requests WHERE id=?",
                (request_id,),
            ).fetchone()
            if not request:
                raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu")
            if request["handover_state"] != "PENDING":
                raise ProtocolError(ERR.INVALID_STATE, "Bàn giao không ở trạng thái chờ xác nhận")
            total = conn.execute(
                """SELECT COUNT(DISTINCT h.exam_id) AS count
                   FROM exam_request_papers rp
                   JOIN handover_logs h ON h.exam_id=rp.exam_id
                   JOIN exam_papers p ON p.id=rp.paper_id
                   WHERE p.request_id=?""",
                (request_id,),
            ).fetchone()["count"]
            pending = conn.execute(
                """SELECT COUNT(DISTINCT h.exam_id) AS count
                   FROM exam_request_papers rp
                   JOIN handover_logs h ON h.exam_id=rp.exam_id
                   JOIN exam_papers p ON p.id=rp.paper_id
                   WHERE p.request_id=? AND h.to_user_id=? AND h.received_at IS NULL""",
                (request_id, actor.user_id),
            ).fetchone()["count"]
            if not total or total != pending:
                raise ProtocolError(ERR.FORBIDDEN, "Bàn giao không thuộc tài khoản Khảo thí này")
            conn.execute(
                """UPDATE handover_logs SET received_at=?
                   WHERE to_user_id=? AND received_at IS NULL AND exam_id IN (
                       SELECT rp.exam_id FROM exam_request_papers rp
                       JOIN exam_papers p ON p.id=rp.paper_id WHERE p.request_id=?
                   )""",
                (now, actor.user_id, request_id),
            )
            conn.execute(
                "UPDATE exam_requests SET handover_state='RECEIVED', updated_at=? WHERE id=?",
                (now, request_id),
            )
        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "HANDOVER_ACCEPT", "exam_request", str(request_id),
            "Khảo thí đã xác nhận nhận toàn bộ đề",
        )
        self.user_service.create_notification(
            request["created_by"], "EXAM_HANDOVER_ACCEPTED", "Khảo thí đã nhận bộ đề",
            request["title"], "exam_request", str(request_id),
        )
        return {"request_id": request_id, "handover_state": "RECEIVED", "received_at": now}

    def create_plan(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_KHAO_THI:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Phòng Khảo thí được lập lịch thi")
        name = str(data.get("name", "")).strip()
        subject_id = int(data.get("subject_id", 0))
        exam_id = data.get("exam_id")
        scheduled_at = str(data.get("scheduled_at", "")).strip() or now_iso()
        requested_duration = data.get("duration_minutes")
        duration = int(requested_duration) if requested_duration is not None else 60
        expected = int(data.get("expected_candidates", 40))
        request_id = data.get("request_id")

        if not name or subject_id <= 0 or duration <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu tên kế hoạch, học phần hoặc thời lượng")
        if request_id is None:
            raise ProtocolError(ERR.INVALID_PARAM, "Kế hoạch phải gắn với yêu cầu thi đã được bàn giao")
        if not self.db.query_one("SELECT id FROM subjects WHERE id = ?", (subject_id,)):
            raise ProtocolError(ERR.INVALID_PARAM, "Học phần không tồn tại")

        try:
            scheduled_norm = parse_iso(scheduled_at.replace(" ", "T")).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError as exc:
            raise ProtocolError(ERR.INVALID_PARAM, f"Thời gian lịch thi không hợp lệ: {scheduled_at}") from exc

        request_id = int(request_id)
        if request_id <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Yêu cầu thi không hợp lệ")
        if exam_id is None:
            raise ProtocolError(ERR.INVALID_PARAM, "Phải chọn đề đã được bàn giao cho yêu cầu thi")
        exam_id = int(exam_id)

        with self.db.transaction() as conn:
            linked_paper = conn.execute(
                """
                SELECT r.duration_minutes, r.expected_student_count, r.created_by, r.title
                FROM exam_requests r
                JOIN exam_papers p ON p.request_id = r.id
                JOIN exam_request_papers rp ON rp.paper_id = p.id
                JOIN exams e ON e.id = rp.exam_id
                WHERE r.id = ? AND r.subject_id = ? AND r.status IN ('DA_TAO_DE','DA_XEP_LICH')
                  AND r.handover_state IN ('RECEIVED','SCHEDULED')
                  AND p.status = 'APPROVED' AND p.approved_by IS NOT NULL AND p.approved_at IS NOT NULL
                  AND e.id = ? AND e.subject_id = r.subject_id AND e.status = 'LOCKED'
                  AND NOT EXISTS (SELECT 1 FROM exam_plans existing WHERE existing.exam_id=e.id)
                  AND EXISTS (
                      SELECT 1
                      FROM handover_logs h
                      JOIN users u ON u.id = h.to_user_id
                      JOIN roles role ON role.id = u.role_id
                      WHERE h.exam_id = e.id AND h.to_user_id=? AND h.received_at IS NOT NULL
                        AND role.code = ?
                  )
                """,
                (request_id, subject_id, exam_id, actor.user_id, ROLE_KHAO_THI),
            ).fetchone()
            if not linked_paper:
                raise ProtocolError(
                    ERR.INVALID_STATE,
                    "Chỉ được xếp lịch cho đề đã duyệt và bàn giao thuộc đúng yêu cầu",
                )
            if requested_duration is not None and duration != linked_paper["duration_minutes"]:
                raise ProtocolError(
                    ERR.INVALID_PARAM,
                    "Thời lượng kế hoạch phải khớp yêu cầu đã duyệt",
                )
            duration = int(linked_paper["duration_minutes"])
            if "expected_candidates" not in data:
                expected = int(linked_paper["expected_student_count"])

            cur = conn.execute(
                """
                INSERT INTO exam_plans (name, subject_id, exam_id, request_id, scheduled_at, duration_minutes, expected_candidates, status, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'PLANNED', ?, ?)
                """,
                (name, subject_id, exam_id, request_id, scheduled_norm, duration, expected, actor.user_id, now_iso()),
            )
            pid = cur.lastrowid
            linked_count = conn.execute(
                """SELECT COUNT(*) AS count FROM exam_request_papers rp
                   JOIN exam_papers p ON p.id=rp.paper_id WHERE p.request_id=?""",
                (request_id,),
            ).fetchone()["count"]
            planned_count = conn.execute(
                """SELECT COUNT(*) AS count FROM exam_plans ep
                   JOIN exam_request_papers rp ON rp.exam_id=ep.exam_id
                   JOIN exam_papers p ON p.id=rp.paper_id
                   WHERE p.request_id=?""",
                (request_id,),
            ).fetchone()["count"]
            state = "SCHEDULED" if linked_count and linked_count == planned_count else "RECEIVED"
            conn.execute(
                "UPDATE exam_requests SET handover_state=?, status=?, updated_at=? WHERE id=?",
                (state, "DA_XEP_LICH" if state == "SCHEDULED" else "DA_TAO_DE", now_iso(), request_id),
            )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "PLAN_CREATE", "plan", str(pid), name)
        self.user_service.create_notification(
            linked_paper["created_by"], "EXAM_PLAN_CREATED", "Lịch thi đã được lập",
            f"{name} · {scheduled_norm} · {duration} phút", "exam_plan", str(pid),
        )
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
        exam_id_override = data.get("exam_id")

        if plan_id <= 0 or not room_name or capacity <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Tên phòng hoặc sức chứa không hợp lệ")

        if proctor_id is not None:
            proctor_id = int(proctor_id)

        now = now_iso()
        with self.db.transaction() as conn:
            plan = conn.execute("SELECT * FROM exam_plans WHERE id = ?", (plan_id,)).fetchone()
            if not plan:
                raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy kế hoạch thi")
            if plan["request_id"]:
                if not plan["exam_id"]:
                    raise ProtocolError(ERR.INVALID_STATE, "Chỉ kế hoạch gắn với yêu cầu đã tiếp nhận mới được tạo phòng thi")
                if exam_id_override and int(exam_id_override) != int(plan["exam_id"]):
                    raise ProtocolError(ERR.INVALID_STATE, "Không thể đổi đề thi sau khi lập lịch từ yêu cầu")
                approved_handover = conn.execute(
                    """SELECT 1
                       FROM exam_requests r
                       JOIN exam_papers p ON p.request_id=r.id AND p.status='APPROVED'
                       JOIN exam_request_papers rp ON rp.paper_id=p.id
                       JOIN handover_logs h ON h.exam_id=rp.exam_id
                       WHERE r.id=? AND r.subject_id=? AND r.status IN ('DA_TAO_DE','DA_XEP_LICH')
                         AND r.handover_state IN ('RECEIVED','SCHEDULED')
                         AND rp.exam_id=? AND p.approved_by IS NOT NULL AND p.approved_at IS NOT NULL
                         AND h.to_user_id=? AND h.received_at IS NOT NULL""",
                    (plan["request_id"], plan["subject_id"], plan["exam_id"], actor.user_id),
                ).fetchone()
                if not approved_handover:
                    raise ProtocolError(ERR.INVALID_STATE, "Kế hoạch không còn gắn với đề đã duyệt và bàn giao cho tài khoản này")
            else:
                target_exam_id = int(exam_id_override) if exam_id_override else plan["exam_id"]
                if not target_exam_id:
                    raise ProtocolError(ERR.INVALID_STATE, "Hãy gắn đề thi đã duyệt cho lịch thi trước khi tạo phòng thi")
                ex = conn.execute("SELECT id, subject_id, status FROM exams WHERE id = ?", (target_exam_id,)).fetchone()
                if not ex or ex["subject_id"] != plan["subject_id"]:
                    raise ProtocolError(ERR.INVALID_PARAM, "Đề thi không thuộc học phần của lịch thi")
                if ex["status"] not in ("APPROVED", "LOCKED"):
                    raise ProtocolError(ERR.INVALID_STATE, "Đề thi phải được Phòng Đào tạo duyệt trước khi tạo phòng thi")
                if exam_id_override and int(exam_id_override) != plan["exam_id"]:
                    conn.execute("UPDATE exam_plans SET exam_id = ? WHERE id = ?", (target_exam_id, plan_id))

            target_start = parse_iso(plan["scheduled_at"])
            target_end = target_start + timedelta(minutes=plan["duration_minutes"])
            occupied = conn.execute(
                """
                SELECT es.id, es.session_name, p.scheduled_at, p.duration_minutes
                FROM exam_rooms er
                JOIN exam_sessions es ON es.room_id = er.id
                JOIN exam_plans p ON p.id = es.plan_id
                WHERE er.room_name = ? AND es.status IN ('PENDING', 'OPEN')
                """,
                (room_name,),
            ).fetchall()
            for session in occupied:
                other_start = parse_iso(session["scheduled_at"])
                other_end = other_start + timedelta(minutes=session["duration_minutes"])
                if target_start < other_end and other_start < target_end:
                    raise ProtocolError(
                        ERR.SCHEDULE_CONFLICT,
                        f"Phòng '{room_name}' đã có ca '{session['session_name']}' trùng giờ",
                    )

            if proctor_id is not None:
                p_user = conn.execute(
                    "SELECT u.id, r.code AS role_code FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = ?",
                    (proctor_id,),
                ).fetchone()
                if not p_user or p_user["role_code"] != ROLE_GIAM_THI:
                    raise ProtocolError(ERR.INVALID_PARAM, "Người được phân công không có vai trò Giám thị")
                self._ensure_proctor_available(conn, proctor_id, target_start, target_end)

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

    def list_sessions(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        if actor.role not in (ROLE_ADMIN, ROLE_DAO_TAO, ROLE_KHAO_THI, ROLE_GIAM_THI):
            raise ProtocolError(ERR.FORBIDDEN, "Không có quyền xem danh sách ca thi")
        plan_id = data.get("plan_id")
        where = ["1=1"]
        params: list[Any] = []
        if plan_id:
            where.append("es.plan_id = ?")
            params.append(int(plan_id))
        if actor.role == ROLE_GIAM_THI:
            where.append("es.proctor_id = ?")
            params.append(actor.user_id)
        elif data.get("proctor_id"):
            where.append("es.proctor_id = ?")
            params.append(int(data["proctor_id"]))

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
        if session_id <= 0 or proctor_id <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Ca thi hoặc giám thị không hợp lệ")
        with self.db.transaction() as conn:
            sess_row = conn.execute("SELECT * FROM exam_sessions WHERE id = ?", (session_id,)).fetchone()
            if not sess_row:
                raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
            if sess_row["config_locked"]:
                raise ProtocolError(ERR.EXAM_LOCKED, "Cấu hình ca thi đã khóa")
            p_user = conn.execute(
                "SELECT u.id, u.full_name, r.code AS role_code FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = ?",
                (proctor_id,),
            ).fetchone()
            if not p_user or p_user["role_code"] != ROLE_GIAM_THI:
                raise ProtocolError(ERR.INVALID_PARAM, "Tài khoản không phải Giám thị")
            target = conn.execute(
                "SELECT p.scheduled_at, p.duration_minutes FROM exam_sessions es JOIN exam_plans p ON p.id=es.plan_id WHERE es.id=?",
                (session_id,),
            ).fetchone()
            target_start = parse_iso(target["scheduled_at"])
            target_end = target_start + timedelta(minutes=target["duration_minutes"])
            self._ensure_proctor_available(conn, proctor_id, target_start, target_end, session_id)
            conn.execute("UPDATE exam_sessions SET proctor_id = ? WHERE id = ?", (proctor_id, session_id))
        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "PROCTOR_ASSIGN", "session", str(session_id),
            f"Giám thị: {p_user['full_name']}",
        )
        self.user_service.create_notification(
            proctor_id, "PROCTOR_ASSIGN", "Bạn được phân công coi thi",
            f"Ca thi #{session_id} · {target['scheduled_at']}", "exam_session", str(session_id),
        )
        return {"exam_session_id": session_id, "proctor_id": proctor_id, "proctor_name": p_user["full_name"]}

    def import_candidates(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Gán danh sách sinh viên vào phòng/ca thi, chống trùng lịch ca thi."""
        session_id = int(data.get("exam_session_id", 0))
        student_ids = data.get("student_ids") or []
        student_usernames = data.get("usernames") or []

        resolved_ids: list[int] = [int(x) for x in student_ids]
        for uname in student_usernames:
            tok = str(uname).strip()
            if not tok:
                continue
            u = self.db.query_one(
                """SELECT u.id FROM users u
                   LEFT JOIN students st ON st.user_id = u.id
                   WHERE u.username = ? OR LOWER(st.student_code) = LOWER(?)""",
                (tok, tok),
            )
            if not u:
                raise ProtocolError(ERR.INVALID_PARAM, f"Không tìm thấy sinh viên '{tok}'")
            resolved_ids.append(u["id"])

        if not resolved_ids:
            raise ProtocolError(ERR.INVALID_PARAM, "Danh sách sinh viên trống")
        resolved_ids = list(dict.fromkeys(resolved_ids))

        added = 0
        added_student_ids: list[int] = []
        now = now_iso()
        with self.db.transaction() as conn:
            session_info = conn.execute(
                """SELECT es.*, p.scheduled_at, p.duration_minutes, er.capacity
                   FROM exam_sessions es
                   JOIN exam_plans p ON p.id=es.plan_id
                   JOIN exam_rooms er ON er.id=es.room_id
                   WHERE es.id=?""",
                (session_id,),
            ).fetchone()
            if not session_info:
                raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
            if session_info["config_locked"]:
                raise ProtocolError(ERR.EXAM_LOCKED, "Ca thi đã khóa danh sách, không thể thay đổi thí sinh")

            existing_cnt = conn.execute(
                "SELECT COUNT(*) AS cnt FROM exam_registrations WHERE exam_session_id=?",
                (session_id,),
            ).fetchone()["cnt"]
            already_registered = {
                row["student_id"]
                for row in conn.execute(
                    "SELECT student_id FROM exam_registrations WHERE exam_session_id=?",
                    (session_id,),
                ).fetchall()
            }
            new_candidate_count = sum(sid not in already_registered for sid in resolved_ids)
            if existing_cnt + new_candidate_count > session_info["capacity"]:
                raise ProtocolError(
                    ERR.INVALID_STATE,
                    f"Vượt quá sức chứa phòng ({session_info['capacity']} chỗ)",
                )

            target_start = parse_iso(session_info["scheduled_at"])
            target_end = target_start + timedelta(minutes=session_info["duration_minutes"])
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
                added_student_ids.append(sid)

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "CANDIDATE_IMPORT", "session", str(session_id),
            f"Thêm {added} thí sinh",
        )
        if added_student_ids:
            self.user_service.notify_users(
                added_student_ids, "EXAM_REGISTRATION", "Bạn đã được xếp vào ca thi",
                f"Ca thi #{session_id} · {added} thí sinh mới được thêm", "exam_session", str(session_id),
            )
        return {"exam_session_id": session_id, "added": added}

    def add_class_candidates(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Thêm toàn bộ sinh viên của một lớp (hoặc tất cả sinh viên) vào ca thi."""
        session_id = int(data.get("exam_session_id", 0))
        class_name = str(data.get("class_name", "")).strip()
        if not class_name or class_name.upper() == "ALL":
            rows = self.db.query_all(
                """SELECT u.id FROM users u
                   JOIN roles r ON r.id = u.role_id
                   WHERE r.code = ? AND u.is_active = 1
                   ORDER BY u.id ASC""",
                (ROLE_SINH_VIEN,),
            )
        else:
            rows = self.db.query_all(
                """SELECT u.id FROM users u
                   JOIN roles r ON r.id = u.role_id
                   JOIN students st ON st.user_id = u.id
                   WHERE r.code = ? AND u.is_active = 1 AND LOWER(st.class_name) = LOWER(?)
                   ORDER BY st.student_code ASC""",
                (ROLE_SINH_VIEN, class_name),
            )
        if not rows:
            raise ProtocolError(ERR.INVALID_PARAM, f"Không tìm thấy sinh viên thuộc lớp '{class_name}'")
        return self.import_candidates(
            actor,
            {"exam_session_id": session_id, "student_ids": [r["id"] for r in rows]},
            ip_addr,
        )

    def handover_confirm(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        raise ProtocolError(ERR.FORBIDDEN, "Bàn giao đề phải thực hiện trên yêu cầu đã được Trưởng Khoa duyệt")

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
        if self.db.query_one(
            "SELECT 1 FROM exam_request_papers WHERE exam_id=? LIMIT 1",
            (exam_id,),
        ):
            raise ProtocolError(
                ERR.INVALID_STATE,
                "Các mã đề của yêu cầu đã được tạo từ bộ đề đã duyệt",
            )

        base_questions = self.db.query_all(
            """SELECT eq.question_id, eq.points, q.content, q.topic
               FROM exam_questions eq JOIN question_bank q ON q.id=eq.question_id
               WHERE eq.exam_id = ? ORDER BY eq.position""",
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

                    options_by_id = {int(o["id"]): o for o in opts}
                    options_snapshot = [
                        {
                            "option_id": int(option_id),
                            "content": str(options_by_id[int(option_id)]["content"]),
                        }
                        for option_id in ordered_opt_ids
                    ]
                    conn.execute(
                        """
                        INSERT INTO exam_code_questions
                            (exam_code_id, question_id, display_order, option_order_json, correct_option_id, points,
                             question_content, question_topic, options_snapshot)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            ec_id, qid, disp_idx, json.dumps(ordered_opt_ids), correct_opt, qitem["points"],
                            qitem["content"], qitem["topic"],
                            json.dumps(options_snapshot, ensure_ascii=False),
                        ),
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
