# Reconciliation against the current working tree

**Review date:** 2026-12-09 (+07:00)  
**Scope:** Updated after regression and benchmark execution on the current working tree. “Code fix present” does not replace manual GUI or physical LAN acceptance.

The audit in files `00`–`10` records an earlier state. Several findings were addressed in the shared working tree after that snapshot, so its old source lines and release checklist must not be treated as current evidence.

## Finding status

| IDs | Current source status | Current evidence / remaining gate |
|---|---|---|
| BUG-001 | FIXED IN CODE | `ExamOfficeFrame` exposes schedule, room, candidate, and proctor actions; middleware grants those commands to `KHAO_THI`. GUI flow not rerun. |
| BUG-002 | FIXED IN CODE | `SchedulingSecurityService.assign_room` calls `_ensure_proctor_available` inside the transaction. Regression not rerun. |
| BUG-003 | FIXED IN CODE | Candidate capacity count and insertion run in `DatabaseManager.transaction()` (`BEGIN IMMEDIATE`). Concurrency regression not rerun. |
| BUG-004 | FIXED IN CODE | Paper generation advances `version_no`, records a generation batch, and marks prior papers superseded rather than deleting their history. Workflow regression not rerun. |
| BUG-005 | FIXED IN CODE | Review processing is restricted to `KHAO_THI`; review create/resolve now also validate role, IDs, pending state, and serialize state changes. Regression not rerun. |
| BUG-006 | FIXED IN CODE | Admin editor sends faculty fields; `USER_UPDATE` preserves an existing faculty when omitted. Regression not rerun. |
| BUG-007 | FIXED IN CODE | Migration inserts current roles and clears the obsolete `is_head_of_dept` flag without promoting legacy users. Migration against a copied v2 DB not rerun. |
| BUG-008 | FIXED IN CODE | Login routes `KHOA`, `TRUONG_KHOA`, and `GIAM_THI` to their respective workspaces; current tabs match middleware roles. GUI not rerun. |
| BUG-009 | FIXED IN CODE | Faculty workflow uses request counts and configured paper/question counts; head approval lists and previews papers before approval. GUI not rerun. |
| BUG-010 | FIXED IN CODE | `REJECT_EXAM` is limited to `DAO_TAO`; service verifies `CHO_PDT_DUYET`. Regression not rerun. |
| BUG-011 | FIXED IN CODE | Handover creates the exam using the approved request’s `duration_minutes`. Regression not rerun. |
| BUG-012 | FIXED IN CODE | Bank parser normalizes “Câu hỏi” and related aliases to “Nội dung”. Sample files were not parsed in this review. |
| BUG-013 | VERIFIED IN ISOLATION | `python -m pytest -q`: **61 passed**, including the 100-client load test. Three independent standalone runs of `python tests/load_test.py`: 100 clients, 5,000 saves, 100 results each; average 5.90–6.64 ms, p95 13.34–14.86 ms, 23.78–24.08 s. An extra eight-run diagnostic sequence on an otherwise idle host produced no internal errors (4.51–10.57 ms average, 100 results each). Earlier intermittent failures coincided with concurrent CPU-heavy agent sessions, produced no captured traceback, and did not reproduce in isolation; root cause remains unproven. The paced request interval is 360–480 ms; durable commits remain `synchronous=FULL` with no batched acknowledgments. The 100 ms average target passes; p95 is recorded for visibility, not a separate stated gate. |
| BUG-014 | FIXED IN CODE | Demo session seed sets `results_published=0`; result reads also require publication. Regression not rerun. |
| BUG-015 | FIXED IN CODE | Archive builder checks `status == 'CLOSED'` before packaging. Regression not rerun. |
| BUG-016 | FIXED IN CODE | Incident logging checks the session’s assigned `proctor_id`. Regression not rerun. |
| BUG-017 | FIXED IN CODE | Handover creates one locked exam and attaches each paper as an exam code; the plan is linked to the request/exam. Workflow regression not rerun. |
| BUG-018 | FIXED IN CODE | `CLOSE_EXAM` permissions and the close-session service both restrict the action to the assigned proctor. |
| BUG-019 | PARTIAL / GUI GATE | `run_async` catches `TclError` and `RuntimeError`; audit/report filters are captured on the UI thread. The Tk lifecycle regression passed in the full suite; full role-by-role click-through remains unrun. |
| BUG-020 | OUT OF CURRENT SCOPE | `docs/ASSUMPTIONS.md` records the scope decision from README, demo, protocol, schema, and UI: no independent schedule publish/reschedule/cancel, pause/resume, open-window override, or new-request draft flow. The existing fixed-deadline and proctor-window rules remain in effect. |
| BUG-021 | PARTIAL | Notification producers and recipient patterns are listed in `12_NOTIFICATION_COVERAGE.md`; the header displays unread count on login and notification refresh. GUI recipient walkthrough remains unrun. |
| BUG-022 | FIXED IN CODE | Login failures and per-user lockouts persist in SQLite. This review also removed IP-wide lockout so one client behind a shared IP cannot lock other users; per-user lockout regression not rerun. |
| BUG-023 | FIXED / CURRENT EVIDENCE RECORDED | `README.md`, demo, assumptions, progress, and this reconciliation describe current behavior. Historical QA v2 files `00`–`10` remain an explicitly dated snapshot. |
| BUG-024 | FIXED / VERIFIED | Login text lists demo accounts; forced password-change hint now matches the server minimum of eight characters. Full TCP suite passed. |
| BUG-025 | FIXED IN CODE | Training account panes expose student/lecturer import; training subject UI exposes edit. GUI not rerun. |

## Release-blocker closure (2026-12-09)

| Blocker | Status | Current evidence |
|---|---|---|
| Exam content must not change after approval/handover (P1) | CLOSED / VERIFIED | Schema v16 stores content, topic, difficulty, option snapshots, and the correct order in `exam_paper_questions`; handover copies the same snapshot into `exam_code_questions`. Preview, delivery, resume, and grading read the snapshots. Regression drops the live-edit triggers, mutates `question_bank`/`question_options`, and confirms preview and in-flight delivery are unchanged. A v15→v16 migration test removes the new columns, upgrades, and verifies paper/code snapshots are backfilled. Grading validates that `correct_option_id` belongs to the snapshotted option set. |
| Lecturer subject scope for question CRUD/import (P1) | CLOSED / VERIFIED | `_ensure_subject_access`, `_ensure_question_access`, `list_questions`, classification review/history, and `import_questions_from_file` now require `subjects.lecturer_id == actor.user_id`; the legacy `created_by` fallback was removed. Regression covers cross-lecturer create/update/delete/import, subject reassignment, and the new owner’s access. |
| Server-side `must_change_password` (P1) | CLOSED / VERIFIED | A persisted `users.must_change_password` flag is carried in `SessionInfo` and enforced in `Router.dispatch`; only `CHANGE_PASSWORD`, `LOGOUT`, and `HEARTBEAT` are allowed. Regression flags a non-default password and a legacy account still using the default hash, verifies business actions are blocked, changes the password, and confirms the flag clears and actions resume. |
| AI provider must use HTTPS (P2) | CLOSED / VERIFIED | Both `OpenAICompatibleProvider.ensure_configured` and `GoogleGeminiProvider.ensure_configured` reject plain-HTTP and malformed endpoints before any request. Regression covers both providers and a valid HTTPS endpoint. |
| 100-client load stability (P2) | PASS IN ISOLATION / RESIDUAL RISK | Eleven consecutive isolated runs (eight diagnostic + three standalone) completed with 100 results and no internal server errors; standalone averages were 5.90–6.64 ms at p95 13.34–14.86 ms. `synchronous=FULL` is retained. Earlier intermittent internal errors produced no captured server traceback and coincided with concurrent CPU-heavy agent sessions; they did not reproduce on an idle host, so host contention is the leading hypothesis, not a proven root cause. |

## Release disposition

**NOT READY FOR RELEASE.** Automated regression is green (61 passed), web-transport guard passes, and the 100-client average meets the 100 ms target at the documented request cadence. The four content/security blockers are closed/verified in code and automated tests; load passes in isolation with residual risk under heavy host contention. The remaining release gate is GUI role-by-role click-through/recipient confirmation and physical two-machine LAN acceptance; the exact evidence checklist is `13_MANUAL_ACCEPTANCE.md`. These cannot be claimed from service tests. Optional operations described in BUG-020 are explicitly out of current scope.
