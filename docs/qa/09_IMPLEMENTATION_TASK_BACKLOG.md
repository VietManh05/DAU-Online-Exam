# Implementation Task Backlog

Tasks are ordered by dependency. Implementation and regression tests in the current working tree complete the legacy-path retirement, request-linked schedule enforcement, and one full TCP workflow E2E. **Master Backlog completion remains in progress; the application is not release-ready.**

## Follow-up implementation status

Verified in the current working tree:

- Lecturer access to `GET_RESULT` and `STATS_SCORE` is denied at both middleware and service boundaries.
- Request-linked scheduling requires the selected exam to be the exact approved paper linked to the request and a handover log addressed to KHAO_THI; approved duration is retained.
- Proctor session lists/status are scoped from the authenticated actor; forged `proctor_id` filters cannot read another proctor's sessions.
- Room/proctor overlap checks and writes share a SQLite write transaction.
- Returned requests can be edited by their owner in `NHAP`, and resubmission retains the return reason.
- Trưởng Khoa now has explicit faculty scope in `head_faculty_scopes`; queue, paper list/preview, approve and return are scoped, with service, migration and loopback TCP regressions. Admin user create/edit supports assigning scope; role changes away from Trưởng Khoa clear stale scope. The demo seed assigns `truongkhoa01` to Công nghệ thông tin.
- Request-linked handover has a receipt timestamp and PENDING/RECEIVED/SCHEDULED state. Khảo thí can list/accept assigned handovers and create linked plans from the role UI; the Server blocks plans until receipt, preserves approved duration, rejects duplicate plans and marks the request scheduled only when all linked papers have plans. TCP tests exercise receipt through plan creation.
- Legacy direct exam create/update/submit-review/approve/reject and direct handover commands are denied for every role at middleware; service methods also hard-deny direct lifecycle calls. Stale legacy UI handlers/buttons are removed. TCP regressions prove denial and no exam insertion.
- Requestless `PLAN_CREATE` is denied before DB writes. A TCP regression verifies the error and unchanged plan count; the load test now builds its schedule through the official request/approval/handover workflow.
- One full request-to-result TCP E2E covers lecturer request and bank upload, PĐT/Khoa approval, paper generation, Trưởng Khoa approval, handover receipt, scheduling, proctor open, student submission, result approval and publication.
- Results now have TCP regression coverage for KHAO_THI listing and approval, rejection of publication while results are pending approval, student access after publication, and self/other-student access boundaries.
- Exam requests require semester, consecutive `YYYY-YYYY` academic-year format and a positive expected-student count; malformed numeric fields and incomplete/invalid suggested date-time pairs return `INVALID_PARAM` without inserting a request.
- Delayed opening uses `opened_at` for late-entry grace; the existing assigned-proctor check has loopback regression coverage.
- Waiting-room polling uses the async helper and exposes retry status; GUI behavior itself remains unverified.

Current verification: full suite with archive/export outputs redirected — **35 passed in 25.99s**; 100-client TCP load test — **5,000 saves, 100 results, 87.65 ms average / 162.03 ms P95** (average threshold <100 ms); `python tests\check_no_web.py`, compilation and `git diff --check` pass. The direct full suite exposed generated files in `data\archives`/`data\exports`; those outputs were left intact. GUI, LAN, Server restart and two-device scenarios remain blocked/not run.

Still blocking release readiness: runtime GUI click-through/simplification; LAN/TLS deployment decision and verification; Server restart/two-device recovery; remaining opening-window edges and DAO screen/permission mismatch; documentation/demo reconciliation. The working tree includes historical-record read compatibility; existing live data was not migrated or rewritten.

## P0 — Release blockers

### TASK-P0-01 — Enforce result and answer-key resource authorization

**Status: PARTIALLY COMPLETE.** Lecturer result/statistics access is denied at both middleware and service boundaries; TCP tests cover student self/other access and published visibility. A policy decision and tests for any lecturer grade-view scope remain open.

- **Problem / impact:** BUG-P0-01 allows lecturers to query arbitrary results and correct options.
- **Likely files:** `server\session_middleware.py`, `server\router.py`, `server\services\grading_archive_service.py`, tests.
- **Scope:** make result services actor-aware; enforce student self-access, authorized KHAO_THI access, and lecturer course/class assignment scope; return answer-key detail only through an explicitly authorized workflow.
- **Dependencies:** policy decision on lecturer grade visibility and answer review.
- **Tests:** requester self/other, published/unpublished, assigned/unassigned lecturer, KHAO_THI, arbitrary session ID; protocol-level.
- **Acceptance Criteria:** unauthorized queries return FORBIDDEN; no unauthorized response contains student result or `correct_option_id`; authorized result behavior remains intact.
- **Definition of Done:** service and raw TCP regression tests pass; no P0 leak in audit.

### TASK-P0-02 — Gate plans on approved and accepted paper linkage

**Status: COMPLETE in current code/tests.** Exact approved-paper linkage, recorded Khảo thí receipt, mandatory request_id and approved duration are enforced; service/TCP regressions cover requestless, early, unrelated, duplicate and accepted planning.

- **Problem / impact:** BUG-P0-02 permits schedules for pending Head approval and unrelated exams.
- **Likely files:** `server\services\scheduling_security_service.py`, `server\services\exam_workflow_service.py`, `server\schema.sql`, migrations, tests.
- **Scope:** use explicit handover/acceptance state and exact request-paper-version-exam relation; reject missing/foreign/unapproved link at Server.
- **Dependencies:** TASK-P1-05 state model; define acceptance receipt fields.
- **Tests:** before approval, returned version, approved but not handed over, unrelated same-subject exam, valid accepted paper.
- **Acceptance Criteria:** only the exact approved and accepted paper can produce a plan/session; DB remains unchanged on rejection.
- **Definition of Done:** raw TCP and service tests cover each invalid transition and one valid path.

## P1 — High priority

### TASK-P1-01 — Make Head approval queue and details usable with scoped reads

- **Related bug:** BUG-P1-01.
- **Files:** `common\protocol.py`, `server\session_middleware.py`, `server\router.py`, `exam_workflow_service.py`, `question_exam_ui.py`.
- **Dependencies:** faculty/Head scope definition.
- **Acceptance Criteria:** TRUONG_KHOA can list only papers awaiting approval in their faculty, inspect version/question detail, approve or return with a reason; all other roles are denied.

### TASK-P1-02 — Enforce proctor assignment scope in session reads

- **Related bug:** BUG-P1-02.
- **Files:** `server\router.py`, `SchedulingSecurityService`, `ExamExecutionService`, tests.
- **Acceptance Criteria:** actor comes from authenticated token, never payload; a proctor sees/monitors only assigned sessions; KHAO_THI/DAO_TAO oversight is explicitly scoped and tested.

### TASK-P1-03 — Retire or constrain legacy direct exam commands

**Status: COMPLETE in current code/tests.** All direct lifecycle/handover commands return FORBIDDEN at middleware and service boundaries; dead UI handlers were removed; a requestless-plan TCP regression and official-workflow load setup are in place. Historical DB records are retained/readable.

- **Related bug:** BUG-P1-03.
- **Files:** `common\protocol.py`, `session_middleware.py`, `router.py`, `subject_exam_service.py`, `scheduling_security_service.py`, `question_exam_ui.py`, tests/docs.
- **Dependencies:** choose migration/compatibility policy.
- **Acceptance Criteria:** GIANG_VIEN cannot create/submit/hand over an exam that bypasses a PDT-approved request and KHOA/Head workflow; all clients use one documented path; historic records remain readable.

### TASK-P1-04 — Add update/edit flow for returned requests

- **Related bug:** BUG-P1-04.
- **Files:** `common\protocol.py`, middleware, router, `exam_workflow_service.py`, `question_exam_ui.py`, schema only if history requires it.
- **Acceptance Criteria:** owner can edit only NHAP/returned request; other users and other states are denied; revised fields are persisted before resubmission; prior reason and transition history remain; duplicate resend is safe.

### TASK-P1-05 — Separate handover, accepted, scheduled and active states; preserve duration

**Status: COMPLETE in current code/tests.** Handover receipt is explicit; planning requires receipt and preserves the approved duration; request becomes scheduled only after all linked papers have plans.

- **Related bug:** BUG-P1-07.
- **Files:** `schema.sql`, `db_manager.py` migration, workflow/scheduling services, UI/tests/docs.
- **Dependencies:** define accepted-handover receipt and plan policy.
- **Acceptance Criteria:** handover does not label request scheduled; plan creation/publication owns schedule transitions; non-default request duration reaches exam/session unless an authorized override is recorded.

### TASK-P1-06 — Make schedule reservation checks atomic

- **Related bug:** BUG-P1-05.
- **Files:** `scheduling_security_service.py`, `db_manager.py` or schema, concurrency tests.
- **Dependencies:** approved room/proctor time interval and buffer policy.
- **Acceptance Criteria:** synchronized concurrent room/proctor conflicts yield one commit and one conflict error; sequential overlap/non-overlap boundaries remain correct.

### TASK-P1-07 — Move waiting-room polling off Tk thread

- **Related bug:** BUG-P1-06.
- **Files:** `client\ui\exam_room_ui.py`, `client\ui\helpers.py`, UI tests.
- **Acceptance Criteria:** slow/failed request never blocks UI event loop; only one poll is in flight; user sees disconnected/retry state; dialog close cancels future updates safely; Server-open notification starts exactly one join.

### TASK-P1-08 — Protect transport credentials on deployment network

- **Related bug:** BUG-P1-08.
- **Files:** `client\socket_client.py`, `server\socket_server.py`, config/docs/tests if TLS chosen.
- **Dependencies:** threat model, certificate provisioning, supported deployment topology.
- **Acceptance Criteria:** either existing TCP framing is protected by TLS with certificate validation and no cleartext fallback, or deployment is explicitly restricted to trusted isolated network and demo credentials are blocked in production mode.

### TASK-P1-09 — Validate waiting-room and result security via TCP

- **Dependencies:** TASK-P0-01, TASK-P0-02, TASK-P1-01, TASK-P1-02.
- **Files:** `tests\test_exam_flow.py`, `tests\test_services.py`, new isolated tests as needed.
- **Acceptance Criteria:** direct commands cannot fetch/start/save/submit before proctor open; direct role/scope spoofing is denied; all tests use temporary DB and loopback only.

## P2 — Medium priority

### TASK-P2-01 — Validate required request fields on Server

- **Related bug:** BUG-P2-01.
- **Dependencies:** business definition of required academic metadata and date/time policy.
- **Acceptance Criteria:** missing semester/year, invalid date/time, zero/negative candidate count, invalid question/paper count/duration are rejected consistently; UI and Server rules match.

### TASK-P2-02 — Scope request queue by role and faculty

- **Related bug:** BUG-P2-02.
- **Acceptance Criteria:** KHOA cannot query PĐT-pending requests via status override; KHOA/Head sees only assigned faculty data; direct TCP tests enforce this.

### TASK-P2-03 — Hide unauthorized DAO schedule controls

- **Related bug:** BUG-P2-03.
- **Acceptance Criteria:** DAO UI has no plan/room/candidate/proctor controls; KHAO_THI retains them; Server authorization remains unchanged and is separately tested.

### TASK-P2-04 — Refresh workflow documentation and demo

- **Related bug:** BUG-P2-04.
- **Files:** README and relevant docs/demo/progress/protocol docs.
- **Acceptance Criteria:** role permissions, sample data counts, command list, actual demo steps and test results agree with the code; no unverified GUI/LAN/restart claim.

## P2 — Coverage and completion tasks

### TASK-P2-05 — Add missing positive/negative result and scheduling tests

**Status: PARTIALLY COMPLETE.** Full positive result-approval/publication and request-linked plan flow are covered by TCP E2E; transactional room/proctor conflict races are covered. Opening-window boundaries, simultaneous session-open, and modified-schedule notification cases remain.

- **Dependencies:** TASK-P0-01, TASK-P1-05, TASK-P1-06.
- **Acceptance Criteria:** positive approve-then-publish, publication ownership, modified schedule notifications, simultaneous assignments, open-window edges and failed transactions are asserted.

### TASK-P2-06 — Add server-process restart and two-device recovery tests

- **Dependencies:** none for the test harness; coordinate with sync policy.
- **Acceptance Criteria:** acknowledged answers survive Server process restart; resume uses same attempt/deadline; stale request cannot overwrite newer answer; second device takeover follows documented policy.

### TASK-P2-07 — Complete UI click-through and control inventory

- **Dependency:** safe disposable UI environment and foreground-control authorization.
- **Acceptance Criteria:** each control in `04_UI_SCREEN_BUTTON_INVENTORY.md` has runtime result, server response, DB effect, UI result, error state and screenshot/log evidence; no untested control labeled PASS.

### TASK-P2-08 — Verify the complete official exam path over TCP

- **Status: COMPLETE for loopback TCP.** `test_full_exam_request_to_published_result_over_tcp` passes using a temporary SQLite database.
- **Scope:** exercise the official approval chain, exact handover/receipt, schedule, proctor-open gate, student submission and result publication in one scenario.
- **Acceptance Criteria:** each role transition is accepted only by the assigned role; no student starts before proctor open; a result is visible to the student only after approval and publication.

## Dependency order

`TASK-P0-01` remains partial pending lecturer-grade visibility policy; `TASK-P0-02`, `TASK-P1-03`, `TASK-P1-05`, and loopback E2E `TASK-P2-08` are complete in the current tree. `TASK-P1-06` is implemented with concurrency tests, though deployment across multiple server processes/LAN is not verified. `TASK-P1-09` is covered by security and workflow regressions. UI and documentation tasks remain; restart/two-device tests must pass before recovery readiness.
