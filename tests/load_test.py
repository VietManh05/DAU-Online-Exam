"""Kiểm thử tải 100 Client đồng thời đăng nhập, làm 50 câu và nộp bài (Task 13.3)."""

from __future__ import annotations

import random
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

from datetime import timedelta

from common.constants import ROLE_GIAM_THI, ROLE_SINH_VIEN
from common.protocol import ACTIONS
from common.utils import now_iso, now_utc
from server.db_manager import DatabaseManager
from server.seed import seed_database
from server.services.user_service import hash_password
from server.socket_server import SocketServer
from client.socket_client import SocketClient


def run_load_test(num_clients: int = 100) -> dict[str, float | int]:
    """Mô phỏng 100 thí sinh làm 50 câu đồng thời qua TCP socket thật."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        db = DatabaseManager(tmp_path / "load.db")
        seed_database(db)

        # Tạo thêm tài khoản sv031..sv100 + tạo ca thi 50 câu cho 100 sinh viên
        now = now_iso()
        pw_hash = hash_password("123456")
        sv_role_id = db.query_one("SELECT id FROM roles WHERE code = ?", (ROLE_SINH_VIEN,))["id"]
        gt_role_id = db.query_one("SELECT id FROM roles WHERE code = ?", (ROLE_GIAM_THI,))["id"]
        db.execute(
            """
            INSERT OR IGNORE INTO users
                (username, password_hash, full_name, email, role_id, is_head_of_dept, is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 0, 1, ?, ?)
            """,
            ("gt02", pw_hash, "Giám thị Tải", "gt02@dau.edu.vn", gt_role_id, now, now),
        )
        with db.transaction() as conn:
            for i in range(31, num_clients + 1):
                uname = f"sv{i:03d}"
                conn.execute(
                    """
                    INSERT OR IGNORE INTO users
                        (username, password_hash, full_name, email, role_id, is_head_of_dept, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 0, 1, ?, ?)
                    """,
                    (uname, pw_hash, f"Sinh viên Tải {i:03d}", f"{uname}@dau.edu.vn", sv_role_id, now, now),
                )
                uid = conn.execute("SELECT id FROM users WHERE username = ?", (uname,)).fetchone()["id"]
                conn.execute(
                    "INSERT OR IGNORE INTO students (user_id, student_code, class_name, faculty) VALUES (?, ?, '21CT_LOAD', 'CNTT')",
                    (uid, f"2151220{i:03d}"),
                )

        # Dùng service tạo đề 50 câu + kế hoạch + 100 thí sinh
        srv = SocketServer(db=db, host="127.0.0.1", port=0)
        srv.start()

        admin_c = SocketClient()
        try:
            admin_c.connect("127.0.0.1", srv.port)
            admin_c.login("gv01", "123456")
            ex = admin_c.request(ACTIONS.EXAM_CREATE, {"subject_id": 1, "title": "Đề Load Test 50 câu", "total_questions": 50, "duration_minutes": 60})
            admin_c.request(ACTIONS.EXAM_SUBMIT_REVIEW, {"exam_id": ex["id"]})
            admin_c.logout()
            admin_c.login("truongkhoa01", "123456")
            admin_c.request(ACTIONS.EXAM_APPROVE, {"exam_id": ex["id"], "note": "OK"})
            admin_c.logout()

            admin_c.login("khaothi01", "123456")
            admin_c.request(ACTIONS.HANDOVER_CONFIRM, {"exam_id": ex["id"]})
            admin_c.request(ACTIONS.GENERATE_CODES, {"exam_id": ex["id"], "count": 4})
            future_iso = (now_utc() - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
            plan = admin_c.request(ACTIONS.PLAN_CREATE, {"name": "Load Test Plan", "subject_id": 1, "exam_id": ex["id"], "scheduled_at": future_iso, "duration_minutes": 60, "expected_candidates": num_clients})
            rm = admin_c.request(ACTIONS.ROOM_ASSIGN, {"plan_id": plan["id"], "room_name": "PM-LOAD", "session_name": "Ca Load Test", "capacity": num_clients + 10})
            sid = rm["session_id"]
            gt_row = db.query_one("SELECT id FROM users WHERE username = 'gt02'")
            admin_c.request(ACTIONS.PROCTOR_ASSIGN, {"exam_session_id": sid, "proctor_id": gt_row["id"]})
            db.execute(
                "DELETE FROM exam_registrations WHERE exam_session_id = 1 AND student_id IN (SELECT id FROM users WHERE username LIKE 'sv%')"
            )
            admin_c.request(ACTIONS.CANDIDATE_IMPORT, {"exam_session_id": sid, "usernames": [f"sv{i:03d}" for i in range(1, num_clients + 1)]})
            admin_c.request(ACTIONS.ASSIGN_EXAM_CODES, {"exam_session_id": sid})
            admin_c.logout()

            admin_c.login("gt02", "123456")
            admin_c.request(ACTIONS.SESSION_OPEN, {"exam_session_id": sid})
            admin_c.disconnect()

            latencies_ms: list[float] = []
            lat_lock = threading.Lock()
            errors: list[str] = []
            err_lock = threading.Lock()
            barrier = threading.Barrier(num_clients)

            def _student_worker(idx: int) -> None:
                uname = f"sv{idx:03d}"
                c = SocketClient()
                c.auto_reconnect = False
                local_lats: list[float] = []
                try:
                    c.connect("127.0.0.1", srv.port, timeout=15.0)
                    c.login(uname, "123456")
                    barrier.wait(timeout=20.0)
                    c.request(ACTIONS.JOIN_EXAM, {"exam_session_id": sid}, timeout=20.0)
                    paper = c.request(ACTIONS.GET_EXAM_PAPER, {"exam_session_id": sid}, timeout=20.0)
                    for seq, q in enumerate(paper["questions"], start=1):
                        time.sleep(random.uniform(0.12, 0.24))
                        t0 = time.perf_counter()
                        c.request(
                            ACTIONS.SAVE_ANSWER,
                            {
                                "exam_session_id": sid,
                                "question_id": q["question_id"],
                                "option_id": q["options"][0]["option_id"],
                                "seq": seq,
                            },
                            timeout=20.0,
                        )
                        local_lats.append((time.perf_counter() - t0) * 1000.0)
                    c.request(ACTIONS.SUBMIT_EXAM, {"exam_session_id": sid}, timeout=20.0)
                except Exception as exc:
                    with err_lock:
                        errors.append(f"{uname}: {exc}")
                finally:
                    with lat_lock:
                        latencies_ms.extend(local_lats)
                    c.disconnect()

            t_start = time.perf_counter()
            workers = [threading.Thread(target=_student_worker, args=(i,)) for i in range(1, num_clients + 1)]
            for w in workers:
                w.start()
            for w in workers:
                w.join(timeout=120.0)
            total_sec = time.perf_counter() - t_start

            res_cnt = db.query_one("SELECT COUNT(*) AS c FROM results WHERE exam_session_id = ?", (sid,))["c"]
            sub_cnt = db.query_one("SELECT COUNT(*) AS c FROM submissions WHERE exam_session_id = ? AND status = 'SUBMITTED'", (sid,))["c"]
            ans_cnt = db.query_one(
                "SELECT COUNT(*) AS c FROM submission_answers sa JOIN submissions s ON s.id = sa.submission_id WHERE s.exam_session_id = ?",
                (sid,),
            )["c"]

            avg_ms = statistics.mean(latencies_ms) if latencies_ms else 9999.0
            p95_ms = sorted(latencies_ms)[int(len(latencies_ms) * 0.95)] if latencies_ms else 9999.0

            assert not errors, f"Lỗi trong load test: {errors[:5]}"
            assert res_cnt == num_clients
            assert sub_cnt == num_clients
            assert ans_cnt == num_clients * 50
            assert avg_ms < 100.0, f"Độ trễ SAVE_ANSWER trung bình {avg_ms:.2f} ms >= 100 ms"

            return {
                "clients": num_clients,
                "total_save_calls": len(latencies_ms),
                "avg_save_ms": round(avg_ms, 2),
                "p95_save_ms": round(p95_ms, 2),
                "total_sec": round(total_sec, 2),
                "results_count": res_cnt,
            }
        finally:
            srv.stop()
            db.close_all()


def test_load_100_clients() -> None:
    """Task 13.3: 100 Client đồng thời làm 50 câu, không mất/trùng bài, SAVE_ANSWER < 100 ms."""
    stats = run_load_test(100)
    print("LOAD TEST STATS:", stats)


if __name__ == "__main__":
    print(run_load_test(100))
    sys.exit(0)
