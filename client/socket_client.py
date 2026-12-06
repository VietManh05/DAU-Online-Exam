"""TCP Socket Client đồng bộ theo req_id, heartbeat PING, tự kết nối lại và truyền file."""

from __future__ import annotations

import json
import logging
import os
import socket
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from common.constants import (
    CHUNK_SIZE,
    CLIENT_REQUEST_TIMEOUT_SEC,
    CONNECT_TIMEOUT_SEC,
    DEFAULT_CLIENT_HOST,
    HEARTBEAT_SEC,
    PORT,
    RECONNECT_BACKOFF_STEPS,
    SOCKET_TIMEOUT_SEC,
)
from common.protocol import (
    ACTIONS,
    ERR,
    FRAME_FILE_CHUNK,
    FRAME_JSON,
    ProtocolError,
    decode_msg,
    encode_msg,
    make_request,
    pack_file_chunk,
    recv_frame,
    send_frame,
    unpack_file_chunk,
)
from common.utils import sha256_file

logger = logging.getLogger("dau.client.socket")

CONFIG_DIR = Path.home() / ".dau_exam"
CONFIG_FILE = CONFIG_DIR / "client_config.json"


def load_client_config() -> dict[str, Any]:
    """Đọc cấu hình IP/Port lưu lần trước."""
    try:
        if CONFIG_FILE.exists():
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {"host": DEFAULT_CLIENT_HOST, "port": PORT}


def save_client_config(host: str, port: int) -> None:
    """Lưu IP/Port Server vừa kết nối thành công."""
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps({"host": host, "port": int(port)}, indent=2), encoding="utf-8")
    except Exception:
        pass


class ClientError(Exception):
    """Lỗi nghiệp vụ hoặc giao thức do Server trả về."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class _PendingRequest:
    event: threading.Event = field(default_factory=threading.Event)
    response: dict[str, Any] | None = None
    error: Exception | None = None


@dataclass
class _IncomingDownload:
    transfer_id: int
    part_path: Path
    file_obj: Any = None
    expected_size: int = 0
    expected_sha256: str = ""
    received_bytes: int = 0
    done_event: threading.Event = field(default_factory=threading.Event)
    error: str | None = None


class SocketClient:
    """TCP Client đa luồng: ghép req_id, heartbeat, auto-reconnect, truyền file hai chiều."""

    def __init__(
        self,
        on_connection_change: Callable[[bool, str], None] | None = None,
        on_ping_update: Callable[[int | None, str], None] | None = None,
        on_push: Callable[[str, dict[str, Any]], None] | None = None,
        on_reconnected: Callable[[bool], None] | None = None,
        on_session_expired: Callable[[str], None] | None = None,
    ) -> None:
        self.on_connection_change = on_connection_change
        self.on_ping_update = on_ping_update
        self.on_push = on_push
        self.on_reconnected = on_reconnected
        self.on_session_expired = on_session_expired

        self.host: str = DEFAULT_CLIENT_HOST
        self.port: int = PORT
        self.token: str | None = None
        self.user: dict[str, Any] | None = None
        self.auto_reconnect: bool = True

        self._sock: socket.socket | None = None
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._connected = threading.Event()
        self._manual_close = threading.Event()
        self._reconnecting = threading.Event()

        self._pending: dict[str, _PendingRequest] = {}
        self._pending_lock = threading.Lock()

        self._downloads: dict[int, _IncomingDownload] = {}
        self._downloads_lock = threading.Lock()
        self._download_progress_cbs: dict[int, Callable[[int, int], None]] = {}

        self._recv_thread: threading.Thread | None = None
        self._hb_thread: threading.Thread | None = None
        self.last_ping_ms: int | None = None
        self.last_server_time: str = ""

    @property
    def is_connected(self) -> bool:
        return self._connected.is_set()

    def connect(self, host: str, port: int, timeout: float = CONNECT_TIMEOUT_SEC) -> dict[str, Any]:
        """Kết nối TCP tới Server và gọi GET_SERVER_INFO."""
        self.host = host.strip()
        self.port = int(port)
        self._manual_close.clear()
        self._open_socket(timeout=timeout)
        info = self.request(ACTIONS.GET_SERVER_INFO, {}, timeout=timeout, include_token=False)
        self.last_server_time = info.get("server_time", "")
        return info

    def _open_socket(self, timeout: float = CONNECT_TIMEOUT_SEC) -> None:
        self._close_socket_only()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect((self.host, self.port))
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            sock.settimeout(SOCKET_TIMEOUT_SEC)
        except OSError:
            try:
                sock.close()
            except OSError:
                pass
            raise

        with self._state_lock:
            self._sock = sock
            self._connected.set()

        self._recv_thread = threading.Thread(target=self._recv_loop, args=(sock,), name="ClientRecv", daemon=True)
        self._recv_thread.start()

        if self._hb_thread is None or not self._hb_thread.is_alive():
            self._hb_thread = threading.Thread(target=self._heartbeat_loop, name="ClientHeartbeat", daemon=True)
            self._hb_thread.start()

        self._notify_conn(True, f"Đã kết nối {self.host}:{self.port}")

    def disconnect(self) -> None:
        """Ngắt kết nối chủ động (không tự kết nối lại)."""
        self._manual_close.set()
        self.token = None
        self.user = None
        self._close_socket_only()
        self._notify_conn(False, "Đã ngắt kết nối")

    def _close_socket_only(self) -> None:
        with self._state_lock:
            sock = self._sock
            self._sock = None
            self._connected.clear()

        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

        # Đánh thức mọi request đang chờ để tránh treo
        with self._pending_lock:
            pending_list = list(self._pending.values())
            self._pending.clear()
        for p in pending_list:
            p.error = ConnectionError("Mất kết nối tới Server")
            p.event.set()

    def request(
        self,
        action: str,
        data: dict[str, Any] | None = None,
        timeout: float = CLIENT_REQUEST_TIMEOUT_SEC,
        include_token: bool = True,
    ) -> dict[str, Any]:
        """Gửi 1 yêu cầu JSON và chờ phản hồi cùng req_id."""
        with self._state_lock:
            sock = self._sock
            if not self._connected.is_set() or sock is None:
                raise ConnectionError("Chưa kết nối tới Server")

        tok = self.token if include_token else None
        msg = make_request(action=action, data=data or {}, token=tok)
        req_id = msg["req_id"]
        waiter = _PendingRequest()

        with self._pending_lock:
            self._pending[req_id] = waiter

        try:
            raw = encode_msg(msg)
            with self._send_lock:
                send_frame(sock, FRAME_JSON, raw)
        except Exception as exc:
            with self._pending_lock:
                self._pending.pop(req_id, None)
            self._handle_disconnect("Mất kết nối khi gửi gói tin")
            raise ConnectionError(f"Không gửi được gói tin: {exc}") from exc

        if not waiter.event.wait(timeout=timeout):
            with self._pending_lock:
                self._pending.pop(req_id, None)
            raise TimeoutError(f"Quá thời gian chờ phản hồi cho {action}")

        if waiter.error is not None:
            raise waiter.error

        resp = waiter.response or {}
        if resp.get("status") != "OK":
            raise ClientError(int(resp.get("code", ERR.GENERAL)), str(resp.get("message", "Lỗi không xác định")))
        return resp.get("data") or {}

    def login(self, username: str, password: str) -> dict[str, Any]:
        res = self.request(ACTIONS.LOGIN, {"username": username, "password": password}, include_token=False)
        self.token = res["token"]
        self.user = res["user"]
        self.last_server_time = res.get("server_time", "")
        return res

    def logout(self) -> None:
        try:
            if self.is_connected and self.token:
                self.request(ACTIONS.LOGOUT, {}, timeout=3.0)
        except Exception:
            pass
        finally:
            self.token = None
            self.user = None

    def upload_file(
        self,
        file_path: str | Path,
        purpose: str,
        params: dict[str, Any] | None = None,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Gửi file theo từng khối 64 KB + kiểm tra SHA-256 lên Server."""
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Không tìm thấy file: {path}")

        size = path.stat().st_size
        digest = sha256_file(path)
        begin_res = self.request(
            ACTIONS.FILE_BEGIN,
            {
                "name": path.name,
                "size": size,
                "sha256": digest,
                "purpose": purpose,
                "params": params or {},
            },
        )
        tid = int(begin_res["transfer_id"])

        with self._state_lock:
            sock = self._sock
            if not sock:
                raise ConnectionError("Mất kết nối khi truyền file")

        offset = 0
        with open(path, "rb") as f:
            while True:
                chunk = f.read(CHUNK_SIZE)
                if not chunk:
                    break
                payload = pack_file_chunk(tid, offset, chunk)
                with self._send_lock:
                    send_frame(sock, FRAME_FILE_CHUNK, payload)
                offset += len(chunk)
                if progress_cb:
                    progress_cb(offset, size)

        return self.request(ACTIONS.FILE_END, {"transfer_id": tid}, timeout=60.0)

    def download_report(
        self,
        action: str,
        data: dict[str, Any],
        dest_path: str | Path,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> Path:
        """Gửi lệnh xuất báo cáo và nhận file Server stream ngược lại qua TCP socket."""
        res = self.request(action, data, timeout=30.0)
        tid = int(res["transfer_id"])
        file_name = str(res["file_name"])

        if progress_cb:
            with self._downloads_lock:
                self._download_progress_cbs[tid] = progress_cb

        dl = self._get_or_create_download(tid)
        if not dl.done_event.wait(timeout=60.0):
            with self._downloads_lock:
                self._downloads.pop(tid, None)
                self._download_progress_cbs.pop(tid, None)
            raise TimeoutError("Hết thời gian chờ nhận file từ Server")

        with self._downloads_lock:
            self._downloads.pop(tid, None)
            self._download_progress_cbs.pop(tid, None)

        if dl.error:
            try:
                if dl.part_path.exists():
                    dl.part_path.unlink()
            except OSError:
                pass
            raise ClientError(ERR.FILE_BAD_CHECKSUM, dl.error)

        dest = Path(dest_path)
        if dest.is_dir():
            dest = dest / file_name
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(dl.part_path, dest)
        return dest

    def _get_or_create_download(self, tid: int) -> _IncomingDownload:
        with self._downloads_lock:
            dl = self._downloads.get(tid)
            if dl is None:
                fd, tmp_name = tempfile.mkstemp(prefix=f"dau_dl_{tid}_", suffix=".part")
                os.close(fd)
                dl = _IncomingDownload(transfer_id=tid, part_path=Path(tmp_name))
                self._downloads[tid] = dl
            return dl

    def _recv_loop(self, sock: socket.socket) -> None:
        while not self._manual_close.is_set():
            try:
                ftype, payload = recv_frame(sock)
            except socket.timeout:
                continue
            except (ConnectionError, OSError, ProtocolError, ValueError):
                break

            if ftype == FRAME_FILE_CHUNK:
                self._handle_download_chunk(payload)
                continue

            try:
                msg = decode_msg(payload, require_request_fields=False)
            except ProtocolError:
                continue

            if msg.get("status") == "PUSH":
                self._handle_push(msg)
                continue

            req_id = msg.get("req_id")
            with self._pending_lock:
                waiter = self._pending.pop(req_id, None)
            if waiter is not None:
                waiter.response = msg
                waiter.event.set()

        if not self._manual_close.is_set():
            self._handle_disconnect("Mất kết nối tới Server")

    def _handle_push(self, msg: dict[str, Any]) -> None:
        action = msg.get("action", "")
        data = msg.get("data") or {}
        if action == ACTIONS.FILE_BEGIN:
            tid = int(data["transfer_id"])
            dl = self._get_or_create_download(tid)
            dl.expected_size = int(data["size"])
            dl.expected_sha256 = str(data["sha256"]).lower()
            dl.file_obj = open(dl.part_path, "wb")
            return

        if action == ACTIONS.FILE_END:
            tid = int(data["transfer_id"])
            dl = self._get_or_create_download(tid)
            if dl.file_obj:
                dl.file_obj.flush()
                dl.file_obj.close()
                dl.file_obj = None
            actual_sha = sha256_file(dl.part_path).lower()
            if actual_sha != dl.expected_sha256:
                dl.error = "File tải về sai checksum SHA-256"
            dl.done_event.set()
            return

        if action in ("SESSION_KICKED", ACTIONS.SERVER_SHUTDOWN):
            if action == "SESSION_KICKED":
                self.auto_reconnect = False
                self.token = None
            if self.on_push:
                self.on_push(action, data)
            return

        if self.on_push:
            self.on_push(action, data)

    def _handle_download_chunk(self, payload: bytes) -> None:
        try:
            tid, offset, chunk_data = unpack_file_chunk(payload)
        except ProtocolError:
            return
        with self._downloads_lock:
            dl = self._downloads.get(tid)
            cb = self._download_progress_cbs.get(tid)
        if dl and dl.file_obj:
            dl.file_obj.seek(offset)
            dl.file_obj.write(chunk_data)
            dl.received_bytes += len(chunk_data)
            if cb:
                cb(dl.received_bytes, dl.expected_size)

    def _handle_disconnect(self, reason: str) -> None:
        was_connected = self._connected.is_set()
        self._close_socket_only()
        if was_connected:
            self._notify_conn(False, reason)
        if self.auto_reconnect and not self._manual_close.is_set() and not self._reconnecting.is_set():
            self._reconnecting.set()
            threading.Thread(target=self._reconnect_loop, name="ClientReconnect", daemon=True).start()

    def _reconnect_loop(self) -> None:
        try:
            idx = 0
            while not self._manual_close.is_set() and self.auto_reconnect and not self._connected.is_set():
                wait_sec = RECONNECT_BACKOFF_STEPS[min(idx, len(RECONNECT_BACKOFF_STEPS) - 1)]
                idx += 1
                self._notify_conn(False, f"Mất kết nối — thử nối lại sau {wait_sec}s...")
                if self._manual_close.wait(wait_sec):
                    return
                try:
                    self._open_socket(timeout=CONNECT_TIMEOUT_SEC)
                    if self.token:
                        try:
                            res = self.request(ACTIONS.RESUME_SESSION, {"token": self.token}, include_token=False)
                            self.user = res["user"]
                            self.last_server_time = res.get("server_time", "")
                            if self.on_reconnected:
                                self.on_reconnected(True)
                            return
                        except ClientError as exc:
                            self.token = None
                            self.user = None
                            if self.on_session_expired:
                                self.on_session_expired(exc.message)
                            return
                    else:
                        if self.on_reconnected:
                            self.on_reconnected(False)
                        return
                except OSError:
                    continue
        finally:
            self._reconnecting.clear()

    def _heartbeat_loop(self) -> None:
        misses = 0
        while not self._manual_close.is_set():
            if self._manual_close.wait(HEARTBEAT_SEC):
                break
            if not self._connected.is_set():
                misses = 0
                continue
            t0 = time.perf_counter()
            try:
                res = self.request(ACTIONS.PING, {}, timeout=5.0, include_token=False)
                rtt_ms = int((time.perf_counter() - t0) * 1000)
                misses = 0
                self.last_ping_ms = rtt_ms
                self.last_server_time = res.get("server_time", "")
                if self.on_ping_update:
                    self.on_ping_update(rtt_ms, self.last_server_time)
            except Exception:
                misses += 1
                if self.on_ping_update:
                    self.on_ping_update(None, self.last_server_time)
                if misses >= 3:
                    misses = 0
                    self._handle_disconnect("Không nhận được phản hồi PING từ Server")

    def _notify_conn(self, connected: bool, detail: str) -> None:
        if self.on_connection_change:
            try:
                self.on_connection_change(connected, detail)
            except Exception:
                pass
