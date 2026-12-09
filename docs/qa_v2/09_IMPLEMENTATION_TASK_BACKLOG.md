# Phase 8 — Implementation Task Backlog (Ordered by Dependency)

> **Execution rule:** Execute tasks in Wave 1 -> Wave 2 -> Wave 3 -> Wave 4 order so schema/security/backend invariants stabilize before UI and load tuning.

---

## Wave 1 — P0 Data Integrity, Migration & Server Authorization

```text
TASK-ID: TASK-001
Title: Fix live DB migration to add TRUONG_KHOA role and clear legacy is_head_of_dept flags
Priority: P0
Problem statement: Existing `data/exam.db` (user_version=2) upgrades to version 7 without inserting `TRUONG_KHOA` into `roles` and leaves `gv01.is_head_of_dept = 1`.
Business impact: Existing deployments cannot log in as Trưởng Khoa and retain legacy Trưởng Bộ môn flags.
Evidence/related BUG-ID: BUG-007
Files/modules likely affected: server/db_manager.py, server/schema.sql, tests/test_exam_workflow.py
Current behavior: `_apply_migrations` only alters workflow/result tables; `roles` and `users.is_head_of_dept` are untouched.
Expected behavior: Migration to current schema version idempotently seeds all `ALL_ROLES` into `roles` and resets `users.is_head_of_dept = 0`.
Implementation scope: Update `DatabaseManager._apply_migrations` (increment `CURRENT_SCHEMA_VERSION`); verify on a copy of `data/exam.db`.
Out of scope: Auto-promoting existing lecturers to `TRUONG_KHOA` without admin input.
Dependencies: None
Migration/protocol compatibility risks: Non-destructive SQLite migration; must preserve all existing rows.
Test cases to add/update: Migration test starting from v2 schema copy verifying `TRUONG_KHOA` role exists and `is_head_of_dept == 0` for all users.
Acceptance Criteria:
  1. Running `init_schema()` on a copy of `data/exam.db` adds `TRUONG_KHOA` to `roles`.
  2. `SELECT COUNT(*) FROM users WHERE is_head_of_dept != 0` returns `0`.
  3. All existing users/questions/sessions remain intact (`PRAGMA integrity_check == 'ok'`).
Definition of Done: Migration unit test passes on v2 DB copy; `pytest` passes.
Rollback/risk notes: Backup DB before running migration in production.
```

```text
TASK-ID: TASK-002
Title: Preserve lecturers.faculty on USER_UPDATE and add faculty selection to AdminUsersFrame
Priority: P0
Problem statement: `AdminUsersFrame` omits `faculty` on create/update, and `UserService.update_user` overwrites `lecturers.faculty` with `""`, breaking `head_faculty_scopes` for `TRUONG_KHOA`.
Business impact: Updating a lecturer wipes their faculty and blocks Trưởng Khoa from seeing or approving their exam papers.
Evidence/related BUG-ID: BUG-006
Files/modules likely affected: server/services/user_service.py, client/ui/admin_manager_ui.py, tests/test_services.py
Current behavior: `update_user` defaults `data.get("faculty", "")` and overwrites `lecturers.faculty` and `students.faculty`.
Expected behavior: `update_user` preserves existing `faculty` when omitted; `AdminUsersFrame` create/edit dialogs include `faculty` field for `GIANG_VIEN` and `SINH_VIEN`.
Implementation scope: Update `user_service.py` (`update_user`, `list_users` column alignment) and `AdminUsersFrame` dialogs.
Out of scope: Multi-faculty lecturer assignments.
Dependencies: None
Migration/protocol compatibility risks: Backward-compatible optional field `"faculty"`.
Test cases to add/update: Test `USER_UPDATE` on `gv01` without `"faculty"` keeps `'Công nghệ thông tin'`; UI create/edit sets `"faculty"`.
Acceptance Criteria:
  1. Editing `gv01` email/name without sending `faculty` leaves `lecturers.faculty == 'Công nghệ thông tin'`.
  2. Creating a new `GIANG_VIEN` in `AdminUsersFrame` persists their `faculty` so `truongkhoa01` can scope-approve their papers.
Definition of Done: Regression test added and passing.
Rollback/risk notes: Low risk.
```

```text
TASK-ID: TASK-003
Title: Preserve exam_papers version history when regenerating papers after Head return
Priority: P0
Problem statement: `ExamWorkflowService.generate_papers` executes `DELETE FROM exam_papers WHERE request_id = ?`, erasing returned papers and Trưởng Khoa's `return_reason`.
Business impact: Loss of auditability and paper version history when Khoa revises returned papers.
Evidence/related BUG-ID: BUG-004
Files/modules likely affected: server/schema.sql, server/db_manager.py, server/services/exam_workflow_service.py, tests/test_exam_workflow.py
Current behavior: Old `exam_papers` rows are deleted on regeneration.
Expected behavior: Old papers are marked `SUPERSEDED` (preserving `return_reason`, `approved_by`, `approved_at`), and new papers are inserted with `version_no + 1`.
Implementation scope: Add `version_no` to `exam_papers`, update unique index to `(request_id, version_no, paper_no)`, update `generate_papers`, `list_papers`, `submit_papers_for_approval`, `approve_papers`, `return_papers`, `send_to_khaothi` to operate on active version while keeping history queryable.
Out of scope: Question-by-question manual paper editor.
Dependencies: TASK-001 (schema migration sequencing)
Migration/protocol compatibility risks: Requires SQLite table rebuild for `exam_papers` to update `UNIQUE` constraint safely.
Test cases to add/update: Test TC14 (generate -> return -> regenerate -> verify old version `SUPERSEDED` with `return_reason` intact and new version `PENDING_HEAD_APPROVAL`).
Acceptance Criteria:
  1. Regenerating after `RETURN_PAPERS` retains old rows with `status='SUPERSEDED'` and original `return_reason`.
  2. `APPROVE_PAPERS` and `SEND_TO_KHAOTHI` only act on the latest non-superseded version.
Definition of Done: Schema migration + service tests pass.
Rollback/risk notes: Test table rebuild on copy of `data/exam.db`.
```

```text
TASK-ID: TASK-004
Title: Fix atomic room/proctor/capacity checks in SchedulingSecurityService
Priority: P0
Problem statement: `ROOM_ASSIGN` skips proctor overlap validation when `proctor_id` is passed, and `import_candidates` checks room capacity outside `db.transaction()`.
Business impact: Double-booked proctors and over-capacity exam rooms under concurrent requests.
Evidence/related BUG-ID: BUG-002, BUG-003
Files/modules likely affected: server/services/scheduling_security_service.py, tests/test_services.py
Current behavior: `assign_room` checks room overlap only; `import_candidates` checks `existing_cnt` before entering transaction.
Expected behavior: Shared `_ensure_proctor_available()` called inside `assign_room` and `assign_proctor` transactions; `import_candidates` checks actual capacity inside `with self.db.transaction() as conn:`.
Implementation scope: Refactor `assign_room`, `assign_proctor`, `import_candidates`.
Out of scope: Adding buffer minutes between sessions (unless configured).
Dependencies: None
Migration/protocol compatibility risks: None.
Test cases to add/update: Test `ROOM_ASSIGN` with conflicting `proctor_id` returns `ERR.SCHEDULE_CONFLICT`; 2-thread `import_candidates` barrier test respects room capacity.
Acceptance Criteria:
  1. `ROOM_ASSIGN` with an already-booked `proctor_id` fails with `ERR.SCHEDULE_CONFLICT` (`2006`).
  2. Concurrent `import_candidates` calls never exceed `exam_rooms.capacity`.
Definition of Done: Both concurrency/conflict tests pass deterministically.
Rollback/risk notes: Low risk.
```

```text
TASK-ID: TASK-005
Title: Restrict REVIEW_PROCESS authorization and scope for GIANG_VIEN
Priority: P0
Problem statement: Any `GIANG_VIEN` (e.g. `gv02`) can call `REVIEW_PROCESS` to change any student's score on any session.
Business impact: Critical grade tampering vulnerability.
Evidence/related BUG-ID: BUG-005
Files/modules likely affected: server/session_middleware.py, server/services/grading_archive_service.py, tests/test_exam_flow.py
Current behavior: `ACTION_PERMISSIONS[REVIEW_PROCESS]` allows `ROLE_GIANG_VIEN` without subject/request/assignment checks.
Expected behavior: Only `ROLE_KHAO_THI` (or explicitly assigned subject lecturer per approved policy) can process reviews; unrelated lecturers receive `ERR.FORBIDDEN`.
Implementation scope: Enforce ownership/subject scope in `process_review` and `list_reviews` (or restrict `REVIEW_PROCESS` to `ROLE_KHAO_THI` + scoped reviewer).
Out of scope: Multi-member grade appeal committee workflow.
Dependencies: Confirm BA rule whether `GIANG_VIEN` participates in review grading or only `KHAO_THI` records the outcome.
Migration/protocol compatibility risks: If `GIANG_VIEN` is removed from `REVIEW_PROCESS`, update `StaffResultFrame` visibility for `GIANG_VIEN`.
Test cases to add/update: Negative test verifying `gv02` calling `REVIEW_PROCESS` on `sv001`'s result fails with `ERR.FORBIDDEN`.
Acceptance Criteria:
  1. Unrelated lecturer receives `ERR.FORBIDDEN` (`1003`) on `REVIEW_PROCESS`.
  2. Audit log records any denied or approved score adjustment.
Definition of Done: Negative security test passes.
Rollback/risk notes: Coordinate with TASK-009 UI update.
```

---

## Wave 2 — P1 Workflow State, Duration, Samples & Security Guards

```text
TASK-ID: TASK-006
Title: Enforce role-specific state guards in ExamWorkflowService (reject, duration_minutes, and Khoa step)
Priority: P1
Problem statement: `KHOA` can `REJECT_EXAM` on `CHO_PDT_DUYET`, and `send_to_khaothi` hardcodes `DEFAULT_EXAM_DURATION_MINUTES` (45) instead of `row["duration_minutes"]`.
Business impact: Khoa can prematurely reject requests before PDT; exam sessions get wrong duration.
Evidence/related BUG-ID: BUG-010, BUG-011
Files/modules likely affected: server/services/exam_workflow_service.py, tests/test_exam_workflow.py
Current behavior: `reject` allows `KHOA` on `CHO_PDT_DUYET`; `send_to_khaothi` uses `DEFAULT_EXAM_DURATION_MINUTES`.
Expected behavior: Only `DAO_TAO` can approve/return/reject `CHO_PDT_DUYET`; `send_to_khaothi` copies `int(row["duration_minutes"])`; `KHOA` can generate papers directly from `DA_DUYET` without a redundant `APPROVE_EXAM` call (or has explicit `RECEIVE_REQUEST`).
Implementation scope: Update `list_pending`, `reject`, `generate_papers`, `send_to_khaothi`.
Out of scope: Changing overall request status strings unless needed.
Dependencies: None
Migration/protocol compatibility risks: Keep UI calls aligned in TASK-009.
Test cases to add/update: Negative test `KHOA` rejecting `CHO_PDT_DUYET` -> `ERR.FORBIDDEN`; test `send_to_khaothi` preserves 30/60/90 min duration.
Acceptance Criteria:
  1. `KHOA` cannot view or reject `CHO_PDT_DUYET` requests.
  2. `exams.duration_minutes` after `SEND_TO_KHAOTHI` equals `exam_requests.duration_minutes`.
Definition of Done: Workflow tests updated and passing.
Rollback/risk notes: Low risk.
```

```text
TASK-ID: TASK-007
Title: Fix bank_parser header compatibility with seed.py sample files
Priority: P1
Problem statement: `seed.py` generates `cau_hoi_mau_15.xlsx/.csv/_bang.docx` with `"Câu hỏi"` header while `bank_parser.py` strictly expects `"Nội dung"`.
Business impact: Sample files fail `UPLOAD_BANK` import with 15 row errors.
Evidence/related BUG-ID: BUG-012
Files/modules likely affected: server/services/bank_parser.py, server/seed.py, tests/test_bank_papers.py
Current behavior: 3/4 sample files generated by `seed.py` fail `parse_bank_file()`.
Expected behavior: `bank_parser.py` accepts `"Nội dung"` and `"Câu hỏi"` headers cleanly, and `seed.py` uses unified `"Nội dung"` header.
Implementation scope: Normalize column aliases in `bank_parser.py` and align `seed.py`.
Out of scope: Supporting arbitrary unstructured Word layouts.
Dependencies: None
Migration/protocol compatibility risks: Backward-compatible with both existing templates.
Test cases to add/update: Unit test running `parse_bank_file()` on all files created by `generate_sample_files()`.
Acceptance Criteria:
  1. `parse_bank_file()` returns `valid=True` and `15` questions for all 4 `cau_hoi_mau_15.*` files and `1000` for `ngan_hang_1000.*`.
Definition of Done: Sample parser unit tests pass.
Rollback/risk notes: None.
```

```text
TASK-ID: TASK-008
Title: Enforce CLOSED-only ARCHIVE_BUILD, proctor-scoped INCIDENT_LOG, CLOSE_EXAM parity, and un-publish demo session
Priority: P1
Problem statement: `ARCHIVE_BUILD` archives `PENDING`/`OPEN` sessions; unassigned proctors can `INCIDENT_LOG`; `CLOSE_EXAM` has RBAC/service mismatch; `seed.py` pre-publishes Ca 1 results.
Business impact: Premature session archival, spoofed incidents, broken Khảo thí emergency close, and unapproved score leak on demo.
Evidence/related BUG-ID: BUG-014, BUG-015, BUG-016, BUG-018
Files/modules likely affected: server/services/grading_archive_service.py, server/services/exam_execution_service.py, server/seed.py, tests/test_services.py, tests/test_exam_flow.py
Current behavior: Missing state/scope checks; `seed.py` sets `results_published=1`.
Expected behavior: `build_archive` requires `status == 'CLOSED'`; `log_incident` requires assigned proctor; `close_session` clarifies `ROLE_KHAO_THI` vs assigned `ROLE_GIAM_THI`; `seed.py` sets `results_published=0`.
Implementation scope: Service guards + seed update.
Out of scope: New archive format.
Dependencies: Update `test_services.py:384` (which archived session 1 directly before closing it!).
Migration/protocol compatibility risks: Test fixtures that expect `results_published=1` on seeded session 1 must explicitly call `APPROVE_RESULTS` + `PUBLISH_RESULTS`.
Test cases to add/update: Negative tests for archiving `PENDING`/`OPEN` session, unassigned proctor `INCIDENT_LOG`, and unpublished score after submit on seeded session 1.
Acceptance Criteria:
  1. `ARCHIVE_BUILD` on `PENDING` or `OPEN` session returns `ERR.INVALID_STATE`.
  2. Unassigned proctor calling `INCIDENT_LOG` receives `ERR.FORBIDDEN`.
  3. Seeded session 1 does not display student score until `APPROVE_RESULTS` + `PUBLISH_RESULTS`.
Definition of Done: All negative and E2E tests pass.
Rollback/risk notes: Update existing test `test_exam_lifecycle_codes_handover_conflict_and_archive` to close session 1 before archiving.
```

---

## Wave 3 — P1/P2 UI Alignment, Role Separation & Missing Controls

```text
TASK-ID: TASK-009
Title: Realign role workspaces, remove forbidden tabs/buttons, and give KHAO_THI full scheduling UI
Priority: P0/P1
Problem statement: `DAO_TAO` holds `ROOM_ASSIGN`/`CANDIDATE_IMPORT`/`PROCTOR_ASSIGN` buttons that fail `[1003]`; `KHAO_THI` has no UI for them; `KHOA`/`TRUONG_KHOA`/`GIANG_VIEN` get `[1003]` popups on login; `TRUONG_KHOA` cannot preview papers.
Business impact: Full workflow cannot be operated through the Tkinter GUI.
Evidence/related BUG-ID: BUG-001, BUG-008, BUG-009
Files/modules likely affected: client/ui/auth_ui.py, client/ui/admin_manager_ui.py, client/ui/question_exam_ui.py, client/ui/result_report_ui.py
Current behavior: Misplaced buttons, forbidden initial calls, and missing `PREVIEW_PAPER` UI.
Expected behavior:
  - `DAO_TAO` sees Subjects + Request Queue (with full request detail view for Approve/Return/Reject) + Reports/Archive/Audit; no room/candidate/proctor controls, no "Tạo yêu cầu" button.
  - `KHAO_THI` `ExamOfficeFrame` has Handover Accept, Plan Create, Room/Session Assign, Candidate Import, Proctor Assign, Generate/Assign Codes, Lock Config, Approve & Publish Results.
  - `KHOA` sees approved requests & generated papers (`LIST_PAPERS`/`PREVIEW_PAPER`), generates using request's `expected_question_count`/`expected_paper_count`, submits to Trưởng Khoa, sends approved papers to Khảo thí; no `ReportAuditFrame`.
  - `TRUONG_KHOA` sees scoped pending approval queue, opens full `PREVIEW_PAPER` (questions, options, points, duration) before Approve/Return; no `ReportAuditFrame`.
  - `GIANG_VIEN` does not trigger forbidden `SESSION_LIST`/`STATS_SCORE` popups on login; `QuestionBankFrame` lets lecturer pick `request_id` from dropdown when uploading.
Implementation scope: Refactor role tabs and dialogs across the 4 client UI modules.
Out of scope: Rewriting Tkinter into another UI framework.
Dependencies: TASK-005, TASK-006
Migration/protocol compatibility risks: Uses existing protocol commands (`LIST_PAPERS`, `PREVIEW_PAPER`, `ROOM_ASSIGN`, etc.).
Test cases to add/update: Automated Tkinter `mainloop()` test logging into all 8 roles with 0 `[1003]` popups and executing end-to-end UI flow from GV -> PDT -> KHOA -> TK -> KHAO_THI -> GT -> SV.
Acceptance Criteria:
  1. Logging in with each of the 8 roles produces 0 error popups.
  2. Full E2E flow succeeds via Tkinter UI handlers without touching DB directly.
Definition of Done: Automated Tk UI suite passes across all 8 roles.
Rollback/risk notes: Keep UI simple with 1 primary action per screen.
```

```text
TASK-ID: TASK-010
Title: Fix multi-paper scheduling model (1 ExamRequest -> 1 ExamPlan with N ExamCodes)
Priority: P1
Problem statement: `send_to_khaothi` creates N separate `exams` records for N papers of 1 request, forcing Khảo thí to create N separate `exam_plans`.
Business impact: Clunky multi-paper workflow where 1 exam with 5 variants cannot share a single plan/session cleanly.
Evidence/related BUG-ID: BUG-017
Files/modules likely affected: server/services/exam_workflow_service.py, server/services/scheduling_security_service.py, server/schema.sql
Current behavior: 1 `exam_paper` -> 1 `exams` -> 1 `exam_plans`.
Expected behavior: Option A: `send_to_khaothi` creates 1 `exams` record for the approved request and N `exam_codes` (`P01..P0N`) from the N approved `exam_papers`, so Khảo thí creates 1 plan and assigns all N codes across candidates in the room/session.
Implementation scope: Consolidate `send_to_khaothi` paper-to-exam bridging and update `list_schedulable_papers` / `create_plan`.
Out of scope: Multi-subject single exam.
Dependencies: TASK-003, TASK-006
Migration/protocol compatibility risks: Verify compatibility with existing `exam_request_papers` records.
Test cases to add/update: Test 1 request with 5 approved papers produces 1 schedulable exam with 5 codes (`P01..P05`) and distributes all 5 codes to students in 1 session.
Acceptance Criteria:
  1. A 5-paper request requires only 1 `PLAN_CREATE` call to schedule.
  2. Candidates in the session receive codes `P01..P05` cleanly.
Definition of Done: `test_exam_workflow.py` and `load_test.py` updated and passing.
Rollback/risk notes: Medium refactor; coordinate with `ExamOfficeFrame` UI.
```

```text
TASK-ID: TASK-011
Title: Fix Tkinter thread-safety in helpers.py and ReportAuditFrame
Priority: P2
Problem statement: `ReportAuditFrame._load_audits` reads `StringVar` inside worker thread; `helpers.py` does not catch `RuntimeError` when mainloop stops.
Business impact: Background thread tracebacks on window close or rapid tab switching.
Evidence/related BUG-ID: BUG-019
Files/modules likely affected: client/ui/helpers.py, client/ui/result_report_ui.py
Current behavior: `RuntimeError: main thread is not in main loop` in background threads.
Expected behavior: Capture `StringVar.get()` on Tk main thread before `run_async`; catch `(tk.TclError, RuntimeError)` in `helpers.py`.
Implementation scope: Audit all `run_async` lambdas across `client/ui/*.py` and fix `helpers.py`.
Out of scope: N/A
Dependencies: None
Migration/protocol compatibility risks: None.
Test cases to add/update: Tk lifecycle test destroying root while async tasks finish produces 0 stderr exceptions.
Acceptance Criteria:
  1. Zero `RuntimeError` tracebacks when running `audit_ui.py` / closing `ClientMainApp`.
Definition of Done: Clean Tk shutdown confirmed.
Rollback/risk notes: None.
```

---

## Wave 4 — P1/P2 Performance, Hardening & Documentation Sync

```text
TASK-ID: TASK-012
Title: Investigate and resolve 100-client SAVE_ANSWER latency >= 100 ms failure in load_test.py
Priority: P1
Problem statement: `tests/load_test.py` fails `assert avg_ms < 100.0` (observed `141.41 ms` in pytest, `138.16 ms` standalone).
Business impact: Baseline test suite fails (`33 passed, 1 failed`) and high-concurrency answer saves exceed 100 ms target.
Evidence/related BUG-ID: BUG-013
Files/modules likely affected: server/db_manager.py, server/services/exam_execution_service.py, tests/load_test.py
Current behavior: 5000 `SAVE_ANSWER` calls from 100 concurrent clients average 138–141 ms due to `PRAGMA synchronous = FULL` + global `_write_lock` serialization.
Expected behavior: Achieve `< 100 ms` average latency under 100 concurrent clients without losing ACID durability on server crash.
Implementation scope: Benchmark `PRAGMA synchronous = NORMAL` (SQLite recommended WAL setting) and/or reduce SQL statements inside `save_answer` transaction (e.g., avoid redundant `SELECT` if `UPDATE`/`INSERT` suffices).
Out of scope: Weakening test assertion or bypassing SQLite persistence.
Dependencies: None
Migration/protocol compatibility risks: Check durability trade-offs of `NORMAL` vs `FULL` in WAL mode.
Test cases to add/update: `python -m pytest -v` (34/34 passing) and `python -m tests.load_test`.
Acceptance Criteria:
  1. `python -m tests.load_test` passes with 0 errors, 5000 answers saved, 100 results, and `avg_save_ms < 100.0`.
Definition of Done: Full `pytest -v` passes 100%.
Rollback/risk notes: Document durability trade-off in `docs/ASSUMPTIONS.md`.
```

```text
TASK-ID: TASK-013
Title: Complete notifications, persistent lockout, minor UI fixes, and synchronize docs
Priority: P2/P3
Problem statement: Notifications only cover initial request creation/return; lockouts are RAM-only; `auth_ui.py` login hint and password prompt are stale; `TrainingOrganizationFrame` lacks `SUBJECT_UPDATE`; docs contradict code.
Business impact: Incomplete notifications, lockout reset on restart, stale demo/operator docs.
Evidence/related BUG-ID: BUG-020, BUG-021, BUG-022, BUG-023, BUG-024, BUG-025
Files/modules likely affected: server/services/exam_workflow_service.py, server/services/user_service.py, client/ui/auth_ui.py, client/ui/admin_manager_ui.py, README.md, docs/*.md
Current behavior: Partial notification coverage, in-memory lockout, stale docs and minor UI labels.
Expected behavior: Full workflow notifications, DB-backed lockout (or explicit cleanup), accurate UI hints/edit subject button, updated README & docs.
Implementation scope: Incremental hardening after P0/P1 fixes land.
Out of scope: Adding external email/SMS gateways.
Dependencies: TASK-001 through TASK-012
Migration/protocol compatibility risks: None.
Test cases to add/update: Notification tests across workflow stages; lockout persistence test; `SUBJECT_UPDATE` UI test.
Acceptance Criteria:
  1. All workflow handoffs generate DB notifications for target role(s).
  2. `README.md` and `docs/` accurately reflect the 8 roles, `truongkhoa01`/`khoa01` accounts, and actual test commands/counts.
Definition of Done: Regression suite passes and documentation review signed off.
Rollback/risk notes: Low risk.
```
