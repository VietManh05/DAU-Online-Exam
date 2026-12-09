"""Dịch vụ coi thi & làm bài trực tuyến: làm đến đâu lưu đến đấy, đồng bộ, tự thu bài (SUB-06)."""

from __future__ import annotations

import json
import logging
import threading
from datetime import timedelta
from typing import Any, Callable

from common.constants import (
    EARLY_OPEN_MINUTES,
    LATE_ENTRY_MINUTES,
    LATE_OPEN_MINUTES,
    ROLE_DAO_TAO,
    ROLE_GIAM_THI,
    ROLE_KHAO_THI,
    SUBMIT_GRACE_SEC,
)
from common.protocol import ERR, ProtocolError
from common.utils import now_iso, now_utc, parse_iso
from server.db_manager import DatabaseManager
from server.services.grading_archive_service import grade_submission_in_tx
from server.services.subject_exam_service import fisher_yates_shuffle
from server.services.user_service import UserService
from server.session_middleware import SessionInfo

logger = logging.getLogger("dau.server.exam_exec")


def _remaining_seconds(end_at_iso: str | None) -> int:
    if not end_at_iso:
        return 0
    diff = (parse_iso(end_at_iso) - now_utc()).total_seconds()
    return max(0, int(diff))


class ExamExecutionService:
    """Xử lý toàn bộ nghiệp vụ coi thi (Giám thị) và làm bài thi (Sinh viên)."""

    def __init__(self, db: DatabaseManager, user_service: UserService) -> None:
        self.db = db
        self.user_service = user_service
        self._code_cache_lock = threading.Lock()
        self._code_options_cache: dict[int, dict[int, set[int]]] = {}

    def _get_valid_options_map(self, exam_code_id: int) -> dict[int, set[int]]:
        with self._code_cache_lock:
            cached = self._code_options_cache.get(exam_code_id)
        if cached is not None:
            return cached
        rows = self.db.query_all(
            "SELECT question_id, option_order_json FROM exam_code_questions WHERE exam_code_id = ?",
            (exam_code_id,),
        )
        mapping = {int(r["question_id"]): set(json.loads(r["option_order_json"])) for r in rows}
        with self._code_cache_lock:
            self._code_options_cache[exam_code_id] = mapping
        return mapping

    # -------------------- GIÁM THỊ COI THI --------------------

    def open_session(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Giám thị bấm bắt đầu ca thi: ghi started_at và end_at theo đồng hồ Server."""
        session_id = int(data.get("exam_session_id", 0))
        sess = self.db.query_one(
            """
            SELECT es.*, p.duration_minutes, p.exam_id, p.scheduled_at
            FROM exam_sessions es
            JOIN exam_plans p ON p.id = es.plan_id
            WHERE es.id = ?
            """,
            (session_id,),
        )
        if not sess:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
        if sess["proctor_id"] is None:
            raise ProtocolError(ERR.INVALID_STATE, "Ca thi chưa được phân công giám thị")
        if sess["proctor_id"] != actor.user_id:
            raise ProtocolError(ERR.FORBIDDEN, "Bạn không phải Giám thị được phân công cho ca thi này")
        if sess["status"] != "PENDING":
            raise ProtocolError(ERR.INVALID_STATE, f"Ca thi đang ở trạng thái '{sess['status']}', không thể mở")
        if not sess["exam_id"]:
            raise ProtocolError(ERR.INVALID_STATE, "Kế hoạch thi chưa gắn đề thi")

        scheduled_dt = parse_iso(sess["scheduled_at"])
        now_check = now_utc()
        earliest = scheduled_dt - timedelta(minutes=EARLY_OPEN_MINUTES)
        latest = scheduled_dt + timedelta(minutes=LATE_OPEN_MINUTES)
        if now_check < earliest:
            raise ProtocolError(ERR.INVALID_STATE, f"Chưa đến khung giờ mở ca (mở sớm nhất {EARLY_OPEN_MINUTES} phút)")
        if now_check > latest:
            raise ProtocolError(ERR.INVALID_STATE, f"Đã ngoài khung giờ mở ca ({LATE_OPEN_MINUTES} phút sau giờ dự kiến)")

        unassigned = self.db.query_one(
            "SELECT COUNT(*) AS cnt FROM exam_registrations WHERE exam_session_id = ? AND exam_code_id IS NULL",
            (session_id,),
        )
        reg_cnt = self.db.query_one(
            "SELECT COUNT(*) AS cnt FROM exam_registrations WHERE exam_session_id = ?",
            (session_id,),
        )["cnt"]
        if reg_cnt == 0:
            raise ProtocolError(ERR.INVALID_STATE, "Ca thi chưa có thí sinh nào")
        if unassigned and unassigned["cnt"] > 0:
            raise ProtocolError(ERR.INVALID_STATE, "Còn thí sinh chưa được gán mã đề")

        start_dt = now_utc()
        end_dt = start_dt + timedelta(minutes=int(sess["duration_minutes"]))
        started_at = start_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        end_at = end_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

        self.db.execute(
            """
            UPDATE exam_sessions
            SET proctor_id = ?, status = 'OPEN', config_locked = 1, opened_at = ?, started_at = ?, end_at = ?
            WHERE id = ?
            """,
            (actor.user_id, started_at, started_at, end_at, session_id),
        )
        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "SESSION_OPEN", "session", str(session_id),
            f"started_at={started_at}, end_at={end_at}",
        )
        candidates = self.db.query_all(
            "SELECT student_id FROM exam_registrations WHERE exam_session_id=?",
            (session_id,),
        )
        self.user_service.notify_users(
            [row["student_id"] for row in candidates], "SESSION_OPEN", "Ca thi đã mở",
            f"Ca {sess['session_name']} đã bắt đầu. Thời gian kết thúc dự kiến: {end_at}",
            "exam_session", str(session_id),
        )
        return {
            "exam_session_id": session_id,
            "status": "OPEN",
            "started_at": started_at,
            "end_at": end_at,
            "remaining_sec": int(sess["duration_minutes"]) * 60,
        }

    def get_session_status(
        self,
        actor: SessionInfo,
        data: dict[str, Any],
        online_user_ids: set[int] | None = None,
    ) -> dict[str, Any]:
        """Giám sát ca thi thời gian thực cho Giám thị."""
        if actor.role not in (ROLE_GIAM_THI, ROLE_KHAO_THI, ROLE_DAO_TAO):
            raise ProtocolError(ERR.FORBIDDEN, "Không có quyền giám sát ca thi")
        session_id = int(data.get("exam_session_id", 0))
        sess = self.db.query_one(
            """
            SELECT es.*, p.name AS plan_name, p.duration_minutes, p.exam_id,
                   s.code AS subject_code, s.name AS subject_name, er.room_name, u.full_name AS proctor_name
            FROM exam_sessions es
            JOIN exam_plans p ON p.id = es.plan_id
            JOIN subjects s ON s.id = p.subject_id
            JOIN exam_rooms er ON er.id = es.room_id
            LEFT JOIN users u ON u.id = es.proctor_id
            WHERE es.id = ?
            """,
            (session_id,),
        )
        if not sess:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
        if actor.role == ROLE_GIAM_THI and sess["proctor_id"] != actor.user_id:
            raise ProtocolError(ERR.FORBIDDEN, "Bạn không được phân công giám sát ca thi này")

        online_ids = online_user_ids or set()
        candidates = self.db.query_all(
            """
            SELECT reg.seat_no, reg.student_id, u.username, u.full_name, st.student_code, st.class_name,
                   ec.code AS exam_code, sub.id AS submission_id, sub.status AS sub_status,
                   sub.last_seq, sub.saved_at, sub.submitted_at,
                   (SELECT COUNT(*) FROM submission_answers sa WHERE sa.submission_id = sub.id AND sa.selected_option_id IS NOT NULL) AS answered_count,
                   (SELECT COUNT(*) FROM exam_code_questions ecq WHERE ecq.exam_code_id = reg.exam_code_id) AS total_questions
            FROM exam_registrations reg
            JOIN users u ON u.id = reg.student_id
            LEFT JOIN students st ON st.user_id = u.id
            LEFT JOIN exam_codes ec ON ec.id = reg.exam_code_id
            LEFT JOIN submissions sub ON sub.exam_session_id = reg.exam_session_id AND sub.student_id = reg.student_id
            WHERE reg.exam_session_id = ?
            ORDER BY reg.seat_no ASC
            """,
            (session_id,),
        )

        for c in candidates:
            sub_status = c["sub_status"]
            is_online = c["student_id"] in online_ids
            if sub_status in ("SUBMITTED", "AUTO_SUBMITTED"):
                c["live_state"] = sub_status
            elif sub_status == "IN_PROGRESS":
                c["live_state"] = "Đang thi" if is_online else "Mất kết nối"
            else:
                c["live_state"] = "Đã trực tuyến (chưa vào bài)" if is_online else "Chưa vào thi"
            c["is_online"] = is_online

        incidents = self.db.query_all(
            """
            SELECT inc.*, u.username AS student_username, u.full_name AS student_name
            FROM incidents inc
            LEFT JOIN users u ON u.id = inc.student_id
            WHERE inc.exam_session_id = ?
            ORDER BY inc.id DESC
            """,
            (session_id,),
        )

        return {
            "session": {
                **sess,
                "remaining_sec": _remaining_seconds(sess["end_at"]) if sess["status"] == "OPEN" else 0,
            },
            "candidates": candidates,
            "incidents": incidents,
        }

    def close_session(
        self,
        actor: SessionInfo,
        data: dict[str, Any],
        ip_addr: str,
        notify_cb: Callable[[int, int, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Giám thị đóng ca thi và thu toàn bộ bài đang làm."""
        session_id = int(data.get("exam_session_id", 0))
        sess = self.db.query_one("SELECT * FROM exam_sessions WHERE id = ?", (session_id,))
        if not sess:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
        if actor.role != ROLE_GIAM_THI or sess["proctor_id"] != actor.user_id:
            raise ProtocolError(ERR.FORBIDDEN, "Bạn không phải Giám thị của ca thi này")
        if sess["status"] in ("CLOSED", "ARCHIVED"):
            return {"exam_session_id": session_id, "status": sess["status"], "auto_submitted": 0}

        closed_items = self._force_close_session(session_id)
        if notify_cb:
            for sid, res in closed_items:
                notify_cb(sid, session_id, res)

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "SESSION_CLOSE", "session", str(session_id),
            f"Thu {len(closed_items)} bài chưa nộp",
        )
        candidates = self.db.query_all(
            "SELECT student_id FROM exam_registrations WHERE exam_session_id=?",
            (session_id,),
        )
        self.user_service.notify_users(
            [row["student_id"] for row in candidates], "SESSION_CLOSE", "Ca thi đã kết thúc",
            f"Ca {sess['session_name']} đã đóng. Bài đang làm đã được thu tự động.",
            "exam_session", str(session_id),
        )
        return {"exam_session_id": session_id, "status": "CLOSED", "auto_submitted": len(closed_items)}

    def log_incident(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        session_id = int(data.get("exam_session_id", 0))
        student_id = data.get("student_id")
        severity = str(data.get("severity", "MEDIUM")).strip().upper()
        desc = str(data.get("description", "")).strip()
        if severity not in ("LOW", "MEDIUM", "HIGH"):
            raise ProtocolError(ERR.INVALID_PARAM, "Mức độ sự cố phải là LOW/MEDIUM/HIGH")
        if not session_id or not desc:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu ca thi hoặc mô tả sự cố")
        session = self.db.query_one("SELECT id, proctor_id FROM exam_sessions WHERE id = ?", (session_id,))
        if not session:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
        if actor.role != ROLE_GIAM_THI or session["proctor_id"] != actor.user_id:
            raise ProtocolError(ERR.FORBIDDEN, "Bạn không được phân công coi ca thi này")

        inc_id = self.db.execute(
            """
            INSERT INTO incidents (exam_session_id, student_id, reported_by, severity, description, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (session_id, int(student_id) if student_id else None, actor.user_id, severity, desc, now_iso()),
        )
        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "INCIDENT_LOG", "session", str(session_id),
            f"[{severity}] {desc}",
        )
        self.user_service.notify_role(
            ROLE_KHAO_THI, "INCIDENT_LOG", "Có sự cố coi thi mới",
            f"Ca #{session_id} · {severity}: {desc}", "exam_session", str(session_id),
        )
        return {"id": inc_id, "exam_session_id": session_id, "severity": severity}

    # -------------------- SINH VIÊN LÀM BÀI THI --------------------

    def list_my_exams(self, actor: SessionInfo) -> dict[str, Any]:
        rows = self.db.query_all(
            """
            SELECT es.id AS exam_session_id, es.session_name, es.status AS session_status,
                   es.started_at, es.end_at, es.results_published,
                   p.name AS plan_name, p.scheduled_at, p.duration_minutes,
                   s.id AS subject_id, s.code AS subject_code, s.name AS subject_name,
                   er.room_name, reg.seat_no, st.student_code, ec.code AS exam_code,
                   sub.id AS submission_id, sub.status AS submission_status, sub.submitted_at,
                   CASE WHEN res.published = 1 THEN res.score ELSE NULL END AS score,
                   CASE WHEN res.published = 1 THEN res.correct_count ELSE NULL END AS correct_count,
                   res.total_questions
            FROM exam_registrations reg
            JOIN exam_sessions es ON es.id = reg.exam_session_id
            JOIN exam_plans p ON p.id = es.plan_id
            JOIN subjects s ON s.id = p.subject_id
            JOIN exam_rooms er ON er.id = es.room_id
            LEFT JOIN students st ON st.user_id = reg.student_id
            LEFT JOIN exam_codes ec ON ec.id = reg.exam_code_id
            LEFT JOIN submissions sub ON sub.exam_session_id = es.id AND sub.student_id = reg.student_id
            LEFT JOIN results res ON res.submission_id = sub.id
            WHERE reg.student_id = ?
            ORDER BY es.id DESC
            """,
            (actor.user_id,),
        )
        for r in rows:
            r["remaining_sec"] = _remaining_seconds(r["end_at"]) if r["session_status"] == "OPEN" else 0
        return {"items": rows}

    def join_exam(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Chỉ cho sinh viên bắt đầu hoặc tiếp tục bài thi sau khi giám thị mở ca."""
        session_id = int(data.get("exam_session_id", 0))
        reg = self.db.query_one(
            """
            SELECT reg.*, es.status AS session_status, es.opened_at, es.started_at, es.end_at,
                   es.session_name, ec.code AS exam_code, p.duration_minutes, p.scheduled_at,
                   p.exam_id, s.name AS subject_name
            FROM exam_registrations reg
            JOIN exam_sessions es ON es.id = reg.exam_session_id
            JOIN exam_plans p ON p.id = es.plan_id
            JOIN subjects s ON s.id = p.subject_id
            LEFT JOIN exam_codes ec ON ec.id = reg.exam_code_id
            WHERE reg.exam_session_id = ? AND reg.student_id = ?
            """,
            (session_id, actor.user_id),
        )
        if not reg:
            raise ProtocolError(ERR.NOT_IN_ROOM, "Bạn không thuộc danh sách phòng/ca thi này")

        sub = self.db.query_one(
            "SELECT * FROM submissions WHERE exam_session_id = ? AND student_id = ?",
            (session_id, actor.user_id),
        )
        if sub and sub["status"] in ("SUBMITTED", "AUTO_SUBMITTED"):
            raise ProtocolError(ERR.ALREADY_SUBMITTED, "Bạn đã nộp bài cho ca thi này")

        if reg["session_status"] in ("CLOSED", "ARCHIVED"):
            raise ProtocolError(ERR.EXAM_ENDED, "Ca thi đã kết thúc")
        if reg["session_status"] != "OPEN":
            raise ProtocolError(ERR.INVALID_STATE, "Chỉ được bắt đầu thi sau khi giám thị mở ca")

        now_dt = now_utc()
        now = now_iso()
        session_end_at = reg["end_at"]
        if sub is None:
            opened_at_raw = reg["opened_at"] or reg["started_at"]
            if not opened_at_raw:
                raise ProtocolError(ERR.INVALID_STATE, "Giám thị chưa xác nhận mở ca thi")
            opened_at = parse_iso(opened_at_raw)
            if now_dt > opened_at + timedelta(minutes=LATE_ENTRY_MINUTES):
                raise ProtocolError(ERR.EXAM_ENDED, f"Đã quá thời hạn vào thi ({LATE_ENTRY_MINUTES} phút)")

        rem = _remaining_seconds(session_end_at)
        if rem <= 0:
            raise ProtocolError(ERR.EXAM_ENDED, "Đã hết thời gian làm bài")

        exam_code_id = reg["exam_code_id"]
        exam_code_str = reg["exam_code"] or ""

        if sub is None:
            exam_id = reg["exam_id"]
            if exam_id:
                eq_rows = self.db.query_all(
                    """SELECT eq.question_id, eq.points, q.content, q.topic
                       FROM exam_questions eq JOIN question_bank q ON q.id=eq.question_id
                       WHERE eq.exam_id = ? ORDER BY eq.position ASC""",
                    (exam_id,),
                )
            else:
                eq_rows = []

            with self.db.transaction() as conn:
                if eq_rows:
                    personal_code = f"SV-{session_id}-{actor.user_id}"
                    existing_ec = conn.execute(
                        "SELECT id, code FROM exam_codes WHERE exam_id = ? AND code = ?",
                        (exam_id, personal_code),
                    ).fetchone()
                    if existing_ec:
                        exam_code_id = existing_ec["id"]
                        exam_code_str = existing_ec["code"]
                    else:
                        cur_ec = conn.execute(
                            "INSERT INTO exam_codes (exam_id, code, created_by, created_at) VALUES (?, ?, ?, ?)",
                            (exam_id, personal_code, actor.user_id, now),
                        )
                        exam_code_id = cur_ec.lastrowid
                        exam_code_str = personal_code
                        for disp, eq in enumerate(fisher_yates_shuffle(eq_rows), start=1):
                            qid = eq["question_id"]
                            opts = conn.execute(
                                "SELECT id, is_correct, content FROM question_options WHERE question_id = ? ORDER BY option_order",
                                (qid,),
                            ).fetchall()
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
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    exam_code_id, qid, disp, json.dumps(shuffled_opts), correct_opt, eq["points"],
                                    eq["content"], eq["topic"],
                                    json.dumps(options_snapshot, ensure_ascii=False),
                                ),
                            )
                    conn.execute(
                        "UPDATE exam_registrations SET exam_code_id = ? WHERE exam_session_id = ? AND student_id = ?",
                        (exam_code_id, session_id, actor.user_id),
                    )
                elif not exam_code_id:
                    raise ProtocolError(ERR.INVALID_STATE, "Đề thi chưa có câu hỏi")

                cur = conn.execute(
                    """
                    INSERT INTO submissions (exam_session_id, student_id, exam_code_id, status, last_seq, started_at, saved_at)
                    VALUES (?, ?, ?, 'IN_PROGRESS', 0, ?, ?)
                    """,
                    (session_id, actor.user_id, exam_code_id, now, now),
                )
                sub_id = cur.lastrowid
            last_seq = 0
            saved_answers: list[dict[str, Any]] = []
            resumed = False
        else:
            sub_id = sub["id"]
            last_seq = sub["last_seq"]
            exam_code_id = sub["exam_code_id"]
            ec_row = self.db.query_one("SELECT code FROM exam_codes WHERE id = ?", (exam_code_id,))
            exam_code_str = ec_row["code"] if ec_row else exam_code_str
            saved_answers = self.db.query_all(
                """
                SELECT question_id, selected_option_id AS option_id, is_flagged, seq, saved_at
                FROM submission_answers
                WHERE submission_id = ?
                """,
                (sub_id,),
            )
            resumed = True

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr,
            "JOIN_EXAM_RESUME" if resumed else "JOIN_EXAM",
            "session", str(session_id),
            f"submission_id={sub_id}, exam_code={exam_code_str}",
        )
        return {
            "submission_id": sub_id,
            "exam_session_id": session_id,
            "session_name": reg["session_name"],
            "subject_name": reg["subject_name"],
            "exam_code_id": exam_code_id,
            "exam_code": exam_code_str,
            "end_at": session_end_at,
            "remaining_sec": rem,
            "last_seq": last_seq,
            "resumed": resumed,
            "saved_answers": saved_answers,
        }

    def join_waiting_room(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        """Cho sinh viên vào phòng chờ; không tạo submission cho tới khi ca OPEN."""
        session_id = int(data.get("exam_session_id", 0))
        reg = self.db.query_one(
            """SELECT reg.student_id, es.status, es.started_at, es.end_at, es.session_name
            FROM exam_registrations reg JOIN exam_sessions es ON es.id=reg.exam_session_id
            WHERE reg.exam_session_id=? AND reg.student_id=?""",
            (session_id, actor.user_id),
        )
        if not reg:
            raise ProtocolError(ERR.NOT_IN_ROOM, "Bạn không thuộc danh sách phòng/ca thi này")
        remaining = _remaining_seconds(reg["end_at"])
        return {
            "exam_session_id": session_id,
            "status": reg["status"],
            "can_start": reg["status"] == "OPEN" and remaining > 0,
            "remaining_sec": remaining,
            "session_name": reg["session_name"],
        }

    def get_exam_state(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        session_id = int(data.get("exam_session_id", 0))
        waiting = self.join_waiting_room(actor, data)
        if waiting["status"] != "OPEN":
            return waiting
        return self.join_exam(actor, data, "")

    def heartbeat(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        session_id = int(data.get("exam_session_id", 0))
        if not session_id:
            return {"server_time": now_iso(), "remaining_sec": None}
        sess = self.db.query_one(
            "SELECT status, end_at FROM exam_sessions WHERE id=?",
            (session_id,),
        )
        if not sess:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
        return {
            "server_time": now_iso(),
            "status": sess["status"],
            "remaining_sec": _remaining_seconds(sess["end_at"]),
        }

    def get_exam_paper(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        """Lấy đề thi theo mã đề của thí sinh. TUYỆT ĐỐI loại bỏ is_correct và correct_option_id."""
        session_id = int(data.get("exam_session_id", 0))
        sub = self.db.query_one(
            """
            SELECT sub.*, es.status AS session_status, es.end_at, ec.code AS exam_code
            FROM submissions sub
            JOIN exam_sessions es ON es.id = sub.exam_session_id
            JOIN exam_codes ec ON ec.id = sub.exam_code_id
            WHERE sub.exam_session_id = ? AND sub.student_id = ?
            """,
            (session_id, actor.user_id),
        )
        if not sub:
            raise ProtocolError(ERR.INVALID_STATE, "Hãy gọi JOIN_EXAM trước khi lấy đề")
        if sub["status"] != "IN_PROGRESS":
            raise ProtocolError(ERR.ALREADY_SUBMITTED, "Bài thi đã được nộp")
        if sub["session_status"] != "OPEN" or _remaining_seconds(sub["end_at"]) <= 0:
            raise ProtocolError(ERR.EXAM_ENDED, "Đã hết thời gian làm bài")

        q_rows = self.db.query_all(
            """
            SELECT ecq.question_id, ecq.display_order, ecq.option_order_json, ecq.points,
                   ecq.question_content AS content, ecq.question_topic AS topic,
                   ecq.options_snapshot
            FROM exam_code_questions ecq
            WHERE ecq.exam_code_id = ?
            ORDER BY ecq.display_order ASC
            """,
            (sub["exam_code_id"],),
        )
        labels = ["A", "B", "C", "D"]
        questions_out: list[dict[str, Any]] = []
        for qr in q_rows:
            try:
                visible_option_ids = [int(option_id) for option_id in json.loads(qr["option_order_json"])]
                snapshot = json.loads(qr["options_snapshot"] or "[]")
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                raise ProtocolError(
                    ERR.SERVER_ERROR, "Mã đề thiếu bản chụp nội dung câu hỏi"
                ) from exc
            snapshot_by_id = {
                int(option["option_id"]): option for option in snapshot
            }
            opts_out = []
            for idx, oid in enumerate(visible_option_ids):
                option = snapshot_by_id.get(oid)
                if option is None:
                    raise ProtocolError(
                        ERR.SERVER_ERROR, "Mã đề thiếu bản chụp nội dung phương án"
                    )
                opts_out.append({
                    "option_id": oid,
                    "label": labels[idx] if idx < 4 else str(idx + 1),
                    "content": option.get("content", ""),
                })
            questions_out.append({
                "question_id": qr["question_id"],
                "display_order": qr["display_order"],
                "topic": qr["topic"],
                "points": qr["points"],
                "content": qr["content"],
                "options": opts_out,
            })

        saved = self.db.query_all(
            "SELECT question_id, selected_option_id AS option_id, is_flagged, seq, saved_at FROM submission_answers WHERE submission_id = ?",
            (sub["id"],),
        )

        return {
            "submission_id": sub["id"],
            "exam_session_id": session_id,
            "exam_code": sub["exam_code"],
            "remaining_sec": _remaining_seconds(sub["end_at"]),
            "last_seq": sub["last_seq"],
            "questions": questions_out,
            "saved_answers": saved,
        }

    def save_answer(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        """Lưu ngay một đáp án sinh viên vừa chọn vào SQLite (UPSERT theo seq)."""
        session_id = int(data.get("exam_session_id", 0))
        question_id = int(data.get("question_id", 0))
        option_id = data.get("option_id")
        if option_id is not None:
            option_id = int(option_id)
        seq = int(data.get("seq", 0))
        is_flagged = data.get("is_flagged")

        if session_id <= 0 or question_id <= 0 or seq <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu exam_session_id, question_id hoặc seq")

        now = now_iso()
        # Kiểm tra nhanh ngoài lock ghi
        sub_pre = self.db.query_one(
            """
            SELECT sub.id, sub.exam_code_id, sub.status, sub.last_seq, es.status AS session_status, es.end_at
            FROM submissions sub
            JOIN exam_sessions es ON es.id = sub.exam_session_id
            WHERE sub.exam_session_id = ? AND sub.student_id = ?
            """,
            (session_id, actor.user_id),
        )
        if not sub_pre:
            raise ProtocolError(ERR.INVALID_STATE, "Chưa vào bài thi")
        if sub_pre["status"] != "IN_PROGRESS":
            raise ProtocolError(ERR.ALREADY_SUBMITTED, "Bài thi đã nộp, không thể sửa đáp án")
        if sub_pre["session_status"] != "OPEN":
            raise ProtocolError(ERR.EXAM_ENDED, "Ca thi đã đóng")
        rem = _remaining_seconds(sub_pre["end_at"])
        if rem <= 0:
            raise ProtocolError(ERR.EXAM_ENDED, "Đã hết thời gian làm bài")

        valid_map = self._get_valid_options_map(int(sub_pre["exam_code_id"]))
        valid_opts = valid_map.get(question_id)
        if valid_opts is None:
            raise ProtocolError(ERR.INVALID_PARAM, "Câu hỏi không thuộc mã đề của bạn")
        if option_id is not None and option_id not in valid_opts:
            raise ProtocolError(ERR.INVALID_PARAM, "Đáp án không hợp lệ với câu hỏi này")

        flag_param = 1 if is_flagged else 0
        with self.db.transaction() as conn:
            # Update the parent row first so the state check, last_seq update,
            # and saved_at timestamp happen in one statement. RETURNING avoids
            # a second read while retaining the serialized sequence value.
            sub = conn.execute(
                """UPDATE submissions
                   SET last_seq = MAX(last_seq, ?), saved_at = ?
                   WHERE id = ? AND status = 'IN_PROGRESS'
                   RETURNING id, last_seq""",
                (seq, now, sub_pre["id"]),
            ).fetchone()
            if not sub:
                raise ProtocolError(ERR.ALREADY_SUBMITTED, "Bài thi đã nộp, không thể sửa đáp án")

            if is_flagged is None:
                conn.execute(
                    """
                    INSERT INTO submission_answers (submission_id, question_id, selected_option_id, is_flagged, seq, saved_at)
                    VALUES (?, ?, ?, 0, ?, ?)
                    ON CONFLICT(submission_id, question_id) DO UPDATE SET
                        selected_option_id = excluded.selected_option_id,
                        seq = excluded.seq,
                        saved_at = excluded.saved_at
                    WHERE excluded.seq > submission_answers.seq
                    """,
                    (sub["id"], question_id, option_id, seq, now),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO submission_answers (submission_id, question_id, selected_option_id, is_flagged, seq, saved_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(submission_id, question_id) DO UPDATE SET
                        selected_option_id = excluded.selected_option_id,
                        is_flagged = excluded.is_flagged,
                        seq = excluded.seq,
                        saved_at = excluded.saved_at
                    WHERE excluded.seq > submission_answers.seq
                    """,
                    (sub["id"], question_id, option_id, flag_param, seq, now),
                )

            new_last_seq = int(sub["last_seq"])

        return {
            "saved_seq": seq,
            "last_seq": new_last_seq,
            "question_id": question_id,
            "option_id": option_id,
            "saved_at": now,
            "remaining_sec": rem,
        }

    def flag_question(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        """Đánh dấu hoặc bỏ đánh dấu câu hỏi phân vân, lưu ngay lên Server."""
        session_id = int(data.get("exam_session_id", 0))
        question_id = int(data.get("question_id", 0))
        is_flagged = 1 if data.get("is_flagged", True) else 0
        seq = int(data.get("seq", 0))
        if session_id <= 0 or question_id <= 0 or seq <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu tham số đánh dấu câu")

        now = now_iso()
        with self.db.transaction() as conn:
            sub = conn.execute(
                """
                SELECT sub.*, es.status AS session_status, es.end_at
                FROM submissions sub JOIN exam_sessions es ON es.id = sub.exam_session_id
                WHERE sub.exam_session_id = ? AND sub.student_id = ?
                """,
                (session_id, actor.user_id),
            ).fetchone()
            if not sub:
                raise ProtocolError(ERR.INVALID_STATE, "Chưa vào bài thi")
            if sub["status"] != "IN_PROGRESS":
                raise ProtocolError(ERR.ALREADY_SUBMITTED, "Bài thi đã nộp")
            rem = _remaining_seconds(sub["end_at"])
            if sub["session_status"] != "OPEN" or rem <= 0:
                raise ProtocolError(ERR.EXAM_ENDED, "Đã hết thời gian")

            ecq = conn.execute(
                "SELECT id FROM exam_code_questions WHERE exam_code_id = ? AND question_id = ?",
                (sub["exam_code_id"], question_id),
            ).fetchone()
            if not ecq:
                raise ProtocolError(ERR.INVALID_PARAM, "Câu hỏi không thuộc mã đề")

            existing = conn.execute(
                "SELECT seq FROM submission_answers WHERE submission_id = ? AND question_id = ?",
                (sub["id"], question_id),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO submission_answers (submission_id, question_id, selected_option_id, is_flagged, seq, saved_at)
                    VALUES (?, ?, NULL, ?, ?, ?)
                    """,
                    (sub["id"], question_id, is_flagged, seq, now),
                )
            elif seq > existing["seq"]:
                conn.execute(
                    "UPDATE submission_answers SET is_flagged = ?, seq = ?, saved_at = ? WHERE submission_id = ? AND question_id = ?",
                    (is_flagged, seq, now, sub["id"], question_id),
                )

            new_last_seq = max(int(sub["last_seq"]), seq)
            conn.execute("UPDATE submissions SET last_seq = ?, saved_at = ? WHERE id = ?", (new_last_seq, now, sub["id"]))

        return {"question_id": question_id, "is_flagged": bool(is_flagged), "saved_seq": seq, "remaining_sec": rem}

    def sync_answers(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        """Đồng bộ hàng loạt các câu trả lời chưa xác nhận và trả về bản chuẩn từ Server."""
        session_id = int(data.get("exam_session_id", 0))
        items = data.get("answers") or []
        if session_id <= 0 or not isinstance(items, list):
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu exam_session_id hoặc danh sách answers")

        now = now_iso()
        with self.db.transaction() as conn:
            sub = conn.execute(
                """
                SELECT sub.*, es.status AS session_status, es.end_at
                FROM submissions sub JOIN exam_sessions es ON es.id = sub.exam_session_id
                WHERE sub.exam_session_id = ? AND sub.student_id = ?
                """,
                (session_id, actor.user_id),
            ).fetchone()
            if not sub:
                raise ProtocolError(ERR.INVALID_STATE, "Chưa vào bài thi")

            rem = _remaining_seconds(sub["end_at"]) if sub["session_status"] == "OPEN" else 0
            can_write = sub["status"] == "IN_PROGRESS" and sub["session_status"] == "OPEN" and rem > 0

            if can_write and items:
                valid_rows = conn.execute(
                    "SELECT question_id, option_order_json FROM exam_code_questions WHERE exam_code_id = ?",
                    (sub["exam_code_id"],),
                ).fetchall()
                valid_map = {r["question_id"]: set(json.loads(r["option_order_json"])) for r in valid_rows}

                max_seq = int(sub["last_seq"])
                for item in items:
                    qid = int(item.get("question_id", 0))
                    seq = int(item.get("seq", 0))
                    if qid not in valid_map or seq <= 0:
                        continue
                    opt_id = item.get("option_id")
                    if opt_id is not None:
                        opt_id = int(opt_id)
                        if opt_id not in valid_map[qid]:
                            continue
                    is_flagged = item.get("is_flagged")

                    existing = conn.execute(
                        "SELECT selected_option_id, is_flagged, seq FROM submission_answers WHERE submission_id = ? AND question_id = ?",
                        (sub["id"], qid),
                    ).fetchone()
                    if existing is None:
                        conn.execute(
                            """
                            INSERT INTO submission_answers (submission_id, question_id, selected_option_id, is_flagged, seq, saved_at)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (sub["id"], qid, opt_id, 1 if is_flagged else 0, seq, now),
                        )
                    elif seq > existing["seq"]:
                        new_opt = opt_id if "option_id" in item else existing["selected_option_id"]
                        new_flag = (1 if is_flagged else 0) if is_flagged is not None else existing["is_flagged"]
                        conn.execute(
                            """
                            UPDATE submission_answers
                            SET selected_option_id = ?, is_flagged = ?, seq = ?, saved_at = ?
                            WHERE submission_id = ? AND question_id = ?
                            """,
                            (new_opt, new_flag, seq, now, sub["id"], qid),
                        )
                    if seq > max_seq:
                        max_seq = seq

                conn.execute("UPDATE submissions SET last_seq = ?, saved_at = ? WHERE id = ?", (max_seq, now, sub["id"]))

            authoritative = conn.execute(
                """
                SELECT question_id, selected_option_id AS option_id, is_flagged, seq, saved_at
                FROM submission_answers
                WHERE submission_id = ?
                """,
                (sub["id"],),
            ).fetchall()
            latest_sub = conn.execute("SELECT status, last_seq FROM submissions WHERE id = ?", (sub["id"],)).fetchone()

        return {
            "exam_session_id": session_id,
            "status": latest_sub["status"],
            "last_seq": latest_sub["last_seq"],
            "remaining_sec": rem,
            "answers": [dict(r) for r in authoritative],
        }

    def get_progress(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        session_id = int(data.get("exam_session_id", 0))
        sub = self.db.query_one(
            """
            SELECT sub.*, es.status AS session_status, es.end_at
            FROM submissions sub JOIN exam_sessions es ON es.id = sub.exam_session_id
            WHERE sub.exam_session_id = ? AND sub.student_id = ?
            """,
            (session_id, actor.user_id),
        )
        if not sub:
            raise ProtocolError(ERR.INVALID_STATE, "Chưa vào bài thi")
        counts = self.db.query_one(
            """
            SELECT
                SUM(CASE WHEN selected_option_id IS NOT NULL THEN 1 ELSE 0 END) AS answered_count,
                SUM(CASE WHEN is_flagged = 1 THEN 1 ELSE 0 END) AS flagged_count
            FROM submission_answers
            WHERE submission_id = ?
            """,
            (sub["id"],),
        )
        total_q = self.db.query_one(
            "SELECT COUNT(*) AS cnt FROM exam_code_questions WHERE exam_code_id = ?",
            (sub["exam_code_id"],),
        )["cnt"]
        rem = _remaining_seconds(sub["end_at"]) if sub["session_status"] == "OPEN" else 0
        return {
            "submission_id": sub["id"],
            "status": sub["status"],
            "answered_count": counts["answered_count"] or 0,
            "flagged_count": counts["flagged_count"] or 0,
            "total_questions": total_q,
            "last_seq": sub["last_seq"],
            "remaining_sec": rem,
        }

    def submit_exam(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Nộp bài thi (idempotent): bù đáp án cuối nếu còn hạn/ân hạn, khóa bài và chấm điểm trong 1 transaction."""
        session_id = int(data.get("exam_session_id", 0))
        pending_answers = data.get("answers") or []
        if session_id <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu exam_session_id")

        now_dt = now_utc()
        now = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

        with self.db.transaction() as conn:
            sub = conn.execute(
                """
                SELECT sub.*, es.status AS session_status, es.end_at, es.results_published
                FROM submissions sub
                JOIN exam_sessions es ON es.id = sub.exam_session_id
                WHERE sub.exam_session_id = ? AND sub.student_id = ?
                """,
                (session_id, actor.user_id),
            ).fetchone()
            if not sub:
                raise ProtocolError(ERR.INVALID_STATE, "Chưa vào bài thi")

            # Idempotent: đã nộp rồi thì trả về kết quả cũ, không chấm lại
            if sub["status"] in ("SUBMITTED", "AUTO_SUBMITTED"):
                res = conn.execute("SELECT * FROM results WHERE submission_id = ?", (sub["id"],)).fetchone()
                return self._format_submit_response(dict(sub), dict(res) if res else None, already_submitted=True)

            end_dt = parse_iso(sub["end_at"]) if sub["end_at"] else now_dt
            within_grace = now_dt <= (end_dt + timedelta(seconds=SUBMIT_GRACE_SEC))

            if within_grace and isinstance(pending_answers, list) and pending_answers:
                valid_rows = conn.execute(
                    "SELECT question_id, option_order_json FROM exam_code_questions WHERE exam_code_id = ?",
                    (sub["exam_code_id"],),
                ).fetchall()
                valid_map = {r["question_id"]: set(json.loads(r["option_order_json"])) for r in valid_rows}
                max_seq = int(sub["last_seq"])
                for item in pending_answers:
                    qid = int(item.get("question_id", 0))
                    seq = int(item.get("seq", 0))
                    if qid not in valid_map or seq <= 0:
                        continue
                    opt_id = item.get("option_id")
                    if opt_id is not None:
                        opt_id = int(opt_id)
                        if opt_id not in valid_map[qid]:
                            continue
                    existing = conn.execute(
                        "SELECT seq, is_flagged FROM submission_answers WHERE submission_id = ? AND question_id = ?",
                        (sub["id"], qid),
                    ).fetchone()
                    if existing is None:
                        conn.execute(
                            """
                            INSERT INTO submission_answers (submission_id, question_id, selected_option_id, is_flagged, seq, saved_at)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (sub["id"], qid, opt_id, 1 if item.get("is_flagged") else 0, seq, now),
                        )
                    elif seq > existing["seq"]:
                        conn.execute(
                            """
                            UPDATE submission_answers
                            SET selected_option_id = ?, seq = ?, saved_at = ?
                            WHERE submission_id = ? AND question_id = ?
                            """,
                            (opt_id, seq, now, sub["id"], qid),
                        )
                    max_seq = max(max_seq, seq)
                conn.execute("UPDATE submissions SET last_seq = ? WHERE id = ?", (max_seq, sub["id"]))

            target_status = "SUBMITTED" if within_grace else "AUTO_SUBMITTED"
            cur = conn.execute(
                """
                UPDATE submissions
                SET status = ?, submitted_at = ?, saved_at = ?
                WHERE id = ? AND status = 'IN_PROGRESS'
                """,
                (target_status, now, now, sub["id"]),
            )
            if cur.rowcount == 0:
                # Đã bị luồng khác thu/nộp đồng thời
                latest_sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (sub["id"],)).fetchone()
                res = conn.execute("SELECT * FROM results WHERE submission_id = ?", (sub["id"],)).fetchone()
                return self._format_submit_response(dict(latest_sub), dict(res) if res else None, already_submitted=True)

            result_row = grade_submission_in_tx(
                conn,
                sub["id"],
                now,
                published=int(sub["results_published"]),
            )
            latest_sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (sub["id"],)).fetchone()

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "SUBMIT_EXAM", "submission", str(sub["id"]),
            f"status={latest_sub['status']}, score={result_row['score']}",
        )
        return self._format_submit_response(dict(latest_sub), result_row, already_submitted=False)

    @staticmethod
    def _format_submit_response(
        sub: dict[str, Any],
        res: dict[str, Any] | None,
        already_submitted: bool,
    ) -> dict[str, Any]:
        published = bool(res and res["published"])
        return {
            "already_submitted": already_submitted,
            "submission_id": sub["id"],
            "status": sub["status"],
            "submitted_at": sub["submitted_at"],
            "published": published,
            "total_questions": res["total_questions"] if res else 0,
            "correct_count": res["correct_count"] if (res and published) else None,
            "score": res["score"] if (res and published) else None,
            "result_id": res["id"] if res else None,
        }

    # -------------------- TỰ THU BÀI KHI HẾT GIỜ (SCHEDULER) --------------------

    def auto_submit_expired_sessions(
        self,
        notify_cb: Callable[[int, int, dict[str, Any]], None] | None = None,
    ) -> int:
        """Quét các ca thi hết giờ, tự thu bài từ đáp án đã lưu và đóng ca."""
        now = now_iso()
        expired = self.db.query_all(
            "SELECT id FROM exam_sessions WHERE status = 'OPEN' AND end_at IS NOT NULL AND end_at <= ?",
            (now,),
        )
        total_closed = 0
        for row in expired:
            sid = row["id"]
            closed_items = self._force_close_session(sid)
            total_closed += len(closed_items)
            if notify_cb:
                for student_id, res in closed_items:
                    notify_cb(student_id, sid, res)
        return total_closed

    def _force_close_session(self, session_id: int) -> list[tuple[int, dict[str, Any]]]:
        now = now_iso()
        closed_items: list[tuple[int, dict[str, Any]]] = []
        with self.db.transaction() as conn:
            sess = conn.execute("SELECT * FROM exam_sessions WHERE id = ?", (session_id,)).fetchone()
            if not sess or sess["status"] in ("CLOSED", "ARCHIVED"):
                return []
            in_prog = conn.execute(
                "SELECT * FROM submissions WHERE exam_session_id = ? AND status = 'IN_PROGRESS'",
                (session_id,),
            ).fetchall()
            for sub in in_prog:
                conn.execute(
                    """
                    UPDATE submissions
                    SET status = 'AUTO_SUBMITTED', submitted_at = ?, saved_at = ?
                    WHERE id = ? AND status = 'IN_PROGRESS'
                    """,
                    (now, now, sub["id"]),
                )
                res = grade_submission_in_tx(conn, sub["id"], now, published=int(sess["results_published"]))
                closed_items.append((sub["student_id"], res))
            conn.execute(
                "UPDATE exam_sessions SET status = 'CLOSED', closed_at = ? WHERE id = ?",
                (now, session_id),
            )
        if closed_items:
            logger.info("Ca thi %s hết giờ/đóng ca: tự thu %d bài", session_id, len(closed_items))
        return closed_items
