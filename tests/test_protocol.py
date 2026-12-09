"""Kiểm thử giao thức TCP Framing, chống gói xấu và truyền file hai chiều (Phase 2)."""

from __future__ import annotations

import os
import random
import socket
import struct
import threading
import time
from pathlib import Path

import pytest

from common.constants import MAX_FRAME
from common.protocol import (
    ACTIONS,
    ERR,
    FRAME_FILE_CHUNK,
    FRAME_JSON,
    ProtocolError,
    decode_msg,
    encode_msg,
    make_request,
    recv_frame,
    send_frame,
)
from common.utils import sha256_file
from server.db_manager import DatabaseManager
from server.file_transfer import FileTransferManager
from server.seed import seed_database
from server.socket_server import SocketServer
from client.socket_client import ClientError, SocketClient
from tests.socket_test_support import login_test


def test_framing_10000_random_packets_socketpair() -> None:
    """Task 2.1: Gửi 10.000 gói ngẫu nhiên qua socketpair(), không dính/mất gói."""
    s1, s2 = socket.socketpair()
    s1.settimeout(10.0)
    s2.settimeout(10.0)
    rng = random.Random(42)

    sizes = [1, 17, 256, 4096, 32768]
    # Đưa thêm các gói kích thước lớn tới 500 KB
    large_sizes = {0: 500 * 1024, 2500: 256 * 1024, 5000: 500 * 1024, 7500: 128 * 1024, 9999: 500 * 1024}

    errors: list[Exception] = []

    def _sender() -> None:
        try:
            for i in range(10_000):
                sz = large_sizes.get(i, rng.choice(sizes))
                tag = f"{i:05d}:".encode("ascii")
                payload = tag + (b"X" * max(0, sz - len(tag)))
                if len(payload) > sz:
                    payload = payload[:sz]
                send_frame(s1, FRAME_JSON, payload)
        except Exception as exc:
            errors.append(exc)

    t = threading.Thread(target=_sender, daemon=True)
    t.start()

    try:
        for i in range(10_000):
            ftype, data = recv_frame(s2)
            assert ftype == FRAME_JSON
            expected_sz = large_sizes.get(i, None)
            if expected_sz is not None:
                assert len(data) == expected_sz
            if len(data) >= 6:
                assert data.startswith(f"{i:05d}:".encode("ascii"))
    finally:
        t.join(timeout=10.0)
        s1.close()
        s2.close()

    assert not errors


def test_json_encode_decode_validation() -> None:
    """Task 2.2: Thiếu trường bắt buộc hoặc JSON hỏng trả lỗi 1001."""
    req = make_request(ACTIONS.PING, {"a": 1}, token="tok")
    raw = encode_msg(req)
    parsed = decode_msg(raw, require_request_fields=True)
    assert parsed["action"] == ACTIONS.PING

    with pytest.raises(ProtocolError) as exc_info:
        decode_msg(b"{bad json", require_request_fields=True)
    assert exc_info.value.code == ERR.INVALID_PARAM

    with pytest.raises(ProtocolError) as exc_info2:
        decode_msg(encode_msg({"v": 1, "req_id": "1"}), require_request_fields=True)
    assert exc_info2.value.code == ERR.INVALID_PARAM


def test_recv_frame_handles_split_and_joined_frames() -> None:
    """Phân tích cả gói dính nhau và gói bị tách qua TCP."""
    s1, s2 = socket.socketpair()
    s1.settimeout(5.0)
    s2.settimeout(5.0)
    try:
        first = make_request(ACTIONS.PING)
        second = make_request(ACTIONS.GET_SERVER_INFO)
        send_frame(s1, FRAME_JSON, encode_msg(first))
        send_frame(s1, FRAME_JSON, encode_msg(second))

        raw1 = recv_frame(s2)
        raw2 = recv_frame(s2)
        assert raw1[0] == raw2[0] == FRAME_JSON
        assert decode_msg(raw1[1])["action"] == ACTIONS.PING
        assert decode_msg(raw2[1])["action"] == ACTIONS.GET_SERVER_INFO

        payload = encode_msg(make_request(ACTIONS.PING))
        frame = struct.pack(">I", len(payload) + 1) + bytes([FRAME_JSON]) + payload
        cut = len(frame) // 2
        s1.sendall(frame[:cut])
        s1.sendall(frame[cut:])
        ftype, received = recv_frame(s2)
        assert ftype == FRAME_JSON
        assert decode_msg(received)["action"] == ACTIONS.PING
    finally:
        s1.close()
        s2.close()


def test_bad_frame_and_oversized_rejected() -> None:
    """Task 2.4: Chặn khung quá lớn > MAX_FRAME và loại khung lạ."""
    s1, s2 = socket.socketpair()
    try:
        with pytest.raises(ValueError):
            send_frame(s1, FRAME_JSON, b"a" * MAX_FRAME)

        # Gửi header có độ dài > MAX_FRAME
        import struct
        s1.sendall(struct.pack(">I", MAX_FRAME + 10))
        with pytest.raises(ProtocolError) as exc_info:
            recv_frame(s2)
        assert exc_info.value.code == ERR.INVALID_PARAM
    finally:
        s1.close()
        s2.close()


def test_file_transfer_20mb_and_corrupt_checksum(tmp_path: Path) -> None:
    """Task 2.5 & 2.6: Truyền file 20 MB qua TCP socket và phát hiện lỗi checksum 3002."""
    db = DatabaseManager(tmp_path / "test.db")
    seed_database(db)
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.file_manager = FileTransferManager(uploads_dir=tmp_path / "uploads")
    srv.router.file_manager = srv.file_manager
    srv.start()

    client = SocketClient()
    try:
        client.connect("127.0.0.1", srv.port)
        login_test(client, "gv01", "123456")

        # 1. File hợp lệ 20 MB (.csv để qua kiểm tra đuôi file)
        big_file = tmp_path / "big_20mb.csv"
        chunk_line = ("A" * 1023 + "\n").encode("ascii")
        target_size = 20 * 1024 * 1024
        with open(big_file, "wb") as f:
            for _ in range(target_size // len(chunk_line)):
                f.write(chunk_line)

        progress_hits: list[tuple[int, int]] = []
        res = client.upload_file(
            big_file,
            purpose="QUESTION_IMPORT",
            params={"subject_id": 1, "duplicate_mode": "skip"},
            progress_cb=lambda s, t: progress_hits.append((s, t)),
        )
        assert res["purpose"] == "QUESTION_IMPORT"
        assert res["size"] == target_size
        assert res["sha256"] == sha256_file(big_file)
        assert len(progress_hits) > 1

        # 2. Chặn đường dẫn ../ hoặc đuôi cấm
        bad_ext = tmp_path / "evil.exe"
        bad_ext.write_bytes(b"mz")
        with pytest.raises(ClientError) as e_ext:
            client.upload_file(bad_ext, purpose="QUESTION_IMPORT", params={"subject_id": 1})
        assert e_ext.value.code == ERR.FILE_BAD_FORMAT

        # 3. File sai checksum 1 byte -> lỗi 3002 và xóa file .part
        small_file = tmp_path / "sample.csv"
        small_file.write_bytes(b"hello world")
        begin = client.request(
            ACTIONS.FILE_BEGIN,
            {
                "name": "sample.csv",
                "size": 11,
                "sha256": "0" * 64,  # cố tình sai SHA-256
                "purpose": "QUESTION_IMPORT",
            },
        )
        tid = begin["transfer_id"]
        from common.protocol import pack_file_chunk
        with client._send_lock:
            send_frame(client._sock, FRAME_FILE_CHUNK, pack_file_chunk(tid, 0, b"hello world"))
        with pytest.raises(ClientError) as e_sha:
            client.request(ACTIONS.FILE_END, {"transfer_id": tid})
        assert e_sha.value.code == ERR.FILE_BAD_CHECKSUM
        assert not list((tmp_path / "uploads").glob("*.part"))
    finally:
        client.disconnect()
        srv.stop()
        db.close_all()


def test_download_report_over_socket(tmp_path: Path) -> None:
    """Task 2.8 & 12.2: Server xuất file bảng điểm và gửi về Client qua socket."""
    db = DatabaseManager(tmp_path / "dl.db")
    seed_database(db)
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()

    client = SocketClient()
    try:
        client.connect("127.0.0.1", srv.port)
        login_test(client, "khaothi01", "123456")

        dest = tmp_path / "client_out" / "score_report.csv"
        saved_path = client.download_report(
            ACTIONS.REPORT_EXPORT,
            {"exam_session_id": 1, "format": "csv"},
            dest,
        )
        assert saved_path.exists()
        txt = saved_path.read_text(encoding="utf-8-sig")
        assert "BẢNG ĐIỂM CA THI" in txt
        assert "sv001" in txt
    finally:
        client.disconnect()
        srv.stop()
        db.close_all()
