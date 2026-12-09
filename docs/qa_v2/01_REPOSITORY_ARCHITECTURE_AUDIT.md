# Phase 1 — Repository Inventory & Architecture Map

## 1. Repository Tree (Non-cache Source & Docs)

```text
.
├─ config.json
├─ requirements.txt
├─ README.md
├─ QA_BACKLOG_BUGLIST.md          (untracked pre-existing artifact)
├─ _QA_AUDIT_PROGRESS.md          (untracked pre-existing artifact)
├─ common/
│  ├─ __init__.py
│  ├─ constants.py                # Paths, config.json validation, TCP/security/exam constants, 8 roles
│  ├─ logging_config.py           # File/console logger setup
│  ├─ protocol.py                 # 4B len + 1B type framing, ERR codes, ACTIONS enum, JSON encode/decode
│  └─ utils.py                    # Local/LAN IP discovery, UTC ISO time, SHA-256, filename sanitization
├─ server/
│  ├─ __init__.py
│  ├─ main_server.py              # CLI entrypoint (--host, --port, --nogui)
│  ├─ server_gui.py               # ServerDashboardApp (Tkinter monitor, IP/port banner, client table, log viewer)
│  ├─ socket_server.py            # Multi-threaded TCP Server (1 daemon thread/client), push, stale prune
│  ├─ session_middleware.py       # In-memory SessionManager, token TTL, single-active-session kick, RBAC map
│  ├─ router.py                   # RequestContext & Router.dispatch() mapping ACTIONS -> services
│  ├─ file_transfer.py            # Chunked 64KB upload/download + SHA-256 verification
│  ├─ db_manager.py               # SQLite WAL + synchronous=FULL + foreign_keys=ON + RLock transaction + backup
│  ├─ schema.sql                  # 23 SQLite tables + indexes
│  ├─ seed.py                     # Demo data seeder + sample import files generator
│  ├─ scheduler.py                # 1s polling thread: auto_submit_expired_sessions, prune_stale_connections, backup
│  └─ services/
│     ├─ user_service.py          # Auth, PBKDF2, IP/user lockout, notifications, audit_logs, user CRUD, student CSV/XLSX import
│     ├─ subject_exam_service.py  # Subjects CRUD, question bank CRUD, legacy question import, legacy exam read/versions
│     ├─ exam_workflow_service.py # Exam requests, linked bank import, paper gen, Head approval, handover to Khảo thí
│     ├─ bank_parser.py           # Strict parser for .xlsx/.csv/.docx used by ExamWorkflowService.import_bank
│     ├─ paper_generator.py       # 50/30/20 quota allocator & random multi-paper generator (4-6 papers)
│     ├─ scheduling_security_service.py # Handover accept, plan create, room/session, proctor assign, candidates, exam codes, config lock
│     ├─ exam_execution_service.py # open_session, monitor, close_session, incident, waiting room, join/resume, get_paper, save/flag/sync, submit, auto-submit
│     └─ grading_archive_service.py # grade_submission_in_tx, get_result, approve_results, publish_results, stats, reviews, CSV/XLSX export, ZIP archive
├─ client/
│  ├─ __init__.py
│  ├─ main_client.py              # Client Tkinter entrypoint
│  ├─ socket_client.py            # Sync req_id over async recv thread, PING heartbeat, exponential backoff reconnect, file chunk upload/download
│  ├─ local_queue.py              # PendingAnswerQueue (~/.dau_exam/pending_<user>_<sid>.json) with seq retry & SYNC_ANSWERS
│  └─ ui/
│     ├─ helpers.py               # run_async() background thread -> widget.after(0, ...), format_err()
│     ├─ auth_ui.py               # ClientMainApp: server connect, login, notification modal, change password, role notebook routing
│     ├─ admin_manager_ui.py      # AdminUsersFrame, TrainingOrganizationFrame, ExamOfficeFrame
│     ├─ question_exam_ui.py      # QuestionBankFrame, ExamBuilderFrame
│     ├─ exam_room_ui.py          # StudentExamPortal, _ExamRoomView, ProctorDashboardFrame
│     └─ result_report_ui.py      # StudentResultFrame, StaffResultFrame, ReportAuditFrame
├─ tests/
│  ├─ check_no_web.py             # AST & regex guard forbidding HTTP/WS/web frameworks
│  ├─ load_test.py                # 100 concurrent clients x 50 questions load test
│  ├─ test_protocol.py            # Framing, split/coalesced packets, malformed JSON, 20MB upload, download
│  ├─ test_bank_papers.py         # Quota & bank_parser unit tests
│  ├─ test_services.py            # DB concurrency, PBKDF2/lockout/SQLi/RBAC, 1000-q import, scheduling conflicts, archive
│  ├─ test_exam_flow.py           # Waiting room, delayed open, head scope, handover, request-edit, save/resume/idempotent submit, offline queue, scheduler
│  └─ test_exam_workflow.py       # Request -> bank -> PDT -> Khoa -> TruongKhoa -> Khảo thí -> Plan -> Migrations -> Notifications
├─ tools/
│  ├─ gen_sample_bank.py          # Generates ngan_hang_1000.{xlsx,csv,docx} with header ["STT","Nội dung",...]
│  └─ simulate_students.py        # 30 concurrent student logins test script
└─ docs/                          # architecture_and_diagrams.md, ASSUMPTIONS.md, DEMO_SCRIPT.md, demo_script_15m.md, PROGRESS.md, PROTOCOL.md, REPOSITORY_AUDIT.md, wireshark_and_report_v4.md, qa/, qa_v2/
```

---

## 2. End-to-End Request Lifecycle (Tkinter -> DB -> UI)

1. **Tkinter UI (`client/ui/*.py`)**: Event callback invokes `run_async(widget, work_fn, on_success, on_error)` in `client/ui/helpers.py`.
2. **Client Transport (`client/socket_client.py`)**:
   - `SocketClient.request()` builds `make_request(action, data, token)` with UUID `req_id` and registers `_PendingRequest` in `self._pending`.
   - `send_frame(sock, FRAME_JSON, encode_msg(msg))` writes `[4B big-endian length][0x01][UTF-8 JSON]` under `self._send_lock`.
   - Background `ClientRecv` thread reads frames via `recv_frame()`, routes `PUSH` messages (`FILE_BEGIN`, `FILE_END`, `SESSION_KICKED`, `SERVER_SHUTDOWN`, `FORCE_SUBMIT`) to `on_push`, or matches `req_id` to wake waiting caller.
   - `ClientHeartbeat` sends `PING` every 10s; 3 consecutive failures trigger disconnect + `ClientReconnect` exponential backoff (`1, 2, 4, 8, 16, 30` s) calling `RESUME_SESSION`.
3. **Server Transport (`server/socket_server.py`)**:
   - `TCPAcceptLoop` spawns 1 daemon thread (`_client_worker`) per accepted TCP connection.
   - Reads frames via `recv_frame()` (1 MB max frame). Binary file chunks (`0x02`) go to `FileTransferManager.receive_chunk()`. JSON frames (`0x01`) go through `decode_msg()` -> `Router.dispatch(req, ctx)`.
4. **Auth & RBAC Middleware (`server/session_middleware.py`)**:
   - `SessionManager.authenticate_and_authorize()` bypasses `PUBLIC_ACTIONS` (`PING`, `GET_SERVER_INFO`, `LOGIN`, `RESUME_SESSION`), validates in-memory `token` & sliding 4h TTL, checks `ACTION_PERMISSIONS[action]`.
5. **Router & Services (`server/router.py`, `server/services/*.py`)**:
   - Dispatches to one of 6 instantiated services (`UserService`, `SubjectExamService`, `SchedulingSecurityService`, `GradingArchiveService`, `ExamExecutionService`, `ExamWorkflowService`).
6. **Database Layer (`server/db_manager.py`, `server/schema.sql`)**:
   - Thread-local `sqlite3.Connection` (`PRAGMA journal_mode=WAL`, `synchronous=FULL`, `foreign_keys=ON`, `busy_timeout=5000`).
   - Writes serialized in-process by `self._write_lock` (`RLock`) + `BEGIN IMMEDIATE` ... `COMMIT`/`ROLLBACK`.
7. **Response & UI Update**:
   - `SocketServer` sends JSON `OK` or `ERROR` frame (and streams file chunks if `ctx.post_send_file` is set).
   - `run_async` posts `on_success` / `on_error` back to Tk main thread via `widget.after(0, ...)`.

---

## 3. Background Schedulers & Threading Model

- **Server threads:**
  - `TCPAcceptLoop` (`SocketServer._accept_loop`)
  - `Client-<ip>:<port>` per active client (`SocketServer._client_worker`)
  - `ServerScheduler` (`server/scheduler.py`): polls every `SCHEDULER_POLL_SEC = 1.0` s -> calls `auto_submit_expired_sessions()`, `prune_stale_connections()` (`> 30s` idle), and `db.backup_to()` every `15 * 60` s.
  - Note: Server Dashboard GUI (`ServerDashboardApp`) adds `after(150, _drain_logs)` and `after(1000, _refresh_dashboard)`.
- **Client threads:**
  - Tk main thread
  - `ClientRecv`, `ClientHeartbeat`, optional `ClientReconnect` (`SocketClient`)
  - `AnswerQueueWorker` (`PendingAnswerQueue` in `local_queue.py`): flushes `~/.dau_exam/pending_<user>_<sid>.json` every 0.5s / retry every 3s / `SYNC_ANSWERS` every 30s.
  - Ad-hoc daemon threads from `run_async()` in `client/ui/helpers.py`.

---

## 4. Database Entities & Relationships (23 Tables in `server/schema.sql`)

| Domain | Tables | Key Relations / Constraints |
|---|---|---|
| Identity & Scope | `roles`, `users`, `students`, `lecturers`, `head_faculty_scopes`, `login_failures`, `login_lockouts` | `users.role_id -> roles(id)`, `students/lecturers/head_faculty_scopes.user_id -> users(id) ON DELETE CASCADE`; legacy column `users.is_head_of_dept` still present |
| Curriculum & Question Bank | `subjects`, `question_bank`, `question_options` | `question_bank.subject_id -> subjects(id)`; `question_options.question_id -> question_bank(id) ON DELETE CASCADE` |
| Exam Request & Papers | `exam_requests`, `exam_request_bank_questions`, `exam_papers`, `exam_paper_questions`, `exam_request_papers` | `exam_request_bank_questions` links request to selected bank questions; `exam_request_papers(paper_id PK, exam_id UNIQUE)` bridges new workflow `exam_papers` to legacy `exams` |
| Legacy/Execution Exams & Codes | `exams`, `exam_versions`, `exam_questions`, `exam_codes`, `exam_code_questions`, `handover_logs` | `exam_codes(exam_id, code)` unique; `exam_code_questions` stores `option_order_json` and `correct_option_id` |
| Scheduling | `exam_plans`, `exam_rooms`, `exam_sessions`, `exam_registrations` | `exam_plans.request_id -> exam_requests(id)`, `exam_plans.exam_id -> exams(id)`; `exam_sessions.plan_id/room_id/proctor_id`; `exam_registrations(exam_session_id, student_id)` unique |
| Exam Execution & Grading | `submissions`, `submission_answers`, `results`, `review_requests`, `review_history`, `incidents` | `submissions(exam_session_id, student_id)` unique; `submission_answers(submission_id, question_id)` unique; `results.submission_id` unique |
| Audit & Notifications | `audit_logs`, `notifications` | `notifications.user_id -> users(id)` |

---

## 5. Section 21 Repository Reference Audit

| Keyword / Reference | Found In Codebase? | Actual Implementation Status |
|---|---|---|
| `TRUONG_BO_MON` | **NOT FOUND** in `.py`/`.sql` | Replaced by `TRUONG_KHOA`; no `TRUONG_BO_MON` role exists in `constants.py` or `seed.py` |
| `is_head_of_dept` | **FOUND** (`schema.sql:18`, `user_service.py`, `session_middleware.py`, `admin_manager_ui.py`, tests) | Not used for authorization (`session_middleware.py` checks `ROLE_TRUONG_KHOA`), **BUT** live `data/exam.db` still has `gv01.is_head_of_dept = 1`, `user_service.py` still stores/returns it, and `admin_manager_ui.py:230` hardcodes `"is_head_of_dept": False` |
| `EXAM_CREATE`, `EXAM_SUBMIT_REVIEW`, `EXAM_APPROVE` | **FOUND** (retired) | `ACTION_PERMISSIONS` maps them to `set()`; `SubjectExamService` raises `ERR.FORBIDDEN` |
| `CREATE_EXAM_REQUEST`, `LIST_MY_REQUESTS`, `LIST_PENDING_EXAMS` | **FOUND** | Implemented in `exam_workflow_service.py`; `LIST_PENDING_EXAMS` granted to `{DAO_TAO, KHOA, TRUONG_KHOA}` |
| `send_to_khaothi` | **FOUND** | `ExamWorkflowService.send_to_khaothi` (`exam_workflow_service.py:635`) |
| `join_exam`, `open_session` | **FOUND** | `ExamExecutionService.join_exam`, `open_session` (`exam_execution_service.py:62,294`) |
| `create_plan`, `assign_room`, `assign_proctor` | **FOUND** | `SchedulingSecurityService` (`scheduling_security_service.py:135,250,363`) |
| `create_request` | **FOUND** | `ExamWorkflowService.create_request` (`exam_workflow_service.py:158`) |
| `notify_user_fn` | **FOUND** | `RequestContext.notify_user_fn` -> `SocketServer.send_push_to_user` (used for `FORCE_SUBMIT` push; DB notifications use `UserService.create_notification`) |
