"""Tầng truy cập dữ liệu SQLite (DAL) với WAL, mỗi thread một kết nối, transaction an toàn."""

from __future__ import annotations

import logging
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from common.constants import ALL_ROLES, BACKUPS_DIR, DB_PATH, MAX_BACKUP_KEEP, ROLE_TRUONG_KHOA

logger = logging.getLogger("dau.server.db")

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
CURRENT_SCHEMA_VERSION = 16


def _letter(order: int) -> str:
    return "ABCD"[order - 1] if 1 <= order <= 4 else str(order)


def _backfill_paper_question_snapshots(conn: sqlite3.Connection) -> None:
    """Ghi bản chụp nội dung/phương án cho đề cũ trước khi bật đọc snapshot."""
    rows = conn.execute(
        """SELECT paper_id, question_id, options_snapshot, question_content
           FROM exam_paper_questions"""
    ).fetchall()
    for row in rows:
        if row["options_snapshot"] not in (None, "", "[]") and row["question_content"]:
            continue
        question = conn.execute(
            "SELECT content, topic, difficulty FROM question_bank WHERE id=?",
            (row["question_id"],),
        ).fetchone()
        options = conn.execute(
            """SELECT id, option_order, content, is_correct FROM question_options
               WHERE question_id=? ORDER BY option_order""",
            (row["question_id"],),
        ).fetchall()
        snapshot = [
            {
                "id": option["id"],
                "order": _letter(option["option_order"]),
                "content": option["content"],
                "is_correct": int(option["is_correct"]),
            }
            for option in options
        ]
        correct = next((option["option_order"] for option in options if option["is_correct"]), 1)
        conn.execute(
            """UPDATE exam_paper_questions
               SET question_content=?, question_topic=?, difficulty=?,
                   options_snapshot=?, correct_order=?
               WHERE paper_id=? AND question_id=?""",
            (
                question["content"] if question else "",
                question["topic"] if question else "",
                question["difficulty"] if question else "tb",
                json.dumps(snapshot, ensure_ascii=False),
                int(correct),
                row["paper_id"],
                row["question_id"],
            ),
        )


def _backfill_code_question_snapshots(conn: sqlite3.Connection) -> None:
    """Ghi bản chụp nội dung/phương án cho mã đề cũ."""
    rows = conn.execute(
        """SELECT id, question_id, option_order_json, options_snapshot, question_content
           FROM exam_code_questions"""
    ).fetchall()
    for row in rows:
        if row["options_snapshot"] not in (None, "", "[]") and row["question_content"]:
            continue
        question = conn.execute(
            "SELECT content, topic FROM question_bank WHERE id=?",
            (row["question_id"],),
        ).fetchone()
        option_rows = conn.execute(
            "SELECT id, content FROM question_options WHERE question_id=?",
            (row["question_id"],),
        ).fetchall()
        contents = {int(option["id"]): option["content"] for option in option_rows}
        try:
            option_ids = json.loads(row["option_order_json"])
        except (TypeError, json.JSONDecodeError):
            option_ids = []
        snapshot = []
        for option_id in option_ids:
            try:
                oid = int(option_id)
            except (TypeError, ValueError):
                continue
            if oid in contents:
                snapshot.append({"option_id": oid, "content": contents[oid]})
        conn.execute(
            """UPDATE exam_code_questions
               SET question_content=?, question_topic=?, options_snapshot=?
               WHERE id=?""",
            (
                question["content"] if question else "",
                question["topic"] if question else "",
                json.dumps(snapshot, ensure_ascii=False),
                row["id"],
            ),
        )


class DatabaseManager:
    """Quản lý kết nối SQLite theo từng thread, bật WAL và cung cấp context manager transaction."""

    def __init__(self, db_path: Path | str = DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._all_conns_lock = threading.Lock()
        self._all_conns: list[sqlite3.Connection] = []
        self._init_lock = threading.Lock()
        self._write_lock = threading.RLock()
        self._initialized = False

    def _open_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=30.0,
            isolation_level=None,  # quản lý transaction tường minh
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = FULL;")
        # Avoid forcing a WAL checkpoint on a SAVE_ANSWER request every 1,000
        # pages. FULL sync still makes each acknowledged commit durable; the
        # larger checkpoint interval moves checkpoint work off the hot path.
        conn.execute("PRAGMA wal_autocheckpoint = 10000;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        with self._all_conns_lock:
            self._all_conns.append(conn)
        return conn

    def get_connection(self) -> sqlite3.Connection:
        """Lấy kết nối SQLite riêng của thread hiện tại."""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._open_connection()
            self._local.conn = conn
        return conn

    def init_schema(self) -> None:
        """Khởi tạo hoặc di trú schema dựa trên PRAGMA user_version."""
        with self._init_lock:
            conn = self.get_connection()
            ver = conn.execute("PRAGMA user_version;").fetchone()[0]
            if ver < CURRENT_SCHEMA_VERSION:
                sql = SCHEMA_PATH.read_text(encoding="utf-8")
                conn.executescript(sql)
                self._apply_migrations(conn, ver)
                conn.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION};")
                logger.info("Đã khởi tạo/nâng cấp CSDL lên user_version=%d", CURRENT_SCHEMA_VERSION)
            elif not self._initialized:
                # Đảm bảo bảng tồn tại nếu DB mới tạo
                sql = SCHEMA_PATH.read_text(encoding="utf-8")
                conn.executescript(sql)
            self._initialized = True

    @staticmethod
    def _apply_migrations(conn: sqlite3.Connection, from_version: int) -> None:
        """Hook di trú phiên bản schema không làm mất dữ liệu (Task 4.7)."""
        if from_version == 0:
            # Phiên bản 1 được tạo trực tiếp bởi schema.sql
            return
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='question_bank'"
        ).fetchone()[0]:
            question_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(question_bank)").fetchall()
            }
            for column, ddl in (
                ("is_active", "ALTER TABLE question_bank ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))"),
                ("explanation", "ALTER TABLE question_bank ADD COLUMN explanation TEXT NOT NULL DEFAULT ''"),
            ):
                if column not in question_columns:
                    conn.execute(ddl)
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='question_classification_suggestions'"
        ).fetchone()[0]:
            suggestion_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(question_classification_suggestions)").fetchall()
            }
            for column, ddl in (
                ("analysis_json", "ALTER TABLE question_classification_suggestions ADD COLUMN analysis_json TEXT NOT NULL DEFAULT '{}'"),
                ("provider", "ALTER TABLE question_classification_suggestions ADD COLUMN provider TEXT NOT NULL DEFAULT ''"),
            ):
                if column not in suggestion_columns:
                    conn.execute(ddl)
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='question_classification_review_events'"
        ).fetchone()[0]:
            review_columns = {row[1] for row in conn.execute("PRAGMA table_info(question_classification_review_events)").fetchall()}
            if "review_note" not in review_columns:
                conn.execute("ALTER TABLE question_classification_review_events ADD COLUMN review_note TEXT NOT NULL DEFAULT ''")
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='exam_papers'"
        ).fetchone()[0]:
            paper_columns = {row[1] for row in conn.execute("PRAGMA table_info(exam_papers)").fetchall()}
            for column, ddl in (
                ("approved_by", "ALTER TABLE exam_papers ADD COLUMN approved_by INTEGER REFERENCES users(id)"),
                ("approved_at", "ALTER TABLE exam_papers ADD COLUMN approved_at TEXT"),
                ("return_reason", "ALTER TABLE exam_papers ADD COLUMN return_reason TEXT DEFAULT ''"),
                ("generation_batch_id", "ALTER TABLE exam_papers ADD COLUMN generation_batch_id INTEGER REFERENCES exam_generation_batches(id)"),
            ):
                if column not in paper_columns:
                    conn.execute(ddl)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_exam_papers_generation_batch ON exam_papers(generation_batch_id)"
            )
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone()[0]:
            user_columns = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
            if "must_change_password" not in user_columns:
                conn.execute(
                    "ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0 "
                    "CHECK (must_change_password IN (0, 1))"
                )
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='exam_paper_questions'"
        ).fetchone()[0]:
            conn.execute(
                """CREATE UNIQUE INDEX IF NOT EXISTS idx_exam_paper_question_position
                   ON exam_paper_questions(paper_id, position)"""
            )
            paper_question_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(exam_paper_questions)").fetchall()
            }
            for column, ddl in (
                ("question_content", "ALTER TABLE exam_paper_questions ADD COLUMN question_content TEXT NOT NULL DEFAULT ''"),
                ("question_topic", "ALTER TABLE exam_paper_questions ADD COLUMN question_topic TEXT NOT NULL DEFAULT ''"),
                ("difficulty", "ALTER TABLE exam_paper_questions ADD COLUMN difficulty TEXT NOT NULL DEFAULT 'tb'"),
                ("options_snapshot", "ALTER TABLE exam_paper_questions ADD COLUMN options_snapshot TEXT NOT NULL DEFAULT '[]'"),
                ("correct_order", "ALTER TABLE exam_paper_questions ADD COLUMN correct_order INTEGER NOT NULL DEFAULT 1"),
            ):
                if column not in paper_question_columns:
                    conn.execute(ddl)
            _backfill_paper_question_snapshots(conn)
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='exam_code_questions'"
        ).fetchone()[0]:
            code_question_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(exam_code_questions)").fetchall()
            }
            for column, ddl in (
                ("question_content", "ALTER TABLE exam_code_questions ADD COLUMN question_content TEXT NOT NULL DEFAULT ''"),
                ("question_topic", "ALTER TABLE exam_code_questions ADD COLUMN question_topic TEXT NOT NULL DEFAULT ''"),
                ("options_snapshot", "ALTER TABLE exam_code_questions ADD COLUMN options_snapshot TEXT NOT NULL DEFAULT '[]'"),
            ):
                if column not in code_question_columns:
                    conn.execute(ddl)
            _backfill_code_question_snapshots(conn)
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='exam_sessions'"
        ).fetchone()[0]:
            session_columns = {row[1] for row in conn.execute("PRAGMA table_info(exam_sessions)").fetchall()}
            if "opened_at" not in session_columns:
                conn.execute("ALTER TABLE exam_sessions ADD COLUMN opened_at TEXT")
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='exam_plans'"
        ).fetchone()[0]:
            plan_columns = {row[1] for row in conn.execute("PRAGMA table_info(exam_plans)").fetchall()}
            if "request_id" not in plan_columns:
                conn.execute("ALTER TABLE exam_plans ADD COLUMN request_id INTEGER REFERENCES exam_requests(id)")
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='subjects'"
        ).fetchone()[0]:
            subj_columns = {row[1] for row in conn.execute("PRAGMA table_info(subjects)").fetchall()}
            for column, ddl in (
                ("lecturer_id", "ALTER TABLE subjects ADD COLUMN lecturer_id INTEGER REFERENCES users(id)"),
                ("department", "ALTER TABLE subjects ADD COLUMN department TEXT DEFAULT ''"),
                ("faculty", "ALTER TABLE subjects ADD COLUMN faculty TEXT DEFAULT ''"),
            ):
                if column not in subj_columns:
                    conn.execute(ddl)
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='exam_requests'"
        ).fetchone()[0]:
            request_columns = {row[1] for row in conn.execute("PRAGMA table_info(exam_requests)").fetchall()}
            request_migrations = (
                ("semester", "ALTER TABLE exam_requests ADD COLUMN semester TEXT DEFAULT ''"),
                ("academic_year", "ALTER TABLE exam_requests ADD COLUMN academic_year TEXT DEFAULT ''"),
                ("expected_student_count", "ALTER TABLE exam_requests ADD COLUMN expected_student_count INTEGER NOT NULL DEFAULT 0"),
                ("expected_question_count", "ALTER TABLE exam_requests ADD COLUMN expected_question_count INTEGER NOT NULL DEFAULT 30"),
                ("expected_paper_count", "ALTER TABLE exam_requests ADD COLUMN expected_paper_count INTEGER NOT NULL DEFAULT 5"),
                ("duration_minutes", "ALTER TABLE exam_requests ADD COLUMN duration_minutes INTEGER NOT NULL DEFAULT 45"),
                ("exam_type", "ALTER TABLE exam_requests ADD COLUMN exam_type TEXT DEFAULT 'TRAC_NGHIEM'"),
                ("suggested_exam_date", "ALTER TABLE exam_requests ADD COLUMN suggested_exam_date TEXT DEFAULT ''"),
                ("suggested_start_time", "ALTER TABLE exam_requests ADD COLUMN suggested_start_time TEXT DEFAULT ''"),
                ("room_name", "ALTER TABLE exam_requests ADD COLUMN room_name TEXT DEFAULT ''"),
                ("class_name", "ALTER TABLE exam_requests ADD COLUMN class_name TEXT DEFAULT ''"),
                ("faculty", "ALTER TABLE exam_requests ADD COLUMN faculty TEXT DEFAULT ''"),
                ("lecturer_name", "ALTER TABLE exam_requests ADD COLUMN lecturer_name TEXT DEFAULT ''"),
                ("exam_term", "ALTER TABLE exam_requests ADD COLUMN exam_term TEXT DEFAULT ''"),
                ("notes", "ALTER TABLE exam_requests ADD COLUMN notes TEXT DEFAULT ''"),
            )
            for column, ddl in request_migrations:
                if column not in request_columns:
                    conn.execute(ddl)
            if "handover_state" not in request_columns:
                conn.execute(
                    "ALTER TABLE exam_requests ADD COLUMN handover_state TEXT NOT NULL DEFAULT 'NOT_SENT'"
                )
                conn.execute(
                    """UPDATE exam_requests
                       SET handover_state=CASE WHEN NOT EXISTS (
                           SELECT 1 FROM exam_request_papers rp
                           JOIN exam_papers p ON p.id=rp.paper_id
                           LEFT JOIN exam_plans ep ON ep.exam_id=rp.exam_id
                           WHERE p.request_id=exam_requests.id AND ep.id IS NULL
                       ) THEN 'SCHEDULED' ELSE 'PENDING' END
                       WHERE status='DA_XEP_LICH' AND EXISTS (
                           SELECT 1 FROM exam_request_papers rp
                           JOIN handover_logs h ON h.exam_id=rp.exam_id
                           JOIN exam_papers p ON p.id=rp.paper_id
                           WHERE p.request_id=exam_requests.id
                       )"""
                )
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='handover_logs'"
        ).fetchone()[0]:
            handover_columns = {row[1] for row in conn.execute("PRAGMA table_info(handover_logs)").fetchall()}
            if "received_at" not in handover_columns:
                conn.execute("ALTER TABLE handover_logs ADD COLUMN received_at TEXT")
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='results'"
        ).fetchone()[0]:
            result_columns = {row[1] for row in conn.execute("PRAGMA table_info(results)").fetchall()}
            for column, ddl in (
                ("approval_status", "ALTER TABLE results ADD COLUMN approval_status TEXT NOT NULL DEFAULT 'PENDING'"),
                ("approved_by", "ALTER TABLE results ADD COLUMN approved_by INTEGER REFERENCES users(id)"),
                ("approved_at", "ALTER TABLE results ADD COLUMN approved_at TEXT"),
            ):
                if column not in result_columns:
                    conn.execute(ddl)

        # Older databases predate the faculty-head role and can retain the
        # obsolete department-head flag. Never infer a new head account here.
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='roles'"
        ).fetchone()[0]:
            for role in ALL_ROLES:
                name = "Trưởng Khoa" if role == ROLE_TRUONG_KHOA else role
                conn.execute(
                    "INSERT OR IGNORE INTO roles (code, name, description) VALUES (?, ?, ?)",
                    (role, name, name),
                )

        conn.executescript("""
            CREATE TRIGGER IF NOT EXISTS trg_locked_question_content_update
            BEFORE UPDATE OF subject_id, topic, difficulty, content, normalized_content, is_active, explanation
            ON question_bank
            WHEN EXISTS (SELECT 1 FROM exam_code_questions WHERE question_id=OLD.id)
              OR EXISTS (SELECT 1 FROM exam_questions WHERE question_id=OLD.id)
              OR EXISTS (SELECT 1 FROM exam_generation_batch_questions WHERE question_id=OLD.id)
              OR EXISTS (SELECT 1 FROM exam_paper_questions WHERE question_id=OLD.id)
            BEGIN SELECT RAISE(ABORT, 'question is locked by an exam'); END;
            CREATE TRIGGER IF NOT EXISTS trg_locked_question_delete
            BEFORE DELETE ON question_bank
            WHEN EXISTS (SELECT 1 FROM exam_code_questions WHERE question_id=OLD.id)
              OR EXISTS (SELECT 1 FROM exam_questions WHERE question_id=OLD.id)
              OR EXISTS (SELECT 1 FROM exam_generation_batch_questions WHERE question_id=OLD.id)
              OR EXISTS (SELECT 1 FROM exam_paper_questions WHERE question_id=OLD.id)
            BEGIN SELECT RAISE(ABORT, 'question is locked by an exam'); END;
            CREATE TRIGGER IF NOT EXISTS trg_locked_option_update
            BEFORE UPDATE ON question_options
            WHEN EXISTS (SELECT 1 FROM exam_code_questions WHERE question_id=OLD.question_id)
              OR EXISTS (SELECT 1 FROM exam_questions WHERE question_id=OLD.question_id)
              OR EXISTS (SELECT 1 FROM exam_generation_batch_questions WHERE question_id=OLD.question_id)
              OR EXISTS (SELECT 1 FROM exam_paper_questions WHERE question_id=OLD.question_id)
            BEGIN SELECT RAISE(ABORT, 'question options are locked by an exam'); END;
            CREATE TRIGGER IF NOT EXISTS trg_locked_option_delete
            BEFORE DELETE ON question_options
            WHEN EXISTS (SELECT 1 FROM exam_code_questions WHERE question_id=OLD.question_id)
              OR EXISTS (SELECT 1 FROM exam_questions WHERE question_id=OLD.question_id)
              OR EXISTS (SELECT 1 FROM exam_generation_batch_questions WHERE question_id=OLD.question_id)
              OR EXISTS (SELECT 1 FROM exam_paper_questions WHERE question_id=OLD.question_id)
            BEGIN SELECT RAISE(ABORT, 'question options are locked by an exam'); END;
        """)
        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone()[0]:
            conn.execute("UPDATE users SET is_head_of_dept=0 WHERE is_head_of_dept != 0")

        if conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='exam_papers'"
        ).fetchone()[0]:
            paper_columns = {row[1] for row in conn.execute("PRAGMA table_info(exam_papers)").fetchall()}
            if "version_no" not in paper_columns:
                conn.execute("PRAGMA foreign_keys=OFF")
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute(
                        """CREATE TABLE exam_papers_new (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            request_id INTEGER NOT NULL REFERENCES exam_requests(id) ON DELETE CASCADE,
                            paper_no INTEGER NOT NULL,
                            version_no INTEGER NOT NULL DEFAULT 1,
                            seed INTEGER NOT NULL,
                            title TEXT NOT NULL,
                            status TEXT NOT NULL DEFAULT 'DA_TAO',
                            approved_by INTEGER REFERENCES users(id),
                            approved_at TEXT,
                            return_reason TEXT DEFAULT '',
                            created_at TEXT NOT NULL,
                            UNIQUE(request_id, version_no, paper_no)
                        )"""
                    )
                    conn.execute(
                        """INSERT INTO exam_papers_new
                           (id, request_id, paper_no, version_no, seed, title, status,
                            approved_by, approved_at, return_reason, created_at)
                           SELECT id, request_id, paper_no, 1, seed, title, status,
                                  approved_by, approved_at, return_reason, created_at
                           FROM exam_papers"""
                    )
                    conn.execute("DROP TABLE exam_papers")
                    conn.execute("ALTER TABLE exam_papers_new RENAME TO exam_papers")
                    conn.execute("COMMIT")
                except Exception:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise
                finally:
                    conn.execute("PRAGMA foreign_keys=ON")

        mapping_exists = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='exam_request_papers'"
        ).fetchone()[0]
        unique_exam_id = False
        if from_version > 0 and mapping_exists:
            for index in conn.execute("PRAGMA index_list(exam_request_papers)").fetchall():
                columns = [
                    row[2]
                    for row in conn.execute(f"PRAGMA index_info('{index[1]}')").fetchall()
                ]
                if index[2] and columns == ["exam_id"]:
                    unique_exam_id = True
                    break
        if unique_exam_id:
            conn.execute("PRAGMA foreign_keys=OFF")
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """CREATE TABLE exam_request_papers_new (
                        paper_id INTEGER PRIMARY KEY REFERENCES exam_papers(id) ON DELETE CASCADE,
                        exam_id INTEGER NOT NULL REFERENCES exams(id)
                    )"""
                )
                conn.execute(
                    """INSERT INTO exam_request_papers_new (paper_id, exam_id)
                       SELECT paper_id, exam_id FROM exam_request_papers"""
                )
                conn.execute("DROP TABLE exam_request_papers")
                conn.execute("ALTER TABLE exam_request_papers_new RENAME TO exam_request_papers")
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            finally:
                conn.execute("PRAGMA foreign_keys=ON")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Context manager giao dịch nguyên tử (tuần tự hóa ghi trong tiến trình bằng RLock, đọc song song nhờ WAL)."""
        with self._write_lock:
            conn = self.get_connection()
            in_tx = conn.in_transaction
            if not in_tx:
                conn.execute("BEGIN IMMEDIATE;")
            try:
                yield conn
                if not in_tx:
                    conn.execute("COMMIT;")
            except Exception:
                if not in_tx and conn.in_transaction:
                    conn.execute("ROLLBACK;")
                raise

    def query_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        """Thực thi SELECT trả về danh sách dict."""
        conn = self.get_connection()
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def query_one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        """Thực thi SELECT trả về 1 dict hoặc None."""
        conn = self.get_connection()
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row is not None else None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        """Thực thi INSERT/UPDATE/DELETE đơn lẻ, tự mở transaction nếu chưa ở trong transaction."""
        with self.transaction() as conn:
            cur = conn.execute(sql, params)
            return cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount

    def backup_to(self, backups_dir: Path = BACKUPS_DIR, keep: int = MAX_BACKUP_KEEP) -> Path:
        """Sao lưu nóng CSDL bằng sqlite3.Connection.backup() và giữ tối đa `keep` bản gần nhất."""
        backups_dir = Path(backups_dir)
        backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        dst_path = backups_dir / f"exam_backup_{stamp}.db"
        src = self.get_connection()
        dst = sqlite3.connect(str(dst_path))
        try:
            src.backup(dst)
        finally:
            dst.close()

        backups = sorted(backups_dir.glob("exam_backup_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old_file in backups[keep:]:
            try:
                old_file.unlink()
            except OSError:
                pass
        logger.info("Đã sao lưu CSDL vào %s", dst_path.name)
        return dst_path

    def close_thread_connection(self) -> None:
        """Đóng kết nối của thread hiện tại."""
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            with self._all_conns_lock:
                if conn in self._all_conns:
                    self._all_conns.remove(conn)
            try:
                conn.close()
            except sqlite3.Error:
                pass
            self._local.conn = None

    def close_all(self) -> None:
        """Đóng tất cả kết nối khi tắt Server."""
        with self._all_conns_lock:
            conns = list(self._all_conns)
            self._all_conns.clear()
        for c in conns:
            try:
                c.close()
            except sqlite3.Error:
                pass
        self._local.conn = None
