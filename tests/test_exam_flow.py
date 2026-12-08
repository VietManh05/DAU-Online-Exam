"""Kiểm thử tích hợp Client-Server: làm đến đâu lưu đến đấy, mất mạng/khôi phục, nộp trùng & tự thu bài (Phase 10 & 13)."""

from __future__ import annotations

import json
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest

from common.protocol import ACTIONS, ERR
from common.utils import now_utc
from server.db_manager import DatabaseManager
from server.scheduler import ServerScheduler
from server.seed import seed_database
from server.socket_server import SocketServer
from client.local_queue import PendingAnswerQueue
from client.socket_client import ClientError, SocketClient


def test_waiting_room_blocks_paper_before_proctor_open(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "waiting.db")
    seed_database(db)
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()
    proctor = SocketClient()
    student = SocketClient()
    try:
        proctor.connect("127.0.0.1", srv.port)
        proctor.login("gt01", "123456")
        student.connect("127.0.0.1", srv.port)
        student.login("sv001", "123456")

        waiting = student.request(ACTIONS.JOIN_WAITING_ROOM, {"exam_session_id": 1})
        assert waiting["status"] == "PENDING"
        assert waiting["can_start"] is False

        with pytest.raises(ClientError) as paper_error:
            student.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": 1})
        assert paper_error.value.code == ERR.INVALID_STATE

        proctor.request(ACTIONS.SESSION_OPEN, {"exam_session_id": 1})
        waiting_open = student.request(ACTIONS.JOIN_WAITING_ROOM, {"exam_session_id": 1})
        assert waiting_open["status"] == "OPEN"
        assert waiting_open["can_start"] is True
    finally:
        proctor.disconnect()
        student.disconnect()
        srv.stop()
        db.close_all()


def test_save_answer_crash_recovery_idempotent_submit_and_no_answer_leak(tmp_path: Path) -> None:
    """Task 10.3-10.11, 13.2a, 13.4, 13.5: Không lộ đáp án đúng, lưu từng câu, tắt Client mở lại còn đủ, nộp trùng chỉ 1 bản ghi."""
    db = DatabaseManager(tmp_path / "flow.db")
    seed_database(db)
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    srv.start()

    c_gt = SocketClient()
    c_sv1 = SocketClient()
    c_sv2 = SocketClient()

    try:
        # Giám thị mở ca 1
        c_gt.connect("127.0.0.1", srv.port)
        c_gt.login("gt01", "123456")
        open_res = c_gt.request(ACTIONS.SESSION_OPEN, {"exam_session_id": 1})
        assert open_res["status"] == "OPEN"

        # Sinh viên sv001 vào thi và lấy đề
        c_sv1.connect("127.0.0.1", srv.port)
        c_sv1.login("sv001", "123456")
        join1 = c_sv1.request(ACTIONS.JOIN_EXAM, {"exam_session_id": 1})
        paper1 = c_sv1.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": 1})

        # Kiểm tra tuyệt đối không chứa is_correct / correct_option_id trong gói tin đề thi
        raw_paper_json = json.dumps(paper1)
        assert "is_correct" not in raw_paper_json
        assert "correct_option_id" not in raw_paper_json
        questions = paper1["questions"]
        assert len(questions) == 20

        # Chọn và lưu ngay 10 câu (Task 10.4) + đánh dấu phân vân 1 câu (10.10)
        chosen: dict[int, int] = {}
        for idx in range(10):
            q = questions[idx]
            opt_id = q["options"][0]["option_id"]
            chosen[q["question_id"]] = opt_id
            ack = c_sv1.request(
                ACTIONS.SAVE_ANSWER,
                {"exam_session_id": 1, "question_id": q["question_id"], "option_id": opt_id, "seq": idx + 1},
            )
            assert ack["saved_seq"] == idx + 1
        c_sv1.request(
            ACTIONS.FLAG_QUESTION,
            {"exam_session_id": 1, "question_id": questions[0]["question_id"], "is_flagged": True, "seq": 11},
        )

        # Kiểm tra DB Server đã có đủ 10 đáp án ngay lập tức
        saved_db = db.query_all(
            "SELECT question_id, selected_option_id, is_flagged FROM submission_answers WHERE submission_id = ?",
            (join1["submission_id"],),
        )
        assert len(saved_db) == 10

        # Kịch bản tắt hẳn Client đột ngột rồi đăng nhập lại trên Client mới (Task 10.8 / 13.2a)
        c_sv1.disconnect()

        c_sv1_reopen = SocketClient()
        c_sv1_reopen.connect("127.0.0.1", srv.port)
        c_sv1_reopen.login("sv001", "123456")
        join_again = c_sv1_reopen.request(ACTIONS.JOIN_EXAM, {"exam_session_id": 1})
        assert join_again["resumed"] is True
        assert join_again["last_seq"] == 11
        restored_map = {a["question_id"]: a for a in join_again["saved_answers"]}
        for qid, opt_id in chosen.items():
            assert restored_map[qid]["option_id"] == opt_id
        assert restored_map[questions[0]["question_id"]]["is_flagged"] == 1

        # Sinh viên khác cố xem điểm của sv001 -> bị chặn 1003
        c_sv2.connect("127.0.0.1", srv.port)
        c_sv2.login("sv002", "123456")
        with pytest.raises(ClientError) as e_other:
            c_sv2.request(ACTIONS.GET_RESULT, {"exam_session_id": 1, "student_id": 7})
        assert e_other.value.code == ERR.FORBIDDEN

        # Nộp bài đồng thời / liên tiếp 10 lần -> chỉ có 1 bản ghi results (Task 10.11 / 13.4)
        results_list = []
        for _ in range(10):
            r = c_sv1_reopen.request(ACTIONS.SUBMIT_EXAM, {"exam_session_id": 1})
            results_list.append(r)
        assert results_list[0]["already_submitted"] is False
        assert all(x["already_submitted"] is True for x in results_list[1:])
        assert len({x["result_id"] for x in results_list}) == 1
        cnt_res = db.query_one("SELECT COUNT(*) AS c FROM results WHERE submission_id = ?", (join1["submission_id"],))["c"]
        assert cnt_res == 1

        # Gửi phúc khảo và kiểm tra lưu vết điều chỉnh điểm
        rev = c_sv1_reopen.request(ACTIONS.REVIEW_REQUEST, {"result_id": results_list[0]["result_id"], "reason": "Kiểm tra lại câu 1"})
        c_gt_kt = SocketClient()
        c_gt_kt.connect("127.0.0.1", srv.port)
        c_gt_kt.login("khaothi01", "123456")
        proc = c_gt_kt.request(
            ACTIONS.REVIEW_PROCESS,
            {"review_request_id": rev["id"], "decision": "APPROVED", "new_score": 8.5, "resolution_note": "Cộng 0.5"},
        )
        assert proc["new_score"] == 8.5
        hist = db.query_one("SELECT * FROM review_history WHERE review_request_id = ?", (rev["id"],))
        assert hist is not None and hist["new_score"] == 8.5

        c_gt_kt.disconnect()
        c_sv1_reopen.disconnect()
    finally:
        c_gt.disconnect()
        c_sv1.disconnect()
        c_sv2.disconnect()
        srv.stop()
        db.close_all()


def test_offline_queue_sync_and_scheduler_auto_submit(tmp_path: Path) -> None:
    """Task 10.5, 10.7, 10.12, 13.2b-c: Rút mạng lưu vào hàng đợi -> nối lại đồng bộ đủ; hết giờ Server tự thu."""
    db = DatabaseManager(tmp_path / "auto.db")
    seed_database(db)
    srv = SocketServer(db=db, host="127.0.0.1", port=0)
    scheduler = ServerScheduler(srv)
    srv.start()
    scheduler.start()

    c_gt = SocketClient()
    c_sv = SocketClient()
    pushed_events: list[tuple[str, dict]] = []
    c_sv.on_push = lambda act, data: pushed_events.append((act, data))

    try:
        c_gt.connect("127.0.0.1", srv.port)
        c_gt.login("gt01", "123456")
        c_gt.request(ACTIONS.SESSION_OPEN, {"exam_session_id": 1})

        c_sv.connect("127.0.0.1", srv.port)
        c_sv.login("sv003", "123456")
        join_res = c_sv.request(ACTIONS.JOIN_EXAM, {"exam_session_id": 1})
        paper = c_sv.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": 1})
        qs = paper["questions"]

        q_worker = PendingAnswerQueue(
            client=c_sv,
            username="sv003",
            session_id=1,
            initial_seq=join_res["last_seq"],
            queue_dir=tmp_path / "qdir",
        )
        q_worker.start()

        # Giả lập mất kết nối mạng: đóng socket tạm thời, chọn 5 câu vào hàng đợi cục bộ
        c_sv.auto_reconnect = False
        c_sv._close_socket_only()
        assert not c_sv.is_connected

        for i in range(5):
            q_worker.enqueue_answer(qs[i]["question_id"], qs[i]["options"][1]["option_id"])
        assert q_worker.pending_count() == 5

        # Nối lại mạng -> hàng đợi tự gửi + SYNC_ANSWERS đồng bộ đủ 5 câu lên Server
        c_sv.auto_reconnect = True
        c_sv.connect("127.0.0.1", srv.port)
        c_sv.login("sv003", "123456")
        q_worker.flush_pending_now()
        sync_res = q_worker.sync_now()
        assert q_worker.pending_count() == 0
        assert len(sync_res["answers"]) == 5

        # Cho ca thi hết giờ ngay lập tức trên Server -> Scheduler tự thu bài & đẩy FORCE_SUBMIT
        past_iso = (now_utc() - timedelta(seconds=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        db.execute("UPDATE exam_sessions SET end_at = ? WHERE id = 1", (past_iso,))

        deadline = time.time() + 5.0
        sub_row = None
        while time.time() < deadline:
            sub_row = db.query_one("SELECT status FROM submissions WHERE id = ?", (join_res["submission_id"],))
            if sub_row and sub_row["status"] == "AUTO_SUBMITTED":
                break
            time.sleep(0.2)

        assert sub_row is not None and sub_row["status"] == "AUTO_SUBMITTED"
        res_row = db.query_one("SELECT * FROM results WHERE submission_id = ?", (join_res["submission_id"],))
        assert res_row is not None

        q_worker.stop(remove_file=True)
    finally:
        c_gt.disconnect()
        c_sv.disconnect()
        scheduler.stop()
        srv.stop()
        db.close_all()
