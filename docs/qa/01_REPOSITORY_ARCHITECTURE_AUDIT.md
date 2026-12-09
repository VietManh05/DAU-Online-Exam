# Repository and Architecture Audit

## Baseline

- Repository: `VietManh05/DAU-Online-Exam`
- Branch/commit: `main` / `f9eee42`
- Worktree contained pre-existing, untracked `QA_BACKLOG_BUGLIST.md` and `_QA_AUDIT_PROGRESS.md`. They were preserved.
- Python: 3.15.2; Tk 9.0; Windows; display 1920x1080.
- `data\exam.db`, `exam.db-wal` and `exam.db-shm` existed. No live database inspection or mutation was performed.
- `docs\qa\` did not exist before this audit; these reports are new and do not overwrite existing reports.

## Source map

| Area | Actual files | Responsibility / evidence |
|---|---|---|
| Shared protocol and configuration | `common\protocol.py`, `common\constants.py`, `common\utils.py` | JSON/TCP framing, action names, limits, roles, config validation, timestamps |
| Client entry/network/queue | `client\main_client.py`, `client\socket_client.py`, `client\local_queue.py` | Tk startup; request IDs, send/receive, reconnect/heartbeat; pending answer queue |
| Client UI | `client\ui\auth_ui.py`, `question_exam_ui.py`, `exam_room_ui.py`, `admin_manager_ui.py`, `result_report_ui.py`, `helpers.py` | Login/role workspaces, question/request/paper flows, student/proctor screens, organization/scheduling, results/audit; `run_async` helper |
| Server entry/network | `server\main_server.py`, `server\socket_server.py`, `server\router.py`, `server\file_transfer.py` | Server startup; TCP client threads/framing; action dispatch; chunked upload/download |
| Authentication/RBAC | `server\session_middleware.py`, `server\services\user_service.py` | In-memory session tokens, permission map, password hash/lockout/user service/notification persistence |
| Exam request/papers | `server\services\exam_workflow_service.py` | Request creation/approval/return/resubmit, bank linking, paper generation/approval/handover |
| Legacy exam/question path | `server\services\subject_exam_service.py` | Questions, direct legacy exam create/review/approve/versioning |
| Schedule and assignment | `server\services\scheduling_security_service.py` | Plans, rooms, candidates, proctors, handover, code assignment |
| Live execution/recovery | `server\services\exam_execution_service.py`, `server\scheduler.py` | Open/join/waiting, paper access, answers, sync, submit, deadline processing |
| Grading/archive | `server\services\grading_archive_service.py` | Results, publication, reviews, exports, audit list and archive |
| Persistence/schema/seed | `server\db_manager.py`, `server\schema.sql`, `server\seed.py` | SQLite WAL, per-thread connections, migrations (schema version 5), sample accounts/data |
| Automated checks | `tests\test_protocol.py`, `test_bank_papers.py`, `test_exam_flow.py`, `test_exam_workflow.py`, `test_services.py`, `load_test.py`, `check_no_web.py` | Protocol, parser/generator, local TCP workflows, service/database checks, 100-client load, web-protocol guard |

## Verified request path

Static path in code:

`Tkinter control -> UI callback -> SocketClient.request(action, data, token) -> common.protocol JSON frame -> SocketServer client handler -> SessionManager.authenticate_and_authorize -> Router.dispatch -> Service -> DatabaseManager/SQLite -> response frame -> SocketClient pending request -> UI callback`.

The UI helper `client\ui\helpers.py::run_async` executes work in a background thread and returns callbacks through `widget.after`. This pattern is not used by the student waiting-room polling callback (see BUG-P1-06).

## Database entities observed

Core tables in `server\schema.sql` include `users`, `roles`, `students`, `lecturers`, `subjects`, `question_bank`, `question_options`, legacy `exams`/`exam_versions`/`exam_codes`, `exam_plans`, `exam_rooms`, `exam_sessions`, `exam_registrations`, `submissions`, `submission_answers`, `results`, `review_requests`, `audit_logs`, `notifications`, `exam_requests`, `exam_request_bank_questions`, `exam_papers`, `exam_request_papers`, and `exam_paper_questions`.

`exam_plans.exam_id` and `request_id` are independently nullable; there is no composite relation enforcing that the selected exam is a paper belonging to that request. `exam_sessions` permits nullable `proctor_id`. These schema facts are part of the schedule/approval findings, not proof by themselves that a runtime exploit was executed.

## Entry points

- Server: `server\main_server.py::main`; default database is `common.constants.DB_PATH` (`data\exam.db`); supports `--nogui`.
- Client: `client\main_client.py::main`; constructs `ClientMainApp`.
- Server listener and push wiring: `server\socket_server.py::SocketServer`.
- Role-to-screen routing: `client\ui\auth_ui.py::ClientMainApp._open_role_workspace`.

## Architecture findings

The existing Python/TCP/Tkinter/SQLite architecture is coherent and was not changed. SQLite connection management enables WAL, `synchronous=FULL`, foreign keys and a 5-second busy timeout. Current transaction locking serializes writes inside one `DatabaseManager` process, but schedule conflict reads occur before the transaction that creates/updates assignments; the check-and-write is therefore not an atomic reservation. No database uniqueness constraint models time-interval conflicts.

The product has both a request/paper workflow and a legacy direct exam workflow. Both remain routed and exposed; see BUG-P1-03. No architectural rewrite is proposed.
