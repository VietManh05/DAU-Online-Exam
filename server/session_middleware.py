"""Quản lý phiên đăng nhập (token trong bộ nhớ) và kiểm tra phân quyền RBAC."""

from __future__ import annotations

import logging
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from common.constants import (
    ALL_ROLES,
    ROLE_ADMIN,
    ROLE_DAO_TAO,
    ROLE_GIAM_THI,
    ROLE_GIANG_VIEN,
    ROLE_KHOA,
    ROLE_TRUONG_KHOA,
    ROLE_KHAO_THI,
    ROLE_SINH_VIEN,
    SESSION_TTL_SEC,
)
from common.protocol import ACTIONS, ERR, ProtocolError

logger = logging.getLogger("dau.server.session")

PUBLIC_ACTIONS = {
    ACTIONS.PING,
    ACTIONS.GET_SERVER_INFO,
    ACTIONS.LOGIN,
    ACTIONS.RESUME_SESSION,
}

# Ma trận phân quyền RBAC theo mục 7
ACTION_PERMISSIONS: dict[str, set[str]] = {
    ACTIONS.LOGOUT: set(ALL_ROLES),
    ACTIONS.CHANGE_PASSWORD: set(ALL_ROLES),
    ACTIONS.FILE_BEGIN: set(ALL_ROLES),
    ACTIONS.FILE_END: set(ALL_ROLES),
    ACTIONS.NOTIFICATION_LIST: set(ALL_ROLES),
    ACTIONS.NOTIFICATION_READ: set(ALL_ROLES),

    # SUB-01: Quản trị người dùng & Hệ thống
    ACTIONS.USER_LIST: {ROLE_ADMIN, ROLE_DAO_TAO, ROLE_KHAO_THI, ROLE_KHOA},
    ACTIONS.USER_CREATE: {ROLE_ADMIN, ROLE_DAO_TAO},
    ACTIONS.USER_UPDATE: {ROLE_ADMIN, ROLE_DAO_TAO},
    ACTIONS.USER_DELETE: {ROLE_ADMIN, ROLE_DAO_TAO},
    ACTIONS.ROLE_ASSIGN: {ROLE_ADMIN},
    ACTIONS.STUDENT_IMPORT_FILE: {ROLE_ADMIN, ROLE_DAO_TAO},
    ACTIONS.LECTURER_IMPORT_FILE: {ROLE_ADMIN, ROLE_DAO_TAO},
    ACTIONS.DOWNLOAD_SAMPLE_FILE: {ROLE_ADMIN, ROLE_DAO_TAO, ROLE_KHOA, ROLE_GIANG_VIEN},
    ACTIONS.CLIENT_SERVER_STATUS: {ROLE_ADMIN},

    # SUB-02: Học phần
    ACTIONS.SUBJECT_LIST: {ROLE_ADMIN, ROLE_DAO_TAO, ROLE_KHAO_THI, ROLE_GIANG_VIEN, ROLE_KHOA},
    ACTIONS.SUBJECT_CREATE: {ROLE_DAO_TAO, ROLE_KHOA},
    ACTIONS.SUBJECT_UPDATE: {ROLE_DAO_TAO, ROLE_KHOA},
    ACTIONS.SUBJECT_DELETE: {ROLE_DAO_TAO, ROLE_KHOA},

    # Luồng yêu cầu kỳ thi mới
    ACTIONS.UPLOAD_BANK_BEGIN: {ROLE_GIANG_VIEN},
    ACTIONS.UPLOAD_BANK_CHUNK: {ROLE_GIANG_VIEN},
    ACTIONS.UPLOAD_BANK_END: {ROLE_GIANG_VIEN},
    ACTIONS.CREATE_EXAM_REQUEST: {ROLE_GIANG_VIEN},
    ACTIONS.LIST_MY_REQUESTS: {ROLE_GIANG_VIEN},
    ACTIONS.UPDATE_EXAM_REQUEST: {ROLE_GIANG_VIEN},
    ACTIONS.RETURN_EXAM_REQUEST: {ROLE_DAO_TAO},
    ACTIONS.RESUBMIT_EXAM_REQUEST: {ROLE_GIANG_VIEN},
    ACTIONS.LIST_PENDING_EXAMS: {ROLE_DAO_TAO, ROLE_KHOA, ROLE_TRUONG_KHOA},
    ACTIONS.APPROVE_EXAM: {ROLE_DAO_TAO},
    ACTIONS.REJECT_EXAM: {ROLE_DAO_TAO},
    ACTIONS.GENERATE_PAPERS: {ROLE_KHOA},
    ACTIONS.LIST_PAPERS: {ROLE_KHOA, ROLE_KHAO_THI, ROLE_TRUONG_KHOA},
    ACTIONS.PREVIEW_PAPER: {ROLE_KHOA, ROLE_KHAO_THI, ROLE_TRUONG_KHOA},
    ACTIONS.SEND_TO_KHAOTHI: {ROLE_KHOA},
    ACTIONS.SUBMIT_PAPERS_FOR_APPROVAL: {ROLE_KHOA},
    ACTIONS.APPROVE_PAPERS: {ROLE_TRUONG_KHOA},
    ACTIONS.RETURN_PAPERS: {ROLE_TRUONG_KHOA},
    ACTIONS.HANDOVER_LIST: {ROLE_KHAO_THI},
    ACTIONS.HANDOVER_ACCEPT: {ROLE_KHAO_THI},
    ACTIONS.SCHEDULABLE_PAPERS_LIST: {ROLE_KHAO_THI},
    ACTIONS.SCHEDULE_EXAM: {ROLE_KHAO_THI},
    ACTIONS.ASSIGN_STUDENTS: {ROLE_KHAO_THI},
    ACTIONS.OPEN_EXAM: {ROLE_GIAM_THI},
    ACTIONS.CLOSE_EXAM: {ROLE_GIAM_THI},
    ACTIONS.MONITOR_ROOM: {ROLE_GIAM_THI, ROLE_KHAO_THI},
    ACTIONS.JOIN_WAITING_ROOM: {ROLE_SINH_VIEN},
    ACTIONS.START_EXAM: {ROLE_SINH_VIEN},
    ACTIONS.GET_EXAM_STATE: {ROLE_SINH_VIEN},
    ACTIONS.HEARTBEAT: set(ALL_ROLES),

    # SUB-03: Ngân hàng câu hỏi & đề thi
    ACTIONS.QUESTION_LIST: {ROLE_GIANG_VIEN, ROLE_KHOA},
    ACTIONS.QUESTION_CREATE: {ROLE_GIANG_VIEN},
    ACTIONS.QUESTION_UPDATE: {ROLE_GIANG_VIEN},
    ACTIONS.QUESTION_DELETE: {ROLE_GIANG_VIEN},
    ACTIONS.QUESTION_IMPORT_FILE: {ROLE_GIANG_VIEN},
    ACTIONS.QUESTION_CLASSIFICATION_CREATE: {ROLE_KHOA},
    ACTIONS.QUESTION_CLASSIFICATION_START: {ROLE_KHOA},
    ACTIONS.QUESTION_CLASSIFICATION_STATUS: {ROLE_KHOA},
    ACTIONS.QUESTION_CLASSIFICATION_PAUSE: {ROLE_KHOA},
    ACTIONS.QUESTION_CLASSIFICATION_CANCEL: {ROLE_KHOA},
    ACTIONS.QUESTION_CLASSIFICATION_RESUME: {ROLE_KHOA},
    ACTIONS.QUESTION_CLASSIFICATION_RETRY: {ROLE_KHOA},
    ACTIONS.QUESTION_CLASSIFICATION_LIST: {ROLE_GIANG_VIEN},
    ACTIONS.QUESTION_CLASSIFICATION_REVIEW: {ROLE_GIANG_VIEN},
    ACTIONS.QUESTION_CLASSIFICATION_BULK_CONFIRM: {ROLE_GIANG_VIEN},
    ACTIONS.QUESTION_CLASSIFICATION_MANUAL_SET: {ROLE_GIANG_VIEN},
    ACTIONS.QUESTION_CLASSIFICATION_HISTORY: {ROLE_GIANG_VIEN},
    ACTIONS.IMPORT_THREE_LEVEL_BANK: set(),
    ACTIONS.EXAM_LIST: {ROLE_GIANG_VIEN, ROLE_KHAO_THI, ROLE_DAO_TAO, ROLE_KHOA},
    ACTIONS.EXAM_DETAIL: {ROLE_GIANG_VIEN, ROLE_KHAO_THI, ROLE_DAO_TAO, ROLE_KHOA},
    ACTIONS.EXAM_VERSIONS: {ROLE_GIANG_VIEN, ROLE_KHAO_THI, ROLE_KHOA},
    ACTIONS.GENERATE_SUBJECT_EXAMS: set(),
    ACTIONS.SUBMIT_EXAM_TO_PDT: set(),
    ACTIONS.APPROVE_SUBJECT_EXAM: set(),
    ACTIONS.RETURN_SUBJECT_EXAM: set(),
    # Retired direct lifecycle commands remain recognized so they fail as forbidden.
    ACTIONS.EXAM_CREATE: set(),
    ACTIONS.EXAM_UPDATE: set(),
    ACTIONS.EXAM_SUBMIT_REVIEW: set(),
    ACTIONS.EXAM_APPROVE: set(),
    ACTIONS.EXAM_REJECT: set(),
    ACTIONS.HANDOVER_CONFIRM: set(),

    # SUB-04 & SUB-05: Kế hoạch, phòng, mã đề, bàn giao
    ACTIONS.PLAN_CREATE: {ROLE_KHAO_THI},
    ACTIONS.PLAN_LIST: {ROLE_DAO_TAO, ROLE_KHAO_THI, ROLE_GIAM_THI},
    ACTIONS.ROOM_ASSIGN: {ROLE_KHAO_THI},
    ACTIONS.CANDIDATE_IMPORT: {ROLE_KHAO_THI},
    ACTIONS.ADD_CLASS_CANDIDATES: {ROLE_KHAO_THI},
    ACTIONS.GENERATE_CODES: {ROLE_KHAO_THI},
    ACTIONS.ASSIGN_EXAM_CODES: {ROLE_KHAO_THI},
    ACTIONS.LOCK_SESSION_CONFIG: {ROLE_KHAO_THI},
    ACTIONS.SESSION_LIST: {ROLE_DAO_TAO, ROLE_KHAO_THI, ROLE_GIAM_THI, ROLE_ADMIN},

    # SUB-06: Coi thi & làm bài
    ACTIONS.PROCTOR_ASSIGN: {ROLE_KHAO_THI},
    ACTIONS.SESSION_OPEN: {ROLE_GIAM_THI},
    ACTIONS.SESSION_STATUS: {ROLE_GIAM_THI, ROLE_KHAO_THI, ROLE_DAO_TAO},
    ACTIONS.SESSION_CLOSE: {ROLE_GIAM_THI},
    ACTIONS.INCIDENT_LOG: {ROLE_GIAM_THI},
    ACTIONS.LIST_MY_EXAMS: {ROLE_SINH_VIEN},
    ACTIONS.JOIN_EXAM: {ROLE_SINH_VIEN},
    ACTIONS.GET_EXAM_PAPER: {ROLE_SINH_VIEN},
    ACTIONS.SAVE_ANSWER: {ROLE_SINH_VIEN},
    ACTIONS.SYNC_ANSWERS: {ROLE_SINH_VIEN},
    ACTIONS.FLAG_QUESTION: {ROLE_SINH_VIEN},
    ACTIONS.GET_PROGRESS: {ROLE_SINH_VIEN},
    ACTIONS.SUBMIT_EXAM: {ROLE_SINH_VIEN},

    # SUB-07: Kết quả, thống kê, phúc khảo
    ACTIONS.GET_RESULT: {ROLE_SINH_VIEN, ROLE_KHAO_THI},
    ACTIONS.PUBLISH_RESULTS: {ROLE_KHAO_THI},
    ACTIONS.APPROVE_RESULTS: {ROLE_KHAO_THI},
    ACTIONS.STATS_SCORE: {ROLE_KHAO_THI},
    ACTIONS.REVIEW_REQUEST: {ROLE_SINH_VIEN},
    ACTIONS.REVIEW_LIST: {ROLE_SINH_VIEN, ROLE_KHAO_THI, ROLE_GIANG_VIEN},
    ACTIONS.REVIEW_PROCESS: {ROLE_KHAO_THI},

    # SUB-08: Hồ sơ, lưu trữ, nhật ký, xuất file
    ACTIONS.ARCHIVE_BUILD: {ROLE_ADMIN, ROLE_DAO_TAO, ROLE_KHAO_THI},
    ACTIONS.EXAM_HISTORY_LIST: {ROLE_ADMIN, ROLE_DAO_TAO, ROLE_KHAO_THI},
    ACTIONS.AUDIT_LIST: {ROLE_ADMIN, ROLE_DAO_TAO, ROLE_KHAO_THI},
    ACTIONS.REPORT_EXPORT: {ROLE_ADMIN, ROLE_DAO_TAO, ROLE_KHAO_THI},
    ACTIONS.PROCTOR_REPORT_EXPORT: {ROLE_GIAM_THI, ROLE_KHAO_THI, ROLE_DAO_TAO},
}


@dataclass
class SessionInfo:
    """Thông tin một phiên làm việc hợp lệ."""

    token: str
    user_id: int
    username: str
    full_name: str
    role: str
    is_head_of_dept: bool
    conn_id: str
    ip_addr: str
    expires_at: float
    must_change_password: bool = False
    created_at: float = field(default_factory=time.time)


class SessionManager:
    """Quản lý token phiên (1 tài khoản = 1 phiên hoạt động) và kiểm tra RBAC."""

    def __init__(self, ttl_sec: int = SESSION_TTL_SEC) -> None:
        self.ttl_sec = ttl_sec
        self._lock = threading.Lock()
        self._tokens: dict[str, SessionInfo] = {}
        self._user_tokens: dict[int, str] = {}
        self._audit_hook: Callable[[int | None, str, str, str, str, str, str], None] | None = None

    def set_audit_hook(
        self,
        hook: Callable[[int | None, str, str, str, str, str, str], None],
    ) -> None:
        """Gắn hàm ghi audit_logs vào DB."""
        self._audit_hook = hook

    def _audit(
        self,
        user_id: int | None,
        username: str,
        ip_addr: str,
        action: str,
        target_type: str = "",
        target_id: str = "",
        detail: str = "",
    ) -> None:
        if self._audit_hook:
            try:
                self._audit_hook(user_id, username, ip_addr, action, target_type, target_id, detail)
            except Exception as exc:
                logger.warning("Không thể ghi audit log: %s", exc)

    def create_session(
        self,
        user: dict[str, Any],
        conn_id: str,
        ip_addr: str,
    ) -> tuple[SessionInfo, str | None]:
        """Tạo phiên mới; nếu user đã có phiên cũ thì đá phiên cũ và trả về conn_id cũ."""
        token = secrets.token_urlsafe(32)
        now = time.time()
        info = SessionInfo(
            token=token,
            user_id=int(user["id"]),
            username=user["username"],
            full_name=user["full_name"],
            role=user["role_code"],
            is_head_of_dept=bool(user.get("is_head_of_dept", 0)),
            conn_id=conn_id,
            ip_addr=ip_addr,
            expires_at=now + self.ttl_sec,
            must_change_password=bool(user.get("must_change_password", 0)),
            created_at=now,
        )

        kicked_conn_id: str | None = None
        with self._lock:
            old_token = self._user_tokens.get(info.user_id)
            if old_token:
                old_sess = self._tokens.pop(old_token, None)
                if old_sess is not None:
                    kicked_conn_id = old_sess.conn_id
            self._tokens[token] = info
            self._user_tokens[info.user_id] = token

        if kicked_conn_id and kicked_conn_id != conn_id:
            self._audit(
                info.user_id,
                info.username,
                ip_addr,
                "SESSION_KICKED",
                "user",
                str(info.user_id),
                f"Đăng nhập mới từ {ip_addr} thay thế phiên cũ (conn={kicked_conn_id})",
            )
        return info, kicked_conn_id

    def resume_session(self, token: str, conn_id: str, ip_addr: str) -> SessionInfo:
        """Khôi phục phiên bằng token hiện có khi Client tự kết nối lại."""
        if not token:
            raise ProtocolError(ERR.UNAUTHENTICATED, "Thiếu token phiên")
        now = time.time()
        with self._lock:
            sess = self._tokens.get(token)
            if sess is None:
                raise ProtocolError(ERR.UNAUTHENTICATED, "Phiên không tồn tại hoặc đã bị thay thế")
            if now > sess.expires_at:
                self._tokens.pop(token, None)
                if self._user_tokens.get(sess.user_id) == token:
                    self._user_tokens.pop(sess.user_id, None)
                raise ProtocolError(ERR.SESSION_EXPIRED, "Phiên làm việc đã hết hạn")
            sess.conn_id = conn_id
            sess.ip_addr = ip_addr
            sess.expires_at = now + self.ttl_sec
            return sess

    def invalidate_token(self, token: str | None) -> SessionInfo | None:
        """Hủy token khi đăng xuất."""
        if not token:
            return None
        with self._lock:
            sess = self._tokens.pop(token, None)
            if sess and self._user_tokens.get(sess.user_id) == token:
                self._user_tokens.pop(sess.user_id, None)
            return sess

    def invalidate_user(self, user_id: int) -> None:
        """Hủy phiên hiện tại của user (ví dụ khi đổi vai trò/khóa tài khoản)."""
        with self._lock:
            tok = self._user_tokens.pop(user_id, None)
            if tok:
                self._tokens.pop(tok, None)

    def set_must_change_password(self, user_id: int, required: bool) -> None:
        """Cập nhật cờ đổi mật khẩu trên phiên đang hoạt động của user."""
        with self._lock:
            token = self._user_tokens.get(user_id)
            session = self._tokens.get(token) if token else None
            if session is not None:
                session.must_change_password = bool(required)

    def authenticate_and_authorize(
        self,
        action: str,
        token: str | None,
        ip_addr: str,
    ) -> SessionInfo | None:
        """Middleware kiểm tra token, hạn phiên và quyền RBAC cho mỗi action."""
        if action in PUBLIC_ACTIONS:
            return None

        if not token:
            raise ProtocolError(ERR.UNAUTHENTICATED, "Chưa đăng nhập")

        now = time.time()
        with self._lock:
            sess = self._tokens.get(token)
            if sess is None:
                raise ProtocolError(ERR.UNAUTHENTICATED, "Token không hợp lệ hoặc phiên đã đăng xuất")
            if now > sess.expires_at:
                self._tokens.pop(token, None)
                if self._user_tokens.get(sess.user_id) == token:
                    self._user_tokens.pop(sess.user_id, None)
                raise ProtocolError(ERR.SESSION_EXPIRED, "Phiên làm việc đã hết hạn")
            # Gia hạn trượt khi có hoạt động
            sess.expires_at = now + self.ttl_sec

        allowed_roles = ACTION_PERMISSIONS.get(action)
        if allowed_roles is None:
            raise ProtocolError(ERR.INVALID_PARAM, f"Lệnh không được hỗ trợ: {action}")

        if sess.role not in allowed_roles:
            self._audit(
                sess.user_id,
                sess.username,
                ip_addr,
                "PERMISSION_DENIED",
                "action",
                action,
                f"Vai trò {sess.role} không có quyền thực hiện {action}",
            )
            raise ProtocolError(ERR.FORBIDDEN, f"Vai trò {sess.role} không có quyền thực hiện {action}")

        return sess

    def get_by_token(self, token: str | None) -> SessionInfo | None:
        if not token:
            return None
        with self._lock:
            return self._tokens.get(token)
