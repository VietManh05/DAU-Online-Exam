"""Dịch vụ quản lý Học phần (SUB-02), Ngân hàng câu hỏi & Đề thi (SUB-03)."""

from __future__ import annotations

import csv
import json
import logging
import re
import secrets
from pathlib import Path
from typing import Any

import docx
import openpyxl

from common.constants import (
    DEFAULT_EXAM_DURATION_MINUTES,
    DEFAULT_EXAM_QUESTIONS,
    DIFFICULTY_RATIOS,
    EXPORTS_DIR,
    ROLE_DAO_TAO,
    ROLE_GIANG_VIEN,
    ROLE_KHOA,
    ROLE_TRUONG_KHOA,
)
from common.protocol import ERR, ProtocolError
from common.utils import normalize_difficulty, normalize_question_text, now_iso
from server.db_manager import DatabaseManager
from server.services.bank_parser import parse_bank_file
from server.services.user_service import UserService
from server.session_middleware import SessionInfo

logger = logging.getLogger("dau.server.subject_exam")


def fisher_yates_shuffle(items: list[Any]) -> list[Any]:
    """Trộn danh sách bằng thuật toán Fisher–Yates sử dụng nguồn ngẫu nhiên an toàn."""
    arr = list(items)
    rng = secrets.SystemRandom()
    for i in range(len(arr) - 1, 0, -1):
        j = rng.randrange(0, i + 1)
        arr[i], arr[j] = arr[j], arr[i]
    return arr


def calc_quota(total: int, ratios: dict[str, float] | None = None) -> dict[str, int]:
    """Tính số câu mỗi mức độ theo tỉ lệ 50% dễ - 30% TB - 20% khó bằng phương pháp phần dư lớn nhất."""
    if total <= 0:
        raise ProtocolError(ERR.INVALID_PARAM, "Số câu hỏi phải lớn hơn 0")
    ratios = ratios or DIFFICULTY_RATIOS
    raw = {k: total * r for k, r in ratios.items()}
    floors = {k: int(v) for k, v in raw.items()}
    remainder = total - sum(floors.values())
    order = sorted(ratios.keys(), key=lambda k: (raw[k] - floors[k]), reverse=True)
    for idx in range(remainder):
        floors[order[idx % len(order)]] += 1
    return floors


def _parse_answer_letter(raw: str) -> int:
    val = str(raw or "").strip().upper()
    mapping = {"A": 1, "B": 2, "C": 3, "D": 4, "1": 1, "2": 2, "3": 3, "4": 4}
    if val not in mapping:
        raise ValueError(f"Đáp án '{raw}' không hợp lệ (chỉ nhận A/B/C/D)")
    return mapping[val]


def _parse_docx_text_questions(doc: docx.Document) -> list[tuple[int, dict[str, str]]]:
    """Phân tích file DOCX dạng văn bản: Câu n. / A. B. C. D. / Đáp án: / Mức độ:."""
    items: list[tuple[int, dict[str, str]]] = []
    cur: dict[str, str] | None = None
    cur_line = 0

    q_re = re.compile(r"^(?:câu|question)\s*\d+\s*[:.)\-]?\s*(.+)$", re.IGNORECASE)
    opt_re = re.compile(r"^([ABCD])\s*[.):\-]\s*(.+)$", re.IGNORECASE)
    ans_re = re.compile(r"^(?:đáp\s*án|dap\s*an|answer)\s*[:\-]?\s*([ABCD1-4])\b", re.IGNORECASE)
    diff_re = re.compile(r"^(?:mức\s*độ|muc\s*do|difficulty)\s*[:\-]?\s*(.+)$", re.IGNORECASE)
    topic_re = re.compile(r"^(?:chủ\s*đề|chu\s*de|topic)\s*[:\-]?\s*(.+)$", re.IGNORECASE)

    for idx, para in enumerate(doc.paragraphs, start=1):
        line = para.text.strip()
        if not line:
            continue
        m_q = q_re.match(line)
        if m_q:
            if cur is not None:
                items.append((cur_line, cur))
            cur = {"content": m_q.group(1).strip(), "A": "", "B": "", "C": "", "D": "", "ans": "", "diff": "tb", "topic": "Chung"}
            cur_line = idx
            continue
        if cur is None:
            continue
        m_opt = opt_re.match(line)
        if m_opt:
            cur[m_opt.group(1).upper()] = m_opt.group(2).strip()
            continue
        m_ans = ans_re.match(line)
        if m_ans:
            cur["ans"] = m_ans.group(1).upper()
            continue
        m_diff = diff_re.match(line)
        if m_diff:
            cur["diff"] = m_diff.group(1).strip()
            continue
        m_topic = topic_re.match(line)
        if m_topic:
            cur["topic"] = m_topic.group(1).strip()
            continue

    if cur is not None:
        items.append((cur_line, cur))
    return items


class SubjectExamService:
    """Quản lý học phần, ngân hàng câu hỏi, nhập file câu hỏi và vòng đời đề thi."""

    def __init__(self, db: DatabaseManager, user_service: UserService) -> None:
        self.db = db
        self.user_service = user_service

    # -------------------- HỌC PHẦN (SUB-02) --------------------

    def list_subjects(self, data: dict[str, Any]) -> dict[str, Any]:
        kw = str(data.get("keyword", "")).strip()
        lecturer_id = data.get("lecturer_id")
        where = ["1=1"]
        params: list[Any] = []
        if kw:
            like = f"%{kw}%"
            where.append("(s.code LIKE ? OR s.name LIKE ?)")
            params.extend([like, like])
        if lecturer_id:
            where.append("s.lecturer_id = ?")
            params.append(int(lecturer_id))
        rows = self.db.query_all(
            f"""
            SELECT s.*,
                   u.full_name AS lecturer_name,
                   l.lecturer_code AS lecturer_code,
                   (SELECT COUNT(*) FROM question_bank q WHERE q.subject_id = s.id) AS question_count,
                   (SELECT COUNT(*) FROM exams e WHERE e.subject_id = s.id) AS exam_count
            FROM subjects s
            LEFT JOIN users u ON u.id = s.lecturer_id
            LEFT JOIN lecturers l ON l.user_id = s.lecturer_id
            WHERE {' AND '.join(where)}
            ORDER BY s.id ASC
            """,
            tuple(params),
        )
        return {"items": rows}

    def create_subject(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        code = str(data.get("code", "")).strip().upper()
        name = str(data.get("name", "")).strip()
        credits = int(data.get("credits", 3))
        desc = str(data.get("description", "")).strip()
        lecturer_id = int(data["lecturer_id"]) if data.get("lecturer_id") else None
        department = str(data.get("department", "")).strip()
        faculty = str(data.get("faculty", "")).strip()
        if not code or not name or credits <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu mã/tên học phần hoặc số tín chỉ không hợp lệ")
        if self.db.query_one("SELECT id FROM subjects WHERE code = ?", (code,)):
            raise ProtocolError(ERR.INVALID_PARAM, f"Mã học phần '{code}' đã tồn tại")
        sid = self.db.execute(
            """INSERT INTO subjects (code, name, credits, description, lecturer_id, department, faculty, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (code, name, credits, desc, lecturer_id, department, faculty, now_iso()),
        )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "SUBJECT_CREATE", "subject", str(sid), f"{code} - {name}")
        return {"id": sid, "code": code, "name": name}

    def update_subject(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        sid = int(data.get("subject_id", 0))
        subj = self.db.query_one("SELECT * FROM subjects WHERE id = ?", (sid,))
        if not subj:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy học phần")
        code = str(data.get("code", subj["code"])).strip().upper()
        name = str(data.get("name", subj["name"])).strip()
        credits = int(data.get("credits", subj["credits"]))
        desc = str(data.get("description", subj["description"])).strip()
        lecturer_id = int(data["lecturer_id"]) if data.get("lecturer_id") else (None if "lecturer_id" in data else subj["lecturer_id"])
        department = str(data.get("department", subj["department"] or "")).strip()
        faculty = str(data.get("faculty", subj["faculty"] or "")).strip()
        if not code or not name or credits <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thông tin học phần không hợp lệ")
        dup = self.db.query_one("SELECT id FROM subjects WHERE code = ? AND id != ?", (code, sid))
        if dup:
            raise ProtocolError(ERR.INVALID_PARAM, f"Mã học phần '{code}' đã được dùng")
        self.db.execute(
            "UPDATE subjects SET code=?, name=?, credits=?, description=?, lecturer_id=?, department=?, faculty=? WHERE id=?",
            (code, name, credits, desc, lecturer_id, department, faculty, sid),
        )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "SUBJECT_UPDATE", "subject", str(sid), f"{code} - {name}")
        return {"updated": True, "subject_id": sid}

    def delete_subject(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        sid = int(data.get("subject_id", 0))
        subj = self.db.query_one("SELECT * FROM subjects WHERE id = ?", (sid,))
        if not subj:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy học phần")
        q_cnt = self.db.query_one("SELECT COUNT(*) AS cnt FROM question_bank WHERE subject_id = ?", (sid,))
        if q_cnt and q_cnt["cnt"] > 0:
            raise ProtocolError(ERR.INVALID_STATE, f"Không thể xóa học phần '{subj['name']}' vì đã có {q_cnt['cnt']} câu hỏi")
        e_cnt = self.db.query_one("SELECT COUNT(*) AS cnt FROM exams WHERE subject_id = ?", (sid,))
        if e_cnt and e_cnt["cnt"] > 0:
            raise ProtocolError(ERR.INVALID_STATE, f"Không thể xóa học phần '{subj['name']}' vì đã có đề thi")
        self.db.execute("DELETE FROM subjects WHERE id = ?", (sid,))
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "SUBJECT_DELETE", "subject", str(sid), subj["code"])
        return {"deleted": True, "subject_id": sid}

    # -------------------- NGÂN HÀNG CÂU HỎI (SUB-03) --------------------

    def _ensure_subject_access(self, actor: SessionInfo, subject_id: int) -> None:
        subject = self.db.query_one("SELECT lecturer_id FROM subjects WHERE id=?", (subject_id,))
        if not subject:
            raise ProtocolError(ERR.INVALID_PARAM, "Học phần không tồn tại")
        if actor.role != ROLE_GIANG_VIEN or subject["lecturer_id"] != actor.user_id:
            raise ProtocolError(ERR.FORBIDDEN, "Bạn không được phân công học phần này")

    def _ensure_question_access(self, actor: SessionInfo, question_id: int) -> dict[str, Any]:
        question = self.db.query_one(
            """SELECT q.*, s.lecturer_id FROM question_bank q
               JOIN subjects s ON s.id=q.subject_id WHERE q.id=?""",
            (question_id,),
        )
        if not question:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy câu hỏi")
        if actor.role != ROLE_GIANG_VIEN or question["lecturer_id"] != actor.user_id:
            raise ProtocolError(ERR.FORBIDDEN, "Bạn không có quyền truy cập câu hỏi này")
        return question

    def _ensure_question_unlocked(self, question_id: int) -> None:
        used = self.db.query_one(
            """SELECT 1 FROM exam_code_questions WHERE question_id=?
               UNION ALL SELECT 1 FROM exam_questions WHERE question_id=?
               UNION ALL SELECT 1 FROM exam_generation_batch_questions WHERE question_id=?
               UNION ALL SELECT 1 FROM exam_paper_questions WHERE question_id=? LIMIT 1""",
            (question_id, question_id, question_id, question_id),
        )
        if used:
            raise ProtocolError(ERR.INVALID_STATE, "Câu hỏi đã được đưa vào đề thi và đã khóa")

    def list_questions(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        subject_id = data.get("subject_id")
        difficulty = str(data.get("difficulty", "")).strip()
        keyword = str(data.get("keyword", "")).strip()
        page = max(1, int(data.get("page", 1)))
        page_size = min(200, max(1, int(data.get("page_size", 50))))
        offset = (page - 1) * page_size

        where = ["1=1"]
        params: list[Any] = []
        if actor.role == ROLE_GIANG_VIEN and subject_id:
            where.append("q.subject_id = ? AND s.lecturer_id=?")
            params.extend([int(subject_id), actor.user_id])
        elif actor.role == ROLE_GIANG_VIEN:
            where.append("s.lecturer_id=?")
            params.append(actor.user_id)
        elif subject_id:
            where.append("q.subject_id=?")
            params.append(int(subject_id))
        if difficulty:
            where.append("q.difficulty = ?")
            params.append(normalize_difficulty(difficulty))
        if keyword:
            like = f"%{keyword}%"
            where.append("(q.content LIKE ? OR q.topic LIKE ?)")
            params.extend([like, like])

        where_sql = " AND ".join(where)
        total_row = self.db.query_one(f"SELECT COUNT(*) AS cnt FROM question_bank q JOIN subjects s ON s.id=q.subject_id WHERE {where_sql}", tuple(params))
        total = total_row["cnt"] if total_row else 0

        rows = self.db.query_all(
            f"""
            SELECT q.*, s.code AS subject_code, s.name AS subject_name
            FROM question_bank q
            JOIN subjects s ON s.id = q.subject_id
            WHERE {where_sql}
            ORDER BY q.id DESC
            LIMIT ? OFFSET ?
            """,
            tuple(params + [page_size, offset]),
        )
        if rows:
            q_ids = [r["id"] for r in rows]
            placeholders = ",".join("?" for _ in q_ids)
            opts = self.db.query_all(
                f"SELECT * FROM question_options WHERE question_id IN ({placeholders}) ORDER BY question_id, option_order",
                tuple(q_ids),
            )
            opt_map: dict[int, list[dict[str, Any]]] = {}
            for o in opts:
                opt_map.setdefault(o["question_id"], []).append(o)
            for r in rows:
                r["options"] = opt_map.get(r["id"], [])
        return {"items": rows, "total": total, "page": page, "page_size": page_size}

    def create_question(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        subject_id = int(data.get("subject_id", 0))
        self._ensure_subject_access(actor, subject_id)
        topic = str(data.get("topic", "Chung")).strip() or "Chung"
        try:
            diff = normalize_difficulty(data.get("difficulty", "tb"))
        except ValueError as exc:
            raise ProtocolError(ERR.INVALID_PARAM, str(exc)) from exc
        content = str(data.get("content", "")).strip()
        options = data.get("options") or []
        correct_idx = int(data.get("correct_option", 1))
        if not content or not isinstance(options, list) or len(options) != 4:
            raise ProtocolError(ERR.INVALID_PARAM, "Câu hỏi phải có nội dung và đủ 4 đáp án")
        if any(not str(opt).strip() for opt in options):
            raise ProtocolError(ERR.INVALID_PARAM, "Không được để trống nội dung đáp án")
        if correct_idx not in (1, 2, 3, 4):
            raise ProtocolError(ERR.INVALID_PARAM, "Đáp án đúng phải từ 1 đến 4")

        norm = normalize_question_text(content)
        dup = self.db.query_one(
            "SELECT id FROM question_bank WHERE subject_id = ? AND normalized_content = ?",
            (subject_id, norm),
        )
        if dup and not data.get("allow_duplicate"):
            raise ProtocolError(ERR.INVALID_PARAM, f"Câu hỏi trùng lặp với câu ID={dup['id']}")

        now = now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO question_bank (subject_id, topic, difficulty, content, normalized_content, created_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (subject_id, topic, diff, content, norm, actor.user_id, now, now),
            )
            qid = cur.lastrowid
            for idx, opt_text in enumerate(options, start=1):
                conn.execute(
                    "INSERT INTO question_options (question_id, option_order, content, is_correct) VALUES (?, ?, ?, ?)",
                    (qid, idx, str(opt_text).strip(), 1 if idx == correct_idx else 0),
                )

        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "QUESTION_CREATE", "question", str(qid), f"subject={subject_id}")
        return {"id": qid, "subject_id": subject_id, "difficulty": diff}

    def update_question(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        qid = int(data.get("question_id", 0))
        q = self._ensure_question_access(actor, qid)
        self._ensure_question_unlocked(qid)
        topic = str(data.get("topic", q["topic"])).strip() or "Chung"
        try:
            diff = normalize_difficulty(data.get("difficulty", q["difficulty"]))
        except ValueError as exc:
            raise ProtocolError(ERR.INVALID_PARAM, str(exc)) from exc
        content = str(data.get("content", q["content"])).strip()
        options = data.get("options")
        correct_idx = int(data.get("correct_option", 1))
        if not content:
            raise ProtocolError(ERR.INVALID_PARAM, "Nội dung câu hỏi không được rỗng")

        now = now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE question_bank SET topic=?, difficulty=?, content=?, normalized_content=?, updated_at=? WHERE id=?",
                (topic, diff, content, normalize_question_text(content), now, qid),
            )
            if isinstance(options, list) and len(options) == 4:
                if correct_idx not in (1, 2, 3, 4):
                    raise ProtocolError(ERR.INVALID_PARAM, "Đáp án đúng phải từ 1 đến 4")
                for idx, opt_text in enumerate(options, start=1):
                    conn.execute(
                        "UPDATE question_options SET content=?, is_correct=? WHERE question_id=? AND option_order=?",
                        (str(opt_text).strip(), 1 if idx == correct_idx else 0, qid, idx),
                    )

        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "QUESTION_UPDATE", "question", str(qid), "")
        return {"updated": True, "question_id": qid}

    def delete_question(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        qid = int(data.get("question_id", 0))
        self._ensure_question_access(actor, qid)
        self._ensure_question_unlocked(qid)
        deleted = self.db.execute("DELETE FROM question_bank WHERE id = ?", (qid,))
        if not deleted:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy câu hỏi")
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "QUESTION_DELETE", "question", str(qid), "")
        return {"deleted": True, "question_id": qid}

    def import_questions_from_file(
        self,
        file_path: Path,
        subject_id: int,
        actor_id: int,
        duplicate_mode: str = "skip",
        forced_difficulty: str | None = None,
    ) -> dict[str, Any]:
        """Nhập ngân hàng câu hỏi từ .xlsx / .csv / .docx gửi qua socket trong 1 transaction."""
        if not self.db.query_one("SELECT id FROM subjects WHERE id = ?", (subject_id,)):
            raise ProtocolError(ERR.INVALID_PARAM, f"Học phần ID={subject_id} không tồn tại")
        assigned = self.db.query_one("SELECT lecturer_id FROM subjects WHERE id=?", (subject_id,))
        if not assigned or assigned["lecturer_id"] != actor_id:
            raise ProtocolError(ERR.FORBIDDEN, "Bạn không được phân công học phần này")

        ext = file_path.suffix.lower()
        parsed_rows: list[tuple[str, dict[str, str]]] = []
        if forced_difficulty in ("de", "tb", "kho"):
            parsed = parse_bank_file(file_path, forced_difficulty=forced_difficulty)
            for idx, q in enumerate(parsed.get("questions", []), start=1):
                parsed_rows.append((
                    f"Dòng {idx + 1}",
                    {
                        "content": q["content"],
                        "A": q["options"][0]["content"],
                        "B": q["options"][1]["content"],
                        "C": q["options"][2]["content"],
                        "D": q["options"][3]["content"],
                        "ans": q["correct"],
                        "diff": q["difficulty"],
                        "topic": "Chung",
                    },
                ))
            for err in parsed.get("errors", []):
                parsed_rows.append((
                    f"Dòng {err.get('row', 0)}",
                    {"content": "", "_parse_error": err.get("message", "Lỗi dòng")},
                ))
        elif ext == ".csv":
            with open(file_path, "r", encoding="utf-8-sig", newline="") as f:
                reader = csv.reader(f)
                for idx, cols in enumerate(reader, start=1):
                    c = [str(x).strip() for x in cols]
                    if not any(c):
                        continue
                    if idx == 1 and any(k in c[0].lower() for k in ("stt", "câu", "cau", "question")):
                        continue
                    parsed_rows.append((f"Dòng {idx}", self._row_to_qdict(c)))
        elif ext == ".xlsx":
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            ws = wb.active
            for idx, r in enumerate(ws.iter_rows(values_only=True), start=1):
                c = [str(x).strip() if x is not None else "" for x in r]
                if not any(c):
                    continue
                if idx == 1 and any(k in c[0].lower() for k in ("stt", "câu", "cau", "question")):
                    continue
                parsed_rows.append((f"Dòng {idx}", self._row_to_qdict(c)))
            wb.close()
        elif ext == ".docx":
            doc = docx.Document(str(file_path))
            if doc.tables:
                tbl = doc.tables[0]
                for idx, row in enumerate(tbl.rows, start=1):
                    c = [cell.text.strip() for cell in row.cells]
                    if not any(c):
                        continue
                    if idx == 1 and any(k in c[0].lower() for k in ("stt", "câu", "cau", "question")):
                        continue
                    parsed_rows.append((f"Bảng dòng {idx}", self._row_to_qdict(c)))
            else:
                for line_no, qdict in _parse_docx_text_questions(doc):
                    parsed_rows.append((f"Đoạn {line_no}", qdict))
        else:
            raise ProtocolError(ERR.FILE_BAD_FORMAT, f"Không hỗ trợ định dạng file '{ext}'")

        existing_rows = self.db.query_all(
            "SELECT id, normalized_content FROM question_bank WHERE subject_id = ?",
            (subject_id,),
        )
        existing_map = {r["normalized_content"]: r["id"] for r in existing_rows}

        imported = 0
        overwritten = 0
        skipped_dup = 0
        imported_question_ids: list[int] = []
        errors: list[dict[str, str]] = []
        now = now_iso()

        with self.db.transaction() as conn:
            for loc, q in parsed_rows:
                if q.get("_parse_error"):
                    errors.append({"location": loc, "reason": q["_parse_error"]})
                    continue
                content = q.get("content", "").strip()
                opts = [q.get("A", "").strip(), q.get("B", "").strip(), q.get("C", "").strip(), q.get("D", "").strip()]
                if not content:
                    errors.append({"location": loc, "reason": "Thiếu nội dung câu hỏi"})
                    continue
                if any(not o for o in opts):
                    errors.append({"location": loc, "reason": "Thiếu một trong 4 đáp án A/B/C/D"})
                    continue
                try:
                    correct_order = _parse_answer_letter(q.get("ans", ""))
                    diff = normalize_difficulty(forced_difficulty or q.get("diff", "tb"))
                except ValueError as exc:
                    errors.append({"location": loc, "reason": str(exc)})
                    continue

                topic = q.get("topic", "Chung").strip() or "Chung"
                norm = normalize_question_text(content)
                dup_id = existing_map.get(norm)
                if dup_id:
                    imported_question_ids.append(dup_id)
                    if duplicate_mode == "overwrite":
                        self._ensure_question_unlocked(int(dup_id))
                        conn.execute(
                            "UPDATE question_bank SET topic=?, difficulty=?, content=?, updated_at=? WHERE id=?",
                            (topic, diff, content, now, dup_id),
                        )
                        for idx, opt_text in enumerate(opts, start=1):
                            conn.execute(
                                "UPDATE question_options SET content=?, is_correct=? WHERE question_id=? AND option_order=?",
                                (opt_text, 1 if idx == correct_order else 0, dup_id, idx),
                            )
                        overwritten += 1
                    else:
                        skipped_dup += 1
                    continue

                cur = conn.execute(
                    """
                    INSERT INTO question_bank (subject_id, topic, difficulty, content, normalized_content, created_by, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (subject_id, topic, diff, content, norm, actor_id, now, now),
                )
                qid = cur.lastrowid
                existing_map[norm] = qid
                imported_question_ids.append(qid)
                for idx, opt_text in enumerate(opts, start=1):
                    conn.execute(
                        "INSERT INTO question_options (question_id, option_order, content, is_correct) VALUES (?, ?, ?, ?)",
                        (qid, idx, opt_text, 1 if idx == correct_order else 0),
                    )
                imported += 1

        error_csv_name = ""
        if errors:
            EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
            error_csv_name = f"import_errors_{subject_id}_{secrets.token_hex(4)}.csv"
            err_path = EXPORTS_DIR / error_csv_name
            with open(err_path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["Vị trí", "Lỗi"])
                for e in errors:
                    w.writerow([e["location"], e["reason"]])

        self.user_service.write_audit(
            actor_id,
            "",
            "socket",
            "QUESTION_IMPORT_FILE",
            "subject",
            str(subject_id),
            f"Nhập {imported}, ghi đè {overwritten}, trùng {skipped_dup}, lỗi {len(errors)}",
        )
        return {
            "total_rows": len(parsed_rows),
            "imported": imported,
            "overwritten": overwritten,
            "skipped_duplicates": skipped_dup,
            "error_count": len(errors),
            "errors": [f"{e['location']}: {e['reason']}" for e in errors[:100]],
            "error_csv_file": error_csv_name,
            "question_ids": imported_question_ids,
        }

    @staticmethod
    def _row_to_qdict(cols: list[str]) -> dict[str, str]:
        # Chuẩn: STT | Câu hỏi | A | B | C | D | Đáp án đúng | Mức độ | [Chủ đề]
        padded = cols + [""] * max(0, 9 - len(cols))
        return {
            "content": padded[1],
            "A": padded[2],
            "B": padded[3],
            "C": padded[4],
            "D": padded[5],
            "ans": padded[6],
            "diff": padded[7] or "tb",
            "topic": padded[8] or "Chung",
        }

    # -------------------- ĐỀ THI & VÒNG ĐỜI ĐỀ (SUB-03) --------------------

    def list_exams(self, data: dict[str, Any]) -> dict[str, Any]:
        subject_id = data.get("subject_id")
        status = str(data.get("status", "")).strip()
        where = ["1=1"]
        params: list[Any] = []
        if subject_id:
            where.append("e.subject_id = ?")
            params.append(int(subject_id))
        if status:
            where.append("e.status = ?")
            params.append(status)
        rows = self.db.query_all(
            f"""
            SELECT e.*, s.code AS subject_code, s.name AS subject_name,
                   u.full_name AS creator_name,
                   (SELECT COUNT(*) FROM exam_codes ec WHERE ec.exam_id = e.id) AS code_count
            FROM exams e
            JOIN subjects s ON s.id = e.subject_id
            LEFT JOIN users u ON u.id = e.created_by
            WHERE {' AND '.join(where)}
            ORDER BY e.id DESC
            """,
            tuple(params),
        )
        return {"items": rows}

    def get_exam_detail(self, data: dict[str, Any]) -> dict[str, Any]:
        eid = int(data.get("exam_id", 0))
        exam = self.db.query_one(
            """
            SELECT e.*, s.code AS subject_code, s.name AS subject_name
            FROM exams e JOIN subjects s ON s.id = e.subject_id
            WHERE e.id = ?
            """,
            (eid,),
        )
        if not exam:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề thi")
        questions = self.db.query_all(
            """
            SELECT eq.position, eq.points, q.id AS question_id, q.difficulty, q.topic, q.content
            FROM exam_questions eq
            JOIN question_bank q ON q.id = eq.question_id
            WHERE eq.exam_id = ?
            ORDER BY eq.position ASC
            """,
            (eid,),
        )
        exam["questions"] = questions
        exam["codes"] = self.db.query_all(
            "SELECT id, code, created_at FROM exam_codes WHERE exam_id = ? ORDER BY code ASC",
            (eid,),
        )
        return exam

    def generate_subject_exams(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Khoa tạo đề thi (mặc định 30 câu, xáo trộn thành 4 mã đề) lưu vào ngân hàng đề của môn học."""
        if actor.role != ROLE_KHOA:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Khoa được tạo đề vào ngân hàng đề môn học")
        subject_id = int(data.get("subject_id", 0))
        subj = self.db.query_one("SELECT * FROM subjects WHERE id = ?", (subject_id,))
        if not subj:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy học phần")

        title = str(data.get("title", "")).strip() or f"Đề thi {subj['name']} ({now_iso()[:10]})"
        question_count = int(data.get("question_count", DEFAULT_EXAM_QUESTIONS))
        code_count = int(data.get("code_count", 4))
        duration_minutes = int(data.get("duration_minutes", DEFAULT_EXAM_DURATION_MINUTES))
        requested_qids = [int(q) for q in (data.get("question_ids") or []) if int(q) > 0]

        if question_count <= 0 or not 1 <= code_count <= 10 or duration_minutes <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thông số số câu / số mã đề / thời lượng không hợp lệ")

        if requested_qids:
            placeholders = ",".join("?" for _ in requested_qids)
            pool = self.db.query_all(
                f"SELECT id, difficulty FROM question_bank WHERE subject_id = ? AND id IN ({placeholders})",
                (subject_id, *requested_qids),
            )
            if len(pool) < question_count and len(pool) > 0:
                question_count = len(pool)
        else:
            pool = self.db.query_all(
                "SELECT id, difficulty FROM question_bank WHERE subject_id = ?",
                (subject_id,),
            )

        if len(pool) < question_count:
            raise ProtocolError(
                ERR.INVALID_STATE,
                f"Ngân hàng câu hỏi môn {subj['code']} mới có {len(pool)} câu, chưa đủ {question_count} câu",
            )

        by_diff: dict[str, list[int]] = {"de": [], "tb": [], "kho": []}
        for row in pool:
            by_diff.setdefault(row["difficulty"], []).append(row["id"])
        for k in by_diff:
            by_diff[k] = fisher_yates_shuffle(by_diff[k])

        quota = calc_quota(question_count)
        chosen: list[int] = []
        chosen_set: set[int] = set()
        for diff in ("de", "tb", "kho"):
            take = by_diff[diff][: quota[diff]]
            chosen.extend(take)
            chosen_set.update(take)

        if len(chosen) < question_count:
            remaining = fisher_yates_shuffle([r["id"] for r in pool if r["id"] not in chosen_set])
            need = question_count - len(chosen)
            chosen.extend(remaining[:need])

        chosen_rows = self.db.query_all(
            f"SELECT id, difficulty FROM question_bank WHERE id IN ({','.join('?' for _ in chosen)})",
            tuple(chosen),
        )
        diff_counts = {"de": 0, "tb": 0, "kho": 0}
        for cr in chosen_rows:
            diff_counts[cr["difficulty"]] = diff_counts.get(cr["difficulty"], 0) + 1

        chosen = fisher_yates_shuffle(chosen)
        points_each = round(10.0 / len(chosen), 4)
        now = now_iso()

        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO exams
                    (subject_id, title, total_questions, duration_minutes,
                     easy_count, medium_count, hard_count, status, version_no,
                     created_by, review_note, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'DRAFT', 1, ?, '', ?, ?)
                """,
                (
                    subject_id,
                    title,
                    len(chosen),
                    duration_minutes,
                    diff_counts["de"],
                    diff_counts["tb"],
                    diff_counts["kho"],
                    actor.user_id,
                    now,
                    now,
                ),
            )
            exam_id = cur.lastrowid

            for pos, qid in enumerate(chosen, start=1):
                conn.execute(
                    "INSERT INTO exam_questions (exam_id, question_id, position, points) VALUES (?, ?, ?, ?)",
                    (exam_id, qid, pos, points_each),
                )

            codes: list[str] = []
            for idx in range(code_count):
                code_str = f"{101 + idx}"
                cur_code = conn.execute(
                    "INSERT INTO exam_codes (exam_id, code, created_by, created_at) VALUES (?, ?, ?, ?)",
                    (exam_id, code_str, actor.user_id, now),
                )
                ec_id = cur_code.lastrowid
                codes.append(code_str)
                for disp, qid in enumerate(fisher_yates_shuffle(chosen), start=1):
                    opts = conn.execute(
                        "SELECT id, is_correct, content FROM question_options WHERE question_id = ? ORDER BY option_order",
                        (qid,),
                    ).fetchall()
                    content_row = conn.execute(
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
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            ec_id, qid, disp, json.dumps(shuffled_opts), correct_opt, points_each,
                            content_row["content"] if content_row else "",
                            content_row["topic"] if content_row else "",
                            json.dumps(options_snapshot, ensure_ascii=False),
                        ),
                    )

            conn.execute(
                "INSERT INTO exam_versions (exam_id, version_no, snapshot_json, changed_by, change_note, created_at) VALUES (?, 1, ?, ?, ?, ?)",
                (
                    exam_id,
                    json.dumps({"question_ids": chosen, "codes": codes}, ensure_ascii=False),
                    actor.user_id,
                    f"Khoa tạo đề ({len(chosen)} câu, {len(codes)} mã đề)",
                    now,
                ),
            )

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "GENERATE_SUBJECT_EXAMS", "exam", str(exam_id),
            f"{subj['code']}: {len(chosen)} câu, mã đề {codes}",
        )
        return {
            "exam_id": exam_id,
            "subject_id": subject_id,
            "title": title,
            "total_questions": len(chosen),
            "codes": codes,
            "status": "DRAFT",
        }

    def submit_exam_to_pdt(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Khoa gửi đề trong ngân hàng đề lên Phòng Đào tạo xét duyệt."""
        if actor.role != ROLE_KHOA:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Khoa được gửi đề lên Phòng Đào tạo duyệt")
        eid = int(data.get("exam_id", 0))
        exam = self.db.query_one("SELECT * FROM exams WHERE id = ?", (eid,))
        if not exam:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề thi")
        if exam["status"] not in ("DRAFT", "REVISION_REQUIRED"):
            raise ProtocolError(ERR.INVALID_STATE, f"Đề đang ở trạng thái '{exam['status']}', không thể gửi duyệt")
        now = now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE exams SET status = 'PENDING_REVIEW', review_note = '', updated_at = ? WHERE id = ?",
                (now, eid),
            )
        pdt_users = self.db.query_all(
            "SELECT u.id FROM users u JOIN roles r ON r.id = u.role_id WHERE r.code = ? AND u.is_active = 1",
            (ROLE_DAO_TAO,),
        )
        for u in pdt_users:
            self.user_service.create_notification(
                u["id"], "SUBMIT_EXAM_TO_PDT", "Đề thi mới chờ duyệt",
                f"Khoa đã gửi đề '{exam['title']}' chờ Phòng Đào tạo xét duyệt.",
                "exam", str(eid),
            )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "SUBMIT_EXAM_TO_PDT", "exam", str(eid), exam["title"])
        return {"exam_id": eid, "status": "PENDING_REVIEW"}

    def approve_subject_exam(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Phòng Đào tạo duyệt đề thi Khoa đã khởi tạo."""
        if actor.role != ROLE_DAO_TAO:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Phòng Đào tạo được duyệt đề thi của Khoa")
        eid = int(data.get("exam_id", 0))
        exam = self.db.query_one("SELECT * FROM exams WHERE id = ?", (eid,))
        if not exam:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề thi")
        if exam["status"] != "PENDING_REVIEW":
            raise ProtocolError(ERR.INVALID_STATE, "Đề không ở trạng thái chờ duyệt")
        note = str(data.get("note", "Phòng Đào tạo đã duyệt")).strip()
        now = now_iso()
        self.db.execute(
            "UPDATE exams SET status = 'APPROVED', approved_by = ?, review_note = ?, updated_at = ? WHERE id = ?",
            (actor.user_id, note, now, eid),
        )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "APPROVE_SUBJECT_EXAM", "exam", str(eid), note)
        return {"exam_id": eid, "status": "APPROVED"}

    def return_subject_exam(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Phòng Đào tạo trả đề lại cho Khoa chỉnh sửa."""
        if actor.role != ROLE_DAO_TAO:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Phòng Đào tạo được trả đề lại cho Khoa")
        eid = int(data.get("exam_id", 0))
        reason = str(data.get("reason", "")).strip()
        if not reason:
            raise ProtocolError(ERR.INVALID_PARAM, "Vui lòng nhập lý do trả đề")
        exam = self.db.query_one("SELECT * FROM exams WHERE id = ?", (eid,))
        if not exam:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề thi")
        if exam["status"] != "PENDING_REVIEW":
            raise ProtocolError(ERR.INVALID_STATE, "Đề không ở trạng thái chờ duyệt")
        now = now_iso()
        self.db.execute(
            "UPDATE exams SET status = 'REVISION_REQUIRED', review_note = ?, updated_at = ? WHERE id = ?",
            (reason, now, eid),
        )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "RETURN_SUBJECT_EXAM", "exam", str(eid), reason)
        return {"exam_id": eid, "status": "REVISION_REQUIRED"}

    def create_exam(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        raise ProtocolError(ERR.FORBIDDEN, "Tạo đề phải bắt đầu từ yêu cầu thi đã được Phòng Đào tạo duyệt")

    def update_exam(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        raise ProtocolError(ERR.FORBIDDEN, "Không hỗ trợ sửa đề ngoài quy trình yêu cầu thi")

    def submit_review(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        raise ProtocolError(ERR.FORBIDDEN, "Gửi duyệt đề phải thực hiện qua quy trình yêu cầu thi")

    def approve_exam(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        raise ProtocolError(ERR.FORBIDDEN, "Duyệt đề phải thực hiện qua quy trình yêu cầu thi")

    def reject_exam(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        raise ProtocolError(ERR.FORBIDDEN, "Trả đề phải thực hiện qua quy trình yêu cầu thi")

    def list_exam_versions(self, data: dict[str, Any]) -> dict[str, Any]:
        eid = int(data.get("exam_id", 0))
        rows = self.db.query_all(
            """
            SELECT ev.*, u.full_name AS changed_by_name
            FROM exam_versions ev
            LEFT JOIN users u ON u.id = ev.changed_by
            WHERE ev.exam_id = ?
            ORDER BY ev.version_no DESC
            """,
            (eid,),
        )
        return {"items": rows}
