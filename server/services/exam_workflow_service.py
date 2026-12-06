"""Luồng tạo, duyệt và chuyển kỳ thi qua các đơn vị."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from common.constants import ROLE_DAO_TAO, ROLE_KHOA, ROLE_KHAO_THI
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
        now = now_iso()
        imported = 0
        with self.db.transaction() as conn:
            for item in result["questions"]:
                cur = conn.execute(
                    """INSERT INTO question_bank
                    (subject_id, topic, difficulty, content, normalized_content, created_by, created_at, updated_at)
                    VALUES (?, 'Ngân hàng demo', ?, ?, ?, ?, ?, ?)""",
                    (subject_id, item["difficulty"], item["content"], " ".join(item["content"].lower().split()), actor.user_id, now, now),
                )
                qid = cur.lastrowid
                for opt in item["options"]:
                    conn.execute(
                        "INSERT INTO question_options (question_id, option_order, content, is_correct) VALUES (?, ?, ?, ?)",
                        (qid, ord(opt["order"]) - 64, opt["content"], 1 if opt["order"] == item["correct"] else 0),
                    )
                imported += 1
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "UPLOAD_BANK_END", "bank", str(imported), f"Đã nhập {imported} câu")
        return {"verified": True, "errors": [], "stats": result["stats"], "imported": imported}

    def create_request(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != "GIANG_VIEN":
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ giảng viên được tạo yêu cầu kỳ thi")
        title = str(data.get("title", "")).strip()
        subject_id = int(data.get("subject_id", 0))
        bank_file = str(data.get("bank_file", "")).strip()
        if not title or subject_id <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu tiêu đề hoặc học phần")
        if not self.db.query_one("SELECT id FROM subjects WHERE id = ?", (subject_id,)):
            raise ProtocolError(ERR.INVALID_PARAM, "Học phần không tồn tại")
        now = now_iso()
        request_id = self.db.execute(
            """INSERT INTO exam_requests
            (title, subject_id, bank_file, status, created_by, created_at, updated_at)
            VALUES (?, ?, ?, 'NHAP', ?, ?, ?)""",
            (title, subject_id, bank_file, actor.user_id, now, now),
        )
        self.db.execute("UPDATE exam_requests SET status='CHO_PDT_DUYET', updated_at=? WHERE id=?", (now, request_id))
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "CREATE_EXAM_REQUEST", "exam_request", str(request_id), title)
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
            status = "DA_TAO_DE"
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

    def generate_papers(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_KHOA:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Khoa được tạo đề")
        request_id = int(data.get("request_id", 0))
        so_cau = int(data.get("so_cau", 30))
        so_de = int(data.get("so_de", 5))
        max_overlap = float(data.get("max_overlap", 0.40))
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu")
        if row["status"] not in ("DA_DUYET", "DA_TAO_DE"):
            raise ProtocolError(ERR.INVALID_STATE, "Yêu cầu chưa ở trạng thái cho phép tạo đề")

        qs = self.db.query_all(
            """SELECT q.id, q.content, q.difficulty,
            (SELECT json_group_array(json_object('order', CASE option_order WHEN 1 THEN 'A' WHEN 2 THEN 'B' WHEN 3 THEN 'C' ELSE 'D' END, 'content', content))
             FROM question_options o WHERE o.question_id=q.id) AS options_json
             FROM question_bank q WHERE q.subject_id=?""",
            (row["subject_id"],),
        )
        questions = []
        for q in qs:
            try:
                options = json.loads(q["options_json"] or "[]")
            except json.JSONDecodeError:
                options = []
            questions.append({"id": q["id"], "content": q["content"], "difficulty": q["difficulty"], "options": options})
        try:
            papers = generate_papers(questions, so_cau, so_de, (50, 30, 20), max_overlap)
        except ValueError as exc:
            raise ProtocolError(ERR.INVALID_PARAM, str(exc)) from exc

        now = now_iso()
        created: list[dict[str, Any]] = []
        with self.db.transaction() as conn:
            for paper in papers:
                cur = conn.execute(
                    "INSERT INTO exam_papers (request_id, paper_no, seed, title, status, created_at) VALUES (?, ?, ?, ?, 'DA_TAO', ?)",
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
            """SELECT pq.position, pq.option_order, q.content
            FROM exam_paper_questions pq
            JOIN question_bank q ON q.id=pq.question_id
            WHERE pq.paper_id=? ORDER BY pq.position""",
            (paper_id,),
        )
        return {"paper": paper, "questions": rows}

    def send_to_khaothi(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_KHOA:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Khoa được chuyển đề sang Khảo thí")
        request_id = int(data.get("request_id", 0))
        row = self.db.query_one("SELECT * FROM exam_requests WHERE id=?", (request_id,))
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy yêu cầu")
        if row["status"] != "DA_TAO_DE":
            raise ProtocolError(ERR.INVALID_STATE, "Chưa tạo đề hoặc đề chưa ở trạng thái hợp lệ")
        now = now_iso()
        self.db.execute("UPDATE exam_requests SET status='DA_XEP_LICH', updated_at=? WHERE id=?", (now, request_id))
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "SEND_TO_KHAOTHI", "exam_request", str(request_id), "Chuyển sang Khảo thí")
        return {"request_id": request_id, "status": "DA_XEP_LICH"}
