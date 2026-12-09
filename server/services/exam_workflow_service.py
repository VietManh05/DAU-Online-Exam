"""Luồng tạo, duyệt và chuyển kỳ thi qua các đơn vị."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from common.constants import (
    DEFAULT_EXAM_DURATION_MINUTES,
    DEFAULT_EXAM_QUESTIONS,
    DEFAULT_PAPER_COUNT,
    ALLOWED_EXAM_COUNTS,
    ALLOWED_QUESTIONS_PER_EXAM,
    MAX_PAPER_OVERLAP,
    PAPER_DIFFICULTY_RATIOS,
    ROLE_DAO_TAO,
    ROLE_GIANG_VIEN,
    ROLE_KHOA,
    ROLE_TRUONG_KHOA,
    ROLE_KHAO_THI,
)
from common.protocol import ERR, ProtocolError
from common.utils import now_iso
from server.services.bank_parser import parse_bank_file
from server.services.paper_generator import generate_papers
from server.services.question_classification_service import QuestionClassificationService
from server.session_middleware import SessionInfo


class ExamWorkflowService:
    def __init__(self, db, user_service) -> None:
        self.db = db
        self.user_service = user_service
        self.classification_service = QuestionClassificationService(db)

    def _notify_roles(
        self,
        role: str,
        action: str,
        title: str,
        message: str,
        request_id: int,
    ) -> None:
        recipients = self.db.query_all(
            """SELECT u.id FROM users u
               JOIN roles r ON r.id=u.role_id
               WHERE r.code=? AND u.is_active=1""",
            (role,),
        )
        for recipient in recipients:
            self.user_service.create_notification(
                recipient["id"], action, title, message, "exam_request", str(request_id)
            )

    def _notify_head_scope(self, request_id: int, action: str, title: str, message: str) -> None:
        recipients = self.db.query_all(
            """SELECT DISTINCT hfs.user_id
               FROM exam_requests r
               JOIN lecturers l ON l.user_id=r.created_by
               JOIN head_faculty_scopes hfs ON hfs.faculty=l.faculty
               JOIN users u ON u.id=hfs.user_id AND u.is_active=1
               WHERE r.id=?""",
            (request_id,),
        )
        for recipient in recipients:
            self.user_service.create_notification(
                recipient["user_id"], action, title, message, "exam_request", str(request_id)
            )

    def _validated_request_fields(self, data: dict[str, Any]) -> dict[str, Any]:
        try:
            title = str(data.get("title", "")).strip() or str(data.get("exam_term", "")).strip()
            fields = {
                "title": title,
                "subject_id": int(data.get("subject_id", 0)),
                "bank_file": str(data.get("bank_file", "")).strip(),
                "semester": str(data.get("semester", "1")).strip(),
                "academic_year": str(data.get("academic_year", "2025-2026")).strip(),
                "expected_student_count": int(data.get("expected_student_count", 40)),
                "expected_question_count": int(data.get("expected_question_count", DEFAULT_EXAM_QUESTIONS)),
                "expected_paper_count": int(data.get("expected_paper_count", DEFAULT_PAPER_COUNT)),
                "duration_minutes": int(data.get("duration_minutes", DEFAULT_EXAM_DURATION_MINUTES)),
                "exam_type": str(data.get("exam_type", "TRAC_NGHIEM")).strip().upper(),
                "suggested_exam_date": str(data.get("suggested_exam_date", "")).strip(),
                "suggested_start_time": str(data.get("suggested_start_time", "")).strip(),
                "room_name": str(data.get("room_name", "")).strip(),
                "class_name": str(data.get("class_name", "")).strip(),
                "faculty": str(data.get("faculty", "")).strip(),
                "lecturer_name": str(data.get("lecturer_name", "")).strip(),
                "exam_term": str(data.get("exam_term", "")).strip() or title,
                "notes": str(data.get("notes", "")).strip(),
            }
        except (TypeError, ValueError) as exc:
            raise ProtocolError(ERR.INVALID_PARAM, "Các trường số phải là số nguyên hợp lệ") from exc
        if not fields["title"] or fields["subject_id"] <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu tiêu đề hoặc học phần")
        if (
            fields["expected_student_count"] <= 0
            or fields["expected_question_count"] not in ALLOWED_QUESTIONS_PER_EXAM
            or fields["expected_paper_count"] not in ALLOWED_EXAM_COUNTS
        ):
            raise ProtocolError(
                ERR.INVALID_PARAM,
                "Số sinh viên phải dương; số câu phải là 25, 45 hoặc 50; số mã đề phải là 2, 4 hoặc 6",
            )
        if not fields["semester"] or not fields["academic_year"]:
            raise ProtocolError(ERR.INVALID_PARAM, "Phải nhập học kỳ và năm học")
        academic_year = fields["academic_year"].split("-")
        if (
            len(academic_year) != 2
            or any(len(year) != 4 or not year.isdigit() for year in academic_year)
            or int(academic_year[1]) != int(academic_year[0]) + 1
        ):
            raise ProtocolError(ERR.INVALID_PARAM, "Năm học phải có định dạng YYYY-YYYY liền kề")
        if fields["duration_minutes"] <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thời lượng thi không hợp lệ")
        if fields["exam_type"] not in ("TRAC_NGHIEM", "HON_HOP", "TU_LUAN"):
            raise ProtocolError(ERR.INVALID_PARAM, "Hình thức thi không hợp lệ")
        if bool(fields["suggested_exam_date"]) != bool(fields["suggested_start_time"]):
            raise ProtocolError(ERR.INVALID_PARAM, "Ngày và giờ thi đề xuất phải cùng được nhập")
        if fields["suggested_exam_date"]:
            try:
                date.fromisoformat(fields["suggested_exam_date"])
                datetime.strptime(fields["suggested_start_time"], "%H:%M")
            except ValueError as exc:
                raise ProtocolError(ERR.INVALID_PARAM, "Ngày/giờ đề xuất không hợp lệ (YYYY-MM-DD, HH:MM)") from exc
        if not self.db.query_one("SELECT id FROM subjects WHERE id = ?", (fields["subject_id"],)):
            raise ProtocolError(ERR.INVALID_PARAM, "Học phần không tồn tại")
        return fields

    def import_bank(
        self,
        actor: SessionInfo,
        file_path: Path,
        ip_addr: str,
        subject_id: int = 0,
        request_id: int = 0,
    ) -> dict[str, Any]:
        if actor.role != "GIANG_VIEN":
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ giảng viên được nhập ngân hàng")
        result = parse_bank_file(file_path)
        if not result["valid"]:
            return {"verified": False, "errors": result["errors"], "stats": result["stats"], "imported": 0}

        if subject_id <= 0:
            subjects = self.db.query_all("SELECT id FROM subjects ORDER BY id LIMIT 1")
            if not subjects:
                raise ProtocolError(ERR.INVALID_PARAM, "Chưa có học phần")
            subject_id = subjects[0]["id"]
        if not self.db.query_one("SELECT id FROM subjects WHERE id = ?", (subject_id,)):
            raise ProtocolError(ERR.INVALID_PARAM, "Học phần không tồn tại")
        request = None
        if request_id:
            request = self.db.query_one(
                "SELECT id, subject_id, status, created_by FROM exam_requests WHERE id = ?",
                (request_id,),
            )
            if not request or request["created_by"] != actor.user_id:
                raise ProtocolError(ERR.FORBIDDEN, "Chỉ người tạo yêu cầu mới được liên kết ngân hàng")
            if request["subject_id"] != subject_id:
                raise ProtocolError(ERR.INVALID_PARAM, "Yêu cầu kỳ thi không thuộc học phần đã chọn")
            if request["status"] not in ("NHAP", "CHO_PDT_DUYET"):
                raise ProtocolError(ERR.INVALID_STATE, "Không thể nhập câu hỏi sau khi yêu cầu đã được duyệt")
        now = now_iso()
        imported = 0
        skipped_duplicates = 0
        with self.db.transaction() as conn:
            for item in result["questions"]:
                normalized = " ".join(item["content"].lower().split())
                existing = conn.execute(
                    "SELECT id FROM question_bank WHERE subject_id = ? AND normalized_content = ?",
                    (subject_id, normalized),
                ).fetchone()
                if existing:
                    qid = existing["id"]
                    skipped_duplicates += 1
                else:
                    cur = conn.execute(
                        """INSERT INTO question_bank
                        (subject_id, topic, difficulty, content, normalized_content, created_by, created_at, updated_at)
                        VALUES (?, 'Ngân hàng demo', ?, ?, ?, ?, ?, ?)""",
                        (subject_id, item["difficulty"], item["content"], normalized, actor.user_id, now, now),
                    )
                    qid = cur.lastrowid
                    for opt in item["options"]:
                        conn.execute(
                            "INSERT INTO question_options (question_id, option_order, content, is_correct) VALUES (?, ?, ?, ?)",
                            (qid, ord(opt["order"]) - 64, opt["content"], 1 if opt["order"] == item["correct"] else 0),
                        )
                    imported += 1
                if request:
                    conn.execute(
                        "INSERT OR IGNORE INTO exam_request_bank_questions (request_id, question_id) VALUES (?, ?)",
                        (request_id, qid),
                    )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "UPLOAD_BANK_END", "bank", str(imported), f"Đã nhập {imported} câu")
        linked_questions = (
            self.db.query_one(
                "SELECT COUNT(*) AS count FROM exam_request_bank_questions WHERE request_id=?",
                (request_id,),
            )["count"]
            if request
            else 0
        )
        return {
            "verified": True,
            "errors": [],
            "stats": result["stats"],
            "imported": imported,
            "skipped_duplicates": skipped_duplicates,
            "linked_questions": linked_questions,
        }

    def create_request(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_GIANG_VIEN:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ giảng viên được tạo yêu cầu kỳ thi")
        fields = self._validated_request_fields(data)
        now = now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """INSERT INTO exam_requests
                (title, subject_id, bank_file, status, created_by, semester, academic_year,
                 expected_student_count, expected_question_count, expected_paper_count,
                 duration_minutes, exam_type, suggested_exam_date, suggested_start_time,
                 room_name, class_name, faculty, lecturer_name, exam_term, notes,
                 created_at, updated_at)
                VALUES (?, ?, ?, 'NHAP', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    fields["title"], fields["subject_id"], fields["bank_file"], actor.user_id,
                    fields["semester"], fields["academic_year"], fields["expected_student_count"],
                    fields["expected_question_count"], fields["expected_paper_count"],
                    fields["duration_minutes"], fields["exam_type"], fields["suggested_exam_date"],
                    fields["suggested_start_time"], fields["room_name"], fields["class_name"],
                    fields["faculty"], fields["lecturer_name"] or actor.full_name, fields["exam_term"],
                    fields["notes"],
                    now, now,
                ),
            )
            request_id = cur.lastrowid
            conn.execute(
                "UPDATE exam_requests SET status='CHO_PDT_DUYET', updated_at=? WHERE id=?",
                (now, request_id),
            )
        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "CREATE_EXAM_REQUEST", "exam_request",
            str(request_id), fields["title"],
        )
        for recipient in self.db.query_all(
            """SELECT u.id FROM users u JOIN roles r ON r.id=u.role_id
               WHERE r.code=? AND u.is_active=1""",
            (ROLE_DAO_TAO,),
        ):
            self.user_service.create_notification(
                recipient["id"],
                "CREATE_EXAM_REQUEST",
                "Yêu cầu thi mới",
                f"{actor.full_name} đã gửi yêu cầu: {fields['title']}",
                "exam_request",
                str(request_id),
            )
        return {"id": request_id, "status": "CHO_PDT_DUYET", "title": fields["title"]}

    def list_pending(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        status = str(data.get("status", "")).strip()
        if actor.role == ROLE_TRUONG_KHOA:
            if status and status != "DA_TAO_DE":
                raise ProtocolError(ERR.FORBIDDEN, "Trưởng Khoa chỉ xem đề chờ phê duyệt")
            rows = self.db.query_all(
                """SELECT DISTINCT r.*, s.code AS subject_code, s.name AS subject_name,
                          u.full_name AS created_name
                   FROM exam_requests r
                   JOIN subjects s ON s.id=r.subject_id
                   JOIN users u ON u.id=r.created_by
                   JOIN lecturers l ON l.user_id=r.created_by
                   JOIN head_faculty_scopes hfs ON hfs.faculty=l.faculty
                   WHERE hfs.user_id=? AND r.status='DA_TAO_DE'
                     AND EXISTS (
                         SELECT 1 FROM exam_papers p
                         WHERE p.request_id=r.id AND p.status='PENDING_HEAD_APPROVAL'
                     )
                   ORDER BY r.id DESC""",
                (actor.user_id,),
            )
        else:
            allowed = (
                ("CHO_PDT_DUYET",)
                if actor.role == ROLE_DAO_TAO
                else ("DA_DUYET", "DA_TAO_DE")
                if actor.role == ROLE_KHOA
                else ()
            )
            if not allowed:
                raise ProtocolError(ERR.FORBIDDEN, "Không có quyền xem yêu cầu")
            if status:
                if status not in allowed:
                    raise ProtocolError(ERR.FORBIDDEN, "Không có quyền xem yêu cầu ở trạng thái này")
                allowed = (status,)
            placeholders = ",".join("?" for _ in allowed)
            khoa_queue_filter = (
                " AND (r.status='DA_DUYET' OR r.handover_state='NOT_SENT')"
                if actor.role == ROLE_KHOA
                else ""
            )
            rows = self.db.query_all(
                f"SELECT r.*, s.code AS subject_code, s.name AS subject_name, u.full_name AS created_name FROM exam_requests r JOIN subjects s ON s.id=r.subject_id JOIN users u ON u.id=r.created_by WHERE r.status IN ({placeholders}){khoa_queue_filter} ORDER BY r.id DESC",
                tuple(allowed),
            )
        return {"items": rows}

    def _ensure_head_faculty_scope(self, actor: SessionInfo, request_id: int) -> None:
        scoped = self.db.query_one(
            """SELECT 1
               FROM exam_requests r
               JOIN lecturers l ON l.user_id=r.created_by
               JOIN head_faculty_scopes hfs ON hfs.faculty=l.faculty
               WHERE r.id=? AND hfs.user_id=?""",
            (request_id, actor.user_id),
        )
        if not scoped:
            raise ProtocolError(ERR.FORBIDDEN, "Yêu cầu không thuộc phạm vi Khoa được phân công")

    def list_my_requests(self, actor: SessionInfo) -> dict[str, Any]:
        if actor.role != ROLE_GIANG_VIEN:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ giảng viên xem được yêu cầu cá nhân")
        rows = self.db.query_all(
            """SELECT r.*, s.code AS subject_code, s.name AS subject_name,
                      u.full_name AS pdt_name
               FROM exam_requests r
               JOIN subjects s ON s.id=r.subject_id
               LEFT JOIN users u ON u.id=r.pdt_by
               WHERE r.created_by=? ORDER BY r.updated_at DESC, r.id DESC""",
            (actor.user_id,),
        )
        return {"items": rows}

    def update_request(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_GIANG_VIEN:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ giảng viên được chỉnh sửa yêu cầu")
        request_id = int(data.get("request_id", 0))
        existing = self.db.query_one(
            "SELECT id, created_by, subject_id, status FROM exam_requests WHERE id = ?",
            (request_id,),
        )
        if not existing or existing["created_by"] != actor.user_id:
            raise ProtocolError(ERR.FORBIDDEN, "Không tìm thấy yêu cầu của bạn")
        if existing["status"] != "NHAP":
            raise ProtocolError(ERR.INVALID_STATE, "Chỉ yêu cầu nháp/trả lại mới được chỉnh sửa")

        fields = self._validated_request_fields(data)
        now = now_iso()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT created_by, subject_id, status FROM exam_requests WHERE id = ?",
                (request_id,),
            ).fetchone()
            if not row or row["created_by"] != actor.user_id:
                raise ProtocolError(ERR.FORBIDDEN, "Không tìm thấy yêu cầu của bạn")
            if row["status"] != "NHAP":
                raise ProtocolError(ERR.INVALID_STATE, "Chỉ yêu cầu nháp/trả lại mới được chỉnh sửa")
            if row["subject_id"] != fields["subject_id"]:
                linked_questions = conn.execute(
                    "SELECT COUNT(*) AS count FROM exam_request_bank_questions WHERE request_id=?",
                    (request_id,),
                ).fetchone()
                if linked_questions and linked_questions["count"]:
                    raise ProtocolError(
                        ERR.INVALID_STATE,
                        "Không thể đổi học phần khi yêu cầu đã liên kết câu hỏi; tạo yêu cầu mới hoặc thay ngân hàng trước",
                    )
            conn.execute(
                """UPDATE exam_requests
                   SET title=?, subject_id=?, bank_file=?, semester=?, academic_year=?,
                       expected_student_count=?, expected_question_count=?, expected_paper_count=?,
                       duration_minutes=?, exam_type=?, suggested_exam_date=?, suggested_start_time=?,
                       room_name=?, class_name=?, faculty=?, lecturer_name=?, exam_term=?,
                       notes=?, updated_at=?
                   WHERE id=? AND created_by=? AND status='NHAP'""",
                (
                    fields["title"], fields["subject_id"], fields["bank_file"],
                    fields["semester"], fields["academic_year"], fields["expected_student_count"],
                    fields["expected_question_count"], fields["expected_paper_count"],
                    fields["duration_minutes"], fields["exam_type"], fields["suggested_exam_date"],
                    fields["suggested_start_time"], fields["room_name"], fields["class_name"],
                    fields["faculty"], fields["lecturer_name"] or actor.full_name, fields["exam_term"],
                    fields["notes"], now, request_id, actor.user_id,
                ),
            )
        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "UPDATE_EXAM_REQUEST",
            "exam_request", str(request_id), fields["title"],
        )
        return {"request_id": request_id, "status": "NHAP"}

    def approve(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        request_id = int(data.get("request_id", 0))
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu")
        if actor.role != ROLE_DAO_TAO:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Phòng Đào tạo được duyệt yêu cầu thi")
        if row["status"] != "CHO_PDT_DUYET":
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu không ở trạng thái chờ PĐT duyệt")
        bank_count = self.db.query_one(
            "SELECT COUNT(*) AS count FROM exam_request_bank_questions WHERE request_id=?",
            (request_id,),
        )["count"]
        required_count = int(row["expected_question_count"])
        if bank_count < required_count:
            raise ProtocolError(
                ERR.INVALID_STATE,
                f"Ngân hàng câu hỏi mới có {bank_count}/{required_count} câu; chưa thể duyệt yêu cầu",
            )
        status = "DA_DUYET"
        actor_field = "pdt_by"
        now = now_iso()
        self.db.execute(
            f"UPDATE exam_requests SET status=?, {actor_field}=?, updated_at=? WHERE id=?",
            (status, actor.user_id, now, request_id),
        )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "APPROVE_EXAM", "exam_request", str(request_id), status)
        self._notify_roles(
            ROLE_KHOA, "APPROVE_EXAM_REQUEST", "Yêu cầu thi đã được PĐT duyệt",
            row["title"], request_id,
        )
        return {"request_id": request_id, "status": status}

    def reject(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_DAO_TAO:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Phòng Đào tạo được từ chối yêu cầu thi")
        request_id = int(data.get("request_id", 0))
        reason = str(data.get("reason", "")).strip()
        if not reason:
            raise ProtocolError(ERR.INVALID_PARAM, "Phải nhập lý do từ chối")
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu")
        if row["status"] != "CHO_PDT_DUYET":
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu không thể từ chối ở trạng thái hiện tại")
        now = now_iso()
        self.db.execute("UPDATE exam_requests SET status='BI_TU_CHOI', reject_reason=?, updated_at=? WHERE id=?", (reason, now, request_id))
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "REJECT_EXAM", "exam_request", str(request_id), reason)
        self.user_service.create_notification(
            row["created_by"], "REJECT_EXAM_REQUEST", "Yêu cầu thi bị từ chối",
            reason, "exam_request", str(request_id),
        )
        return {"request_id": request_id, "status": "BI_TU_CHOI", "reason": reason}

    def return_request(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_DAO_TAO:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Phòng Đào tạo được trả yêu cầu")
        request_id = int(data.get("request_id", 0))
        reason = str(data.get("reason", "")).strip()
        if not reason:
            raise ProtocolError(ERR.INVALID_PARAM, "Phải nhập lý do trả lại")
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row or row["status"] != "CHO_PDT_DUYET":
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu không chờ Phòng Đào tạo duyệt")
        now = now_iso()
        self.db.execute(
            "UPDATE exam_requests SET status='NHAP', reject_reason=?, updated_at=? WHERE id=?",
            (reason, now, request_id),
        )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "RETURN_EXAM_REQUEST", "exam_request", str(request_id), reason)
        self.user_service.create_notification(
            row["created_by"],
            "RETURN_EXAM_REQUEST",
            "Yêu cầu thi được trả lại",
            reason,
            "exam_request",
            str(request_id),
        )
        return {"request_id": request_id, "status": "NHAP", "reason": reason}

    def resubmit_request(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_GIANG_VIEN:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ giảng viên được gửi lại yêu cầu")
        request_id = int(data.get("request_id", 0))
        now = now_iso()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM exam_requests WHERE id=? AND created_by=?",
                (request_id, actor.user_id),
            ).fetchone()
            if not row:
                raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu của bạn")
            if row["status"] != "NHAP":
                raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu không ở trạng thái được chỉnh sửa")
            conn.execute(
                "UPDATE exam_requests SET status='CHO_PDT_DUYET', updated_at=? WHERE id=? AND status='NHAP'",
                (now, request_id),
            )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "RESUBMIT_EXAM_REQUEST", "exam_request", str(request_id), "Giảng viên gửi lại")
        for recipient in self.db.query_all(
            """SELECT u.id FROM users u JOIN roles r ON r.id=u.role_id
               WHERE r.code=? AND u.is_active=1""",
            (ROLE_DAO_TAO,),
        ):
            self.user_service.create_notification(
                recipient["id"],
                "RESUBMIT_EXAM_REQUEST",
                "Yêu cầu thi được gửi lại",
                row["title"],
                "exam_request",
                str(request_id),
            )
        return {"request_id": request_id, "status": "CHO_PDT_DUYET"}

    def generate_papers(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_KHOA:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Khoa được tạo đề")
        request_id = int(data.get("request_id", 0))
        so_cau = int(data.get("so_cau", DEFAULT_EXAM_QUESTIONS))
        so_de = int(data.get("so_de", DEFAULT_PAPER_COUNT))
        try:
            max_overlap = float(data.get("max_overlap", MAX_PAPER_OVERLAP))
        except (TypeError, ValueError) as exc:
            raise ProtocolError(ERR.INVALID_PARAM, "max_overlap không hợp lệ") from exc
        if not 0.0 <= max_overlap <= 1.0:
            raise ProtocolError(ERR.INVALID_PARAM, "max_overlap phải nằm trong khoảng 0..1")
        if so_cau not in ALLOWED_QUESTIONS_PER_EXAM or so_de not in ALLOWED_EXAM_COUNTS:
            raise ProtocolError(
                ERR.INVALID_PARAM,
                "Chỉ hỗ trợ sinh 2, 4 hoặc 6 đề; mỗi đề gồm 25, 45 hoặc 50 câu",
            )
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu")
        if row["status"] not in ("DA_DUYET", "DA_TAO_DE") or not row["pdt_by"]:
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu chưa ở trạng thái cho phép tạo đề")

        existing = self.db.query_all(
            """SELECT p.status, p.version_no,
                      EXISTS (SELECT 1 FROM exam_request_papers rp WHERE rp.paper_id=p.id) AS handed_over
               FROM exam_papers p
               WHERE p.request_id=?
                 AND p.version_no=(SELECT MAX(version_no) FROM exam_papers WHERE request_id=?)""",
            (request_id, request_id),
        )
        if any(paper["handed_over"] for paper in existing):
            raise ProtocolError(ERR.INVALID_STATE, "Đề đã bàn giao, không thể tạo lại")
        if existing and any(paper["status"] != "RETURNED_TO_FACULTY" for paper in existing):
            raise ProtocolError(ERR.INVALID_STATE, "Chỉ được tạo lại đề sau khi Trưởng Khoa trả đề")
        version_no = max((paper["version_no"] for paper in existing), default=0) + 1

        qs = self.db.query_all(
            """SELECT q.id, q.content, q.topic, q.explanation, q.is_active,
                      c.confirmed_difficulty, c.content_fingerprint,
                      s.code AS subject_code, s.name AS subject_name,
                      (SELECT json_group_array(json_object(
                          'id', id,
                          'order', CASE option_order WHEN 1 THEN 'A' WHEN 2 THEN 'B' WHEN 3 THEN 'C' ELSE 'D' END,
                          'content', content, 'is_correct', is_correct))
                       FROM question_options o WHERE o.question_id=q.id) AS options_json
               FROM question_bank q
               JOIN subjects s ON s.id=q.subject_id
               JOIN exam_request_bank_questions rbq ON rbq.question_id = q.id
               LEFT JOIN question_classifications c ON c.question_id=q.id
               WHERE rbq.request_id = ? AND q.subject_id = ? AND q.is_active=1""",
            (request_id, row["subject_id"]),
        )
        questions = []
        for q in qs:
            try:
                options = json.loads(q["options_json"] or "[]")
            except json.JSONDecodeError:
                options = []
            classification = {
                "content_fingerprint": q["content_fingerprint"],
            } if q["content_fingerprint"] else None
            payload = self.classification_service._question_payload(q, options)
            if (
                not classification
                or q["confirmed_difficulty"] not in ("de", "tb", "kho")
                or self.classification_service.fingerprint(payload)
                != classification["content_fingerprint"]
            ):
                continue
            questions.append(
                {
                    "id": q["id"],
                    "content": q["content"],
                    "topic": q["topic"],
                    "difficulty": q["confirmed_difficulty"],
                    "options": options,
                }
            )
        try:
            papers = generate_papers(
                questions, so_cau, so_de, PAPER_DIFFICULTY_RATIOS, max_overlap=max_overlap
            )
        except ValueError as exc:
            raise ProtocolError(ERR.INVALID_PARAM, str(exc)) from exc

        now = now_iso()
        created: list[dict[str, Any]] = []
        with self.db.transaction() as conn:
            batch_cursor = conn.execute(
                """INSERT INTO exam_generation_batches
                   (request_id, version_no, exam_count, questions_per_exam,
                    difficulty_ratios, generated_by, generated_at, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'GENERATING')""",
                (
                    request_id,
                    version_no,
                    so_de,
                    so_cau,
                    json.dumps(PAPER_DIFFICULTY_RATIOS, sort_keys=True),
                    actor.user_id,
                    now,
                ),
            )
            batch_id = batch_cursor.lastrowid
            conn.execute(
                "UPDATE exam_papers SET status='SUPERSEDED' WHERE request_id=? AND status!='SUPERSEDED'",
                (request_id,),
            )
            for paper in papers:
                cur = conn.execute(
                    """INSERT INTO exam_papers
                       (request_id, paper_no, version_no, seed, title, status, created_at, generation_batch_id)
                       VALUES (?, ?, ?, ?, ?, 'PENDING_HEAD_APPROVAL', ?, ?)""",
                    (
                        request_id,
                        paper["paper_no"],
                        version_no,
                        paper["seed"],
                        f"{row['title']} - Đề {paper['paper_no']}",
                        now,
                        batch_id,
                    ),
                )
                paper_id = cur.lastrowid
                for item in paper["questions"]:
                    question = item["question"]
                    position = item["position"]
                    options_snapshot = [
                        {
                            "id": int(option["id"]),
                            "order": str(option["order"]),
                            "content": str(option["content"]),
                            "is_correct": int(option["is_correct"]),
                        }
                        for option in question["options"]
                    ]
                    correct_option = next(
                        (option for option in options_snapshot if option["is_correct"] == 1),
                        None,
                    )
                    if correct_option is None:
                        raise ProtocolError(
                            ERR.INVALID_STATE,
                            f"Câu hỏi {question['id']} chưa có đáp án đúng",
                        )
                    correct_letter = str(correct_option["order"]).upper()
                    correct_order = "ABCD".index(correct_letter) + 1 if correct_letter in "ABCD" else 1
                    conn.execute(
                        """INSERT INTO exam_paper_questions
                           (paper_id, question_id, position, option_order, points,
                            question_content, question_topic, difficulty, options_snapshot, correct_order)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            paper_id,
                            question["id"],
                            position,
                            json.dumps(item["option_order"], ensure_ascii=False),
                            round(10 / so_cau, 6),
                            question["content"],
                            question.get("topic", ""),
                            question["difficulty"],
                            json.dumps(options_snapshot, ensure_ascii=False),
                            int(correct_order),
                        ),
                    )
                    conn.execute(
                        """INSERT INTO exam_generation_batch_questions
                           (batch_id, question_id, paper_id, position)
                           VALUES (?, ?, ?, ?)""",
                        (batch_id, question["id"], paper_id, position),
                    )
                created.append(
                    {
                        "id": paper_id,
                        "paper_no": paper["paper_no"],
                        "version_no": version_no,
                        "warning": paper["warning"],
                    }
                )
            conn.execute(
                "UPDATE exam_generation_batches SET status='GENERATED' WHERE id=?",
                (batch_id,),
            )
            conn.execute("UPDATE exam_requests SET status='DA_TAO_DE', updated_at=? WHERE id=?", (now, request_id))
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "GENERATE_PAPERS", "exam_request", str(request_id), f"Tạo {so_de} đề")
        return {"request_id": request_id, "status": "DA_TAO_DE", "papers": created}

    def list_papers(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        request_id = int(data.get("request_id", 0))
        include_history = bool(data.get("include_history", False))
        if actor.role == ROLE_TRUONG_KHOA and request_id:
            self._ensure_head_faculty_scope(actor, request_id)
        if request_id:
            history_filter = "" if include_history else (
                " AND version_no=(SELECT MAX(version_no) FROM exam_papers WHERE request_id=?)"
            )
            params = (request_id,) if include_history else (request_id, request_id)
            rows = self.db.query_all(
                "SELECT id, request_id, paper_no, version_no, seed, title, status, created_at "
                f"FROM exam_papers WHERE request_id=?{history_filter} ORDER BY version_no DESC, paper_no",
                params,
            )
        elif actor.role == ROLE_TRUONG_KHOA:
            history_filter = "" if include_history else (
                " AND p.version_no=(SELECT MAX(version_no) FROM exam_papers WHERE request_id=p.request_id)"
            )
            rows = self.db.query_all(
                """SELECT p.id, p.request_id, p.paper_no, p.version_no, p.seed, p.title, p.status, p.created_at
                   FROM exam_papers p
                   JOIN exam_requests r ON r.id=p.request_id
                   JOIN lecturers l ON l.user_id=r.created_by
                   JOIN head_faculty_scopes hfs ON hfs.faculty=l.faculty
                   WHERE hfs.user_id=?""" + history_filter + " ORDER BY p.version_no DESC, p.paper_no",
                (actor.user_id,),
            )
        else:
            rows = self.db.query_all(
                """SELECT id, request_id, paper_no, version_no, seed, title, status, created_at
                   FROM exam_papers
                   WHERE (? OR version_no=(SELECT MAX(version_no) FROM exam_papers p2 WHERE p2.request_id=exam_papers.request_id))
                   ORDER BY id DESC""",
                (int(include_history),),
            )
        return {"items": rows}

    def preview_paper(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        paper_id = int(data.get("paper_id", 0))
        paper = self.db.query_one(
            """SELECT p.*, r.duration_minutes
               FROM exam_papers p JOIN exam_requests r ON r.id=p.request_id
               WHERE p.id=?""",
            (paper_id,),
        )
        if not paper:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề")
        if actor.role == ROLE_TRUONG_KHOA:
            self._ensure_head_faculty_scope(actor, paper["request_id"])
        rows = self.db.query_all(
            """SELECT pq.position, pq.option_order, pq.points,
                      pq.question_content AS content, pq.question_topic AS topic,
                      pq.difficulty, pq.options_snapshot, pq.correct_order
               FROM exam_paper_questions pq
               WHERE pq.paper_id=? ORDER BY pq.position""",
            (paper_id,),
        )
        for question in rows:
            try:
                snapshot = json.loads(question.pop("options_snapshot") or "[]")
            except json.JSONDecodeError:
                snapshot = []
            snapshot_by_letter = {
                str(option.get("order", "")).upper(): option for option in snapshot
            }
            try:
                display_order = [
                    str(letter).upper()
                    for letter in json.loads(question.pop("option_order") or "[]")
                ]
            except (TypeError, json.JSONDecodeError):
                display_order = []
            display_order = [
                letter for letter in display_order if letter in snapshot_by_letter
            ]
            if not display_order:
                display_order = list(snapshot_by_letter)
            question["options"] = []
            correct_letter = None
            for index, letter in enumerate(display_order):
                option = snapshot_by_letter[letter]
                label = "ABCD"[index] if index < 4 else str(index + 1)
                is_correct = int(option.get("is_correct", 0))
                question["options"].append(
                    {
                        "order": label,
                        "content": option.get("content", ""),
                        "is_correct": is_correct,
                    }
                )
                if is_correct:
                    correct_letter = label
            if correct_letter is None:
                correct_order = int(question.pop("correct_order", 1) or 1)
                correct_letter = "ABCD"[correct_order - 1] if 1 <= correct_order <= 4 else "-"
            else:
                question.pop("correct_order", None)
            question["correct_option"] = correct_letter
        return {"paper": paper, "questions": rows}

    def submit_papers_for_approval(
        self,
        actor: SessionInfo,
        data: dict[str, Any],
        ip_addr: str,
    ) -> dict[str, Any]:
        if actor.role != ROLE_KHOA:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Khoa được trình đề duyệt")
        request_id = int(data.get("request_id", 0))
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu")
        if row["status"] != "DA_TAO_DE":
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu chưa có đề sẵn sàng trình duyệt")
        papers = self.db.query_all(
            """SELECT id, status FROM exam_papers
               WHERE request_id=? AND version_no=(SELECT MAX(version_no) FROM exam_papers WHERE request_id=?)""",
            (request_id, request_id),
        )
        if not papers:
            raise ProtocolError(ERR.INVALID_STATE, "Chưa có đề để trình duyệt")
        invalid = [p for p in papers if p["status"] not in ("PENDING_HEAD_APPROVAL", "RETURNED_TO_FACULTY")]
        if invalid:
            raise ProtocolError(ERR.INVALID_STATE, "Có đề không ở trạng thái cho phép trình duyệt")
        now = now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """UPDATE exam_papers SET status='PENDING_HEAD_APPROVAL', return_reason='', approved_by=NULL, approved_at=NULL
                   WHERE request_id=? AND version_no=(SELECT MAX(version_no) FROM exam_papers WHERE request_id=?)""",
                (request_id, request_id),
            )
            conn.execute(
                "UPDATE exam_requests SET status='DA_TAO_DE', updated_at=? WHERE id=?",
                (now, request_id),
            )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "SUBMIT_PAPERS_FOR_APPROVAL", "exam_request", str(request_id), f"Trình {len(papers)} đề")
        self._notify_head_scope(
            request_id, "PAPERS_PENDING_HEAD_APPROVAL",
            "Bộ đề chờ Trưởng Khoa phê duyệt", row["title"],
        )
        return {"request_id": request_id, "status": "DA_TAO_DE", "paper_count": len(papers)}

    def approve_papers(
        self,
        actor: SessionInfo,
        data: dict[str, Any],
        ip_addr: str,
    ) -> dict[str, Any]:
        if actor.role != ROLE_TRUONG_KHOA:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Trưởng Khoa được duyệt đề")
        request_id = int(data.get("request_id", 0))
        self._ensure_head_faculty_scope(actor, request_id)
        comment = str(data.get("comment", "Đã duyệt")).strip()
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row or row["status"] != "DA_TAO_DE":
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu không có đề chờ Trưởng Khoa duyệt")
        papers = self.db.query_all(
            """SELECT id FROM exam_papers
               WHERE request_id=? AND version_no=(SELECT MAX(version_no) FROM exam_papers WHERE request_id=?)
                 AND status='PENDING_HEAD_APPROVAL'""",
            (request_id, request_id),
        )
        if not papers:
            raise ProtocolError(ERR.INVALID_STATE, "Không có đề để duyệt")
        now = now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """UPDATE exam_papers SET status='APPROVED', approved_by=?, approved_at=?, return_reason=''
                   WHERE request_id=? AND version_no=(SELECT MAX(version_no) FROM exam_papers WHERE request_id=?)""",
                (actor.user_id, now, request_id, request_id),
            )
            conn.execute(
                "UPDATE exam_requests SET status='DA_TAO_DE', reject_reason='', updated_at=? WHERE id=?",
                (now, request_id),
            )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "APPROVE_PAPERS", "exam_request", str(request_id), comment)
        self._notify_roles(
            ROLE_KHOA, "APPROVE_EXAM_PAPERS", "Trưởng Khoa đã duyệt bộ đề",
            row["title"], request_id,
        )
        return {"request_id": request_id, "status": "DA_TAO_DE", "approved_papers": len(papers)}

    def return_papers(
        self,
        actor: SessionInfo,
        data: dict[str, Any],
        ip_addr: str,
    ) -> dict[str, Any]:
        if actor.role != ROLE_TRUONG_KHOA:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Trưởng Khoa được trả đề")
        request_id = int(data.get("request_id", 0))
        self._ensure_head_faculty_scope(actor, request_id)
        reason = str(data.get("reason", "")).strip()
        if not reason:
            raise ProtocolError(ERR.INVALID_PARAM, "Phải nhập lý do trả đề")
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row or row["status"] != "DA_TAO_DE":
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu không có đề chờ Trưởng Khoa duyệt")
        now = now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """UPDATE exam_papers SET status='RETURNED_TO_FACULTY', approved_by=NULL, approved_at=NULL, return_reason=?
                   WHERE request_id=? AND version_no=(SELECT MAX(version_no) FROM exam_papers WHERE request_id=?)""",
                (reason, request_id, request_id),
            )
            conn.execute(
                "UPDATE exam_requests SET status='DA_TAO_DE', reject_reason=?, updated_at=? WHERE id=?",
                (reason, now, request_id),
            )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "RETURN_PAPERS", "exam_request", str(request_id), reason)
        self._notify_roles(
            ROLE_KHOA, "RETURN_EXAM_PAPERS", "Trưởng Khoa trả bộ đề về Khoa",
            reason, request_id,
        )
        return {"request_id": request_id, "status": "DA_TAO_DE", "reason": reason}

    def send_to_khaothi(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_KHOA:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Khoa được chuyển đề sang Khảo thí")
        request_id = int(data.get("request_id", 0))
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu")
        if row["status"] != "DA_TAO_DE":
            raise ProtocolError(ERR.INVALID_STATE, "Chưa tạo đề hoặc đề chưa ở trạng thái hợp lệ")
        if row["handover_state"] != "NOT_SENT":
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu đã được chuyển cho Khảo thí")
        papers = self.db.query_all(
            """SELECT p.* FROM exam_papers p
            WHERE p.request_id = ? AND NOT EXISTS (
                SELECT 1 FROM exam_request_papers rp WHERE rp.paper_id = p.id
            )
            AND p.version_no=(SELECT MAX(version_no) FROM exam_papers WHERE request_id=?)
            ORDER BY p.paper_no""",
            (request_id, request_id),
        )
        if not papers:
            raise ProtocolError(ERR.INVALID_STATE, "Không có đề hợp lệ để bàn giao")
        not_approved = [paper for paper in papers if paper["status"] != "APPROVED"]
        if not_approved:
            raise ProtocolError(ERR.INVALID_STATE, "Tất cả đề phải được Trưởng Khoa duyệt trước khi bàn giao")

        now = now_iso()
        recipient = self.db.query_one(
            "SELECT u.id FROM users u JOIN roles r ON r.id = u.role_id WHERE r.code = ? AND u.is_active = 1 ORDER BY u.id LIMIT 1",
            (ROLE_KHAO_THI,),
        )
        if not recipient:
            raise ProtocolError(ERR.INVALID_STATE, "Chưa có tài khoản Khảo thí đang hoạt động")

        exam_id: int | None = None
        with self.db.transaction() as conn:
            current = conn.execute(
                "SELECT status, handover_state FROM exam_requests WHERE id=?",
                (request_id,),
            ).fetchone()
            if not current or current["status"] != "DA_TAO_DE" or current["handover_state"] != "NOT_SENT":
                raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu đã thay đổi hoặc đã được chuyển cho Khảo thí")
            for paper in papers:
                paper_questions = conn.execute(
                    """SELECT pq.question_id, pq.position, pq.option_order, pq.points,
                              pq.question_content, pq.question_topic, pq.difficulty, pq.options_snapshot
                    FROM exam_paper_questions pq WHERE pq.paper_id=? ORDER BY pq.position""",
                    (paper["id"],),
                ).fetchall()
                if not paper_questions:
                    raise ProtocolError(ERR.INVALID_STATE, f"Đề {paper['paper_no']} chưa có câu hỏi")
                q_count = len(paper_questions)
                counts = {diff: 0 for diff in ("de", "tb", "kho")}
                for item in paper_questions:
                    difficulty = str(item["difficulty"] or "tb")
                    if difficulty not in counts:
                        difficulty = "tb"
                    counts[difficulty] += 1
                if exam_id is None:
                    cur_exam = conn.execute(
                        """INSERT INTO exams
                        (subject_id, title, total_questions, duration_minutes, easy_count, medium_count, hard_count,
                         status, created_by, approved_by, review_note, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 'LOCKED', ?, ?, ?, ?, ?)""",
                        (
                            row["subject_id"], row["title"], q_count, int(row["duration_minutes"]),
                            counts["de"], counts["tb"], counts["kho"], actor.user_id, actor.user_id,
                            "Được bàn giao từ yêu cầu kỳ thi", now, now,
                        ),
                    )
                    exam_id = cur_exam.lastrowid
                    for item in paper_questions:
                        conn.execute(
                            "INSERT INTO exam_questions (exam_id, question_id, position, points) VALUES (?, ?, ?, ?)",
                            (exam_id, item["question_id"], item["position"], item["points"]),
                        )
                cur_code = conn.execute(
                    "INSERT INTO exam_codes (exam_id, code, created_by, created_at) VALUES (?, ?, ?, ?)",
                    (exam_id, f"P{paper['paper_no']:02d}", actor.user_id, now),
                )
                code_id = cur_code.lastrowid
                for item in paper_questions:
                    qid = item["question_id"]
                    try:
                        option_order = [
                            str(letter).upper() for letter in json.loads(item["option_order"])
                        ]
                        snapshot = json.loads(item["options_snapshot"] or "[]")
                    except (TypeError, json.JSONDecodeError) as exc:
                        raise ProtocolError(
                            ERR.INVALID_STATE,
                            f"Đề {paper['paper_no']} thiếu bản chụp nội dung câu {qid}",
                        ) from exc
                    snapshot_by_letter = {
                        str(option.get("order", "")).upper(): option for option in snapshot
                    }
                    display_options = []
                    correct = None
                    for letter in option_order:
                        option = snapshot_by_letter.get(letter)
                        if option is None:
                            raise ProtocolError(
                                ERR.INVALID_STATE,
                                f"Đề {paper['paper_no']} thiếu phương án {letter} của câu {qid}",
                            )
                        option_id = int(option["id"])
                        display_options.append(
                            {"option_id": option_id, "content": str(option.get("content", ""))}
                        )
                        if int(option.get("is_correct", 0)):
                            correct = option_id
                    if correct is None:
                        raise ProtocolError(
                            ERR.INVALID_STATE,
                            f"Đề {paper['paper_no']} thiếu đáp án đúng của câu {qid}",
                        )
                    conn.execute(
                        """INSERT INTO exam_code_questions
                        (exam_code_id, question_id, display_order, option_order_json, correct_option_id, points,
                         question_content, question_topic, options_snapshot)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            code_id, qid, item["position"],
                            json.dumps([option["option_id"] for option in display_options]), correct,
                            item["points"], item["question_content"], item["question_topic"],
                            json.dumps(display_options, ensure_ascii=False),
                        ),
                    )
                conn.execute(
                    "INSERT INTO exam_request_papers (paper_id, exam_id) VALUES (?, ?)",
                    (paper["id"], exam_id),
                )
            if exam_id is None:
                raise ProtocolError(ERR.INVALID_STATE, "Không có đề được duyệt để bàn giao")
            conn.execute(
                    """INSERT INTO handover_logs (exam_id, from_user_id, to_user_id, note, handed_over_at)
                    VALUES (?, ?, ?, ?, ?)""",
                    (exam_id, actor.user_id, recipient["id"], f"Bàn giao {len(papers)} mã đề từ yêu cầu #{request_id}", now),
            )
            conn.execute(
                "UPDATE exam_requests SET handover_state='PENDING', updated_at=? WHERE id=?",
                (now, request_id),
            )
        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "SEND_TO_KHAOTHI",
            "exam_request", str(request_id), f"Bàn giao {len(papers)} mã đề",
        )
        self._notify_roles(
            ROLE_KHAO_THI, "EXAM_HANDOVER_PENDING", "Có bộ đề chờ tiếp nhận",
            f"{row['title']} · {len(papers)} mã đề", request_id,
        )
        return {"request_id": request_id, "status": row["status"], "handover_state": "PENDING", "exam_ids": [exam_id]}
