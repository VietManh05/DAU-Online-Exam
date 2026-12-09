# Requirements Traceability

Status describes current evidence, not what a screen or function name suggests.

| Requirement / step | Actor | UI/control | Client action | Server/service | DB evidence | Status / test evidence |
|---|---|---|---|---|---|---|
| Create and submit exam request | Giảng viên | `ExamBuilderFrame._create_exam_request` | `CREATE_EXAM_REQUEST` | `ExamWorkflowService.create_request` | `exam_requests` | **PARTIAL** — `test_exam_request_workflow_generates_five_papers` exercises service-level creation; no draft/edit support; required metadata can be omitted |
| View own requests | Giảng viên | `_view_my_requests` | `LIST_MY_REQUESTS` | `list_my_requests` | `exam_requests.created_by` | **IMPLEMENTED / service-tested** in workflow test |
| PDT approve/return/reject | DAO_TAO | TrainingOrganization/ExamBuilder controls | `APPROVE_EXAM`, `RETURN_EXAM_REQUEST`, `REJECT_EXAM` | `approve`, `return_request`, `reject` | request state/audit/notifications | **PARTIAL** — service-level approve/return tested; return then edit not possible |
| Send/revise question bank | Giảng viên | `QuestionBankFrame` import/CRUD | upload/question actions | `ExamWorkflowService.import_bank`, `SubjectExamService` | `question_bank`, request-bank link | **PARTIAL** — parsing/import tests exist; assigned-course scope and complete version lifecycle not verified |
| Faculty builds papers | KHOA | `ExamBuilderFrame` | `GENERATE_PAPERS` | `generate_papers` | `exam_papers`, `exam_paper_questions` | **IMPLEMENTED / service-tested** for five papers; source-bank/version and changed-paper history remain partial |
| Trưởng Khoa approves/returns papers | TRUONG_KHOA | `_process_papers_for_approval` | first `LIST_PENDING_EXAMS`, then approve/return | router and `ExamWorkflowService` | approval fields on `exam_papers` | **BUG** — list action is denied by RBAC; the checked-in test calls service methods directly and misses UI/Router access |
| Handover only approved papers | KHOA | `_send_workflow_request` | `SEND_TO_KHAOTHI` | `send_to_khaothi` | bridge into `exams`, `exam_request_papers`, `handover_logs` | **PARTIAL** — test proves pending papers are rejected and approved papers bridge; request state is marked `DA_XEP_LICH` before any plan |
| Create plan linked to approved/received paper | KHAO_THI | `TrainingOrganizationFrame` / `ExamOfficeFrame` | `PLAN_CREATE` | `create_plan` | `exam_plans` | **BUG** — service accepts a `DA_TAO_DE` request before paper approval and does not verify exam-to-request relation |
| Room/candidate/proctor assignment | KHAO_THI | schedule controls | `ROOM_ASSIGN`, `CANDIDATE_IMPORT`, `PROCTOR_ASSIGN` | `assign_room`, `import_candidates`, `assign_proctor` | rooms/sessions/registrations | **PARTIAL** — sequential room/proctor conflict negatives pass; race safety, actual capacity hardware, LAN concurrency not verified |
| Correct role for scheduling | KHAO_THI | DAO training screen also displays schedule controls | plan/room/proctor actions | middleware denies DAO | plans/rooms/sessions | **PARTIAL/UX BUG** — server permission is restricted; DAO screen still exposes buttons |
| Student waits before open | SINH_VIEN | `StudentExamPortal._open_waiting_room` | `JOIN_WAITING_ROOM` | `join_waiting_room` | `exam_sessions` | **PASS for tested path** — integration test sees PENDING and denies paper fetch |
| Student starts only after server open | SINH_VIEN | enter/continue | `JOIN_EXAM`, `GET_EXAM_PAPER` | `join_exam`, `get_exam_paper` | submissions/session state | **PARTIAL** — local TCP test opens then joins; direct JOIN while pending not separately asserted |
| Proctor opens assigned session/window | GIAM_THI | `ProctorDashboardFrame._open_session` | `SESSION_OPEN` | `open_session` | `opened_at`, `started_at`, `end_at` | **IMPLEMENTED / integration-tested** for seeded assignment; simultaneous open and real clock-edge cases not tested |
| Save/resume/submit | SINH_VIEN | `_ExamRoomView` controls | `SAVE_ANSWER`, `SYNC_ANSWERS`, `SUBMIT_EXAM` | `save_answer`, sync/submit | `submissions`, `submission_answers`, `results` | **PASS for covered local tests** — ACK persistence, client disconnect/relogin, offline queue, idempotent submit, scheduler auto-submit |
| Server-process restart recovery | SINH_VIEN | none clicked | reconnect/login | service/SQLite | same tables | **NOT RUN** — current recovery test restarts Client only, not Server process |
| Results, review, publish | KHAO_THI / SV / GV | result/report frames | `GET_RESULT`, approve/publish/review actions | `GradingArchiveService` | results/review tables | **PARTIAL** — publish-before-approval negative tested; positive approve-then-publish and lecturer scoping not tested; result access scope is defective |
| Notification persistence | all roles | notification window | list/read actions | `UserService` | `notifications` | **PASS for service test** — create/list/read state; full workflow notification delivery not verified |
| No Trưởng Bộ môn role | all | role workspace | role map | constants/seed/middleware | legacy `is_head_of_dept` remains | **IMPLEMENTED by static inspection** — no active role literal; no authorization found using the legacy flag; database field is retained |
| Full UI-to-DB workflow | all | all screens | all actions | all services | all entities | **NOT RUN** — no full GUI click-through or end-to-end single scenario |

## Important state transitions

The request table supports `NHAP`, `CHO_PDT_DUYET`, `DA_DUYET`, `DA_TAO_DE`, `DA_XEP_LICH`, `DANG_THI`, `KET_THUC`, `BI_TU_CHOI`. In code, `send_to_khaothi` sets `DA_XEP_LICH` at handover time; no plan is required first. The same `DA_TAO_DE` status is used while papers await Trưởng Khoa approval, so plan eligibility cannot safely use request status alone.
