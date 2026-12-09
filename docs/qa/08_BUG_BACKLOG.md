# Confirmed Bug Backlog

Environment for source findings: baseline `main` at `f9eee42`, Windows/Python 3.15.2. `CONFIRMED (static)` records the original audit snapshot; it does not mean a protocol exploit was executed. The implementation follow-up changed production code; current statuses below distinguish fixed findings from open ones.

## P0

### BUG-P0-01 — Lecturer can retrieve other students' results and correct answers

```text
Priority: P0
Severity/Impact: Critical exam-integrity and student privacy exposure; correct options and submitted answers can be returned before publication.
Affected role(s): GIANG_VIEN (also any other non-student role allowed by middleware)
Affected workflow: Grading, result review, exam security
Environment/commit: main @ f9eee42; current source
Source evidence: server\session_middleware.py ACTIONS.GET_RESULT permission; server\router.py GET_RESULT dispatch; server\services\grading_archive_service.py::get_result (line 85 onward)
Preconditions: A result exists for a session.
Steps to reproduce: Authenticate as an ordinary lecturer; send GET_RESULT with another student's student_id and that exam_session_id, or omit student_id and request the session list. No course/scope field is checked in the service.
Expected result: Deny unless actor is the student owner or an authorized results officer; lecturer reads restricted to assigned course/session and policy-approved fields.
Actual result: Service path returns arbitrary result and details with correct_option_id; session-list branch returns all result rows for the supplied session.
Evidence: Middleware allows GIANG_VIEN; service query filters only by caller-supplied session/student IDs and returns answer details.
Root cause: Confirmed missing actor/resource authorization in read service.
Related protocol command: GET_RESULT; STATS_SCORE has the same actorless service pattern.
Related DB tables: results, submissions, exam_sessions, exam_code_questions, submission_answers
Regression test needed: Yes; raw TCP tests for student self, student other, lecturer assigned/unassigned, unpublished result, and correct-option disclosure.
Suggested fix: Enforce actor-aware role/scope in service before querying; avoid returning correct-option details except the policy-authorized review path.
Dependencies/blockers: Define which faculty/lecturer may access which class/session and whether answer review is allowed.
Status at audited baseline: CONFIRMED (static); protocol reproduction NOT RUN. Follow-up denies `GIANG_VIEN` at middleware and service boundaries for `GET_RESULT` and `STATS_SCORE`. TCP regressions now verify KHAO_THI can list results, publication is blocked until approval, and a student can access their own published result but not another student's result. GUI result workflow remains unverified.
```

### BUG-P0-02 — Schedule plan can be created before Head approval and can be linked to an unrelated exam

```text
Priority: P0
Severity/Impact: Critical approval bypass/data integrity: an official plan may use an unapproved request and an exam not produced/approved for that request.
Affected role(s): KHAO_THI
Affected workflow: Paper approval, handover, scheduling
Environment/commit: main @ f9eee42
Source evidence: server\services\scheduling_security_service.py::create_plan (line 39); server\services\exam_workflow_service.py::submit_papers_for_approval (line 397); paper status generation at exam_workflow_service.py line 346
Preconditions: Request is `DA_TAO_DE`; papers can still be `PENDING_HEAD_APPROVAL`; an approved/locked exam for the same subject may exist.
Steps to reproduce: Complete request/bank/PDT/Khoa/generate; submit papers for Head approval and leave them pending. As KHAO_THI call PLAN_CREATE with that request_id and either no exam_id (accepted) or an unrelated approved same-subject exam_id (service checks subject/status only, not request-paper association).
Expected result: No plan/session is schedulable until the exact paper version is approved and handed over/accepted; plan must reference that paper's generated exam.
Actual result: `create_plan` allows request status `DA_TAO_DE`; exam_id is optional and its relation to the request is not checked.
Evidence: `create_plan` accepts statuses `DA_XEP_LICH` or `DA_TAO_DE`, then validates a supplied exam only by existence, subject and status.
Root cause: Workflow state is ambiguous and no FK/domain check connects plan exam to an approved request paper.
Related protocol command: PLAN_CREATE
Related DB tables: exam_requests, exam_papers, exam_request_papers, exams, exam_plans
Regression test needed: Yes; test pending Head approval, returned paper, unrelated exam, exact approved paper.
Suggested fix: Require explicit accepted handover item; validate the exact request_id/paper_id/exam_id/version relationship within a transaction.
Dependencies/blockers: Normalize meaning of `DA_TAO_DE` vs handover/accepted/scheduled states.
Status at audited baseline: CONFIRMED (static). **CURRENT STATUS: FIXED in current code/tests.** `PLAN_CREATE` requires request_id and exam_id, exact approved paper linkage, assigned recipient receipt, and approved duration. A negative TCP test proves requestless plans are rejected without DB writes; service/TCP tests also cover early, unrelated, duplicate and accepted planning. The old requestless UI handler is removed. GUI click-through remains BLOCKED.
```

## P1

### BUG-P1-01 — Trưởng Khoa approval screen cannot load its queue

```text
Priority: P1
Severity/Impact: Required approval workflow is unreachable from its primary UI action.
Affected role(s): TRUONG_KHOA
Affected workflow: Review/approve/return papers
Source evidence: client\ui\question_exam_ui.py::ExamBuilderFrame._process_papers_for_approval (line 588); server\session_middleware.py ACTIONS.LIST_PENDING_EXAMS (line 66), LIST_PAPERS/PREVIEW_PAPER (70-71)
Preconditions: Trưởng Khoa is logged in and papers await approval.
Steps to reproduce: Click primary `Xem và duyệt đề`; UI sends LIST_PENDING_EXAMS with status DA_TAO_DE.
Expected result: Server returns only papers awaiting that Head's review and paper details.
Actual result: Middleware excludes TRUONG_KHOA from LIST_PENDING_EXAMS; request is denied before UI can display the approval dialog. LIST_PAPERS and PREVIEW_PAPER also exclude the role.
Evidence: UI callback calls LIST_PENDING_EXAMS; allowed roles are DAO_TAO/KHOA only; APPROVE_PAPERS alone is granted to TRUONG_KHOA.
Root cause: UI and action permission matrix were not kept consistent.
Related protocol command: LIST_PENDING_EXAMS, LIST_PAPERS, PREVIEW_PAPER, APPROVE_PAPERS, RETURN_PAPERS
Related DB tables: exam_requests, exam_papers, exam_paper_questions
Regression test needed: Yes; actual Router/socket permission test and approval UI flow.
Suggested fix: Add a scoped Head queue/detail read action and grant it only to authorized TRUONG_KHOA; don't broaden general queue reads.
Dependencies/blockers: Add faculty/organization scope for Head review.
Status at audited baseline: CONFIRMED (static); click/runtime response NOT RUN. Follow-up adds an explicit `head_faculty_scopes` mapping, seeds the demo Head's CNTT assignment, scopes pending queue, paper list/preview, approve, and return operations, and adds admin create/edit controls for assignments. Service, migration, and loopback TCP regressions prove an out-of-scope request is hidden and cannot be approved, while an in-scope request is visible and can be approved. Actual Tk click-through remains BLOCKED.
```

### BUG-P1-02 — Proctor can read another proctor's sessions/status

```text
Priority: P1
Severity/Impact: Unauthorized schedule/student monitoring information disclosure.
Affected role(s): GIAM_THI
Affected workflow: Proctor assignment and session monitoring
Source evidence: server\session_middleware.py permissions lines 110, 115; server\router.py SESSION_LIST/SESSION_STATUS lines 295, 320; server\services\scheduling_security_service.py::list_sessions line 174; exam execution get_session_status
Preconditions: At least one session is assigned to another proctor.
Steps to reproduce: As GIAM_THI, call SESSION_LIST with another proctor's ID; call SESSION_STATUS with the other session's ID.
Expected result: Server derives actor identity from token and returns only sessions assigned to that actor; deny status access to unrelated sessions.
Actual result: Service receives only caller-controlled filters/session ID; UI-supplied current user ID is not a security boundary.
Evidence: `list_sessions(data)` has no actor argument; Router calls it without `sess`; get_session_status likewise receives data and online IDs, not actor.
Root cause: Role-only authorization used where resource-scope authorization is required.
Related protocol command: SESSION_LIST, SESSION_STATUS, MONITOR_ROOM
Related DB tables: exam_sessions, exam_plans, exam_rooms, exam_registrations, submissions, incidents
Regression test needed: Yes; forged filter and unrelated session ID via actual TCP.
Suggested fix: Pass authenticated SessionInfo through Router; ignore payload proctor_id for authorization and enforce assignment in SQL/service.
Dependencies/blockers: Define KHAO_THI/DAO_TAO oversight access separately from GIAM_THI assignment access.
Status at audited baseline: CONFIRMED (static); follow-up direct TCP tests verify that a forged `proctor_id` returns no other sessions and that an unassigned proctor is denied `SESSION_STATUS`. DAO/Khảo thí oversight behavior still needs positive scope tests.
```

### BUG-P1-03 — Legacy direct exam workflow bypasses request/PDT/Khoa path

```text
Priority: P1
Severity/Impact: Business process can be completed through a parallel route that omits an approved exam request and Khoa's builder/handover role.
Affected role(s): GIANG_VIEN, TRUONG_KHOA, KHAO_THI
Affected workflow: Request approval, paper creation and handover
Source evidence: common\protocol.py legacy EXAM_CREATE/EXAM_SUBMIT_REVIEW/EXAM_APPROVE; server\session_middleware.py lines 94-99 and HANDOVER_CONFIRM line 108; server\router.py lines 187-196 and 303; client\ui\question_exam_ui.py legacy handlers around lines 705, 770, 776; scheduling_service.handover_confirm
Preconditions: Lecturer has course/questions and can create legacy exam.
Steps to reproduce: As GIANG_VIEN create a legacy exam and submit review without CREATE_EXAM_REQUEST/PDT approval; Head approves; invoke HANDOVER_CONFIRM as GIANG_VIEN.
Expected result: All official papers originate from a PDT-approved request, are built/handled by KHOA and handed over through the approved paper workflow.
Actual result: Legacy commands remain active in RBAC/router/UI; HANDOVER_CONFIRM allows GIANG_VIEN and service checks only legacy exam APPROVED state.
Evidence: Active middleware permissions and routed callbacks; no deprecation/feature gate.
Root cause: Legacy and new request workflows remain simultaneously usable.
Related protocol command: EXAM_CREATE, EXAM_SUBMIT_REVIEW, EXAM_APPROVE, HANDOVER_CONFIRM
Related DB tables: exams, exam_versions, handover_logs; no request_id linkage required
Regression test needed: Yes; prove legacy route is rejected/deprecated or remains policy-compliant.
Suggested fix: Deprecate/gate legacy flow server-side after migrating call sites; retain historical read compatibility only if required.
Dependencies/blockers: Choose supported compatibility policy and update load/demo tests.
Status at audited baseline: CONFIRMED (static); end-to-end bypass NOT RUN. **CURRENT STATUS: FIXED in current code/tests.** Direct create/update/submit-review/approve/reject and legacy handover commands are denied for every role at middleware; service lifecycle methods hard-deny direct creation/review/approval; stale direct UI handlers are removed. A negative TCP test verifies denial and no exam insertion. The load-test setup now uses the official request-to-schedule flow. Historic records remain readable and were not deleted.
```

### BUG-P1-04 — Returned requests cannot be edited before resubmission

```text
Priority: P1
Severity/Impact: A returned request cannot complete the required correction workflow.
Affected role(s): GIANG_VIEN
Affected workflow: PDT return/resubmit
Source evidence: server\services\exam_workflow_service.py::create_request line 104, ::resubmit_request line 267; client\ui\question_exam_ui.py::_resubmit_my_request line 460
Preconditions: PDT returns a request to NHAP with a reason.
Steps to reproduce: Open returned request and choose `Gửi lại yêu cầu đã trả`; UI selects only a request ID and sends RESUBMIT_EXAM_REQUEST.
Expected result: Lecturer edits returned fields, saves, then resubmits the modified version with history.
Actual result: No request update/edit action is implemented; resubmit changes status/reason only and sends existing values.
Evidence: resubmit service updates only status, reject_reason, updated_at; UI form contains only request selection and submit.
Root cause: Return/resubmit implemented without an editable request state.
Related protocol command: RESUBMIT_EXAM_REQUEST; missing UPDATE_EXAM_REQUEST equivalent
Related DB tables: exam_requests
Regression test needed: Yes; verify field updates, ownership, state, history, then resend.
Suggested fix: Add owner/state-guarded update operation and an edit form for NHAP returned requests.
Dependencies/blockers: Define immutable fields after PDT first review and history/version model.
Status at audited baseline: CONFIRMED (static). **CURRENT STATUS: FIXED in service/TCP tests.** Owner/state-guarded `UPDATE_EXAM_REQUEST` and an edit/resubmit flow persist revised fields and preserve the return reason. GUI click-through remains NOT RUN.
```

### BUG-P1-05 — Schedule conflict validation is not atomic

```text
Priority: P1
Severity/Impact: Concurrent Khảo thí operators may reserve the same room or proctor during overlapping time slots.
Affected role(s): KHAO_THI
Affected workflow: Room/proctor assignment
Source evidence: server\services\scheduling_security_service.py::assign_room line 102 and ::assign_proctor line 205; `DatabaseManager.transaction` serializes writes only after the conflict reads; schema has no time-range uniqueness constraint.
Preconditions: Two clients submit conflicting assignments concurrently.
Steps to reproduce: Barrier-sync two ROOM_ASSIGN requests for the same room/time or PROCTOR_ASSIGN requests for the same proctor/time.
Expected result: Exactly one transaction commits; the other receives SCHEDULE_CONFLICT.
Actual result: Both can pass the conflict query before either write, then commit serially; no invariant prevents both.
Evidence: The overlap query is outside the insertion/update transaction; existing tests are sequential.
Root cause: Check-then-write race.
Related protocol command: ROOM_ASSIGN, PROCTOR_ASSIGN
Related DB tables: exam_plans, exam_rooms, exam_sessions
Regression test needed: Yes; concurrent TCP tests with barrier and repeat runs.
Suggested fix: Put conflict query and reservation write in one transaction/lock boundary and add durable reservation constraints where feasible.
Dependencies/blockers: Confirm interval end/buffer/setup policy.
Status at audited baseline: CONFIRMED (missing atomicity in source); race NOT reproduced. Follow-up moves conflict reads and writes into the same SQLite write transaction. Concurrent room and proctor reservation regressions pass in the current suite using separate worker threads/connections against a temporary DB; multi-process/LAN behavior is not separately exercised.
```

### BUG-P1-06 — Student waiting-room polling blocks Tk main thread

```text
Priority: P1
Severity/Impact: A slow/unreachable Server can freeze the Student UI while waiting; errors are hidden and stale waiting state remains.
Affected role(s): SINH_VIEN
Affected workflow: Waiting room / start exam
Source evidence: client\ui\exam_room_ui.py::StudentExamPortal._open_waiting_room line 94; client\socket_client.py::request default timeout; client\ui\helpers.py::run_async
Preconditions: Student is waiting and a JOIN_WAITING_ROOM request stalls or fails.
Steps to reproduce: Open waiting room, make Server unresponsive/slow, let the 2-second `after` poll call `client.request`.
Expected result: Network polling occurs off Tk thread; UI remains interactive and displays connection/error/retry state.
Actual result: `poll()` calls blocking `SocketClient.request` directly in the Tk callback and catches all exceptions without user feedback.
Evidence: Direct synchronous request in `poll`; existing helper documents worker-thread pattern but is not used there.
Root cause: Polling code bypasses `run_async` and swallows network exceptions.
Related protocol command: JOIN_WAITING_ROOM
Related DB tables: none (read state)
Regression test needed: Yes; fake slow socket plus GUI responsiveness/error-state test.
Suggested fix: Use non-overlapping background polling and report failures/reconnect state without swallowing them.
Dependencies/blockers: Test actual Tk callback in disposable GUI session.
Status at audited baseline: CONFIRMED (static); UI reproduction BLOCKED. Follow-up moves polling to `run_async`, prevents overlapping polls, shows retry errors and cancels scheduled polls on close. Python compilation passes; actual GUI responsiveness remains BLOCKED pending foreground click-through.
```

### BUG-P1-07 — Request handover state and requested duration are not preserved

```text
Priority: P1
Severity/Impact: Request appears scheduled before a plan exists; requested duration is discarded when paper bridge creates legacy exams.
Affected role(s): KHOA, KHAO_THI, GIAM_THI, SINH_VIEN
Affected workflow: Handover and exam scheduling
Source evidence: server\services\exam_workflow_service.py lines 548 and 600; `create_plan` accepts DA_TAO_DE/DA_XEP_LICH; request duration stored from create_request.
Preconditions: Request uses duration different from configured default.
Steps to reproduce: Create request with duration_minutes other than default, build/approve/handover papers, compare created legacy `exams.duration_minutes` and request state before any plan.
Expected result: Handover has a distinct state; actual plan/session duration is explicitly derived from the approved request or an authorized override.
Actual result: Bridge writes `DEFAULT_EXAM_DURATION_MINUTES`; request becomes `DA_XEP_LICH` immediately on handover, before any plan.
Evidence: Source writes default duration and updates request status in handover transaction; workflow test observes DA_XEP_LICH with zero plans.
Root cause: Handover and schedule states are conflated; request metadata not propagated.
Related protocol command: SEND_TO_KHAOTHI, PLAN_CREATE
Related DB tables: exam_requests, exams, exam_plans
Regression test needed: Yes; non-default duration and handover-before-plan assertions.
Suggested fix: Add/restore accurate handed-over/accepted state; propagate duration and require explicit override when schedule differs.
Dependencies/blockers: State-machine and duration policy decision.
Status: **FIXED in current code/tests.** Handover, receipt, and scheduled states are distinct; plan creation preserves the approved duration; request status becomes scheduled only after all linked papers have plans. Workflow/TCP tests cover receipt and duration. GUI click-through remains NOT RUN.
```

### BUG-P1-08 — Credentials and tokens traverse raw TCP without transport encryption

```text
Priority: P1 (deployment-dependent)
Severity/Impact: Passwords and bearer tokens can be observed on an untrusted/shared LAN.
Affected role(s): All users
Affected workflow: Login and all authenticated requests
Source evidence: client\socket_client.py::login line 256; common\protocol.py JSON encoding/framing; no TLS wrapper found under client/server/common; README documents raw TCP.
Preconditions: Network attacker can capture traffic on the path.
Steps to reproduce: Passive packet capture on a shared network while logging in would expose JSON login/token values. No capture was performed in this audit.
Expected result: Protect transport or restrict deployment to trusted isolated network with documented credential controls.
Actual result: Current socket payload is plaintext JSON framing.
Evidence: Source and protocol docs; no claim of captured secrets.
Root cause: No transport confidentiality layer.
Related protocol command: LOGIN and every token-bearing action
Related DB tables: none
Regression test needed: Yes; TLS handshake/negative cleartext test if transport encryption is adopted.
Suggested fix: Evaluate TLS wrapping the existing TCP socket or mandate trusted isolated network; do not replace the protocol architecture.
Dependencies/blockers: Deployment threat model and certificate provisioning.
Status: CONFIRMED (static); packet capture NOT RUN.
```

## P2

### BUG-P2-01 — Required request metadata is optional at Server

```text
Priority: P2
Severity/Impact: Incomplete requests can enter official queue and be approved.
Affected role(s): GIANG_VIEN, DAO_TAO
Source evidence: server\services\exam_workflow_service.py::create_request lines 104-146; only title/subject, counts/duration/type are partially checked.
Preconditions: Direct request or blank fields in UI.
Steps to reproduce: Send CREATE_EXAM_REQUEST with only title and valid subject_id.
Expected result: Server rejects missing semester/year, positive candidate count, and required proposed schedule/type fields according to policy.
Actual result: Code defaults semester/year/date/time to empty and expected_student_count to zero; zero is accepted.
Related protocol command: CREATE_EXAM_REQUEST
Related DB tables: exam_requests
Regression test needed: Yes; missing, invalid date/time, zero/negative candidates, and valid minimum payload.
Suggested fix: Define required/optional fields and validate on Server with bounded formats/ranges.
Dependencies/blockers: Academic calendar and minimum candidate policy.
Status at audited baseline: CONFIRMED (static); **CURRENT STATUS: FIXED in service/TCP tests.** Missing/malformed required request fields are rejected before insertion; see `test_exam_request_rejects_missing_or_malformed_required_fields`.
```

### BUG-P2-02 — KHOA can query the PĐT waiting queue

```text
Priority: P2
Severity/Impact: Premature visibility of requests not yet approved for faculty handling.
Affected role(s): KHOA
Source evidence: `ACTION_PERMISSIONS[LIST_PENDING_EXAMS]` includes KHOA; `ExamWorkflowService.list_pending` applies caller-supplied status without role-specific validation.
Steps to reproduce: Authenticate as KHOA and request LIST_PENDING_EXAMS with status CHO_PDT_DUYET.
Expected result: Return only requests in the Khoa's authorized/approved scope.
Actual result: Explicit status query returns rows of that status.
Related protocol command: LIST_PENDING_EXAMS
Related DB tables: exam_requests
Regression test needed: Yes; role/state matrix through TCP.
Suggested fix: Validate requested statuses and organization scope server-side per role.
Dependencies/blockers: Define faculty boundaries.
Status: CONFIRMED (static); protocol reproduction NOT RUN.
```

### BUG-P2-03 — DAO_TAO screen shows schedule actions denied by Server

```text
Priority: P2
Severity/Impact: Misleading controls produce authorization errors and contradicts unit responsibility.
Affected role(s): DAO_TAO
Source evidence: client\ui\auth_ui.py routes DAO_TAO to TrainingOrganizationFrame; client\ui\admin_manager_ui.py lines 301-307 renders plan/room/candidate/proctor buttons; middleware grants those actions to KHAO_THI only.
Steps to reproduce: Log in as daotao01 and inspect/click schedule controls.
Expected result: DAO screen exposes request review and authorized academic-data functions only; scheduling controls belong to KHAO_THI.
Actual result: Buttons are constructed for the shared frame regardless of role; Server will reject unauthorized operations.
Related protocol command: PLAN_CREATE, ROOM_ASSIGN, CANDIDATE_IMPORT, PROCTOR_ASSIGN
Regression test needed: Yes; UI role visibility plus direct Server denial.
Suggested fix: Role-specific action layout; preserve Server checks.
Status: CONFIRMED (static); click NOT RUN.
```

### BUG-P2-04 — Documentation describes stale or conflicting workflows/data

```text
Priority: P2
Severity/Impact: Operator/demo users may follow an incomplete flow or wrong permissions/sample counts.
Affected role(s): All
Source evidence: README.md account/DAO scheduling description; docs\DEMO_SCRIPT.md omits Trưởng Khoa and has Khoa direct transfer; docs\demo_script_15m.md describes direct legacy demo; docs\ASSUMPTIONS.md says 1000 questions while generated import samples are 15; docs\PROGRESS.md describes phases complete without full current GUI/LAN verification.
Steps to reproduce: Compare these documents with auth_ui, middleware and `seed.py::generate_sample_files`.
Expected result: One current workflow, accurate account permissions and accurate sample/test claims.
Actual result: Documents conflict with one another and code.
Related areas: README, demo, assumptions, progress, protocol
Regression test needed: Documentation consistency review.
Suggested fix: Establish a source-of-truth demo flow and annotate unverified runtime claims.
Status: CONFIRMED (document/code comparison).
```

## Historical backlog hypotheses checked

| Hypothesis in pre-existing `QA_BACKLOG_BUGLIST.md` | Audit status |
|---|---|
| P0-01 student joins before proctor opens | **NOT REPRODUCIBLE by code path**: `join_exam` rejects PENDING; existing TCP test confirms waiting/paper gate. Direct JOIN while pending was not separately sent. |
| P1-02 lockout/shared-IP DoS | **NOT VERIFIED** as a vulnerability; existing lockout test covers one tested account/IP path only. Do not treat as confirmed. |
| P2-03 import button visible to unauthorized role | **NOT REPRODUCIBLE by role routing**: AdminUsersFrame is added only for ADMIN; no GUI click test. |
| P1-06 malformed import crash | **FIXED / VERIFIED for malformed DOCX parser path** by `test_parse_malformed_docx_returns_invalid_result`; all import formats/oversize UI cases remain unverified. |
| P2-05/P1-07 missing workflow and phuc-khao negative coverage | Coverage remains incomplete; see tasks and test report. |
