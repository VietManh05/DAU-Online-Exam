"""Dịch vụ quản lý tài khoản, xác thực, khóa chống dò mật khẩu và nhập danh sách sinh viên."""

from __future__ import annotations

import csv
import hashlib
import hmac
import logging
import secrets
import time
from pathlib import Path
from typing import Any

import openpyxl

from common.constants import (
    LOGIN_LOCKOUT_SEC,
    LOGIN_WINDOW_SEC,
    MAX_LOGIN_ATTEMPTS,
    PBKDF2_ITERATIONS,
    ROLE_ADMIN,
    ROLE_DAO_TAO,
    ROLE_GIANG_VIEN,
    ROLE_SINH_VIEN,
    ROLE_TRUONG_KHOA,
)
from common.protocol import ERR, ProtocolError
from common.utils import now_iso
from server.db_manager import DatabaseManager
from server.session_middleware import SessionInfo, SessionManager

logger = logging.getLogger("dau.server.user")


def hash_password(password: str) -> str:
    """Băm mật khẩu bằng PBKDF2-HMAC-SHA256 kèm salt ngẫu nhiên."""
    if not password or len(password) < 4:
        raise ProtocolError(ERR.INVALID_PARAM, "Mật khẩu phải có ít nhất 4 ký tự")
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERATIONS)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Kiểm tra mật khẩu với chuỗi salt$hash bằng hmac.compare_digest."""
    try:
        salt, hex_digest = stored_hash.split("$", 1)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERATIONS)
    return hmac.compare_digest(dk.hex(), hex_digest)


class UserService:
    """Xử lý xác thực (Phase 5) và quản trị người dùng SUB-01 (Phase 7)."""

    def __init__(self, db: DatabaseManager, sessions: SessionManager) -> None:
        self.db = db
        self.sessions = sessions

        # Gắn hook audit vào SessionManager
        self.sessions.set_audit_hook(self.write_audit)

    def write_audit(
        self,
        user_id: int | None,
        username: str,
        ip_addr: str,
        action: str,
        target_type: str = "",
        target_id: str = "",
        detail: str = "",
    ) -> None:
        """Ghi bản ghi vào bảng audit_logs."""
        self.db.execute(
            """
            INSERT INTO audit_logs (user_id, username, ip_addr, action, target_type, target_id, detail, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, username, ip_addr, action, target_type, str(target_id), detail, now_iso()),
        )

    def create_notification(
        self,
        user_id: int,
        action: str,
        title: str,
        message: str = "",
        entity_type: str = "",
        entity_id: str = "",
    ) -> int:
        return self.db.execute(
            """INSERT INTO notifications
               (user_id, action, title, message, entity_type, entity_id, is_read, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 0, ?)""",
            (user_id, action, title, message, entity_type, entity_id, now_iso()),
        )

    def notify_role(
        self,
        role_code: str,
        action: str,
        title: str,
        message: str = "",
        entity_type: str = "",
        entity_id: str = "",
    ) -> int:
        """Send an in-app notification to active users with the given role."""
        recipients = self.db.query_all(
            """SELECT u.id FROM users u JOIN roles r ON r.id=u.role_id
               WHERE r.code=? AND u.is_active=1""",
            (role_code,),
        )
        for recipient in recipients:
            self.create_notification(
                recipient["id"], action, title, message, entity_type, entity_id
            )
        return len(recipients)

    def notify_users(
        self,
        user_ids: list[int] | tuple[int, ...] | set[int],
        action: str,
        title: str,
        message: str = "",
        entity_type: str = "",
        entity_id: str = "",
    ) -> int:
        """Send an in-app notification to a deduplicated list of users."""
        recipients = list(dict.fromkeys(int(user_id) for user_id in user_ids if user_id))
        for user_id in recipients:
            self.create_notification(
                user_id, action, title, message, entity_type, entity_id
            )
        return len(recipients)

    def list_notifications(self, actor: SessionInfo) -> dict[str, Any]:
        rows = self.db.query_all(
            """SELECT id, action, title, message, entity_type, entity_id, is_read, created_at, read_at
               FROM notifications WHERE user_id=? ORDER BY created_at DESC, id DESC LIMIT 200""",
            (actor.user_id,),
        )
        return {"items": rows}

    def mark_notification_read(self, actor: SessionInfo, data: dict[str, Any]) -> dict[str, Any]:
        notification_id = int(data.get("notification_id", 0))
        row = self.db.query_one(
            "SELECT id FROM notifications WHERE id=? AND user_id=?",
            (notification_id, actor.user_id),
        )
        if not row:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy thông báo")
        self.db.execute(
            "UPDATE notifications SET is_read=1, read_at=? WHERE id=?",
            (now_iso(), notification_id),
        )
        return {"notification_id": notification_id, "is_read": True}

    def _check_lockout(self, username: str) -> None:
        now = time.time()
        username_norm = username.lower()
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM login_failures WHERE failed_at < ?", (now - LOGIN_WINDOW_SEC,))
            conn.execute("DELETE FROM login_lockouts WHERE scope='ip'")
            row = conn.execute(
                "SELECT locked_until FROM login_lockouts WHERE scope='user' AND scope_key=?",
                (username_norm,),
            ).fetchone()
            if row:
                until = float(row["locked_until"])
                if now >= until:
                    conn.execute(
                        "DELETE FROM login_lockouts WHERE scope='user' AND scope_key=?",
                        (username_norm,),
                    )
                    conn.execute("DELETE FROM login_failures WHERE username_norm=?", (username_norm,))
                else:
                    remain = int(until - now) + 1
                    raise ProtocolError(
                        ERR.ACCOUNT_LOCKED,
                        f"Tài khoản tạm khóa do nhập sai nhiều lần. Thử lại sau {remain} giây",
                    )

    def _record_failure(self, username: str, ip_addr: str) -> None:
        now = time.time()
        username_norm = username.lower()
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM login_failures WHERE failed_at < ?", (now - LOGIN_WINDOW_SEC,))
            conn.execute(
                "INSERT INTO login_failures (username_norm, ip_addr, failed_at) VALUES (?, ?, ?)",
                (username_norm, ip_addr, now),
            )
            user_failures = conn.execute(
                "SELECT COUNT(*) FROM login_failures WHERE username_norm=?",
                (username_norm,),
            ).fetchone()[0]
            if user_failures >= MAX_LOGIN_ATTEMPTS:
                conn.execute(
                    """INSERT INTO login_lockouts (scope, scope_key, locked_until) VALUES ('user', ?, ?)
                       ON CONFLICT(scope, scope_key) DO UPDATE SET locked_until=excluded.locked_until""",
                    (username_norm, now + LOGIN_LOCKOUT_SEC),
                )
                conn.execute("DELETE FROM login_failures WHERE username_norm=?", (username_norm,))
                logger.warning(
                    "Khóa tạm đăng nhập username=%s ip=%s trong %ds",
                    username, ip_addr, LOGIN_LOCKOUT_SEC,
                )

    def _clear_failures(self, username: str, ip_addr: str) -> None:
        username_norm = username.lower()
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM login_failures WHERE username_norm=?", (username_norm,))
            conn.execute(
                "DELETE FROM login_lockouts WHERE scope='user' AND scope_key=?",
                (username_norm,),
            )

    def login(self, data: dict[str, Any], conn_id: str, ip_addr: str) -> tuple[dict[str, Any], str | None]:
        """Xác thực tài khoản và tạo phiên mới. Trả về (response_data, kicked_conn_id)."""
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))
        if not username or not password:
            raise ProtocolError(ERR.INVALID_PARAM, "Vui lòng nhập tên đăng nhập và mật khẩu")

        self._check_lockout(username)

        user = self.db.query_one(
            """
            SELECT u.*, r.code AS role_code, r.name AS role_name
            FROM users u
            JOIN roles r ON r.id = u.role_id
            LEFT JOIN students st ON st.user_id = u.id
            WHERE u.username = ? OR LOWER(st.student_code) = LOWER(?)
            """,
            (username, username),
        )
        if not user:
            # Chạy băm giả để không tiết lộ tên tài khoản qua độ trễ.
            verify_password(password, "0" * 32 + "$" + "0" * 64)
            self._record_failure(username, ip_addr)
            self.write_audit(
                None,
                username,
                ip_addr,
                "LOGIN_FAILED",
                "user",
                username,
                "Sai tên đăng nhập hoặc mật khẩu",
            )
            raise ProtocolError(ERR.INVALID_CREDENTIALS, "Sai tên đăng nhập hoặc mật khẩu")
        if not verify_password(password, user["password_hash"]):
            self._record_failure(username, ip_addr)
            self.write_audit(
                user["id"] if user else None,
                username,
                ip_addr,
                "LOGIN_FAILED",
                "user",
                username,
                "Sai tên đăng nhập hoặc mật khẩu",
            )
            raise ProtocolError(ERR.INVALID_CREDENTIALS, "Sai tên đăng nhập hoặc mật khẩu")

        if not user["is_active"]:
            raise ProtocolError(ERR.FORBIDDEN, "Tài khoản đã bị khóa")

        self._clear_failures(username, ip_addr)
        must_change = bool(user.get("must_change_password", 0)) or verify_password(
            "123456", user["password_hash"]
        )
        if must_change and not user.get("must_change_password", 0):
            self.db.execute(
                "UPDATE users SET must_change_password=1 WHERE id=?",
                (user["id"],),
            )
        user = dict(user)
        user["must_change_password"] = 1 if must_change else 0
        sess, kicked_conn_id = self.sessions.create_session(user, conn_id, ip_addr)
        self.write_audit(sess.user_id, sess.username, ip_addr, "LOGIN_SUCCESS", "user", str(sess.user_id), "Đăng nhập thành công")

        profile = self._get_profile(sess.user_id, sess.role)
        return (
            {
                "token": sess.token,
                "user": {
                    "id": sess.user_id,
                    "username": sess.username,
                    "full_name": sess.full_name,
                    "email": user["email"],
                    "role": sess.role,
                    "role_name": user["role_name"],
                    "is_head_of_dept": sess.is_head_of_dept,
                    **profile,
                },
                "server_time": now_iso(),
                "must_change_password": bool(sess.must_change_password),
            },
            kicked_conn_id,
        )

    def resume_session(self, data: dict[str, Any], conn_id: str, ip_addr: str) -> dict[str, Any]:
        """Khôi phục phiên làm việc sau khi tự kết nối lại."""
        token = str(data.get("token", ""))
        sess = self.sessions.resume_session(token, conn_id, ip_addr)
        user = self.db.query_one(
            """
            SELECT u.*, r.code AS role_code, r.name AS role_name
            FROM users u JOIN roles r ON r.id = u.role_id
            WHERE u.id = ?
            """,
            (sess.user_id,),
        )
        if not user or not user["is_active"]:
            self.sessions.invalidate_token(token)
            raise ProtocolError(ERR.FORBIDDEN, "Tài khoản không còn hoạt động")
        sess.must_change_password = bool(user.get("must_change_password", 0))
        profile = self._get_profile(sess.user_id, sess.role)
        return {
            "token": sess.token,
            "user": {
                "id": sess.user_id,
                "username": sess.username,
                "full_name": sess.full_name,
                "email": user["email"],
                "role": sess.role,
                "role_name": user["role_name"],
                "is_head_of_dept": sess.is_head_of_dept,
                **profile,
            },
            "server_time": now_iso(),
            "must_change_password": bool(sess.must_change_password),
        }

    def logout(self, token: str | None, ip_addr: str) -> dict[str, Any]:
        sess = self.sessions.invalidate_token(token)
        if sess:
            self.write_audit(sess.user_id, sess.username, ip_addr, "LOGOUT", "user", str(sess.user_id), "Đăng xuất")
        return {"logged_out": True}

    def change_password(self, sess: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        old_pw = str(data.get("old_password", ""))
        new_pw = str(data.get("new_password", ""))
        if not old_pw or not new_pw:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu mật khẩu cũ hoặc mật khẩu mới")
        if len(new_pw) < 8:
            raise ProtocolError(ERR.INVALID_PARAM, "Mật khẩu mới phải có ít nhất 8 ký tự")
        if new_pw == "123456":
            raise ProtocolError(ERR.INVALID_PARAM, "Không được dùng mật khẩu mặc định")
        user = self.db.query_one("SELECT id, password_hash FROM users WHERE id = ?", (sess.user_id,))
        if not user or not verify_password(old_pw, user["password_hash"]):
            raise ProtocolError(ERR.INVALID_CREDENTIALS, "Mật khẩu cũ không đúng")
        new_hash = hash_password(new_pw)
        self.db.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 0, updated_at = ? WHERE id = ?",
            (new_hash, now_iso(), sess.user_id),
        )
        self.sessions.set_must_change_password(sess.user_id, False)
        sess.must_change_password = False
        self.write_audit(sess.user_id, sess.username, ip_addr, "CHANGE_PASSWORD", "user", str(sess.user_id), "Đổi mật khẩu")
        return {"changed": True}

    def _get_profile(self, user_id: int, role_code: str) -> dict[str, Any]:
        if role_code == ROLE_SINH_VIEN:
            row = self.db.query_one("SELECT student_code, class_name, faculty FROM students WHERE user_id = ?", (user_id,))
            return row or {}
        if role_code == ROLE_GIANG_VIEN:
            row = self.db.query_one("SELECT lecturer_code, department, faculty FROM lecturers WHERE user_id = ?", (user_id,))
            return row or {}
        if role_code == ROLE_TRUONG_KHOA:
            row = self.db.query_one(
                "SELECT group_concat(faculty, ', ') AS faculty_scope FROM head_faculty_scopes WHERE user_id=?",
                (user_id,),
            )
            return {"faculty_scope": row["faculty_scope"] or ""} if row else {"faculty_scope": ""}
        return {}

    def list_users(self, data: dict[str, Any]) -> dict[str, Any]:
        """Danh sách tài khoản có lọc theo vai trò, từ khóa và phân trang."""
        role_filter = str(data.get("role", "")).strip()
        keyword = str(data.get("keyword", "")).strip()
        page = max(1, int(data.get("page", 1)))
        page_size = min(200, max(1, int(data.get("page_size", 50))))
        offset = (page - 1) * page_size

        where = ["1=1"]
        params: list[Any] = []
        if role_filter:
            where.append("r.code = ?")
            params.append(role_filter)
        if keyword:
            like = f"%{keyword}%"
            where.append("(u.username LIKE ? OR u.full_name LIKE ? OR COALESCE(s.student_code, '') LIKE ?)")
            params.extend([like, like, like])

        where_sql = " AND ".join(where)
        total_row = self.db.query_one(
            f"""
            SELECT COUNT(*) AS cnt
            FROM users u
            JOIN roles r ON r.id = u.role_id
            LEFT JOIN students s ON s.user_id = u.id
            WHERE {where_sql}
            """,
            tuple(params),
        )
        total = total_row["cnt"] if total_row else 0

        rows = self.db.query_all(
            f"""
            SELECT u.id, u.username, u.full_name, u.email, u.is_head_of_dept, u.is_active,
                   u.created_at, r.code AS role, r.name AS role_name,
                   s.student_code, s.class_name, s.faculty AS student_faculty,
                   l.lecturer_code, l.department, l.faculty AS lecturer_faculty,
                   (SELECT group_concat(faculty, ', ') FROM head_faculty_scopes WHERE user_id=u.id) AS faculty_scope
            FROM users u
            JOIN roles r ON r.id = u.role_id
            LEFT JOIN students s ON s.user_id = u.id
            LEFT JOIN lecturers l ON l.user_id = u.id
            WHERE {where_sql}
            ORDER BY u.id ASC
            LIMIT ? OFFSET ?
            """,
            tuple(params + [page_size, offset]),
        )
        return {"items": rows, "total": total, "page": page, "page_size": page_size}

    def create_user(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", "")).strip() or "123456"
        full_name = str(data.get("full_name", "")).strip()
        email = str(data.get("email", "")).strip()
        role_code = str(data.get("role", ROLE_SINH_VIEN)).strip().upper()
        is_head = 1 if data.get("is_head_of_dept") else 0
        faculty_scopes = self._normalize_faculty_scopes(data.get("faculty_scope", ""))

        if actor.role == ROLE_DAO_TAO and role_code not in (ROLE_GIANG_VIEN, ROLE_SINH_VIEN):
            raise ProtocolError(ERR.FORBIDDEN, "Phòng Đào tạo chỉ được tạo tài khoản Giảng viên hoặc Sinh viên")

        if not username or not full_name:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu username hoặc họ tên")

        role = self.db.query_one("SELECT id, code FROM roles WHERE code = ?", (role_code,))
        if not role:
            raise ProtocolError(ERR.INVALID_PARAM, f"Vai trò không tồn tại: {role_code}")
        if role_code == ROLE_TRUONG_KHOA and not faculty_scopes:
            raise ProtocolError(ERR.INVALID_PARAM, "Phải gán ít nhất một Khoa cho Trưởng Khoa")

        existing = self.db.query_one("SELECT id FROM users WHERE username = ?", (username,))
        if existing:
            raise ProtocolError(ERR.INVALID_PARAM, f"Tên đăng nhập '{username}' đã tồn tại")

        pw_hash = hash_password(password)
        must_change = 1 if password == "123456" else 0
        now = now_iso()

        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO users (username, password_hash, full_name, email, role_id, is_head_of_dept, is_active,
                                   must_change_password, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (username, pw_hash, full_name, email, role["id"], is_head, must_change, now, now),
            )
            uid = cur.lastrowid
            if role_code == ROLE_SINH_VIEN:
                sc = str(data.get("student_code") or username).strip()
                conn.execute(
                    "INSERT INTO students (user_id, student_code, class_name, faculty) VALUES (?, ?, ?, ?)",
                    (uid, sc, str(data.get("class_name", "")).strip(), str(data.get("faculty", "")).strip()),
                )
            elif role_code == ROLE_GIANG_VIEN:
                lc = str(data.get("lecturer_code") or username).strip()
                conn.execute(
                    "INSERT INTO lecturers (user_id, lecturer_code, department, faculty) VALUES (?, ?, ?, ?)",
                    (uid, lc, str(data.get("department", "")).strip(), str(data.get("faculty", "")).strip()),
                )
            elif role_code == ROLE_TRUONG_KHOA:
                conn.executemany(
                    "INSERT INTO head_faculty_scopes (user_id, faculty) VALUES (?, ?)",
                    [(uid, faculty) for faculty in faculty_scopes],
                )

        self.write_audit(actor.user_id, actor.username, ip_addr, "USER_CREATE", "user", str(uid), f"Tạo {username} ({role_code})")
        return {"id": uid, "username": username, "role": role_code}

    def update_user(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        uid = int(data.get("user_id", 0))
        if uid <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu user_id")
        user = self.db.query_one(
            "SELECT u.*, r.code AS role_code FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = ?",
            (uid,),
        )
        if not user:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy tài khoản")
        if actor.role == ROLE_DAO_TAO and user["role_code"] not in (ROLE_GIANG_VIEN, ROLE_SINH_VIEN):
            raise ProtocolError(ERR.FORBIDDEN, "Phòng Đào tạo chỉ được chỉnh sửa tài khoản Giảng viên hoặc Sinh viên")

        full_name = str(data.get("full_name", user["full_name"])).strip()
        email = str(data.get("email", user["email"])).strip()
        is_active = int(bool(data.get("is_active", user["is_active"])))
        is_head = int(bool(data.get("is_head_of_dept", user["is_head_of_dept"])))
        reset_pw = str(data.get("new_password", "")).strip()

        if user["role_code"] == ROLE_ADMIN and is_active == 0:
            self._ensure_another_active_admin(uid)

        now = now_iso()
        with self.db.transaction() as conn:
            if reset_pw:
                pw_hash = hash_password(reset_pw)
                conn.execute(
                    "UPDATE users SET full_name=?, email=?, is_active=?, is_head_of_dept=?, password_hash=?, "
                    "must_change_password=1, updated_at=? WHERE id=?",
                    (full_name, email, is_active, is_head, pw_hash, now, uid),
                )
            else:
                conn.execute(
                    "UPDATE users SET full_name=?, email=?, is_active=?, is_head_of_dept=?, updated_at=? WHERE id=?",
                    (full_name, email, is_active, is_head, now, uid),
                )
            if user["role_code"] == ROLE_SINH_VIEN:
                sc = str(data.get("student_code") or user["username"]).strip()
                cn = str(data.get("class_name", "")).strip()
                faculty = self.db.query_one("SELECT faculty FROM students WHERE user_id=?", (uid,))
                fac = str(data["faculty"]).strip() if "faculty" in data else (faculty["faculty"] if faculty else "")
                conn.execute(
                    """
                    INSERT INTO students (user_id, student_code, class_name, faculty)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET student_code=excluded.student_code,
                        class_name=excluded.class_name, faculty=excluded.faculty
                    """,
                    (uid, sc, cn, fac),
                )
            elif user["role_code"] == ROLE_GIANG_VIEN:
                lc = str(data.get("lecturer_code") or user["username"]).strip()
                dep = str(data.get("department", "")).strip()
                faculty = self.db.query_one("SELECT faculty FROM lecturers WHERE user_id=?", (uid,))
                fac = str(data["faculty"]).strip() if "faculty" in data else (faculty["faculty"] if faculty else "")
                conn.execute(
                    """
                    INSERT INTO lecturers (user_id, lecturer_code, department, faculty)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET lecturer_code=excluded.lecturer_code,
                        department=excluded.department, faculty=excluded.faculty
                    """,
                    (uid, lc, dep, fac),
                )
            elif user["role_code"] == ROLE_TRUONG_KHOA and "faculty_scope" in data:
                faculty_scopes = self._normalize_faculty_scopes(data["faculty_scope"])
                conn.execute("DELETE FROM head_faculty_scopes WHERE user_id=?", (uid,))
                conn.executemany(
                    "INSERT INTO head_faculty_scopes (user_id, faculty) VALUES (?, ?)",
                    [(uid, faculty) for faculty in faculty_scopes],
                )

        if is_active == 0:
            self.sessions.invalidate_user(uid)
        elif reset_pw:
            self.sessions.set_must_change_password(uid, True)
        self.write_audit(actor.user_id, actor.username, ip_addr, "USER_UPDATE", "user", str(uid), f"Cập nhật {user['username']}")
        return {"updated": True, "user_id": uid}

    @staticmethod
    def _normalize_faculty_scopes(value: Any) -> list[str]:
        if isinstance(value, str):
            values = value.split(",")
        elif isinstance(value, (list, tuple)) and all(isinstance(item, str) for item in value):
            values = value
        else:
            raise ProtocolError(ERR.INVALID_PARAM, "Phạm vi Khoa phải là danh sách tên Khoa")
        return list(dict.fromkeys(str(faculty).strip() for faculty in values if str(faculty).strip()))

    def delete_user(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        uid = int(data.get("user_id", 0))
        if uid <= 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu user_id")
        if uid == actor.user_id:
            raise ProtocolError(ERR.INVALID_PARAM, "Không thể tự xóa tài khoản đang đăng nhập")
        user = self.db.query_one(
            "SELECT u.id, u.username, r.code AS role_code FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = ?",
            (uid,),
        )
        if not user:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy tài khoản")
        if actor.role == ROLE_DAO_TAO and user["role_code"] not in (ROLE_GIANG_VIEN, ROLE_SINH_VIEN):
            raise ProtocolError(ERR.FORBIDDEN, "Phòng Đào tạo chỉ được xóa tài khoản Giảng viên hoặc Sinh viên")
        if user["role_code"] == ROLE_ADMIN:
            self._ensure_another_active_admin(uid)
        self.sessions.invalidate_user(uid)
        self.db.execute("DELETE FROM users WHERE id = ?", (uid,))
        self.write_audit(actor.user_id, actor.username, ip_addr, "USER_DELETE", "user", str(uid), f"Xóa {user['username']}")
        return {"deleted": True, "user_id": uid}

    def assign_role(self, actor: SessionInfo, data: dict[str, Any], ip_addr: str) -> dict[str, Any]:
        uid = int(data.get("user_id", 0))
        new_role = str(data.get("role", "")).strip().upper()
        is_head = 0
        if uid <= 0 or not new_role:
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu user_id hoặc role")

        role = self.db.query_one("SELECT id, code FROM roles WHERE code = ?", (new_role,))
        if not role:
            raise ProtocolError(ERR.INVALID_PARAM, f"Vai trò không tồn tại: {new_role}")

        user = self.db.query_one(
            "SELECT u.id, u.username, r.code AS role_code FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = ?",
            (uid,),
        )
        if not user:
            raise ProtocolError(ERR.INVALID_PARAM, "Không tìm thấy tài khoản")

        if user["role_code"] == ROLE_ADMIN and new_role != ROLE_ADMIN:
            self._ensure_another_active_admin(uid)

        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE users SET role_id = ?, is_head_of_dept = ?, updated_at = ? WHERE id = ?",
                (role["id"], is_head, now_iso(), uid),
            )
            if new_role != ROLE_TRUONG_KHOA:
                conn.execute("DELETE FROM head_faculty_scopes WHERE user_id=?", (uid,))
        self.sessions.invalidate_user(uid)
        self.write_audit(
            actor.user_id,
            actor.username,
            ip_addr,
            "ROLE_ASSIGN",
            "user",
            str(uid),
            f"{user['username']}: {user['role_code']} -> {new_role}",
        )
        return {"user_id": uid, "role": new_role, "is_head_of_dept": False}

    def _ensure_another_active_admin(self, excluding_uid: int) -> None:
        row = self.db.query_one(
            """
            SELECT COUNT(*) AS cnt
            FROM users u
            JOIN roles r ON r.id = u.role_id
            WHERE r.code = ? AND u.is_active = 1 AND u.id != ?
            """,
            (ROLE_ADMIN, excluding_uid),
        )
        if not row or row["cnt"] < 1:
            raise ProtocolError(ERR.INVALID_STATE, "Không thể xóa hoặc hạ quyền Admin cuối cùng")

    def import_students_from_file(self, file_path: Path, actor_id: int, default_password: str = "123456") -> dict[str, Any]:
        """Nhập hàng loạt sinh viên từ file CSV hoặc XLSX gửi qua socket."""
        ext = file_path.suffix.lower()
        rows: list[tuple[int, list[str]]] = []
        if ext == ".csv":
            with open(file_path, "r", encoding="utf-8-sig", newline="") as f:
                reader = csv.reader(f)
                for idx, r in enumerate(reader, start=1):
                    rows.append((idx, [c.strip() for c in r]))
        elif ext == ".xlsx":
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            ws = wb.active
            for idx, r in enumerate(ws.iter_rows(values_only=True), start=1):
                rows.append((idx, [str(c).strip() if c is not None else "" for c in r]))
            wb.close()
        else:
            raise ProtocolError(ERR.FILE_BAD_FORMAT, "Chỉ hỗ trợ nhập danh sách sinh viên từ .csv hoặc .xlsx")

        role = self.db.query_one("SELECT id FROM roles WHERE code = ?", (ROLE_SINH_VIEN,))
        if not role:
            raise ProtocolError(ERR.SERVER_ERROR, "Thiếu vai trò SINH_VIEN trong CSDL")

        pw_hash = hash_password(default_password)
        imported = 0
        errors: list[str] = []
        now = now_iso()

        with self.db.transaction() as conn:
            for line_no, cols in rows:
                if not any(cols):
                    continue
                first = cols[0].lower()
                if line_no == 1 and any(k in first for k in ("stt", "mã", "ma_sv", "username", "student")):
                    continue
                # Định dạng: STT | Mã SV | Họ tên | Lớp | Khoa | Email (hoặc không có cột STT)
                if len(cols) >= 5 and cols[0].isdigit():
                    student_code = cols[1]
                    full_name = cols[2]
                    class_name = cols[3]
                    faculty = cols[4]
                    email = cols[5] if len(cols) > 5 else ""
                elif len(cols) >= 2:
                    student_code = cols[0]
                    full_name = cols[1]
                    class_name = cols[2] if len(cols) > 2 else ""
                    faculty = cols[3] if len(cols) > 3 else ""
                    email = cols[4] if len(cols) > 4 else ""
                else:
                    errors.append(f"Dòng {line_no}: thiếu cột dữ liệu")
                    continue

                if not student_code or not full_name:
                    errors.append(f"Dòng {line_no}: thiếu mã sinh viên hoặc họ tên")
                    continue

                username = student_code.lower()
                dup = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
                if dup:
                    errors.append(f"Dòng {line_no}: tài khoản '{username}' đã tồn tại")
                    continue

                cur = conn.execute(
                    """
                    INSERT INTO users (username, password_hash, full_name, email, role_id, is_head_of_dept, is_active,
                                       must_change_password, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 0, 1, 1, ?, ?)
                    """,
                    (username, pw_hash, full_name, email, role["id"], now, now),
                )
                uid = cur.lastrowid
                conn.execute(
                    "INSERT INTO students (user_id, student_code, class_name, faculty) VALUES (?, ?, ?, ?)",
                    (uid, student_code, class_name, faculty),
                )
                imported += 1

        self.write_audit(
            actor_id,
            "",
            "socket",
            "STUDENT_IMPORT_FILE",
            "students",
            str(imported),
            f"Nhập {imported} sinh viên, {len(errors)} lỗi",
        )
        return {"imported": imported, "error_count": len(errors), "errors": errors[:100]}

    def import_lecturers_from_file(self, file_path: Path, actor_id: int, default_password: str = "123456") -> dict[str, Any]:
        """Nhập hàng loạt giảng viên từ file CSV hoặc XLSX gửi qua socket."""
        ext = file_path.suffix.lower()
        rows: list[tuple[int, list[str]]] = []
        if ext == ".csv":
            with open(file_path, "r", encoding="utf-8-sig", newline="") as f:
                reader = csv.reader(f)
                for idx, r in enumerate(reader, start=1):
                    rows.append((idx, [c.strip() for c in r]))
        elif ext == ".xlsx":
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            ws = wb.active
            for idx, r in enumerate(ws.iter_rows(values_only=True), start=1):
                rows.append((idx, [str(c).strip() if c is not None else "" for c in r]))
            wb.close()
        else:
            raise ProtocolError(ERR.FILE_BAD_FORMAT, "Chỉ hỗ trợ nhập danh sách giảng viên từ .csv hoặc .xlsx")

        role = self.db.query_one("SELECT id FROM roles WHERE code = ?", (ROLE_GIANG_VIEN,))
        if not role:
            raise ProtocolError(ERR.SERVER_ERROR, "Thiếu vai trò GIANG_VIEN trong CSDL")

        pw_hash = hash_password(default_password)
        imported = 0
        errors: list[str] = []
        now = now_iso()

        with self.db.transaction() as conn:
            for line_no, cols in rows:
                if not any(cols):
                    continue
                first = cols[0].lower()
                if line_no == 1 and any(k in first for k in ("stt", "mã", "ma_gv", "username", "lecturer")):
                    continue
                if len(cols) >= 5 and cols[0].isdigit():
                    lecturer_code = cols[1]
                    full_name = cols[2]
                    department = cols[3]
                    faculty = cols[4]
                    email = cols[5] if len(cols) > 5 else ""
                elif len(cols) >= 2:
                    lecturer_code = cols[0]
                    full_name = cols[1]
                    department = cols[2] if len(cols) > 2 else ""
                    faculty = cols[3] if len(cols) > 3 else ""
                    email = cols[4] if len(cols) > 4 else ""
                else:
                    errors.append(f"Dòng {line_no}: thiếu cột dữ liệu")
                    continue

                if not lecturer_code or not full_name:
                    errors.append(f"Dòng {line_no}: thiếu mã giảng viên hoặc họ tên")
                    continue

                username = lecturer_code.lower()
                dup = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
                if dup:
                    errors.append(f"Dòng {line_no}: tài khoản '{username}' đã tồn tại")
                    continue

                cur = conn.execute(
                    """
                    INSERT INTO users (username, password_hash, full_name, email, role_id, is_head_of_dept, is_active,
                                       must_change_password, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 0, 1, 1, ?, ?)
                    """,
                    (username, pw_hash, full_name, email, role["id"], now, now),
                )
                uid = cur.lastrowid
                conn.execute(
                    "INSERT INTO lecturers (user_id, lecturer_code, department, faculty) VALUES (?, ?, ?, ?)",
                    (uid, lecturer_code, department, faculty),
                )
                imported += 1

        self.write_audit(
            actor_id,
            "",
            "socket",
            "LECTURER_IMPORT_FILE",
            "lecturers",
            str(imported),
            f"Nhập {imported} giảng viên, {len(errors)} lỗi",
        )
        return {"imported": imported, "error_count": len(errors), "errors": errors[:100]}
