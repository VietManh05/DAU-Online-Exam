"""Điểm khởi chạy ứng dụng Client Tkinter."""

from __future__ import annotations

import sys

from common.constants import DATA_DIR, LOGS_DIR
from common.logging_config import setup_logger
from common.utils import ensure_directories
from client.ui.auth_ui import ClientMainApp


def main() -> int:
    ensure_directories([DATA_DIR, LOGS_DIR])
    setup_logger("dau.client", "client.log")
    app = ClientMainApp()
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
