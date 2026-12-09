"""TCP Socket Server đa luồng tự lập trình (không HTTP/API/microservice)."""

from __future__ import annotations

import logging
import socket
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from common.constants import (
    CLIENT_DEAD_MULTIPLIER,
    DEFAULT_HOST,
    HEARTBEAT_SEC,
    PORT,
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
    make_error,
    make_push,
    make_response,
    recv_frame,
    send_frame,
)
from common.utils import now_vn_hms
from server.db_manager import DatabaseManager
from server.file_transfer import FileTransferManager
from server.router import RequestContext, Router
from server.session_middleware import SessionManager

logger = logging.getLogger("dau.server.socket")


@dataclass
class ClientConnection:
    """Thông tin một kết nối Client đang hoạt động."""

    conn_id: str
    sock: socket.socket
    ip: str
    port: int
    connected_at: str
    last_seen_ts: float
    last_seen_str: str
    user_id: int | None = None
    username: str = "(chưa đăng nhập)"
    role: str = "-"
    status: str = "Đã kết nối"
    bytes_in: int = 0
    bytes_out: int = 0
    packets_in: int = 0
    packets_out: int = 0
    send_lock: threading.Lock = field(default_factory=threading.Lock)


class SocketServer:
    """TCP Server đa luồng: mỗi Client một daemon thread, quản lý kết nối & log gói tin."""

    def __init__(
        self,
        db: DatabaseManager,
        host: str = DEFAULT_HOST,
        port: int = PORT,
        on_packet_log: Callable[[str], None] | None = None,
        on_state_change: Callable[[], None] | None = None,
    ) -> None:
        self.db = db
        self.host = host
        self.port = port
        self.on_packet_log = on_packet_log
        self.on_state_change = on_state_change

        self.sessions = SessionManager()
        self.file_manager = FileTransferManager()
        self.router = Router(db, self.sessions, self.file_manager)

        self._lock = threading.Lock()
        self._connections: dict[str, ClientConnection] = {}
        self._listen_sock: socket.socket | None = None
        self._accept_thread: threading.Thread | None = None
        self._running = threading.Event()
        self.total_packets_in = 0
        self.total_packets_out = 0

    @property
    def is_running(self) -> bool:
        return self._running.is_set()

    def start(self, port: int | None = None) -> None:
        """Khởi động socket lắng nghe và thread accept()."""
        if self._running.is_set():
            return
        if port is not None:
            self.port = int(port)

        self.db.init_schema()

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.host, self.port))
        sock.listen(100)
        sock.settimeout(1.0)
        # Cập nhật port thực tế (hữu ích khi truyền port=0 trong test)
        self.port = sock.getsockname()[1]

        self._listen_sock = sock
        self._running.set()
        self._accept_thread = threading.Thread(target=self._accept_loop, name="TCPAcceptLoop", daemon=True)
        self._accept_thread.start()

        msg = f"{now_vn_hms()} | SERVER | Bắt đầu lắng nghe TCP tại {self.host}:{self.port}"
        logger.info(msg)
        self._emit_log(msg)
        self._emit_state()

    def stop(self) -> None:
        """Dừng sạch Server: thông báo SERVER_SHUTDOWN tới các Client và đóng mọi socket."""
        if not self._running.is_set() and self._listen_sock is None:
            return
        self._running.clear()

        # Đóng listener trước để thoát accept()
        if self._listen_sock is not None:
            try:
                self._listen_sock.close()
            except OSError:
                pass
            self._listen_sock = None

        with self._lock:
            conns = list(self._connections.values())

        shutdown_bytes = encode_msg(make_push(ACTIONS.SERVER_SHUTDOWN, {"reason": "Server đã dừng"}))
        for conn in conns:
            try:
                with conn.send_lock:
                    send_frame(conn.sock, FRAME_JSON, shutdown_bytes)
            except OSError:
                pass
            try:
                conn.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                conn.sock.close()
            except OSError:
                pass

        if self._accept_thread and self._accept_thread.is_alive():
            self._accept_thread.join(timeout=2.0)
        self._accept_thread = None

        msg = f"{now_vn_hms()} | SERVER | Đã dừng lắng nghe cổng {self.port}"
        logger.info(msg)
        self._emit_log(msg)
        self._emit_state()

    def _accept_loop(self) -> None:
        while self._running.is_set() and self._listen_sock is not None:
            try:
                client_sock, addr = self._listen_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            try:
                client_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                client_sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                client_sock.settimeout(SOCKET_TIMEOUT_SEC)
            except OSError:
                pass

            conn_id = uuid.uuid4().hex[:10]
            now_str = now_vn_hms()
            conn = ClientConnection(
                conn_id=conn_id,
                sock=client_sock,
                ip=addr[0],
                port=addr[1],
                connected_at=now_str,
                last_seen_ts=time.time(),
                last_seen_str=now_str,
            )
            with self._lock:
                self._connections[conn_id] = conn

            self._emit_log(f"{now_str} | {addr[0]}:{addr[1]} | + KẾT NỐI MỚI (conn={conn_id})")
            self._emit_state()

            t = threading.Thread(
                target=self._client_worker,
                args=(conn,),
                name=f"Client-{addr[0]}:{addr[1]}",
                daemon=True,
            )
            t.start()

    def _client_worker(self, conn: ClientConnection) -> None:
        peer = f"{conn.ip}:{conn.port}"
        try:
            while self._running.is_set():
                try:
                    ftype, payload = recv_frame(conn.sock)
                except socket.timeout:
                    logger.info("Client %s hết thời gian chờ đọc (%ss), đóng kết nối", peer, SOCKET_TIMEOUT_SEC)
                    self._emit_log(f"{now_vn_hms()} | {peer} | ! TIMEOUT đọc gói tin -> đóng kết nối")
                    break
                except (ConnectionError, OSError):
                    break
                except (ProtocolError, ValueError) as exc:
                    logger.warning("Gói tin không hợp lệ từ %s: %s", peer, exc)
                    self._emit_log(f"{now_vn_hms()} | {peer} | ! GÓI XẤU ({exc}) -> đóng kết nối")
                    break

                frame_wire_len = 5 + len(payload)
                now_ts = time.time()
                now_str = now_vn_hms()
                with self._lock:
                    conn.last_seen_ts = now_ts
                    conn.last_seen_str = now_str
                    conn.bytes_in += frame_wire_len
                    conn.packets_in += 1
                    self.total_packets_in += 1

                if ftype == FRAME_FILE_CHUNK:
                    try:
                        tid, rec, exp = self.file_manager.receive_chunk(conn.conn_id, payload)
                        if rec == exp or rec % (512 * 1024) < len(payload):
                            self._emit_log(
                                f"{now_str} | {peer} | <- NHẬN FILE CHUNK tid={tid} ({rec}/{exp} B)"
                            )
                    except ProtocolError as exc:
                        self._emit_log(f"{now_str} | {peer} | ! LỖI KHỐI FILE: {exc.message}")
                        break
                    continue

                # FRAME_JSON
                req_id = "unknown"
                action = "INVALID"
                try:
                    req = decode_msg(payload, require_request_fields=True)
                    req_id = req["req_id"]
                    action = req["action"]
                except ProtocolError as exc:
                    err_resp = make_error(req_id, exc.code, exc.message)
                    self._send_json_response(conn, err_resp)
                    self._emit_log(f"{now_str} | {peer} | <- NHẬN JSON LỖI ({frame_wire_len} B) | -> TRẢ ERROR {exc.code}")
                    continue

                if action != ACTIONS.PING:
                    self._emit_log(f"{now_str} | {peer} | <- NHẬN {action} ({frame_wire_len} B)")

                ctx = RequestContext(
                    conn_id=conn.conn_id,
                    ip_addr=conn.ip,
                    port=conn.port,
                    online_user_ids_fn=self.get_online_user_ids,
                    kick_conn_fn=self.kick_connection,
                    notify_user_fn=self.send_push_to_user,
                    server_port=self.port,
                    server_snapshot_fn=self.get_snapshot,
                )

                try:
                    result_data = self.router.dispatch(req, ctx)
                    resp = make_response(req_id=req_id, status="OK", code=ERR.OK, message="OK", data=result_data)
                except ProtocolError as exc:
                    resp = make_error(req_id=req_id, code=exc.code, message=exc.message)
                except Exception as exc:
                    logger.exception("Lỗi không mong đợi khi xử lý %s từ %s", action, peer)
                    if isinstance(exc, (ValueError, TypeError)):
                        resp = make_error(req_id=req_id, code=ERR.INVALID_PARAM, message="Tham số yêu cầu không hợp lệ")
                    else:
                        resp = make_error(req_id=req_id, code=ERR.SERVER_ERROR, message="Lỗi máy chủ nội bộ")

                # Cập nhật thông tin user trên bảng kết nối
                self._sync_conn_identity(conn, action, ctx)

                sent_bytes = self._send_json_response(conn, resp)
                if action != ACTIONS.PING:
                    self._emit_log(
                        f"{now_vn_hms()} | {peer} | -> TRẢ {resp['status']}({resp['code']}) {action} ({sent_bytes} B)"
                    )

                # Nếu handler tạo file xuất báo cáo -> stream file về Client
                if ctx.post_send_file and resp["status"] == "OK":
                    fpath, tid, purpose = ctx.post_send_file
                    try:
                        _, file_wire_bytes, _ = self.file_manager.stream_file_to_socket(
                            conn.sock, conn.send_lock, fpath, purpose=purpose, transfer_id=tid
                        )
                        with self._lock:
                            conn.bytes_out += file_wire_bytes
                            conn.packets_out += 1
                            self.total_packets_out += 1
                        self._emit_log(
                            f"{now_vn_hms()} | {peer} | -> GỬI FILE {fpath.name} ({file_wire_bytes} B)"
                        )
                    except OSError as exc:
                        logger.warning("Không gửi được file về %s: %s", peer, exc)

                if action != ACTIONS.PING:
                    self._emit_state()
        finally:
            self.file_manager.cleanup_connection(conn.conn_id)
            self.db.close_thread_connection()
            with self._lock:
                self._connections.pop(conn.conn_id, None)
            try:
                conn.sock.close()
            except OSError:
                pass
            self._emit_log(f"{now_vn_hms()} | {peer} | - NGẮT KẾT NỐI ({conn.username})")
            self._emit_state()

    def _sync_conn_identity(self, conn: ClientConnection, action: str, ctx: RequestContext) -> None:
        with self._lock:
            if action == ACTIONS.LOGOUT:
                conn.user_id = None
                conn.username = "(chưa đăng nhập)"
                conn.role = "-"
                conn.status = "Đã đăng xuất"
            elif ctx.bound_session is not None:
                conn.user_id = ctx.bound_session.user_id
                conn.username = ctx.bound_session.username
                conn.role = ctx.bound_session.role
                if action in (ACTIONS.JOIN_EXAM, ACTIONS.SAVE_ANSWER, ACTIONS.GET_EXAM_PAPER):
                    conn.status = "Đang thi"
                elif action == ACTIONS.SUBMIT_EXAM:
                    conn.status = "Đã nộp bài"
                elif conn.status in ("Đã kết nối", "Đã đăng xuất"):
                    conn.status = "Trực tuyến"

    def _send_json_response(self, conn: ClientConnection, msg: dict[str, Any]) -> int:
        raw = encode_msg(msg)
        try:
            with conn.send_lock:
                sent = send_frame(conn.sock, FRAME_JSON, raw)
            with self._lock:
                conn.bytes_out += sent
                conn.packets_out += 1
                self.total_packets_out += 1
            return sent
        except OSError:
            return 0

    def kick_connection(self, conn_id: str, reason: str) -> None:
        """Ngắt kết nối cũ khi tài khoản đăng nhập từ máy khác."""
        with self._lock:
            conn = self._connections.get(conn_id)
        if not conn:
            return
        try:
            push = encode_msg(make_push("SESSION_KICKED", {"reason": reason}))
            with conn.send_lock:
                send_frame(conn.sock, FRAME_JSON, push)
        except OSError:
            pass
        try:
            conn.sock.shutdown(socket.SHUT_RDWR)
            conn.sock.close()
        except OSError:
            pass

    def send_push_to_user(self, user_id: int, event: str, data: dict[str, Any]) -> None:
        """Đẩy bản tin chủ động tới các kết nối đang đăng nhập của user_id."""
        with self._lock:
            targets = [c for c in self._connections.values() if c.user_id == user_id]
        raw = encode_msg(make_push(event, data))
        for conn in targets:
            try:
                with conn.send_lock:
                    sent = send_frame(conn.sock, FRAME_JSON, raw)
                with self._lock:
                    conn.bytes_out += sent
                    conn.packets_out += 1
                    self.total_packets_out += 1
                self._emit_log(f"{now_vn_hms()} | {conn.ip}:{conn.port} | -> ĐẨY {event}")
            except OSError:
                pass

    def prune_stale_connections(self) -> int:
        """Xóa các kết nối không có hoạt động quá HEARTBEAT_SEC * 3."""
        deadline = time.time() - (HEARTBEAT_SEC * CLIENT_DEAD_MULTIPLIER)
        with self._lock:
            stale = [c for c in self._connections.values() if c.last_seen_ts < deadline]
        for conn in stale:
            logger.info("Ngắt kết nối treo %s:%s", conn.ip, conn.port)
            try:
                conn.sock.shutdown(socket.SHUT_RDWR)
                conn.sock.close()
            except OSError:
                pass
        return len(stale)

    def get_online_user_ids(self) -> set[int]:
        with self._lock:
            return {c.user_id for c in self._connections.values() if c.user_id is not None}

    def get_snapshot(self) -> dict[str, Any]:
        """Lấy ảnh chụp danh sách kết nối và thống kê gói tin cho Dashboard."""
        with self._lock:
            clients = [
                {
                    "conn_id": c.conn_id,
                    "addr": f"{c.ip}:{c.port}",
                    "username": c.username,
                    "role": c.role,
                    "connected_at": c.connected_at,
                    "last_seen": c.last_seen_str,
                    "status": c.status,
                    "bytes_in": c.bytes_in,
                    "bytes_out": c.bytes_out,
                }
                for c in self._connections.values()
            ]
            return {
                "running": self.is_running,
                "port": self.port,
                "client_count": len(clients),
                "packets_in": self.total_packets_in,
                "packets_out": self.total_packets_out,
                "clients": clients,
            }

    def _emit_log(self, line: str) -> None:
        if self.on_packet_log:
            try:
                self.on_packet_log(line)
            except Exception:
                pass

    def _emit_state(self) -> None:
        if self.on_state_change:
            try:
                self.on_state_change()
            except Exception:
                pass
