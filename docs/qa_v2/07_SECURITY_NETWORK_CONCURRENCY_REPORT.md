# Phase 6 — Security, Network, Concurrency & Recovery Report

## 1. Authentication, Password & Session Lifecycle

| Check | Result | Evidence |
|---|---|---|
| Password hashing | **PASS** | `user_service.py:37-53`: PBKDF2-HMAC-SHA256 (`200,000` iterations) + random 16-byte hex salt + `hmac.compare_digest`. Dummy hash check prevents username timing enumeration (`user_service.py:195`). |
| Brute-force lockout | **PASS** | `user_service.py:128-174`: locks `(username, ip_addr)` after 5 failures in 10 min (`LOGIN_LOCKOUT_SEC=300`) and `ip_addr` after 30 failures. Note: in-memory lockouts clear on server restart (DB tables `login_failures`/`login_lockouts` exist in `schema.sql:67-80` but are unused!). |
| Default password enforcement | **PARTIAL** | `login` returns `must_change_password: True` when password is `"123456"`, UI prompts change (`auth_ui.py:269-278`), **BUT** Server does not block subsequent exam/admin actions if user dismisses the dialog! |
| Single-active-session & kick | **PASS** | `audit_rbac_and_races.py`: second login of `sv001` emits `SESSION_KICKED` push to first client and invalidates first token immediately. |
| Disabled user token invalidation | **PASS** | `audit_rbac_and_races.py`: disabling `sv003` via `USER_UPDATE` immediately revokes active token (`ERR 1002`). |
| Payload spoofing (`user_id`, `role`, `student_id`) | **PASS** | `audit_rbac_and_races.py`: `sv002` sending forged `student_id`, `user_id`, `role` in `SAVE_ANSWER` only writes to `sv002`'s own submission (`sess.user_id`). |
| Transport security (LAN) | **RISK (Architectural)** | Raw TCP JSON without TLS (explicitly constrained by project scope). Session tokens & login credentials traverse LAN in cleartext JSON frames. |

---

## 2. Authorization & Scope Vulnerabilities Found

1. **Unscoped `REVIEW_PROCESS` for `GIANG_VIEN` (P0):** `audit_e2e_security_net.py` confirmed `gv02` (unrelated to request/subject/session) called `REVIEW_PROCESS` and changed `sv001`'s score to `10.0`.
2. **`KHOA` can `REJECT_EXAM` on `CHO_PDT_DUYET` (P1):** `audit_e2e_security_net.py` confirmed `khoa01` rejected `req1` while it was still awaiting Phòng Đào tạo.
3. **Unassigned `GIAM_THI` can `INCIDENT_LOG` on any session (P1):** `audit_e2e_security_net.py` confirmed `gt02` logged an incident on session 1 (assigned to `gt01`).
4. **`ARCHIVE_BUILD` does not verify session is `CLOSED` (P1):** `audit_e2e_security_net.py` confirmed `daotao01` archived `PENDING` session 1, flipping its status to `ARCHIVED`.
5. **`CLOSE_EXAM` RBAC vs service mismatch (P2):** `session_middleware.py:83` grants `CLOSE_EXAM` to `ROLE_KHAO_THI`, but `exam_execution_service.py:222` denies `khaothi01` with `ERR.FORBIDDEN`.
6. **Direct `QUESTION_CREATE`/`UPDATE`/`DELETE` unscoped (P2):** Any `GIANG_VIEN` can edit/delete any question in any subject without checking creator or subject assignment.

---

## 3. TCP Protocol & Network Resilience (`audit_e2e_security_net.py`)

| Protocol Test | Result | Actual Output / Evidence |
|---|---|---|
| 10,000 random packets framing (`test_protocol.py`) | **PASS** | `test_framing_10000_random_packets_socketpair` passed |
| Partial 1-byte reads + 2 coalesced frames (`audit_e2e_security_net.py`) | **PASS** | Both `PING` responses decoded cleanly (`partial_and_coalesced: true`) |
| Malformed JSON frame | **PASS** | Server returned `{"status":"ERROR","code":1001,"message":"JSON không hợp lệ..."}` and kept connection open |
| Wrong protocol version (`v=99`) | **PASS** | Server returned `ERR 1001: Sai phiên bản giao thức (v)` |
| Unknown action (`NON_EXISTENT_CMD`) | **PASS** | Server returned `ERR 1001: Lệnh không được hỗ trợ: NON_EXISTENT_CMD` |
| Oversized frame (`> 1 MB`) & unknown frame type (`0x99`) | **PASS** | Server logged bad frame, closed offending socket (`CLOSED (ConnectionError)`), stayed alive (`server_alive_after_bad_client: true`) |
| 20 MB chunked upload & SHA-256 corrupt rejection | **PASS** | `test_file_transfer_20mb_and_corrupt_checksum` passed |
| Bidirectional report download over socket | **PASS** | `test_download_report_over_socket` passed |

---

## 4. Concurrency, Race Conditions, Load & Recovery

| Test | Result | Actual Outcome / Evidence |
|---|---|---|
| 20 concurrent DB write threads (`test_services.py`) | **PASS** | 300/300 inserts, 0 `database is locked` errors |
| Concurrent `ROOM_ASSIGN` same room (`test_services.py`) | **PASS** | 1 succeeded, 1 returned `ERR 2006 SCHEDULE_CONFLICT` |
| Concurrent `PROCTOR_ASSIGN` same proctor (`test_services.py`) | **PASS** | 1 succeeded, 1 returned `ERR 2006 SCHEDULE_CONFLICT` |
| **`ROOM_ASSIGN` with conflicting `proctor_id` (`audit_e2e_security_net.py`)** | **FAIL** | **Allowed creating overlapping session 2 for `gt01`!** (`room_assign_with_conflicting_proctor_id: ALLOWED`) |
| **Concurrent `CANDIDATE_IMPORT` capacity race (`audit_e2e_security_net.py`)** | **FAIL** | **2 threads simultaneously inserted 4 students into a capacity=2 room!** (`outcomes: ["OK", "OK"]`, `actual_registered: 4`) |
| Stale `SAVE_ANSWER` `seq` race (`audit_e2e_security_net.py`) | **PASS** | Sending `seq=1` after `seq=3` did NOT overwrite newer answer (`stale_seq_ignored: true`) |
| Server restart mid-exam recovery (`audit_e2e_security_net.py`) | **PASS** | Stopping `SocketServer` and starting new `SocketServer` on same DB preserved 3 saved answers, `last_seq=3`, `remaining_sec=1799` on re-login + `JOIN_EXAM` |
| Offline `PendingAnswerQueue` + `ServerScheduler` auto-submit (`test_exam_flow.py`) | **PASS** | 5 offline answers synced on reconnect; expired session auto-submitted & graded |
| **100-client load test (`tests/load_test.py`)** | **FAIL** | 100/100 clients completed with 0 errors, 5000 answers, 100 results, **BUT `avg_save_ms` was `141.41 ms` (in `pytest`) and `138.16 ms` (standalone), failing `< 100 ms` assertion** due to `PRAGMA synchronous = FULL` + global `_write_lock` serializing 5000 `BEGIN IMMEDIATE` writes |
