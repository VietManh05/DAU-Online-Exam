"""Luồng nền định kỳ: tự thu bài khi hết giờ, dọn kết nối chết và sao lưu SQLite."""

from __future__ import annotations

import logging
import threading
import time

from common.constants import BACKUP_INTERVAL_SEC, SCHEDULER_POLL_SEC
from common.protocol import ACTIONS
from server.socket_server import SocketServer

logger = logging.getLogger("dau.server.scheduler")


class ServerScheduler:
    """Chạy nền mỗi giây để thu bài hết giờ và định kỳ sao lưu CSDL."""

    def __init__(self, server: SocketServer) -> None:
        self.server = server
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_backup_ts = time.time()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="ServerScheduler", daemon=True)
        self._thread.start()
        logger.info("Đã khởi động ServerScheduler")

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def _loop(self) -> None:
        try:
            while not self._stop_event.is_set():
                try:
                    self.server.router.exam_exec_service.auto_submit_expired_sessions(
                        notify_cb=lambda uid, sid, res: self.server.send_push_to_user(
                            uid,
                            ACTIONS.FORCE_SUBMIT,
                            {
                                "exam_session_id": sid,
                                "status": "AUTO_SUBMITTED",
                                "published": bool(res.get("published")),
                                "score": res.get("score") if res.get("published") else None,
                            },
                        )
                    )
                    self.server.prune_stale_connections()

                    now = time.time()
                    if now - self._last_backup_ts >= BACKUP_INTERVAL_SEC:
                        self._last_backup_ts = now
                        self.server.db.backup_to()
                except Exception as exc:
                    logger.exception("Lỗi trong ServerScheduler: %s", exc)

                self._stop_event.wait(SCHEDULER_POLL_SEC)
        finally:
            self.server.db.close_thread_connection()
