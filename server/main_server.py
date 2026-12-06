"""Điểm khởi chạy Server (hỗ trợ giao diện Dashboard Tkinter và chế độ --nogui)."""

from __future__ import annotations

import argparse
import signal
import sys
import time

from common.constants import (
    ARCHIVES_DIR,
    BACKUPS_DIR,
    DATA_DIR,
    DEFAULT_HOST,
    EXPORTS_DIR,
    LOGS_DIR,
    PORT,
    UPLOADS_DIR,
)
from common.logging_config import setup_logger
from common.utils import ensure_directories, get_local_ips, get_primary_lan_ip
from server.db_manager import DatabaseManager
from server.scheduler import ServerScheduler
from server.socket_server import SocketServer


def run_nogui(db: DatabaseManager, host: str, port: int) -> None:
    """Chế độ chạy console không giao diện (Task 3.10)."""
    server = SocketServer(
        db=db,
        host=host,
        port=port,
        on_packet_log=lambda line: print(line, flush=True),
    )
    scheduler = ServerScheduler(server)

    print("=" * 68)
    print("  DAU ONLINE EXAM — TCP SOCKET SERVER (NO-GUI MODE)")
    print(f"  IP chính: {get_primary_lan_ip()}  |  Port: {port}  |  Giao thức: TCP")
    print(f"  Tất cả IP: {', '.join(get_local_ips())}  |  Bind: {host}:{port}")
    print("=" * 68)

    server.start(port=port)
    scheduler.start()

    stop_flag = False

    def _handle_sig(_sig: int, _frame: object) -> None:
        nonlocal stop_flag
        stop_flag = True

    signal.signal(signal.SIGINT, _handle_sig)
    signal.signal(signal.SIGTERM, _handle_sig)

    try:
        while not stop_flag:
            time.sleep(0.5)
    finally:
        print("\nĐang dừng Server...")
        scheduler.stop()
        server.stop()
        db.close_all()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DAU Online Exam TCP Server")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Địa chỉ bind (mặc định 0.0.0.0)")
    parser.add_argument("--port", type=int, default=PORT, help="Cổng TCP lắng nghe (mặc định 5000)")
    parser.add_argument("--nogui", action="store_true", help="Chạy ở chế độ terminal không mở Tkinter")
    args = parser.parse_args(argv)

    ensure_directories([DATA_DIR, UPLOADS_DIR, EXPORTS_DIR, BACKUPS_DIR, LOGS_DIR, ARCHIVES_DIR])
    setup_logger("dau.server", "server.log")

    db = DatabaseManager()
    db.init_schema()

    if args.nogui:
        run_nogui(db, args.host, args.port)
    else:
        from server.server_gui import ServerDashboardApp
        app = ServerDashboardApp(db=db, host=args.host, port=args.port, auto_start=True)
        app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
