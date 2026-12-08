"""Quản lý truyền file hai chiều theo khối 64 KB và kiểm tra SHA-256."""

from __future__ import annotations

import logging
import os
import socket
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from common.constants import ALLOWED_UPLOAD_EXT, CHUNK_SIZE, MAX_UPLOAD_SIZE, UPLOADS_DIR
from common.protocol import (
    ACTIONS,
    ERR,
    FRAME_FILE_CHUNK,
    FRAME_JSON,
    ProtocolError,
    encode_msg,
    make_push,
    pack_file_chunk,
    send_frame,
    unpack_file_chunk,
)
from common.utils import sanitize_filename, sha256_file

logger = logging.getLogger("dau.server.file_transfer")


@dataclass
class UploadSession:
    """Trạng thái một phiên tải file lên Server."""

    transfer_id: int
    conn_id: str
    user_id: int
    original_name: str
    safe_name: str
    expected_size: int
    expected_sha256: str
    purpose: str
    params: dict[str, Any]
    part_path: Path
    final_path: Path
    file_obj: Any
    received_bytes: int = 0
    last_logged_pct: int = -1
    lock: threading.Lock = field(default_factory=threading.Lock)


class FileTransferManager:
    """Quản lý nhận file theo khối (Upload) và gửi file về Client (Download)."""

    def __init__(self, uploads_dir: Path = UPLOADS_DIR) -> None:
        self.uploads_dir = Path(uploads_dir)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._next_id = 1
        self._uploads: dict[int, UploadSession] = {}
        self._active_uploads_by_conn: dict[str, int] = {}
        self._max_active_uploads_per_conn = 2

    def _allocate_id(self) -> int:
        with self._lock:
            tid = self._next_id
            self._next_id = (self._next_id % 0xFFFFFFFF) + 1
            return tid

    def begin_upload(
        self,
        conn_id: str,
        user_id: int,
        name: str,
        size: int,
        sha256_hex: str,
        purpose: str,
        params: dict[str, Any] | None = None,
        requested_transfer_id: int | None = None,
    ) -> dict[str, Any]:
        """Khởi tạo phiên nhận file: kiểm tra tên file, phần mở rộng, dung lượng."""
        with self._lock:
            active = self._active_uploads_by_conn.get(conn_id, 0)
            if active >= self._max_active_uploads_per_conn:
                raise ProtocolError(ERR.INVALID_STATE, "Kết nối đã có quá nhiều phiên upload đang chạy")
        if not name or not isinstance(name, str):
            raise ProtocolError(ERR.FILE_BAD_FORMAT, "Thiếu tên file")
        try:
            safe_name = sanitize_filename(name)
        except ValueError as exc:
            raise ProtocolError(ERR.FILE_BAD_FORMAT, str(exc)) from exc

        ext = Path(safe_name).suffix.lower()
        if ext not in ALLOWED_UPLOAD_EXT:
            raise ProtocolError(
                ERR.FILE_BAD_FORMAT,
                f"Đuôi file '{ext}' không được phép (chỉ nhận {', '.join(sorted(ALLOWED_UPLOAD_EXT))})",
            )

        if not isinstance(size, int) or size < 0:
            raise ProtocolError(ERR.INVALID_PARAM, "Kích thước file không hợp lệ")
        if size > MAX_UPLOAD_SIZE:
            raise ProtocolError(
                ERR.FILE_TOO_LARGE,
                f"File vượt quá dung lượng tối đa {MAX_UPLOAD_SIZE // (1024 * 1024)} MB",
            )

        if not sha256_hex or not isinstance(sha256_hex, str) or len(sha256_hex) != 64:
            raise ProtocolError(ERR.INVALID_PARAM, "Checksum SHA-256 không hợp lệ")

        if not purpose or not isinstance(purpose, str):
            raise ProtocolError(ERR.INVALID_PARAM, "Thiếu mục đích truyền file (purpose)")

        tid = requested_transfer_id if isinstance(requested_transfer_id, int) and requested_transfer_id > 0 else self._allocate_id()
        with self._lock:
            while tid in self._uploads:
                tid = self._allocate_id()

            unique_prefix = uuid.uuid4().hex[:10]
            part_path = self.uploads_dir / f"{unique_prefix}_{tid}.part"
            final_path = self.uploads_dir / f"{unique_prefix}_{safe_name}"
            file_obj = open(part_path, "wb")
            session = UploadSession(
                transfer_id=tid,
                conn_id=conn_id,
                user_id=user_id,
                original_name=name,
                safe_name=safe_name,
                expected_size=size,
                expected_sha256=sha256_hex.lower(),
                purpose=purpose,
                params=params or {},
                part_path=part_path,
                final_path=final_path,
                file_obj=file_obj,
            )
            self._uploads[tid] = session
            self._active_uploads_by_conn[conn_id] = self._active_uploads_by_conn.get(conn_id, 0) + 1

        logger.info(
            "Bắt đầu nhận file transfer_id=%s name=%s size=%s purpose=%s conn=%s",
            tid, safe_name, size, purpose, conn_id,
        )
        return {"transfer_id": tid, "chunk_size": CHUNK_SIZE}

    def receive_chunk(self, conn_id: str, payload: bytes) -> tuple[int, int, int]:
        """Ghi 1 khối file nhị phân vào file .part. Trả về (transfer_id, received, expected)."""
        transfer_id, offset, data = unpack_file_chunk(payload)
        with self._lock:
            session = self._uploads.get(transfer_id)
        if not session:
            raise ProtocolError(ERR.FILE_NOT_FOUND, f"Không tìm thấy phiên truyền file {transfer_id}")
        if session.conn_id != conn_id:
            raise ProtocolError(ERR.FORBIDDEN, "Phiên truyền file không thuộc kết nối này")

        with session.lock:
            if offset < 0 or offset + len(data) > session.expected_size:
                raise ProtocolError(ERR.FILE_TOO_LARGE, "Khối dữ liệu vượt quá kích thước đã khai báo")
            session.file_obj.seek(offset)
            session.file_obj.write(data)
            session.received_bytes += len(data)
            if session.expected_size > 0:
                pct = min(100, int((session.received_bytes * 100) / session.expected_size))
                if pct >= session.last_logged_pct + 20 or pct == 100:
                    session.last_logged_pct = pct
                    logger.info(
                        "Nhận file transfer_id=%s: %d%% (%d/%d bytes)",
                        transfer_id, pct, session.received_bytes, session.expected_size,
                    )
            return transfer_id, session.received_bytes, session.expected_size

    def finish_upload(
        self,
        conn_id: str,
        transfer_id: int,
        processor: Callable[[UploadSession], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Đóng file .part, kiểm tra dung lượng + SHA-256, đổi tên và gọi hàm xử lý nghiệp vụ."""
        with self._lock:
            session = self._uploads.get(transfer_id)
        if not session:
            raise ProtocolError(ERR.FILE_NOT_FOUND, f"Không tìm thấy phiên truyền file {transfer_id}")
        if session.conn_id != conn_id:
            raise ProtocolError(ERR.FORBIDDEN, "Phiên truyền file không thuộc kết nối này")

        with self._lock:
            self._uploads.pop(transfer_id, None)
            remaining = max(0, self._active_uploads_by_conn.get(conn_id, 1) - 1)
            if remaining:
                self._active_uploads_by_conn[conn_id] = remaining
            else:
                self._active_uploads_by_conn.pop(conn_id, None)

        with session.lock:
            try:
                session.file_obj.flush()
                session.file_obj.close()
            except OSError:
                pass

            actual_size = session.part_path.stat().st_size if session.part_path.exists() else -1
            if actual_size != session.expected_size:
                self._safe_unlink(session.part_path)
                raise ProtocolError(
                    ERR.FILE_BAD_CHECKSUM,
                    f"Thiếu dữ liệu file: nhận {actual_size} bytes, mong đợi {session.expected_size} bytes",
                )

            actual_sha = sha256_file(session.part_path).lower()
            if actual_sha != session.expected_sha256:
                self._safe_unlink(session.part_path)
                logger.warning(
                    "Sai checksum file transfer_id=%s expected=%s actual=%s",
                    transfer_id, session.expected_sha256, actual_sha,
                )
                raise ProtocolError(ERR.FILE_BAD_CHECKSUM, "File sai checksum SHA-256")

            os.replace(session.part_path, session.final_path)

        logger.info(
            "Hoàn tất nhận file transfer_id=%s path=%s sha256=%s",
            transfer_id, session.final_path.name, actual_sha[:12],
        )

        result: dict[str, Any] = {
            "transfer_id": transfer_id,
            "file_name": session.safe_name,
            "saved_path": str(session.final_path),
            "size": actual_size,
            "sha256": actual_sha,
            "purpose": session.purpose,
        }
        if processor is not None:
            proc_result = processor(session)
            result.update(proc_result)
        self._safe_unlink(session.final_path)
        return result

    def cleanup_connection(self, conn_id: str) -> None:
        """Dọn dẹp các phiên upload dở dang khi Client ngắt kết nối."""
        with self._lock:
            stale = [tid for tid, s in self._uploads.items() if s.conn_id == conn_id]
            sessions = [self._uploads.pop(tid) for tid in stale]
        for s in sessions:
            try:
                s.file_obj.close()
            except OSError:
                pass
            self._safe_unlink(s.part_path)
            self._safe_unlink(s.final_path)
        with self._lock:
            self._active_uploads_by_conn.pop(conn_id, None)

    @staticmethod
    def _safe_unlink(path: Path) -> None:
        try:
            if path.exists():
                path.unlink()
        except OSError:
            pass

    def stream_file_to_socket(
        self,
        sock: socket.socket,
        send_lock: threading.Lock,
        file_path: Path,
        purpose: str = "REPORT_EXPORT",
        transfer_id: int | None = None,
    ) -> tuple[int, int, str]:
        """Gửi file từ Server -> Client qua socket theo đúng khung FILE_BEGIN / 0x02 / FILE_END.

        Trả về (transfer_id, tổng_bytes_gửi, sha256).
        """
        file_path = Path(file_path)
        size = file_path.stat().st_size
        digest = sha256_file(file_path)
        tid = transfer_id or self._allocate_id()
        total_wire_bytes = 0

        begin_push = make_push(
            ACTIONS.FILE_BEGIN,
            {
                "transfer_id": tid,
                "name": file_path.name,
                "size": size,
                "sha256": digest,
                "purpose": purpose,
            },
        )
        with send_lock:
            total_wire_bytes += send_frame(sock, FRAME_JSON, encode_msg(begin_push))
            offset = 0
            with open(file_path, "rb") as f:
                while True:
                    chunk = f.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    total_wire_bytes += send_frame(
                        sock, FRAME_FILE_CHUNK, pack_file_chunk(tid, offset, chunk)
                    )
                    offset += len(chunk)
            end_push = make_push(
                ACTIONS.FILE_END,
                {
                    "transfer_id": tid,
                    "name": file_path.name,
                    "size": size,
                    "sha256": digest,
                    "purpose": purpose,
                },
            )
            total_wire_bytes += send_frame(sock, FRAME_JSON, encode_msg(end_push))

        logger.info("Đã gửi file về Client transfer_id=%s name=%s size=%s", tid, file_path.name, size)
        return tid, total_wire_bytes, digest
