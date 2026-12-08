"""Tầng truy cập dữ liệu SQLite (DAL) với WAL, mỗi thread một kết nối, transaction an toàn."""

from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from common.constants import BACKUPS_DIR, DB_PATH, MAX_BACKUP_KEEP

logger = logging.getLogger("dau.server.db")

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
CURRENT_SCHEMA_VERSION = 5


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
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='exam_papers'"
        ).fetchone()[0]:
            paper_columns = {row[1] for row in conn.execute("PRAGMA table_info(exam_papers)").fetchall()}
            for column, ddl in (
                ("approved_by", "ALTER TABLE exam_papers ADD COLUMN approved_by INTEGER REFERENCES users(id)"),
                ("approved_at", "ALTER TABLE exam_papers ADD COLUMN approved_at TEXT"),
                ("return_reason", "ALTER TABLE exam_papers ADD COLUMN return_reason TEXT DEFAULT ''"),
            ):
                if column not in paper_columns:
                    conn.execute(ddl)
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
                ("notes", "ALTER TABLE exam_requests ADD COLUMN notes TEXT DEFAULT ''"),
            )
            for column, ddl in request_migrations:
                if column not in request_columns:
                    conn.execute(ddl)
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
