"""Luồng tạo, duyệt và chuyển kỳ thi qua các đơn vị."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from common.constants import (
    DEFAULT_EXAM_DURATION_MINUTES,
    DEFAULT_EXAM_QUESTIONS,
    DEFAULT_PAPER_COUNT,
    MAX_PAPER_OVERLAP,
    PAPER_DIFFICULTY_RATIOS,
    ROLE_DAO_TAO,
    ROLE_KHOA,
    ROLE_TRUONG_KHOA,
    ROLE_KHAO_THI,
)
from common.protocol import ERR, ProtocolError
from common.utils import now_iso
from server.services.bank_parser import parse_bank_file
from server.services.paper_generator import generate_papers
from server.session_middleware import SessionInfo


class ExamWorkflowService:
    def __init__(self, db, user_service) -> None:
        self.db = db
        self.user_service = user_service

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
                "SELECT id, subject_id, status FROM exam_requests WHERE id = ?",
                (request_id,),
            )
            if not request or request["subject_id"] != subject_id:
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
        return {
            "verified": True,
            "errors": [],
            "stats": result["stats"],
            "imported": imported,
            "skipped_duplicates": skipped_duplicates,
        }

    def create_request(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != "GIANG_VIEN":
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ giảng viên được tạo yêu cầu kỳ thi")
        title = str(data.get("title", "")).strip()
        subject_id = int(data.get("subject_id", 0))
        bank_file = str(data.get("bank_file", "")).strip()
        semester = str(data.get("semester", "")).strip()
        academic_year = str(data.get("academic_year", "")).strip()
        expected_student_count = int(data.get("expected_student_count", 0))
        expected_question_count = int(data.get("expected_question_count", DEFAULT_EXAM_QUESTIONS))
        expected_paper_count = int(data.get("expected_paper_count", DEFAULT_PAPER_COUNT))
        duration_minutes = int(data.get("duration_minutes", DEFAULT_EXAM_DURATION_MINUTES))
        exam_type = str(data.get("exam_type", "TRAC_NGHIEM")).strip().upper()
        suggested_exam_date = str(data.get("suggested_exam_date", "")).strip()
        suggested_start_time = str(data.get("suggested_start_time", "")).strip()
        notes = str(data.get("notes", "")).strip()
        if not title or subject_id <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu tiêu đề hoặc học phần")
        if expected_student_count < 0 or expected_question_count <= 0 or not 4 <= expected_paper_count <= 6:
            raise ProtocolError(ERR.INVALID_PARAM, "Số sinh viên/câu hỏi/mã đề không hợp lệ")
        if duration_minutes <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thời lượng thi không hợp lệ")
        if exam_type not in ("TRAC_NGHIEM", "HON_HOP", "TU_LUAN"):
            raise ProtocolError(ERR.INVALID_PARAM, "Hình thức thi không hợp lệ")
        if not self.db.query_one("SELECT id FROM subjects WHERE id = ?", (subject_id,)):
            raise ProtocolError(ERR.INVALID_PARAM, "Học phần không tồn tại")
        now = now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """INSERT INTO exam_requests
                (title, subject_id, bank_file, status, created_by, semester, academic_year,
                 expected_student_count, expected_question_count, expected_paper_count,
                 duration_minutes, exam_type, suggested_exam_date, suggested_start_time, notes,
                 created_at, updated_at)
                VALUES (?, ?, ?, 'NHAP', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    title, subject_id, bank_file, actor.user_id, semester, academic_year,
                    expected_student_count, expected_question_count, expected_paper_count,
                    duration_minutes, exam_type, suggested_exam_date, suggested_start_time, notes,
                    now, now,
                ),
            )
            request_id = cur.lastrowid
            conn.execute(
                "UPDATE exam_requests SET status='CHO_PDT_DUYET', updated_at=? WHERE id=?",
                (now, request_id),
            )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "CREATE_EXAM_REQUEST", "exam_request", str(request_id), title)
        for recipient in self.db.query_all(
            """SELECT u.id FROM users u JOIN roles r ON r.id=u.role_id
               WHERE r.code=? AND u.is_active=1""",
            (ROLE_DAO_TAO,),
        ):
            self.user_service.create_notification(
                recipient["id"],
                "CREATE_EXAM_REQUEST",
                "Yêu cầu thi mới",
                f"{actor.full_name} đã gửi yêu cầu: {title}",
                "exam_request",
                str(request_id),
            )
        return {"id": request_id, "status": "CHO_PDT_DUYET", "title": title}

    def list_pending(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        status = str(data.get("status", "")).strip()
        if status:
            rows = self.db.query_all(
                "SELECT r.*, s.code AS subject_code, s.name AS subject_name, u.full_name AS created_name FROM exam_requests r JOIN subjects s ON s.id=r.subject_id JOIN users u ON u.id=r.created_by WHERE r.status=? ORDER BY r.id DESC",
                (status,),
            )
        else:
            allowed = ("CHO_PDT_DUYET", "DA_DUYET") if actor.role in (ROLE_DAO_TAO, ROLE_KHOA) else ()
            if not allowed:
                raise ProtocolError(ERR.FORBIDDEN, "Không có quyền xem yêu cầu")
            placeholders = ",".join("?" for _ in allowed)
            rows = self.db.query_all(
                f"SELECT r.*, s.code AS subject_code, s.name AS subject_name, u.full_name AS created_name FROM exam_requests r JOIN subjects s ON s.id=r.subject_id JOIN users u ON u.id=r.created_by WHERE r.status IN ({placeholders}) ORDER BY r.id DESC",
                tuple(allowed),
            )
        return {"items": rows}

    def list_my_requests(self, actor: SessionInfo) -> dict[str, Any]:
        if actor.role != "GIANG_VIEN":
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

    def approve(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        request_id = int(data.get("request_id", 0))
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu")
        if actor.role == ROLE_DAO_TAO:
            if row["status"] != "CHO_PDT_DUYET":
                raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu không ở trạng thái chờ PĐT duyệt")
            status = "DA_DUYET"
            actor_field = "pdt_by"
        elif actor.role == ROLE_KHOA:
            if row["status"] != "DA_DUYET":
                raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu chưa được PĐT duyệt")
            status = "DA_DUYET"
            actor_field = "khoa_by"
        else:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ PĐT hoặc Khoa được duyệt")
        now = now_iso()
        self.db.execute(
            f"UPDATE exam_requests SET status=?, {actor_field}=?, updated_at=? WHERE id=?",
            (status, actor.user_id, now, request_id),
        )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "APPROVE_EXAM", "exam_request", str(request_id), status)
        return {"request_id": request_id, "status": status}

    def reject(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role not in (ROLE_DAO_TAO, ROLE_KHOA):
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ PĐT hoặc Khoa được từ chối")
        request_id = int(data.get("request_id", 0))
        reason = str(data.get("reason", "")).strip()
        if not reason:
            raise ProtocolError(ERR.INVALID_PARAM, "Phải nhập lý do từ chối")
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu")
        if row["status"] not in ("CHO_PDT_DUYET", "DA_DUYET"):
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu không thể từ chối ở trạng thái hiện tại")
        now = now_iso()
        self.db.execute("UPDATE exam_requests SET status='BI_TU_CHOI', reject_reason=?, updated_at=? WHERE id=?", (reason, now, request_id))
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "REJECT_EXAM", "exam_request", str(request_id), reason)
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
        if actor.role != "GIANG_VIEN":
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ giảng viên được gửi lại yêu cầu")
        request_id = int(data.get("request_id", 0))
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=? AND created_by=?", (request_id, actor.user_id))
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu của bạn")
        if row["status"] != "NHAP":
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu không ở trạng thái được chỉnh sửa")
        now = now_iso()
        self.db.execute(
            "UPDATE exam_requests SET status='CHO_PDT_DUYET', reject_reason='', updated_at=? WHERE id=?",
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
        max_overlap = float(data.get("max_overlap", MAX_PAPER_OVERLAP))
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu")
        if row["status"] not in ("DA_DUYET", "DA_TAO_DE") or not row["khoa_by"]:
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu chưa ở trạng thái cho phép tạo đề")

        existing = self.db.query_one(
            """SELECT COUNT(*) AS cnt FROM exam_papers p
            LEFT JOIN exam_request_papers rp ON rp.paper_id = p.id
            WHERE p.request_id = ? AND rp.paper_id IS NOT NULL""",
            (request_id,),
        )
        if existing and existing["cnt"]:
            raise ProtocolError(ERR.INVALID_STATE, "Đề đã bàn giao, không thể tạo lại")

        qs = self.db.query_all(
            """SELECT q.id, q.content, q.difficulty,
            (SELECT json_group_array(json_object('order', CASE option_order WHEN 1 THEN 'A' WHEN 2 THEN 'B' WHEN 3 THEN 'C' ELSE 'D' END, 'content', content))
             FROM question_options o WHERE o.question_id=q.id) AS options_json
             FROM question_bank q
             JOIN exam_request_bank_questions rbq ON rbq.question_id = q.id
             WHERE rbq.request_id = ? AND q.subject_id = ?""",
            (request_id, row["subject_id"]),
        )
        questions = []
        for q in qs:
            try:
                options = json.loads(q["options_json"] or "[]")
            except json.JSONDecodeError:
                options = []
            questions.append({"id": q["id"], "content": q["content"], "difficulty": q["difficulty"], "options": options})
        try:
            papers = generate_papers(questions, so_cau, so_de, PAPER_DIFFICULTY_RATIOS, max_overlap)
        except ValueError as exc:
            raise ProtocolError(ERR.INVALID_PARAM, str(exc)) from exc

        now = now_iso()
        created: list[dict[str, Any]] = []
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM exam_papers WHERE request_id = ?", (request_id,))
            for paper in papers:
                cur = conn.execute(
                    "INSERT INTO exam_papers (request_id, paper_no, seed, title, status, created_at) VALUES (?, ?, ?, ?, 'PENDING_HEAD_APPROVAL', ?)",
                    (request_id, paper["paper_no"], paper["seed"], f"{row['title']} - Đề {paper['paper_no']}", now),
                )
                paper_id = cur.lastrowid
                for item in paper["questions"]:
                    question = item["question"]
                    conn.execute(
                        "INSERT INTO exam_paper_questions (paper_id, question_id, position, option_order, points) VALUES (?, ?, ?, ?, ?)",
                        (paper_id, question["id"], item["position"], json.dumps(item["option_order"], ensure_ascii=False), round(10 / so_cau, 6)),
                    )
                created.append({"id": paper_id, "paper_no": paper["paper_no"], "warning": paper["warning"]})
            conn.execute("UPDATE exam_requests SET status='DA_TAO_DE', updated_at=? WHERE id=?", (now, request_id))
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "GENERATE_PAPERS", "exam_request", str(request_id), f"Tạo {so_de} đề")
        return {"request_id": request_id, "status": "DA_TAO_DE", "papers": created}

    def list_papers(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        request_id = int(data.get("request_id", 0))
        if request_id:
            rows = self.db.query_all(
                "SELECT id, request_id, paper_no, seed, title, status, created_at FROM exam_papers WHERE request_id=? ORDER BY paper_no",
                (request_id,),
            )
        else:
            rows = self.db.query_all(
                "SELECT id, request_id, paper_no, seed, title, status, created_at FROM exam_papers ORDER BY id DESC",
            )
        return {"items": rows}

    def preview_paper(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        paper_id = int(data.get("paper_id", 0))
        paper = self.db.query_one("SELECT * FROM exam_papers WHERE id=?", (paper_id,))
        if not paper:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề")
        rows = self.db.query_all(
            """SELECT pq.position, pq.option_order, q.content,
                      (SELECT json_group_array(json_object(
                          'order', CASE o.option_order WHEN 1 THEN 'A' WHEN 2 THEN 'B' WHEN 3 THEN 'C' ELSE 'D' END,
                          'content', o.content
                      )) FROM question_options o WHERE o.question_id = q.id) AS options_json
            FROM exam_paper_questions pq
            JOIN question_bank q ON q.id=pq.question_id
            WHERE pq.paper_id=? ORDER BY pq.position""",
            (paper_id,),
        )
        for question in rows:
            try:
                question["options"] = json.loads(question.pop("options_json") or "[]")
            except json.JSONDecodeError:
                question["options"] = []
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
            "SELECT id, status FROM exam_papers WHERE request_id=?",
            (request_id,),
        )
        if not papers:
            raise ProtocolError(ERR.INVALID_STATE, "Chưa có đề để trình duyệt")
        invalid = [p for p in papers if p["status"] not in ("PENDING_HEAD_APPROVAL", "RETURNED_TO_FACULTY")]
        if invalid:
            raise ProtocolError(ERR.INVALID_STATE, "Có đề không ở trạng thái cho phép trình duyệt")
        now = now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE exam_papers SET status='PENDING_HEAD_APPROVAL', return_reason='', approved_by=NULL, approved_at=NULL WHERE request_id=?",
                (request_id,),
            )
            conn.execute(
                "UPDATE exam_requests SET status='DA_TAO_DE', updated_at=? WHERE id=?",
                (now, request_id),
            )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "SUBMIT_PAPERS_FOR_APPROVAL", "exam_request", str(request_id), f"Trình {len(papers)} đề")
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
        comment = str(data.get("comment", "Đã duyệt")).strip()
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row or row["status"] != "DA_TAO_DE":
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu không có đề chờ Trưởng Khoa duyệt")
        papers = self.db.query_all(
            "SELECT id FROM exam_papers WHERE request_id=? AND status='PENDING_HEAD_APPROVAL'",
            (request_id,),
        )
        if not papers:
            raise ProtocolError(ERR.INVALID_STATE, "Không có đề để duyệt")
        now = now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE exam_papers SET status='APPROVED', approved_by=?, approved_at=?, return_reason='' WHERE request_id=?",
                (actor.user_id, now, request_id),
            )
            conn.execute(
                "UPDATE exam_requests SET status='DA_TAO_DE', reject_reason='', updated_at=? WHERE id=?",
                (now, request_id),
            )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "APPROVE_PAPERS", "exam_request", str(request_id), comment)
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
        reason = str(data.get("reason", "")).strip()
        if not reason:
            raise ProtocolError(ERR.INVALID_PARAM, "Phải nhập lý do trả đề")
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row or row["status"] != "DA_TAO_DE":
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu không có đề chờ Trưởng Khoa duyệt")
        now = now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE exam_papers SET status='RETURNED_TO_FACULTY', approved_by=NULL, approved_at=NULL, return_reason=? WHERE request_id=?",
                (reason, request_id),
            )
            conn.execute(
                "UPDATE exam_requests SET status='DA_TAO_DE', reject_reason=?, updated_at=? WHERE id=?",
                (reason, now, request_id),
            )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "RETURN_PAPERS", "exam_request", str(request_id), reason)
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
        papers = self.db.query_all(
            """SELECT p.* FROM exam_papers p
            WHERE p.request_id = ? AND NOT EXISTS (
                SELECT 1 FROM exam_request_papers rp WHERE rp.paper_id = p.id
            )
            ORDER BY p.paper_no""",
            (request_id,),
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

        exam_ids: list[int] = []
        with self.db.transaction() as conn:
            for paper in papers:
                paper_questions = conn.execute(
                    """SELECT pq.question_id, pq.position, pq.option_order, pq.points
                    FROM exam_paper_questions pq WHERE pq.paper_id=? ORDER BY pq.position""",
                    (paper["id"],),
                ).fetchall()
                if not paper_questions:
                    raise ProtocolError(ERR.INVALID_STATE, f"Đề {paper['paper_no']} chưa có câu hỏi")
                q_count = len(paper_questions)
                counts = {diff: 0 for diff in ("de", "tb", "kho")}
                for item in paper_questions:
                    question = conn.execute(
                        "SELECT difficulty FROM question_bank WHERE id = ?",
                        (item["question_id"],),
                    ).fetchone()
                    counts[question["difficulty"]] += 1
                cur_exam = conn.execute(
                    """INSERT INTO exams
                    (subject_id, title, total_questions, duration_minutes, easy_count, medium_count, hard_count,
                     status, created_by, approved_by, review_note, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'LOCKED', ?, ?, ?, ?, ?)""",
                    (
                        row["subject_id"], paper["title"], q_count, DEFAULT_EXAM_DURATION_MINUTES,
                        counts["de"], counts["tb"], counts["kho"], actor.user_id, actor.user_id,
                        "Được bàn giao từ yêu cầu kỳ thi", now, now,
                    ),
                )
                exam_id = cur_exam.lastrowid
                exam_ids.append(exam_id)
                cur_code = conn.execute(
                    "INSERT INTO exam_codes (exam_id, code, created_by, created_at) VALUES (?, ?, ?, ?)",
                    (exam_id, f"P{paper['paper_no']:02d}", actor.user_id, now),
                )
                code_id = cur_code.lastrowid
                for item in paper_questions:
                    qid = item["question_id"]
                    option_order = json.loads(item["option_order"])
                    options = conn.execute(
                        "SELECT id, option_order, is_correct FROM question_options WHERE question_id = ? ORDER BY option_order",
                        (qid,),
                    ).fetchall()
                    option_ids = {option["option_order"]: option for option in options}
                    display_ids = []
                    for letter in option_order:
                        order = ord(letter) - 64
                        if order not in option_ids:
                            raise ProtocolError(ERR.INVALID_STATE, f"Câu hỏi {qid} thiếu phương án {letter}")
                        display_ids.append(option_ids[order]["id"])
                    correct = next((option["id"] for option in options if option["is_correct"]), None)
                    if correct is None:
                        raise ProtocolError(ERR.INVALID_STATE, f"Câu hỏi {qid} chưa có đáp án đúng")
                    conn.execute(
                        "INSERT INTO exam_questions (exam_id, question_id, position, points) VALUES (?, ?, ?, ?)",
                        (exam_id, qid, item["position"], item["points"]),
                    )
                    conn.execute(
                        """INSERT INTO exam_code_questions
                        (exam_code_id, question_id, display_order, option_order_json, correct_option_id, points)
                        VALUES (?, ?, ?, ?, ?, ?)""",
                        (
                            code_id, qid, item["position"],
                            json.dumps(display_ids), correct, item["points"],
                        ),
                    )
                conn.execute(
                    "INSERT INTO exam_request_papers (paper_id, exam_id) VALUES (?, ?)",
                    (paper["id"], exam_id),
                )
                conn.execute(
                    """INSERT INTO handover_logs (exam_id, from_user_id, to_user_id, note, handed_over_at)
                    VALUES (?, ?, ?, ?, ?)""",
                    (exam_id, actor.user_id, recipient["id"], f"Bàn giao đề #{paper['paper_no']} từ yêu cầu #{request_id}", now),
                )
            conn.execute(
                "UPDATE exam_requests SET status='DA_XEP_LICH', updated_at=? WHERE id=?",
                (now, request_id),
            )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "SEND_TO_KHAOTHI", "exam_request", str(request_id), f"Bàn giao {len(exam_ids)} đề")
        return {"request_id": request_id, "status": "DA_XEP_LICH", "exam_ids": exam_ids}
