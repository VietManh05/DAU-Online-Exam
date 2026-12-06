"""Tiện ích dùng chung: lấy IP cục bộ, thời gian chuẩn UTC/ISO, băm SHA-256, làm sạch đường dẫn."""

from __future__ import annotations

import hashlib
import os
import re
import socket
import unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Iterable

VN_TZ = timezone(timedelta(hours=7))


def get_local_ips() -> list[str]:
    """Liệt kê các địa chỉ IPv4 cục bộ của máy (luôn gồm 127.0.0.1)."""
    ips = {"127.0.0.1"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("169.254."):
                ips.add(ip)
    except OSError:
        pass

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # UDP connect không gửi gói tin thật, chỉ giúp hệ điều hành chọn interface định tuyến chính
        sock.connect(("10.255.255.255", 1))
        primary_ip = sock.getsockname()[0]
        if primary_ip:
            ips.add(primary_ip)
    except OSError:
        pass
    finally:
        sock.close()

    return sorted(ips, key=lambda x: (x == "127.0.0.1", x))


def get_primary_lan_ip() -> str:
    """Trả về IP LAN ưu tiên (không phải 127.0.0.1 nếu có)."""
    for ip in get_local_ips():
        if ip != "127.0.0.1":
            return ip
    return "127.0.0.1"


def now_utc() -> datetime:
    """Thời điểm UTC hiện tại."""
    return datetime.now(timezone.utc)


def now_iso() -> str:
    """Chuỗi thời gian UTC định dạng ISO-8601 (giây)."""
    return now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")


def now_vn_hms() -> str:
    """Giờ địa phương Việt Nam hh:mm:ss để hiển thị trên UI/log."""
    return datetime.now(VN_TZ).strftime("%H:%M:%S")


def parse_iso(ts: str) -> datetime:
    """Phân tích chuỗi ISO-8601 về datetime có múi giờ UTC."""
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def sha256_file(path: str | Path) -> str:
    """Tính SHA-256 hex cho file theo từng khối 64 KB."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    """Tính SHA-256 hex cho dữ liệu bytes."""
    return hashlib.sha256(data).hexdigest()


def sanitize_filename(name: str) -> str:
    """Làm sạch tên file, chặn path traversal (../, \\, ký tự lạ)."""
    base = os.path.basename(name.strip().replace("\\", "/"))
    base = re.sub(r"[^A-Za-z0-9._\-\u00C0-\u1EF9 ]+", "_", base)
    if not base or base in {".", ".."}:
        raise ValueError("Tên file không hợp lệ")
    if ".." in base:
        raise ValueError("Phát hiện đường dẫn không an toàn")
    return base


def normalize_question_text(text: str) -> str:
    """Chuẩn hóa nội dung câu hỏi để phát hiện trùng lặp."""
    s = unicodedata.normalize("NFC", text or "").strip().lower()
    s = re.sub(r"\s+", " ", s)
    return s


def normalize_difficulty(raw: str) -> str:
    """Chuẩn hóa mức độ câu hỏi về 'de' | 'tb' | 'kho'."""
    val = unicodedata.normalize("NFC", str(raw or "")).strip().lower()
    mapping = {
        "de": "de",
        "dễ": "de",
        "easy": "de",
        "1": "de",
        "tb": "tb",
        "trung binh": "tb",
        "trung bình": "tb",
        "medium": "tb",
        "2": "tb",
        "kho": "kho",
        "khó": "kho",
        "hard": "kho",
        "3": "kho",
    }
    if val not in mapping:
        raise ValueError(f"Mức độ không hợp lệ: '{raw}' (chỉ nhận Dễ/TB/Khó)")
    return mapping[val]


def ensure_directories(paths: Iterable[Path]) -> None:
    """Đảm bảo các thư mục cần thiết tồn tại."""
    for p in paths:
        Path(p).mkdir(parents=True, exist_ok=True)
