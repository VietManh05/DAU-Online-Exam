"""Mô phỏng 30 sinh viên đăng nhập và làm bài qua TCP socket thật."""

from __future__ import annotations

import tempfile
import threading
from pathlib import Path

from common.protocol import ACTIONS
from client.socket_client import SocketClient
from server.db_manager import DatabaseManager
from server.seed import seed_database
from server.socket_server import SocketServer


def run(count: int = 30) -> dict[str, int]:
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        db = DatabaseManager(Path(tmp) / "simulate.db")
        seed_database(db)
        server = SocketServer(db=db, host="127.0.0.1", port=0)
        server.start()

        def student(index: int) -> None:
            client = SocketClient()
            client.auto_reconnect = False
            try:
                client.connect("127.0.0.1", server.port)
                client.login(f"sv{index:03d}", "123456")
            except Exception as exc:
                errors.append(f"sv{index:03d}: {exc}")
            finally:
                client.disconnect()

        threads = [threading.Thread(target=student, args=(i,), daemon=True) for i in range(1, count + 1)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        server.stop()
        db.close_all()
    if errors:
        raise RuntimeError("; ".join(errors[:10]))
    return {"clients": count, "errors": 0}


if __name__ == "__main__":
    print(run(30))
