"""Cấu hình logging ghi ra file và console, lọc thông tin nhạy cảm."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from common.constants import LOGS_DIR

_SENSITIVE_PATTERN = re.compile(
    r'("(?:password|new_password|old_password|token|password_hash)"\s*:\s*)"[^"]*"',
    re.IGNORECASE,
)


class RedactingFilter(logging.Filter):
    """Che mật khẩu và token trước khi ghi log."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        redacted = _SENSITIVE_PATTERN.sub(r'\1"***"', msg)
        if redacted != msg:
            record.msg = redacted
            record.args = ()
        return True


def setup_logger(name: str, log_filename: str, level: int = logging.INFO) -> logging.Logger:
    """Khởi tạo logger ghi file xoay vòng trong data/logs/."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(name)
    logger.setLevel(level)

    if logger.handlers:
        return logger

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    redactor = RedactingFilter()

    file_handler = RotatingFileHandler(
        Path(LOGS_DIR) / log_filename,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)
    file_handler.addFilter(redactor)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(fmt)
    stream_handler.addFilter(redactor)
    logger.addHandler(stream_handler)

    logger.propagate = False
    return logger
