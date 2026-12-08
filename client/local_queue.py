"""Hàng đợi lưu câu trả lời cục bộ ở Client: lưu đĩa ngay, chỉ xóa khi Server ack, tự gửi lại."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from common.constants import ANSWER_RETRY_SEC, SYNC_INTERVAL_SEC
from common.protocol import ACTIONS, ERR
from common.utils import now_vn_hms
from client.socket_client import ClientError, SocketClient

logger = logging.getLogger("dau.client.queue")


class PendingAnswerQueue:
    """Quản lý hàng đợi đáp án chưa ack theo cơ chế seq tăng dần và file tạm cục bộ."""

    def __init__(
        self,
        client: SocketClient,
        username: str,
        session_id: int,
        initial_seq: int = 0,
        queue_dir: Path | None = None,
        on_status_change: Callable[[str, str, int], None] | None = None,
        on_answer_acked: Callable[[int, int], None] | None = None,
        on_server_time_sync: Callable[[int], None] | None = None,
        on_server_merge: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.client = client
        self.username = username
        self.session_id = session_id
        self.on_status_change = on_status_change
        self.on_answer_acked = on_answer_acked
        self.on_server_time_sync = on_server_time_sync
        self.on_server_merge = on_server_merge

        base_dir = queue_dir or (Path.home() / ".dau_exam")
        base_dir.mkdir(parents=True, exist_ok=True)
        self.file_path = base_dir / f"pending_{username}_{session_id}.json"

        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()

        self._seq = int(initial_seq)
        # Map question_id -> item {question_id, option_id, is_flagged, seq, last_sent_at}
        self._pending: dict[int, dict[str, Any]] = {}
        self.last_saved_hms: str = ""
        self._load_from_disk(initial_seq)

        self._thread: threading.Thread | None = None
        self._last_sync_ts = time.time()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._worker_loop, name="AnswerQueueWorker", daemon=True)
        self._thread.start()

    def stop(self, remove_file: bool = False) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        if remove_file:
            self.clear_all()

    def clear_all(self) -> None:
        with self._lock:
            self._pending.clear()
            try:
                if self.file_path.exists():
                    self.file_path.unlink()
            except OSError:
                pass

    def _load_from_disk(self, server_seq: int) -> None:
        if not self.file_path.exists():
            return
        try:
            raw = json.loads(self.file_path.read_text(encoding="utf-8"))
            items = raw.get("items", [])
            max_seq = max(server_seq, int(raw.get("last_seq", 0)))
            for it in items:
                qid = int(it["question_id"])
                it["last_sent_at"] = 0.0
                self._pending[qid] = it
                max_seq = max(max_seq, int(it["seq"]))
            self._seq = max_seq
        except Exception as exc:
            logger.warning("Không đọc được hàng đợi tạm: %s", exc)

    def _persist_locked(self) -> None:
        payload = {
            "session_id": self.session_id,
            "last_seq": self._seq,
            "items": list(self._pending.values()),
        }
        tmp = self.file_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.file_path)

    def enqueue_answer(
        self,
        question_id: int,
        option_id: int | None,
        is_flagged: bool | None = None,
    ) -> int:
        """Đưa lựa chọn mới vào hàng đợi và đánh thức luồng gửi ngay lập tức."""
        with self._lock:
            self._seq += 1
            seq = self._seq
            prev = self._pending.get(question_id)
            item = {
                "question_id": int(question_id),
                "option_id": int(option_id) if option_id is not None else (prev.get("option_id") if prev else None),
                "is_flagged": is_flagged if is_flagged is not None else (prev.get("is_flagged") if prev else None),
                "seq": seq,
                "last_sent_at": 0.0,
            }
            self._pending[int(question_id)] = item
            self._persist_locked()
            pending_cnt = len(self._pending)

        self._emit_status("SAVING", f"⏳ Đang lưu... (còn {pending_cnt} chưa xác nhận)", pending_cnt)
        self._wake_event.set()
        return seq

    def enqueue_flag(self, question_id: int, is_flagged: bool, current_option_id: int | None) -> int:
        return self.enqueue_answer(question_id=question_id, option_id=current_option_id, is_flagged=is_flagged)

    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    def get_pending_snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(v) for v in self._pending.values()]

    def trigger_flush_and_sync(self) -> None:
        """Ép gửi ngay hàng đợi và đồng bộ toàn bộ sau khi vừa nối lại mạng."""
        self._last_sync_ts = 0.0
        with self._lock:
            for item in self._pending.values():
                item["last_sent_at"] = 0.0
        self._wake_event.set()

    def flush_pending_now(self) -> int:
        """Gửi đồng bộ toàn bộ các câu đang chờ trong hàng đợi (dùng trong kiểm thử hoặc trước khi nộp)."""
        with self._lock:
            items = sorted([dict(v) for v in self._pending.values()], key=lambda x: x["seq"])
        acked = 0
        for item in items:
            if self._send_single_item(item):
                acked += 1
        return acked

    def _send_single_item(self, item: dict[str, Any]) -> bool:
        qid = item["question_id"]
        seq = item["seq"]
        try:
            if item.get("option_id") is None and item.get("is_flagged") is not None:
                res = self.client.request(
                    ACTIONS.FLAG_QUESTION,
                    {
                        "exam_session_id": self.session_id,
                        "question_id": qid,
                        "is_flagged": bool(item["is_flagged"]),
                        "seq": seq,
                    },
                    timeout=5.0,
                )
            else:
                res = self.client.request(
                    ACTIONS.SAVE_ANSWER,
                    {
                        "exam_session_id": self.session_id,
                        "question_id": qid,
                        "option_id": item.get("option_id"),
                        "is_flagged": item.get("is_flagged"),
                        "seq": seq,
                    },
                    timeout=5.0,
                )
        except ClientError as exc:
            if exc.code in (ERR.ALREADY_SUBMITTED, ERR.EXAM_ENDED):
                self.stop(remove_file=True)
            return False
        except Exception:
            return False

        saved_seq = int(res.get("saved_seq", seq))
        with self._lock:
            cur = self._pending.get(qid)
            if cur and cur["seq"] <= saved_seq:
                self._pending.pop(qid, None)
                self._persist_locked()
            pending_cnt = len(self._pending)

        self.last_saved_hms = now_vn_hms()
        if self.on_answer_acked:
            self.on_answer_acked(qid, saved_seq)
        if self.on_server_time_sync and "remaining_sec" in res:
            self.on_server_time_sync(int(res["remaining_sec"]))
        if pending_cnt == 0:
            self._emit_status("SAVED", f"✔ Đã lưu lúc {self.last_saved_hms}", 0)
        else:
            self._emit_status("SAVING", f"⏳ Đang lưu... (còn {pending_cnt} câu)", pending_cnt)
        return True

    def sync_now(self) -> dict[str, Any] | None:
        """Gọi SYNC_ANSWERS đồng bộ hai chiều với Server."""
        if not self.client.is_connected or not self.client.token:
            return None
        snapshot = self.get_pending_snapshot()
        try:
            res = self.client.request(
                ACTIONS.SYNC_ANSWERS,
                {"exam_session_id": self.session_id, "answers": snapshot},
                timeout=10.0,
            )
        except Exception:
            return None

        server_last_seq = int(res.get("last_seq", 0))
        acknowledged = {
            int(answer["question_id"]): int(answer["seq"])
            for answer in res.get("answers", [])
        }
        with self._lock:
            to_remove = [
                qid for qid, it in self._pending.items()
                if acknowledged.get(qid, 0) >= int(it["seq"])
            ]
            for qid in to_remove:
                self._pending.pop(qid, None)
            self._seq = max(self._seq, server_last_seq)
            self._persist_locked()
            pending_cnt = len(self._pending)

        if self.on_server_time_sync and "remaining_sec" in res:
            self.on_server_time_sync(int(res["remaining_sec"]))
        if self.on_server_merge:
            self.on_server_merge(res)

        if pending_cnt == 0:
            self.last_saved_hms = now_vn_hms()
            self._emit_status("SAVED", f"✔ Đã đồng bộ lúc {self.last_saved_hms}", 0)
        return res

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            now = time.time()
            with self._lock:
                due_items = [
                    dict(it)
                    for it in self._pending.values()
                    if it.get("last_sent_at", 0.0) == 0.0 or (now - it.get("last_sent_at", 0.0)) >= ANSWER_RETRY_SEC
                ]
                pending_cnt = len(self._pending)

            if not self.client.is_connected and pending_cnt > 0:
                self._emit_status(
                    "OFFLINE",
                    f"⚠ Mất kết nối — đang thử lại (còn {pending_cnt} câu chưa lưu)",
                    pending_cnt,
                )
            elif due_items and self.client.is_connected:
                due_items.sort(key=lambda x: x["seq"])
                for item in due_items:
                    if self._stop_event.is_set():
                        break
                    with self._lock:
                        cur = self._pending.get(item["question_id"])
                        if cur and cur["seq"] == item["seq"]:
                            cur["last_sent_at"] = time.time()
                    ok = self._send_single_item(item)
                    if not ok and not self.client.is_connected:
                        cnt = self.pending_count()
                        self._emit_status(
                            "OFFLINE",
                            f"⚠ Mất kết nối — đang thử lại (còn {cnt} câu chưa lưu)",
                            cnt,
                        )
                        break

            # Đồng bộ định kỳ mỗi SYNC_INTERVAL_SEC (30 giây)
            if self.client.is_connected and (time.time() - self._last_sync_ts) >= SYNC_INTERVAL_SEC:
                self._last_sync_ts = time.time()
                self.sync_now()

            self._wake_event.wait(timeout=0.5)
            self._wake_event.clear()

    def _emit_status(self, code: str, text: str, pending_cnt: int) -> None:
        if self.on_status_change:
            try:
                self.on_status_change(code, text, pending_cnt)
            except Exception:
                pass
