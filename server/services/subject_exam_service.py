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

from common.constants import DEFAULT_EXAM_QUESTIONS, DIFFICULTY_RATIOS, EXPORTS_DIR, ROLE_TRUONG_KHOA
from common.protocol import ERR, ProtocolError
from common.utils import normalize_difficulty, normalize_question_text, now_iso
from server.db_manager import DatabaseManager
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
        if kw:
            like = f"%{kw}%"
            rows = self.db.query_all(
                """
                SELECT s.*,
                    (SELECT COUNT(*) FROM question_bank q WHERE q.subject_id = s.id) AS question_count
                FROM subjects s
                WHERE s.code LIKE ? OR s.name LIKE ?
                ORDER BY s.id ASC
                """,
                (like, like),
            )
        else:
            rows = self.db.query_all(
                """
                SELECT s.*,
                    (SELECT COUNT(*) FROM question_bank q WHERE q.subject_id = s.id) AS question_count
                FROM subjects s
                ORDER BY s.id ASC
                """
            )
        return {"items": rows}

    def create_subject(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        code = str(data.get("code", "")).strip().upper()
        name = str(data.get("name", "")).strip()
        credits = int(data.get("credits", 3))
        desc = str(data.get("description", "")).strip()
        if not code or not name or credits <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu mã/tên học phần hoặc số tín chỉ không hợp lệ")
        if self.db.query_one("SELECT id FROM subjects WHERE code = ?", (code,)):
            raise ProtocolError(ERR.INVALID_PARAM, f"Mã học phần '{code}' đã tồn tại")
        sid = self.db.execute(
            "INSERT INTO subjects (code, name, credits, description, created_at) VALUES (?, ?, ?, ?, ?)",
            (code, name, credits, desc, now_iso()),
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
        if not code or not name or credits <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thông tin học phần không hợp lệ")
        dup = self.db.query_one("SELECT id FROM subjects WHERE code = ? AND id != ?", (code, sid))
        if dup:
            raise ProtocolError(ERR.INVALID_PARAM, f"Mã học phần '{code}' đã được dùng")
        self.db.execute(
            "UPDATE subjects SET code=?, name=?, credits=?, description=? WHERE id=?",
            (code, name, credits, desc, sid),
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

    def list_questions(self, data: dict[str, Any]) -> dict[str, Any]:
        subject_id = data.get("subject_id")
        difficulty = str(data.get("difficulty", "")).strip()
        keyword = str(data.get("keyword", "")).strip()
        page = max(1, int(data.get("page", 1)))
        page_size = min(200, max(1, int(data.get("page_size", 50))))
        offset = (page - 1) * page_size

        where = ["1=1"]
        params: list[Any] = []
        if subject_id:
            where.append("q.subject_id = ?")
            params.append(int(subject_id))
        if difficulty:
            where.append("q.difficulty = ?")
            params.append(normalize_difficulty(difficulty))
        if keyword:
            like = f"%{keyword}%"
            where.append("(q.content LIKE ? OR q.topic LIKE ?)")
            params.extend([like, like])

        where_sql = " AND ".join(where)
        total_row = self.db.query_one(f"SELECT COUNT(*) AS cnt FROM question_bank q WHERE {where_sql}", tuple(params))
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
        if not self.db.query_one("SELECT id FROM subjects WHERE id = ?", (subject_id,)):
            raise ProtocolError(ERR.INVALID_PARAM, "Học phần không tồn tại")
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
        q = self.db.query_one("SELECT * FROM question_bank WHERE id = ?", (qid,))
        if not q:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy câu hỏi")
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
        used = self.db.query_one("SELECT exam_id FROM exam_questions WHERE question_id = ? LIMIT 1", (qid,))
        if used:
            raise ProtocolError(ERR.INVALID_STATE, "Câu hỏi đã nằm trong đề thi, không thể xóa")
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
    ) -> dict[str, Any]:
        """Nhập ngân hàng câu hỏi từ .xlsx / .csv / .docx gửi qua socket trong 1 transaction."""
        if not self.db.query_one("SELECT id FROM subjects WHERE id = ?", (subject_id,)):
            raise ProtocolError(ERR.INVALID_PARAM, f"Học phần ID={subject_id} không tồn tại")

        ext = file_path.suffix.lower()
        parsed_rows: list[tuple[str, dict[str, str]]] = []

        if ext == ".csv":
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
        errors: list[dict[str, str]] = []
        now = now_iso()

        with self.db.transaction() as conn:
            for loc, q in parsed_rows:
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
                    diff = normalize_difficulty(q.get("diff", "tb"))
                except ValueError as exc:
                    errors.append({"location": loc, "reason": str(exc)})
                    continue

                topic = q.get("topic", "Chung").strip() or "Chung"
                norm = normalize_question_text(content)
                dup_id = existing_map.get(norm)
                if dup_id:
                    if duplicate_mode == "overwrite":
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
        return exam

    def create_exam(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        """Tạo đề ngẫu nhiên phân tầng 50% Dễ - 30% TB - 20% Khó bằng Fisher–Yates."""
        subject_id = int(data.get("subject_id", 0))
        title = str(data.get("title", "")).strip()
        total_q = int(data.get("total_questions", DEFAULT_EXAM_QUESTIONS))
        duration = int(data.get("duration_minutes", 60))

        if not title or total_q <= 0 or duration <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu tiêu đề, số câu hoặc thời lượng thi")
        if not self.db.query_one("SELECT id FROM subjects WHERE id = ?", (subject_id,)):
            raise ProtocolError(ERR.INVALID_PARAM, "Học phần không tồn tại")

        quota = calc_quota(total_q)
        labels = {"de": "Dễ", "tb": "Trung bình", "kho": "Khó"}
        selected_ids: list[int] = []

        for diff in ("de", "tb", "kho"):
            need = quota[diff]
            pool = self.db.query_all(
                "SELECT id FROM question_bank WHERE subject_id = ? AND difficulty = ?",
                (subject_id, diff),
            )
            if len(pool) < need:
                raise ProtocolError(
                    ERR.INVALID_STATE,
                    f"Nhóm {labels[diff]} chỉ có {len(pool)} câu, cần {need} câu",
                )
            shuffled = fisher_yates_shuffle([r["id"] for r in pool])
            selected_ids.extend(shuffled[:need])

        selected_ids = fisher_yates_shuffle(selected_ids)
        base_pt = round(10.0 / total_q, 6)
        now = now_iso()

        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO exams (subject_id, title, total_questions, duration_minutes,
                                   easy_count, medium_count, hard_count, status, version_no,
                                   created_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'DRAFT', 1, ?, ?, ?)
                """,
                (subject_id, title, total_q, duration, quota["de"], quota["tb"], quota["kho"], actor.user_id, now, now),
            )
            exam_id = cur.lastrowid
            running_sum = 0.0
            for pos, qid in enumerate(selected_ids, start=1):
                pts = round(10.0 - running_sum, 6) if pos == total_q else base_pt
                running_sum += pts
                conn.execute(
                    "INSERT INTO exam_questions (exam_id, question_id, position, points) VALUES (?, ?, ?, ?)",
                    (exam_id, qid, pos, pts),
                )
            snapshot = json.dumps(
                {"title": title, "duration_minutes": duration, "quota": quota, "question_ids": selected_ids},
                ensure_ascii=False,
            )
            conn.execute(
                "INSERT INTO exam_versions (exam_id, version_no, snapshot_json, changed_by, change_note, created_at) VALUES (?, 1, ?, ?, ?, ?)",
                (exam_id, snapshot, actor.user_id, "Tạo đề mới", now),
            )

        self.user_service.write_audit(
            actor.user_id, actor.username, ip_addr, "EXAM_CREATE", "exam", str(exam_id),
            f"{title} ({total_q} câu: {quota['de']}/{quota['tb']}/{quota['kho']})",
        )
        return {
            "id": exam_id,
            "title": title,
            "total_questions": total_q,
            "quota": quota,
            "status": "DRAFT",
            "version_no": 1,
        }

    def update_exam(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        eid = int(data.get("exam_id", 0))
        exam = self.db.query_one("SELECT * FROM exams WHERE id = ?", (eid,))
        if not exam:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề thi")
        if exam["status"] not in ("DRAFT", "REVISION_REQUIRED"):
            raise ProtocolError(ERR.EXAM_LOCKED, f"Đề đang ở trạng thái '{exam['status']}', không thể chỉnh sửa")

        title = str(data.get("title", exam["title"])).strip()
        duration = int(data.get("duration_minutes", exam["duration_minutes"]))
        change_note = str(data.get("change_note", "Cập nhật thông tin đề")).strip()
        if not title or duration <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Tiêu đề hoặc thời lượng không hợp lệ")

        new_ver = exam["version_no"] + 1
        now = now_iso()
        q_rows = self.db.query_all(
            "SELECT question_id FROM exam_questions WHERE exam_id = ? ORDER BY position",
            (eid,),
        )
        snapshot = json.dumps(
            {"title": title, "duration_minutes": duration, "question_ids": [r["question_id"] for r in q_rows]},
            ensure_ascii=False,
        )
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE exams SET title=?, duration_minutes=?, version_no=?, updated_at=? WHERE id=?",
                (title, duration, new_ver, now, eid),
            )
            conn.execute(
                "INSERT INTO exam_versions (exam_id, version_no, snapshot_json, changed_by, change_note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (eid, new_ver, snapshot, actor.user_id, change_note, now),
            )

        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "EXAM_UPDATE", "exam", str(eid), f"v{new_ver}: {change_note}")
        return {"exam_id": eid, "version_no": new_ver, "title": title, "duration_minutes": duration}

    def submit_review(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        eid = int(data.get("exam_id", 0))
        exam = self.db.query_one("SELECT * FROM exams WHERE id = ?", (eid,))
        if not exam:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề thi")
        if exam["status"] not in ("DRAFT", "REVISION_REQUIRED"):
            raise ProtocolError(ERR.INVALID_STATE, f"Không thể gửi duyệt từ trạng thái '{exam['status']}'")
        self.db.execute("UPDATE exams SET status='PENDING_REVIEW', updated_at=? WHERE id=?", (now_iso(), eid))
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "EXAM_SUBMIT_REVIEW", "exam", str(eid), "")
        return {"exam_id": eid, "status": "PENDING_REVIEW"}

    def approve_exam(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_TRUONG_KHOA:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Trưởng Khoa mới được phê duyệt đề")
        eid = int(data.get("exam_id", 0))
        exam = self.db.query_one("SELECT * FROM exams WHERE id = ?", (eid,))
        if not exam:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề thi")
        if exam["status"] != "PENDING_REVIEW":
            raise ProtocolError(ERR.INVALID_STATE, "Chỉ phê duyệt đề đang chờ phản biện")
        note = str(data.get("note", "Đã duyệt")).strip()
        self.db.execute(
            "UPDATE exams SET status='APPROVED', approved_by=?, review_note=?, updated_at=? WHERE id=?",
            (actor.user_id, note, now_iso(), eid),
        )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "EXAM_APPROVE", "exam", str(eid), note)
        return {"exam_id": eid, "status": "APPROVED"}

    def reject_exam(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        if actor.role != ROLE_TRUONG_KHOA:
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Trưởng Khoa mới được từ chối đề")
        eid = int(data.get("exam_id", 0))
        note = str(data.get("note", "")).strip()
        if not note:
            raise ProtocolError(ERR.INVALID_PARAM, "Vui lòng nhập lý do yêu cầu sửa đề")
        exam = self.db.query_one("SELECT * FROM exams WHERE id = ?", (eid,))
        if not exam:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy đề thi")
        if exam["status"] != "PENDING_REVIEW":
            raise ProtocolError(ERR.INVALID_STATE, "Chỉ từ chối đề đang chờ phản biện")
        self.db.execute(
            "UPDATE exams SET status='REVISION_REQUIRED', review_note=?, updated_at=? WHERE id=?",
            (note, now_iso(), eid),
        )
        self.user_service.write_audit(actor.user_id, actor.username, ip_addr, "EXAM_REJECT", "exam", str(eid), note)
        return {"exam_id": eid, "status": "REVISION_REQUIRED"}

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
