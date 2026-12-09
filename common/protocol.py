"""Đặc tả giao thức TCP Framing, bản tin JSON và truyền khối file nhị phân."""

from __future__ import annotations

import json
import socket
import struct
import uuid
from typing import Any

from common.constants import CHUNK_SIZE, MAX_FRAME, PROTOCOL_VERSION

FRAME_JSON = 0x01
FRAME_FILE_CHUNK = 0x02

_HEADER_STRUCT = struct.Struct(">IB")       # 4B độ dài + 1B loại khung
_LEN_STRUCT = struct.Struct(">I")           # 4B độ dài uint32 BE
_CHUNK_HEADER_STRUCT = struct.Struct(">IQ") # 4B transfer_id + 8B offset


class ERR:
    """Bảng mã lỗi chuẩn dùng chung giữa Server và Client."""

    OK = 0
    GENERAL = 1000
    INVALID_PARAM = 1001
    UNAUTHENTICATED = 1002
    FORBIDDEN = 1003
    INVALID_CREDENTIALS = 1004
    SESSION_EXPIRED = 1005
    ACCOUNT_LOCKED = 1006

    EXAM_NOT_STARTED = 2001
    EXAM_ENDED = 2002
    ALREADY_SUBMITTED = 2003
    NOT_IN_ROOM = 2004
    EXAM_LOCKED = 2005
    SCHEDULE_CONFLICT = 2006
    INVALID_STATE = 2007

    FILE_BAD_FORMAT = 3001
    FILE_BAD_CHECKSUM = 3002
    FILE_TOO_LARGE = 3003
    FILE_NOT_FOUND = 3004

    SERVER_ERROR = 9000


class ACTIONS:
    """Danh sách mã lệnh (action) của toàn hệ thống."""

    # Hệ thống & truyền file
    PING = "PING"
    GET_SERVER_INFO = "GET_SERVER_INFO"
    FILE_BEGIN = "FILE_BEGIN"
    FILE_END = "FILE_END"
    FILE_RESULT = "FILE_RESULT"
    SERVER_SHUTDOWN = "SERVER_SHUTDOWN"
    FORCE_SUBMIT = "FORCE_SUBMIT"
    NOTIFICATION_LIST = "NOTIFICATION_LIST"
    NOTIFICATION_READ = "NOTIFICATION_READ"

    # Luồng kỳ thi theo yêu cầu đồ án
    UPLOAD_BANK_BEGIN = "UPLOAD_BANK_BEGIN"
    UPLOAD_BANK_CHUNK = "UPLOAD_BANK_CHUNK"
    UPLOAD_BANK_END = "UPLOAD_BANK_END"
    CREATE_EXAM_REQUEST = "CREATE_EXAM_REQUEST"
    LIST_MY_REQUESTS = "LIST_MY_REQUESTS"
    RETURN_EXAM_REQUEST = "RETURN_EXAM_REQUEST"
    UPDATE_EXAM_REQUEST = "UPDATE_EXAM_REQUEST"
    RESUBMIT_EXAM_REQUEST = "RESUBMIT_EXAM_REQUEST"
    LIST_PENDING_EXAMS = "LIST_PENDING_EXAMS"
    APPROVE_EXAM = "APPROVE_EXAM"
    REJECT_EXAM = "REJECT_EXAM"
    GENERATE_PAPERS = "GENERATE_PAPERS"
    LIST_PAPERS = "LIST_PAPERS"
    PREVIEW_PAPER = "PREVIEW_PAPER"
    SEND_TO_KHAOTHI = "SEND_TO_KHAOTHI"
    SUBMIT_PAPERS_FOR_APPROVAL = "SUBMIT_PAPERS_FOR_APPROVAL"
    APPROVE_PAPERS = "APPROVE_PAPERS"
    RETURN_PAPERS = "RETURN_PAPERS"
    HANDOVER_LIST = "HANDOVER_LIST"
    HANDOVER_ACCEPT = "HANDOVER_ACCEPT"
    SCHEDULABLE_PAPERS_LIST = "SCHEDULABLE_PAPERS_LIST"
    SCHEDULE_EXAM = "SCHEDULE_EXAM"
    ASSIGN_STUDENTS = "ASSIGN_STUDENTS"
    OPEN_EXAM = "OPEN_EXAM"
    CLOSE_EXAM = "CLOSE_EXAM"
    MONITOR_ROOM = "MONITOR_ROOM"
    JOIN_WAITING_ROOM = "JOIN_WAITING_ROOM"
    START_EXAM = "START_EXAM"
    GET_EXAM_STATE = "GET_EXAM_STATE"
    HEARTBEAT = "HEARTBEAT"

    # Tài khoản & người dùng (SUB-01)
    LOGIN = "LOGIN"
    RESUME_SESSION = "RESUME_SESSION"
    LOGOUT = "LOGOUT"
    CHANGE_PASSWORD = "CHANGE_PASSWORD"
    USER_LIST = "USER_LIST"
    USER_CREATE = "USER_CREATE"
    USER_UPDATE = "USER_UPDATE"
    USER_DELETE = "USER_DELETE"
    ROLE_ASSIGN = "ROLE_ASSIGN"
    STUDENT_IMPORT_FILE = "STUDENT_IMPORT_FILE"
    LECTURER_IMPORT_FILE = "LECTURER_IMPORT_FILE"
    DOWNLOAD_SAMPLE_FILE = "DOWNLOAD_SAMPLE_FILE"
    CLIENT_SERVER_STATUS = "CLIENT_SERVER_STATUS"

    # Học phần (SUB-02)
    SUBJECT_LIST = "SUBJECT_LIST"
    SUBJECT_CREATE = "SUBJECT_CREATE"
    SUBJECT_UPDATE = "SUBJECT_UPDATE"
    SUBJECT_DELETE = "SUBJECT_DELETE"

    # Ngân hàng câu hỏi & đề thi (SUB-03)
    QUESTION_LIST = "QUESTION_LIST"
    QUESTION_CREATE = "QUESTION_CREATE"
    QUESTION_UPDATE = "QUESTION_UPDATE"
    QUESTION_DELETE = "QUESTION_DELETE"
    QUESTION_IMPORT_FILE = "QUESTION_IMPORT_FILE"
    QUESTION_CLASSIFICATION_CREATE = "QUESTION_CLASSIFICATION_CREATE"
    QUESTION_CLASSIFICATION_START = "QUESTION_CLASSIFICATION_START"
    QUESTION_CLASSIFICATION_STATUS = "QUESTION_CLASSIFICATION_STATUS"
    QUESTION_CLASSIFICATION_PAUSE = "QUESTION_CLASSIFICATION_PAUSE"
    QUESTION_CLASSIFICATION_CANCEL = "QUESTION_CLASSIFICATION_CANCEL"
    QUESTION_CLASSIFICATION_RESUME = "QUESTION_CLASSIFICATION_RESUME"
    QUESTION_CLASSIFICATION_RETRY = "QUESTION_CLASSIFICATION_RETRY"
    QUESTION_CLASSIFICATION_LIST = "QUESTION_CLASSIFICATION_LIST"
    QUESTION_CLASSIFICATION_REVIEW = "QUESTION_CLASSIFICATION_REVIEW"
    QUESTION_CLASSIFICATION_BULK_CONFIRM = "QUESTION_CLASSIFICATION_BULK_CONFIRM"
    QUESTION_CLASSIFICATION_MANUAL_SET = "QUESTION_CLASSIFICATION_MANUAL_SET"
    QUESTION_CLASSIFICATION_HISTORY = "QUESTION_CLASSIFICATION_HISTORY"
    IMPORT_THREE_LEVEL_BANK = "IMPORT_THREE_LEVEL_BANK"
    EXAM_LIST = "EXAM_LIST"
    EXAM_DETAIL = "EXAM_DETAIL"
    EXAM_CREATE = "EXAM_CREATE"
    EXAM_UPDATE = "EXAM_UPDATE"
    EXAM_SUBMIT_REVIEW = "EXAM_SUBMIT_REVIEW"
    EXAM_APPROVE = "EXAM_APPROVE"
    EXAM_REJECT = "EXAM_REJECT"
    EXAM_VERSIONS = "EXAM_VERSIONS"
    GENERATE_SUBJECT_EXAMS = "GENERATE_SUBJECT_EXAMS"
    SUBMIT_EXAM_TO_PDT = "SUBMIT_EXAM_TO_PDT"
    APPROVE_SUBJECT_EXAM = "APPROVE_SUBJECT_EXAM"
    RETURN_SUBJECT_EXAM = "RETURN_SUBJECT_EXAM"
    ADD_CLASS_CANDIDATES = "ADD_CLASS_CANDIDATES"

    # Kế hoạch, phòng thi, mã đề, bàn giao (SUB-04, SUB-05)
    PLAN_CREATE = "PLAN_CREATE"
    PLAN_LIST = "PLAN_LIST"
    ROOM_ASSIGN = "ROOM_ASSIGN"
    CANDIDATE_IMPORT = "CANDIDATE_IMPORT"
    GENERATE_CODES = "GENERATE_CODES"
    ASSIGN_EXAM_CODES = "ASSIGN_EXAM_CODES"
    HANDOVER_CONFIRM = "HANDOVER_CONFIRM"
    LOCK_SESSION_CONFIG = "LOCK_SESSION_CONFIG"
    SESSION_LIST = "SESSION_LIST"

    # Coi thi & làm bài (SUB-06)
    PROCTOR_ASSIGN = "PROCTOR_ASSIGN"
    SESSION_OPEN = "SESSION_OPEN"
    SESSION_STATUS = "SESSION_STATUS"
    SESSION_CLOSE = "SESSION_CLOSE"
    INCIDENT_LOG = "INCIDENT_LOG"
    LIST_MY_EXAMS = "LIST_MY_EXAMS"
    JOIN_EXAM = "JOIN_EXAM"
    GET_EXAM_PAPER = "GET_EXAM_PAPER"
    SAVE_ANSWER = "SAVE_ANSWER"
    SYNC_ANSWERS = "SYNC_ANSWERS"
    FLAG_QUESTION = "FLAG_QUESTION"
    GET_PROGRESS = "GET_PROGRESS"
    SUBMIT_EXAM = "SUBMIT_EXAM"

    # Chấm điểm, kết quả, phúc khảo (SUB-07)
    GET_RESULT = "GET_RESULT"
    PUBLISH_RESULTS = "PUBLISH_RESULTS"
    APPROVE_RESULTS = "APPROVE_RESULTS"
    STATS_SCORE = "STATS_SCORE"
    REVIEW_REQUEST = "REVIEW_REQUEST"
    REVIEW_LIST = "REVIEW_LIST"
    REVIEW_PROCESS = "REVIEW_PROCESS"

    # Báo cáo, lưu trữ, nhật ký (SUB-08)
    ARCHIVE_BUILD = "ARCHIVE_BUILD"
    EXAM_HISTORY_LIST = "EXAM_HISTORY_LIST"
    AUDIT_LIST = "AUDIT_LIST"
    REPORT_EXPORT = "REPORT_EXPORT"
    PROCTOR_REPORT_EXPORT = "PROCTOR_REPORT_EXPORT"


class ProtocolError(Exception):
    """Lỗi giao thức có kèm mã lỗi chuẩn."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def recv_exact(sock: socket.socket, n: int) -> bytes:
    """Đọc chính xác n byte từ TCP socket; ném ConnectionError nếu đối tác đóng."""
    if n < 0:
        raise ValueError("Số byte cần đọc không được âm")
    if n == 0:
        return b""
    buf = bytearray()
    while len(buf) < n:
        part = sock.recv(n - len(buf))
        if not part:
            raise ConnectionError("Đối tác đã đóng kết nối")
        buf.extend(part)
    return bytes(buf)


def send_frame(sock: socket.socket, ftype: int, payload: bytes) -> int:
    """Đóng gói và gửi 1 khung TCP: [4B length BE][1B type][payload]. Trả về tổng số byte gửi."""
    if ftype not in (FRAME_JSON, FRAME_FILE_CHUNK):
        raise ValueError(f"Loại khung không hợp lệ: {ftype}")
    total_len = len(payload) + 1
    if total_len > MAX_FRAME:
        raise ValueError(f"Gói tin vượt quá kích thước tối đa ({total_len} > {MAX_FRAME})")
    frame = _HEADER_STRUCT.pack(total_len, ftype) + payload
    sock.sendall(frame)
    return len(frame)


def recv_frame(sock: socket.socket) -> tuple[int, bytes]:
    """Đọc và kiểm tra 1 khung TCP. Trả về (loại_khung, payload)."""
    raw_len = recv_exact(sock, 4)
    (length,) = _LEN_STRUCT.unpack(raw_len)
    if length < 1 or length > MAX_FRAME:
        raise ProtocolError(ERR.INVALID_PARAM, f"Độ dài khung không hợp lệ: {length}")
    body = recv_exact(sock, length)
    ftype = body[0]
    if ftype not in (FRAME_JSON, FRAME_FILE_CHUNK):
        raise ProtocolError(ERR.INVALID_PARAM, f"Loại khung không hỗ trợ: {ftype:#x}")
    return ftype, body[1:]


def pack_file_chunk(transfer_id: int, offset: int, data: bytes) -> bytes:
    """Đóng gói khối file nhị phân: [transfer_id 4B][offset 8B][dữ liệu]."""
    if len(data) > CHUNK_SIZE:
        raise ValueError(f"Khối file vượt quá CHUNK_SIZE ({len(data)} > {CHUNK_SIZE})")
    return _CHUNK_HEADER_STRUCT.pack(transfer_id, offset) + data


def unpack_file_chunk(payload: bytes) -> tuple[int, int, bytes]:
    """Giải gói khối file nhị phân thành (transfer_id, offset, data)."""
    if len(payload) < _CHUNK_HEADER_STRUCT.size:
        raise ProtocolError(ERR.INVALID_PARAM, "Khối file thiếu header")
    transfer_id, offset = _CHUNK_HEADER_STRUCT.unpack_from(payload, 0)
    return transfer_id, offset, payload[_CHUNK_HEADER_STRUCT.size:]


def encode_msg(msg: dict[str, Any]) -> bytes:
    """Mã hóa dict thành JSON UTF-8."""
    return json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def decode_msg(raw: bytes, require_request_fields: bool = True) -> dict[str, Any]:
    """Giải mã bytes JSON UTF-8 và kiểm tra các trường bắt buộc."""
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(ERR.INVALID_PARAM, f"JSON không hợp lệ: {exc}") from exc

    if not isinstance(obj, dict):
        raise ProtocolError(ERR.INVALID_PARAM, "Bản tin phải là đối tượng JSON")

    if obj.get("v") != PROTOCOL_VERSION:
        raise ProtocolError(ERR.INVALID_PARAM, "Sai phiên bản giao thức (v)")
    if not obj.get("req_id") or not isinstance(obj.get("req_id"), str):
        raise ProtocolError(ERR.INVALID_PARAM, "Thiếu req_id hợp lệ")

    if require_request_fields:
        if not obj.get("action") or not isinstance(obj.get("action"), str):
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu action hợp lệ")
        data = obj.get("data")
        if data is not None and not isinstance(data, dict):
            raise ProtocolError(ERR.INVALID_PARAM, "Trường data phải là object")

    return obj


def new_req_id(prefix: str = "req") -> str:
    """Sinh mã định danh yêu cầu duy nhất."""
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def make_request(
    action: str,
    data: dict[str, Any] | None = None,
    token: str | None = None,
    req_id: str | None = None,
) -> dict[str, Any]:
    """Tạo bản tin yêu cầu chuẩn Client -> Server."""
    return {
        "v": PROTOCOL_VERSION,
        "req_id": req_id or new_req_id("c"),
        "action": action,
        "token": token,
        "data": data if data is not None else {},
    }


def make_response(
    req_id: str,
    status: str = "OK",
    code: int = ERR.OK,
    message: str = "OK",
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Tạo bản tin phản hồi chuẩn Server -> Client."""
    return {
        "v": PROTOCOL_VERSION,
        "req_id": req_id,
        "status": status,
        "code": code,
        "message": message,
        "data": data if data is not None else {},
    }


def make_error(
    req_id: str,
    code: int,
    message: str,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Tạo bản tin lỗi chuẩn."""
    return make_response(req_id=req_id, status="ERROR", code=code, message=message, data=data)


def make_push(event: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    """Tạo bản tin đẩy chủ động từ Server -> Client (ví dụ FORCE_SUBMIT, SERVER_SHUTDOWN)."""
    return {
        "v": PROTOCOL_VERSION,
        "req_id": new_req_id("push"),
        "status": "PUSH",
        "action": event,
        "code": ERR.OK,
        "message": event,
        "data": data if data is not None else {},
    }
