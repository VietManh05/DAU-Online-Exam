"""Dịch vụ chấm điểm, kết quả, phúc khảo (SUB-07) và hồ sơ, báo cáo, lưu trữ, nhật ký (SUB-08)."""

from __future__ import annotations

import csv
import json
import logging
import math
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

import openpyxl

from common.constants import ARCHIVES_DIR, EXPORTS_DIR, ROLE_KHAO_THI, ROLE_SINH_VIEN
from common.protocol import ERR, ProtocolError
from common.utils import now_iso, sha256_file
from server.db_manager import DatabaseManager
from server.services.user_service import UserService
from server.session_middleware import SessionInfo

logger = logging.getLogger("dau.server.grading_archive")


def grade_submission_in_tx(
    conn: sqlite3.Connection,
    submission_id: int,
    graded_at: str,
    published: int = 0,
) -> dict[str, Any]:
    """Chấm điểm một bài làm dựa trên ánh xạ đáp án đúng của mã đề trong cùng transaction."""
    existing = conn.execute("SELECT * FROM results WHERE submission_id = ?", (submission_id,)).fetchone()
    if existing:
        return dict(existing)

    sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
    if not sub:
        raise ValueError(f"Không tìm thấy submission_id={submission_id}")

    code_qs = conn.execute(
        """
        SELECT question_id, correct_option_id, points, options_snapshot
        FROM exam_code_questions
        WHERE exam_code_id = ?
        """,
        (sub["exam_code_id"],),
    ).fetchall()

    for q in code_qs:
        try:
            snapshot_ids = {
                int(option["option_id"])
                for option in json.loads(q["options_snapshot"] or "[]")
            }
        except (TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"Mã đề hỏng bản chụp phương án cho câu {q['question_id']}"
            ) from exc
        if snapshot_ids and int(q["correct_option_id"]) not in snapshot_ids:
            raise ValueError(
                f"Đáp án đúng câu {q['question_id']} không khớp bản chụp phương án"
            )

    ans_rows = conn.execute(
        "SELECT question_id, selected_option_id FROM submission_answers WHERE submission_id = ?",
        (submission_id,),
    ).fetchall()
    ans_map = {r["question_id"]: r["selected_option_id"] for r in ans_rows}

    total_q = len(code_qs)
    correct_count = 0
    total_score = 0.0
    for q in code_qs:
        chosen = ans_map.get(q["question_id"])
        if chosen is not None and int(chosen) == int(q["correct_option_id"]):
            correct_count += 1
            total_score += float(q["points"])

    final_score = round(min(10.0, total_score), 2)
    conn.execute(
        """
        INSERT INTO results (submission_id, exam_session_id, student_id, correct_count, total_questions, score, graded_at, published)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (submission_id, sub["exam_session_id"], sub["student_id"], correct_count, total_q, final_score, graded_at, int(bool(published))),
    )
    row = conn.execute("SELECT * FROM results WHERE submission_id = ?", (submission_id,)).fetchone()
    return dict(row)


class GradingArchiveService:
    """Xử lý chấm điểm, thống kê, phúc khảo, xuất báo cáo, audit log và đóng gói lưu trữ."""

    def __init__(self, db: DatabaseManager, user_service: UserService) -> None:
        self.db = db
        self.user_service = user_service

    # -------------------- KẾT QUẢ & PHÚC KHẢO (SUB-07) --------------------

    def get_result(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        """Xem điểm và chi tiết bài làm. Sinh viên chỉ xem được bài của chính mình khi đã công bố."""
        if actor.role not in (ROLE_SINH_VIEN, ROLE_KHAO_THI):
            raise ProtocolError(ERR.FORBIDDEN, "Không có quyền xem kết quả thi")
        session_id = data.get("exam_session_id")
        student_id = data.get("student_id")

        if actor.role == ROLE_SINH_VIEN:
            if student_id is not None and int(student_id) != actor.user_id:
                raise ProtocolError(ERR.FORBIDDEN, "Sinh viên không được phép xem điểm của thí sinh khác")
            target_student_id = actor.user_id
        else:
            if student_id is None:
                # Trả về danh sách kết quả của ca thi
                if not session_id:
                    raise ProtocolError(ERR.INVALID_PARAM, "Thiếu exam_session_id hoặc student_id")
                rows = self.db.query_all(
                    """
                    SELECT r.*, u.username, u.full_name, st.student_code, ec.code AS exam_code, sub.status AS submission_status
                    FROM results r
                    JOIN submissions sub ON sub.id = r.submission_id
                    JOIN exam_codes ec ON ec.id = sub.exam_code_id
                    JOIN users u ON u.id = r.student_id
                    LEFT JOIN students st ON st.user_id = u.id
                    WHERE r.exam_session_id = ?
                    ORDER BY r.score DESC, u.username ASC
                    """,
                    (int(session_id),),
                )
                return {"items": rows}
            target_student_id = int(student_id)

        if not session_id:
            # Trả về tất cả kết quả đã công bố của sinh viên
            rows = self.db.query_all(
                """
                SELECT r.*, es.session_name, s.code AS subject_code, s.name AS subject_name,
                       sub.status AS submission_status, sub.submitted_at, ec.code AS exam_code
                FROM results r
                JOIN exam_sessions es ON es.id = r.exam_session_id
                JOIN exam_plans ep ON ep.id = es.plan_id
                JOIN subjects s ON s.id = ep.subject_id
                JOIN submissions sub ON sub.id = r.submission_id
                JOIN exam_codes ec ON ec.id = sub.exam_code_id
                WHERE r.student_id = ? AND r.published = 1
                ORDER BY r.graded_at DESC
                """,
                (target_student_id,),
            )
            return {"items": rows}

        res = self.db.query_one(
            """
            SELECT r.*, es.session_name, es.results_published, sub.exam_code_id, sub.status AS submission_status,
                   sub.submitted_at, ec.code AS exam_code, s.name AS subject_name
            FROM results r
            JOIN exam_sessions es ON es.id = r.exam_session_id
            JOIN exam_plans ep ON ep.id = es.plan_id
            JOIN subjects s ON s.id = ep.subject_id
            JOIN submissions sub ON sub.id = r.submission_id
            JOIN exam_codes ec ON ec.id = sub.exam_code_id
            WHERE r.exam_session_id = ? AND r.student_id = ?
            """,
            (int(session_id), target_student_id),
        )
        if not res:
            raise ProtocolError(ERR.INVALID_PARAM, "Chưa có kết quả cho ca thi này")

        if actor.role == ROLE_SINH_VIEN and not (res["published"] or res["results_published"]):
            raise ProtocolError(ERR.FORBIDDEN, "Kết quả ca thi chưa được Khảo thí công bố")

        details = self.db.query_all(
            """
            SELECT ecq.display_order, ecq.question_id, q.content, ecq.correct_option_id,
                   sa.selected_option_id, ecq.points,
                   (CASE WHEN sa.selected_option_id = ecq.correct_option_id THEN 1 ELSE 0 END) AS is_correct
            FROM exam_code_questions ecq
            JOIN question_bank q ON q.id = ecq.question_id
            LEFT JOIN submission_answers sa
                ON sa.submission_id = ? AND sa.question_id = ecq.question_id
            WHERE ecq.exam_code_id = ?
            ORDER BY ecq.display_order ASC
            """,
            (res["submission_id"], res["exam_code_id"]),
        )
        res["details"] = details
        return res

    def publish_results(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Khảo thí bật/tắt công bố điểm cho một ca thi."""
        session_id = int(data.get("exam_session_id", 0))
        publish = 1 if data.get("publish", True) else 0
        sess = self.db.query_one("SELECT id FROM exam_sessions WHERE id = ?", (session_id,))
        if not sess:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
        if publish:
            total = self.db.query_one(
                "SELECT COUNT(*) AS c FROM results WHERE exam_session_id=?",
                (session_id,),
            )["c"]
            pending = self.db.query_one(
                "SELECT COUNT(*) AS c FROM results WHERE exam_session_id=? AND approval_status!='APPROVED'",
                (session_id,),
            )["c"]
            if total == 0:
                raise ProtocolError(ERR.INVALID_STATE, "Ca thi chưa có kết quả để công bố")
            if pending:
                raise ProtocolError(ERR.INVALID_STATE, "Còn kết quả chưa được duyệt")

        with self.db.transaction() as conn:
            conn.execute("UPDATE exam_sessions SET results_published = ? WHERE id = ?", (publish, session_id))
            conn.execute("UPDATE results SET published = ? WHERE exam_session_id = ?", (publish, session_id))

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "PUBLISH_RESULTS", "session", str(session_id),
            f"publish={bool(publish)}",
        )
        candidates = self.db.query_all(
            "SELECT student_id FROM exam_registrations WHERE exam_session_id=?",
            (session_id,),
        )
        action = "RESULTS_PUBLISHED" if publish else "RESULTS_UNPUBLISHED"
        title = "Kết quả thi đã được công bố" if publish else "Kết quả thi đã được ẩn"
        message = "Bạn có thể mở mục Kết quả để xem điểm thi." if publish else "Kết quả ca thi hiện không còn được công bố."
        self.user_service.notify_users(
            [row["student_id"] for row in candidates], action, title, message,
            "exam_session", str(session_id),
        )
        return {"exam_session_id": session_id, "published": bool(publish)}

    def approve_results(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Khảo thí duyệt toàn bộ kết quả ca thi trước công bố."""
        session_id = int(data.get("exam_session_id", 0))
        sess = self.db.query_one("SELECT id FROM exam_sessions WHERE id=?", (session_id,))
        if not sess:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
        now = now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """UPDATE results
                   SET approval_status='APPROVED', approved_by=?, approved_at=?
                   WHERE exam_session_id=? AND approval_status!='APPROVED'""",
                (actor.user_id, now, session_id),
            )
        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "APPROVE_RESULTS", "session", str(session_id),
            "Duyệt kết quả để công bố",
        )
        return {"exam_session_id": session_id, "approved": True}

    def stats_score(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        """Thống kê điểm ca thi: dự thi, vắng, TB, cao/thấp nhất, phổ điểm."""
        if actor.role != ROLE_KHAO_THI:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Phòng Khảo thí được xem thống kê điểm")
        session_id = int(data.get("exam_session_id", 0))
        sess = self.db.query_one("SELECT id, session_name FROM exam_sessions WHERE id = ?", (session_id,))
        if not sess:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")

        reg_cnt = self.db.query_one(
            "SELECT COUNT(*) AS cnt FROM exam_registrations WHERE exam_session_id = ?",
            (session_id,),
        )["cnt"]
        rows = self.db.query_all("SELECT score FROM results WHERE exam_session_id = ?", (session_id,))
        scores = [float(r["score"]) for r in rows]
        attended = len(scores)
        absent = max(0, reg_cnt - attended)

        if scores:
            avg_score = round(sum(scores) / len(scores), 2)
            max_score = max(scores)
            min_score = min(scores)
        else:
            avg_score = max_score = min_score = 0.0

        buckets = {"0-2": 0, "2-4": 0, "4-5": 0, "5-6.5": 0, "6.5-8": 0, "8-9": 0, "9-10": 0}
        for sc in scores:
            if sc < 2:
                buckets["0-2"] += 1
            elif sc < 4:
                buckets["2-4"] += 1
            elif sc < 5:
                buckets["4-5"] += 1
            elif sc < 6.5:
                buckets["5-6.5"] += 1
            elif sc < 8:
                buckets["6.5-8"] += 1
            elif sc < 9:
                buckets["8-9"] += 1
            else:
                buckets["9-10"] += 1

        return {
            "exam_session_id": session_id,
            "session_name": sess["session_name"],
            "registered": reg_cnt,
            "attended": attended,
            "absent": absent,
            "avg_score": avg_score,
            "max_score": max_score,
            "min_score": min_score,
            "distribution": buckets,
        }

    def create_review_request(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_SINH_VIEN:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ sinh viên được tạo yêu cầu phúc khảo")
        try:
            result_id = int(data.get("result_id", 0))
        except (TypeError, ValueError) as exc:
            raise ProtocolError(ERR.INVALID_PARAM, "result_id không hợp lệ") from exc
        reason_raw = data.get("reason")
        reason = str(reason_raw).strip() if isinstance(reason_raw, str) else ""
        if result_id <= 0 or not reason:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu result_id hoặc lý do phúc khảo")

        with self.db.transaction() as conn:
            res = conn.execute("SELECT * FROM results WHERE id = ?", (result_id,)).fetchone()
            if not res:
                raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy kết quả thi")
            if res["student_id"] != actor.user_id:
                raise ProtocolError(ERR.FORBIDDEN, "Không thể gửi phúc khảo cho kết quả của người khác")
            if not res["published"]:
                raise ProtocolError(ERR.INVALID_STATE, "Kết quả chưa được công bố")

            pending = conn.execute(
                "SELECT id FROM review_requests WHERE result_id = ? AND status = 'PENDING'",
                (result_id,),
            ).fetchone()
            if pending:
                raise ProtocolError(ERR.INVALID_STATE, "Bạn đã có yêu cầu phúc khảo đang chờ xử lý")

            cur = conn.execute(
                """
                INSERT INTO review_requests (result_id, student_id, reason, status, created_at)
                VALUES (?, ?, ?, 'PENDING', ?)
                """,
                (result_id, actor.user_id, reason, now_iso()),
            )
            rid = cur.lastrowid
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "REVIEW_REQUEST", "result", str(result_id), reason)
        self.user_service.notify_role(
            ROLE_KHAO_THI, "REVIEW_REQUEST", "Có yêu cầu phúc khảo mới",
            f"Kết quả #{result_id}: {reason}", "review_request", str(rid),
        )
        return {"id": rid, "result_id": result_id, "status": "PENDING"}

    def list_reviews(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        status = str(data.get("status", "")).strip()
        where = ["1=1"]
        params: list[Any] = []
        if actor.role == ROLE_SINH_VIEN:
            where.append("rr.student_id = ?")
            params.append(actor.user_id)
        if status:
            where.append("rr.status = ?")
            params.append(status)

        rows = self.db.query_all(
            f"""
            SELECT rr.*, r.score, r.correct_count, r.total_questions, r.exam_session_id,
                   es.session_name, u.username, u.full_name, st.student_code
            FROM review_requests rr
            JOIN results r ON r.id = rr.result_id
            JOIN exam_sessions es ON es.id = r.exam_session_id
            JOIN users u ON u.id = rr.student_id
            LEFT JOIN students st ON st.user_id = u.id
            WHERE {' AND '.join(where)}
            ORDER BY rr.id DESC
            """,
            tuple(params),
        )
        return {"items": rows}

    def process_review(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Xử lý yêu cầu phúc khảo và ghi review_history nếu có điều chỉnh điểm."""
        if actor.role != ROLE_KHAO_THI:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Phòng Khảo thí được xử lý phúc khảo")
        try:
            req_id = int(data.get("review_request_id", 0))
        except (TypeError, ValueError) as exc:
            raise ProtocolError(ERR.INVALID_PARAM, "review_request_id không hợp lệ") from exc
        if req_id <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "review_request_id không hợp lệ")
        decision = str(data.get("decision") or "").strip().upper()  # APPROVED | REJECTED
        note_raw = data.get("resolution_note")
        note = str(note_raw).strip() if isinstance(note_raw, str) else ""
        new_score_raw = data.get("new_score")

        if decision not in ("APPROVED", "REJECTED"):
            raise ProtocolError(ERR.INVALID_PARAM, "Quyết định phải là APPROVED hoặc REJECTED")

        now = now_iso()

        with self.db.transaction() as conn:
            rr = conn.execute("SELECT * FROM review_requests WHERE id = ?", (req_id,)).fetchone()
            if not rr:
                raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu phúc khảo")
            if rr["status"] != "PENDING":
                raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu phúc khảo đã được xử lý")

            res = conn.execute("SELECT * FROM results WHERE id = ?", (rr["result_id"],)).fetchone()
            if not res:
                raise ProtocolError(ERR.INVALID_STATE, "Kết quả của yêu cầu phúc khảo không còn tồn tại")
            old_score = float(res["score"])
            update = conn.execute(
                """
                UPDATE review_requests
                SET status = ?, processed_by = ?, resolution_note = ?, processed_at = ?
                WHERE id = ? AND status = 'PENDING'
                """,
                (decision, actor.user_id, note, now, req_id),
            )
            if update.rowcount != 1:
                raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu phúc khảo vừa được xử lý")
            final_new_score = old_score
            if decision == "APPROVED" and new_score_raw is not None:
                try:
                    requested_score = float(new_score_raw)
                except (TypeError, ValueError) as exc:
                    raise ProtocolError(ERR.INVALID_PARAM, "Điểm mới phải là số từ 0 đến 10") from exc
                if not math.isfinite(requested_score) or requested_score < 0 or requested_score > 10:
                    raise ProtocolError(ERR.INVALID_PARAM, "Điểm mới phải từ 0 đến 10")
                final_new_score = round(requested_score, 2)
                conn.execute("UPDATE results SET score = ? WHERE id = ?", (final_new_score, res["id"]))
                conn.execute(
                    """
                    INSERT INTO review_history (review_request_id, result_id, old_score, new_score, changed_by, reason, changed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (req_id, res["id"], old_score, final_new_score, actor.user_id, note or rr["reason"], now),
                )

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "REVIEW_PROCESS", "review_request", str(req_id),
            f"{decision} ({old_score} -> {final_new_score}): {note}",
        )
        self.user_service.create_notification(
            rr["student_id"], "REVIEW_PROCESSED", "Yêu cầu phúc khảo đã được xử lý",
            f"Kết quả: {decision}. Điểm: {old_score:g} → {final_new_score:g}. {note}".strip(),
            "review_request", str(req_id),
        )
        return {
            "review_request_id": req_id,
            "status": decision,
            "old_score": old_score,
            "new_score": final_new_score,
        }

    # -------------------- NHẬT KÝ, XUẤT FILE & LƯU TRỮ (SUB-08) --------------------

    def list_audits(self, data: dict[str, Any]) -> dict[str, Any]:
        username = str(data.get("username", "")).strip()
        action = str(data.get("action", "")).strip()
        from_ts = str(data.get("from_ts", "")).strip()
        to_ts = str(data.get("to_ts", "")).strip()
        limit = min(500, max(1, int(data.get("limit", 100))))

        where = ["1=1"]
        params: list[Any] = []
        if username:
            where.append("username LIKE ?")
            params.append(f"%{username}%")
        if action:
            where.append("action LIKE ?")
            params.append(f"%{action}%")
        if from_ts:
            where.append("created_at >= ?")
            params.append(from_ts)
        if to_ts:
            where.append("created_at <= ?")
            params.append(to_ts)

        rows = self.db.query_all(
            f"""
            SELECT * FROM audit_logs
            WHERE {' AND '.join(where)}
            ORDER BY id DESC
            LIMIT ?
            """,
            tuple(params + [limit]),
        )
        return {"items": rows}

    def generate_score_report_file(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> Path:
        """Tạo file báo cáo điểm (.csv hoặc .xlsx) trong data/exports/ để gửi về Client qua socket."""
        session_id = int(data.get("exam_session_id", 0))
        fmt = str(data.get("format", "csv")).strip().lower()
        if fmt not in ("csv", "xlsx"):
            raise ProtocolError(ERR.INVALID_PARAM, "Định dạng xuất báo cáo chỉ nhận csv hoặc xlsx")

        sess = self.db.query_one(
            """
            SELECT es.*, p.name AS plan_name, s.code AS subject_code, s.name AS subject_name, er.room_name
            FROM exam_sessions es
            JOIN exam_plans p ON p.id = es.plan_id
            JOIN subjects s ON s.id = p.subject_id
            JOIN exam_rooms er ON er.id = es.room_id
            WHERE es.id = ?
            """,
            (session_id,),
        )
        if not sess:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")

        rows = self.db.query_all(
            """
            SELECT reg.seat_no, u.username, st.student_code, u.full_name, st.class_name,
                   ec.code AS exam_code, sub.status AS submission_status,
                   r.correct_count, r.total_questions, r.score, sub.submitted_at
            FROM exam_registrations reg
            JOIN users u ON u.id = reg.student_id
            LEFT JOIN students st ON st.user_id = u.id
            LEFT JOIN exam_codes ec ON ec.id = reg.exam_code_id
            LEFT JOIN submissions sub ON sub.exam_session_id = reg.exam_session_id AND sub.student_id = reg.student_id
            LEFT JOIN results r ON r.submission_id = sub.id
            WHERE reg.exam_session_id = ?
            ORDER BY reg.seat_no ASC
            """,
            (session_id,),
        )

        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        fname = f"bang_diem_ca_{session_id}_{sess['subject_code']}.{fmt}"
        out_path = EXPORTS_DIR / fname
        headers = [
            "SBD", "Tài khoản", "Mã SV", "Họ tên", "Lớp", "Mã đề",
            "Trạng thái bài", "Số câu đúng", "Tổng câu", "Điểm", "Giờ nộp",
        ]

        if fmt == "csv":
            with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow([f"BẢNG ĐIỂM CA THI: {sess['session_name']} - {sess['subject_name']} ({sess['room_name']})"])
                w.writerow(headers)
                for r in rows:
                    w.writerow([
                        r["seat_no"], r["username"], r["student_code"] or "", r["full_name"],
                        r["class_name"] or "", r["exam_code"] or "",
                        r["submission_status"] or "Vắng",
                        r["correct_count"] if r["correct_count"] is not None else "",
                        r["total_questions"] if r["total_questions"] is not None else "",
                        r["score"] if r["score"] is not None else "",
                        r["submitted_at"] or "",
                    ])
        else:
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "BangDiem"
            ws.append([f"BẢNG ĐIỂM CA THI: {sess['session_name']} - {sess['subject_name']} ({sess['room_name']})"])
            ws.append(headers)
            for r in rows:
                ws.append([
                    r["seat_no"], r["username"], r["student_code"] or "", r["full_name"],
                    r["class_name"] or "", r["exam_code"] or "",
                    r["submission_status"] or "Vắng",
                    r["correct_count"] if r["correct_count"] is not None else "",
                    r["total_questions"] if r["total_questions"] is not None else "",
                    r["score"] if r["score"] is not None else "",
                    r["submitted_at"] or "",
                ])
            wb.save(out_path)

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "REPORT_EXPORT", "session", str(session_id), fname,
        )
        return out_path

    def generate_proctor_report_file(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> Path:
        """Xuất biên bản coi thi (.csv) gồm danh sách dự thi, vắng và sự cố."""
        session_id = int(data.get("exam_session_id", 0))
        sess = self.db.query_one(
            """
            SELECT es.*, p.name AS plan_name, s.code AS subject_code, s.name AS subject_name, er.room_name, u.full_name AS proctor_name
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

        candidates = self.db.query_all(
            """
            SELECT reg.seat_no, st.student_code, u.full_name, st.class_name,
                   COALESCE(sub.status, 'ABSENT') AS exam_status, sub.started_at, sub.submitted_at
            FROM exam_registrations reg
            JOIN users u ON u.id = reg.student_id
            LEFT JOIN students st ON st.user_id = u.id
            LEFT JOIN submissions sub ON sub.exam_session_id = reg.exam_session_id AND sub.student_id = reg.student_id
            WHERE reg.exam_session_id = ?
            ORDER BY reg.seat_no ASC
            """,
            (session_id,),
        )
        incidents = self.db.query_all(
            """
            SELECT inc.*, u.username AS student_username, rep.full_name AS reporter_name
            FROM incidents inc
            LEFT JOIN users u ON u.id = inc.student_id
            LEFT JOIN users rep ON rep.id = inc.reported_by
            WHERE inc.exam_session_id = ?
            ORDER BY inc.created_at ASC
            """,
            (session_id,),
        )

        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        fname = f"bien_ban_coi_thi_ca_{session_id}.csv"
        out_path = EXPORTS_DIR / fname
        with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["BIÊN BẢN COI THI", sess["session_name"], sess["subject_name"], sess["room_name"]])
            w.writerow(["Giám thị", sess["proctor_name"] or "", "Mở ca", sess["started_at"] or "", "Đóng ca", sess["closed_at"] or ""])
            w.writerow([])
            w.writerow(["SBD", "Mã SV", "Họ tên", "Lớp", "Trạng thái", "Giờ vào", "Giờ nộp"])
            for c in candidates:
                w.writerow([c["seat_no"], c["student_code"] or "", c["full_name"], c["class_name"] or "", c["exam_status"], c["started_at"] or "", c["submitted_at"] or ""])
            w.writerow([])
            w.writerow(["SỰ CỐ COI THI", "Mức độ", "Thí sinh", "Mô tả", "Người lập", "Thời gian"])
            for inc in incidents:
                w.writerow([inc["id"], inc["severity"], inc["student_username"] or "Chung", inc["description"], inc["reporter_name"] or "", inc["created_at"]])

        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "PROCTOR_REPORT_EXPORT", "session", str(session_id), fname)
        return out_path

    def build_archive(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Đóng gói toàn bộ hồ sơ ca thi (.zip) kèm manifest.json và SHA-256."""
        session_id = int(data.get("exam_session_id", 0))
        sess = self.db.query_one(
            """
            SELECT es.*, p.name AS plan_name, p.exam_id, s.code AS subject_code, s.name AS subject_name, er.room_name
            FROM exam_sessions es
            JOIN exam_plans p ON p.id = es.plan_id
            JOIN subjects s ON s.id = p.subject_id
            JOIN exam_rooms er ON er.id = es.room_id
            WHERE es.id = ?
            """,
            (session_id,),
        )
        if not sess:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy ca thi")
        if sess["status"] != "CLOSED":
            raise ProtocolError(ERR.INVALID_STATE, "Chỉ được lưu trữ ca thi đã đóng")

        submissions = self.db.query_all(
            "SELECT * FROM submissions WHERE exam_session_id = ? ORDER BY id ASC",
            (session_id,),
        )
        answers = self.db.query_all(
            """
            SELECT sa.* FROM submission_answers sa
            JOIN submissions sub ON sub.id = sa.submission_id
            WHERE sub.exam_session_id = ?
            ORDER BY sa.submission_id, sa.question_id
            """,
            (session_id,),
        )
        results = self.db.query_all("SELECT * FROM results WHERE exam_session_id = ?", (session_id,))
        incidents = self.db.query_all("SELECT * FROM incidents WHERE exam_session_id = ?", (session_id,))
        audits = self.db.query_all(
            "SELECT * FROM audit_logs WHERE target_type='session' AND target_id=? ORDER BY id ASC",
            (str(session_id),),
        )
        exam_codes = self.db.query_all("SELECT * FROM exam_codes WHERE exam_id = ?", (sess["exam_id"],)) if sess["exam_id"] else []

        ARCHIVES_DIR.mkdir(parents=True, exist_ok=True)
        zip_path = ARCHIVES_DIR / f"archive_session_{session_id}.zip"
        payloads = {
            "session.json": json.dumps(sess, ensure_ascii=False, indent=2),
            "exam_codes.json": json.dumps(exam_codes, ensure_ascii=False, indent=2),
            "submissions.json": json.dumps(submissions, ensure_ascii=False, indent=2),
            "submission_answers.json": json.dumps(answers, ensure_ascii=False, indent=2),
            "results.json": json.dumps(results, ensure_ascii=False, indent=2),
            "incidents.json": json.dumps(incidents, ensure_ascii=False, indent=2),
            "audit_logs.json": json.dumps(audits, ensure_ascii=False, indent=2),
        }

        import hashlib
        file_hashes = {name: hashlib.sha256(txt.encode("utf-8")).hexdigest() for name, txt in payloads.items()}
        manifest = {
            "exam_session_id": session_id,
            "archived_at": now_iso(),
            "archived_by": actor.username,
            "files": file_hashes,
        }

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name, txt in payloads.items():
                zf.writestr(name, txt)
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

        self.db.execute("UPDATE exam_sessions SET status = 'ARCHIVED' WHERE id = ?", (session_id,))
        zip_sha = sha256_file(zip_path)
        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "ARCHIVE_BUILD", "session", str(session_id),
            f"{zip_path.name} sha256={zip_sha[:16]}",
        )
        return {
            "exam_session_id": session_id,
            "archive_path": str(zip_path),
            "archive_name": zip_path.name,
            "sha256": zip_sha,
            "status": "ARCHIVED",
        }

    def list_exam_history(self, data: dict[str, Any]) -> dict[str, Any]:
        """Tra cứu lịch sử các kỳ/ca thi đã đóng hoặc lưu trữ."""
        rows = self.db.query_all(
            """
            SELECT es.*, p.name AS plan_name, s.code AS subject_code, s.name AS subject_name, er.room_name,
                   (SELECT COUNT(*) FROM results r WHERE r.exam_session_id = es.id) AS result_count,
                   (SELECT ROUND(AVG(r.score), 2) FROM results r WHERE r.exam_session_id = es.id) AS avg_score
            FROM exam_sessions es
            JOIN exam_plans p ON p.id = es.plan_id
            JOIN subjects s ON s.id = p.subject_id
            JOIN exam_rooms er ON er.id = es.room_id
            WHERE es.status IN ('CLOSED', 'ARCHIVED')
            ORDER BY es.id DESC
            """
        )
        return {"items": rows}
