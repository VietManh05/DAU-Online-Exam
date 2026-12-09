# UI Screen and Control Inventory

## Method and status

Static inventory based on the six Tkinter UI source files and server dashboard. The rows below identify user-facing action groups, callbacks and protocol paths. **No control was clicked in this audit.** Runtime state, server response, DB effect and visual layout are therefore `NOT RUN`, except where covered by automated integration tests explicitly cited below. This inventory reflects the current removal of dead legacy handlers; role layout and button visibility still need GUI verification.

The desktop was available, but `orca computer capabilities --json` reported `supports.input.background=false`. Driving the GUI would require foreground interaction; none was performed. A full control-by-control click inventory remains **BLOCKED**.

## Static control inventory

| UI ID | Role / screen | Control(s) and callback | TCP action / Server path | DB effect | Result |
|---|---|---|---|---|---|
| UI-AUTH-01 | All / connection | Host/port, `Kiểm tra / Kết nối TCP`, `_connect_clicked` | `GET_SERVER_INFO` via `SocketClient.connect` | none | NOT RUN |
| UI-AUTH-02 | All / login | Username/password, Enter, login button, `_login_clicked` | `LOGIN` -> `UserService.login` | session/audit/login failures | NOT RUN |
| UI-AUTH-03 | All / workspace | Change password, logout, notifications | `CHANGE_PASSWORD`, `LOGOUT`, notification list/read | users/session/notifications | NOT RUN |
| UI-AUTH-04 | All / notifications dialog | Refresh, mark-read | `NOTIFICATION_LIST`, `NOTIFICATION_READ` | read flag | Service notification test PASS; UI NOT RUN |
| UI-GV-BANK-01 | GIANG_VIEN / QuestionBankFrame | Subject and difficulty selectors, keyword, filter | `SUBJECT_LIST`, `QUESTION_LIST` | reads question bank | NOT RUN |
| UI-GV-BANK-02 | GIANG_VIEN / QuestionBankFrame | Add/save/edit/delete question | `QUESTION_CREATE/UPDATE/DELETE` | question/options | Parser/service suite partial; click NOT RUN |
| UI-GV-BANK-03 | GIANG_VIEN / QuestionBankFrame | Import XLSX/CSV/DOCX, progress | `UPLOAD_*` / `QUESTION_IMPORT_FILE` | question bank and errors | Parser tests PASS; upload protocol test PASS; UI NOT RUN |
| UI-REQ-01 | GIANG_VIEN / ExamBuilderFrame | Primary `Tạo yêu cầu`, request form, `Gửi yêu cầu` | `CREATE_EXAM_REQUEST` -> `create_request` | `exam_requests`, audit/notifications | Service workflow PASS; UI NOT RUN |
| UI-REQ-02 | GIANG_VIEN / request detail | My requests/list, close | `LIST_MY_REQUESTS` | request rows | Service workflow PASS; UI NOT RUN |
| UI-REQ-03 | GIANG_VIEN / returned request | Pick returned request, edit fields, save or `Lưu và gửi lại` | `UPDATE_EXAM_REQUEST`, `RESUBMIT_EXAM_REQUEST` | request fields/status/reason | Service and TCP edit/resubmit tests PASS; GUI NOT RUN |
| UI-REQ-04 | DAO_TAO / ExamBuilderFrame | Approve, return, reject request | `LIST_PENDING_EXAMS`, `APPROVE_EXAM`, `RETURN_EXAM_REQUEST`, `REJECT_EXAM` | request state/audit/notification | Service tests partial; UI NOT RUN |
| UI-REQ-05 | KHOA / ExamBuilderFrame | Approve/acknowledge request | `LIST_PENDING_EXAMS`, `APPROVE_EXAM` | `khoa_by` | Service path exists; policy requires clarification; NOT RUN |
| UI-PAPER-01 | KHOA / ExamBuilderFrame | Generate 4–6 papers | `LIST_PENDING_EXAMS`, `GENERATE_PAPERS` | paper/questions | Workflow test PASS at service layer |
| UI-PAPER-02 | KHOA / ExamBuilderFrame | Submit papers to Head | `LIST_PENDING_EXAMS`, `SUBMIT_PAPERS_FOR_APPROVAL` | paper status | Service test PASS; UI NOT RUN |
| UI-PAPER-03 | TRUONG_KHOA / ExamBuilderFrame | Primary `Xem và duyệt đề`; approve/return dialog | starts with scoped `LIST_PENDING_EXAMS`, then `APPROVE_PAPERS` / `RETURN_PAPERS` | paper approval metadata | Service/TCP scope tests PASS; GUI NOT RUN |
| UI-PAPER-04 | KHOA / ExamBuilderFrame | Send papers to Khảo thí after Head approval | `LIST_PENDING_EXAMS`, `SEND_TO_KHAOTHI` | bridge exams/codes/handover | Request workflow tests PASS; GUI NOT RUN |
| UI-PAPER-05 | GIANG_VIEN / legacy ExamBuilderFrame | Former direct create/edit/review handlers | `EXAM_CREATE`, `EXAM_UPDATE`, `EXAM_SUBMIT_REVIEW` | legacy `exams` | Legacy UI handlers removed; middleware and service deny these commands; TCP denial test PASS |
| UI-ORG-01 | DAO_TAO / TrainingOrganizationFrame | Subject refresh/add/delete | `SUBJECT_LIST/CREATE/DELETE` | subjects | NOT RUN |
| UI-ORG-02 | DAO_TAO / TrainingOrganizationFrame | Create plan, assign room, import candidates, assign proctor | `PLAN_CREATE`, `ROOM_ASSIGN`, `CANDIDATE_IMPORT`, `PROCTOR_ASSIGN` | plans/rooms/sessions/registrations | Buttons are visible, but Server denies these roles; UI mismatch |
| UI-KT-01 | KHAO_THI / ExamOfficeFrame | Accept assigned handover, schedule received paper, generate/assign codes | `HANDOVER_LIST`, `HANDOVER_ACCEPT`, `PLAN_CREATE`, `GENERATE_CODES`, `ASSIGN_EXAM_CODES` | handover receipt/plans/codes | TCP workflow tests PASS; GUI NOT RUN |
| UI-KT-02 | KHAO_THI / ExamOfficeFrame | Plan/session/room/candidate/proctor controls | `PLAN_CREATE`, `ROOM_ASSIGN`, `CANDIDATE_IMPORT`, `PROCTOR_ASSIGN`, `SESSION_LIST` | schedule entities | Service conflict tests PASS sequentially; GUI NOT RUN |
| UI-KT-03 | KHAO_THI / ExamOfficeFrame | Lock configuration, approve/publish results | `LOCK_SESSION_CONFIG`, `APPROVE_RESULTS`, `PUBLISH_RESULTS` | session/results | Negative publication gate tested; positive flow NOT RUN |
| UI-GT-01 | GIAM_THI / ProctorDashboardFrame | Session selector, reload, status auto-poll | `SESSION_LIST`, `SESSION_STATUS` | reads schedule/monitoring | Scope issue; UI NOT RUN |
| UI-GT-02 | GIAM_THI / ProctorDashboardFrame | Open, close, incident, export report | `SESSION_OPEN`, `SESSION_CLOSE`, `INCIDENT_LOG`, `PROCTOR_REPORT_EXPORT` | session/incidents/audit/export | Open tested through localhost integration; other UI actions NOT RUN |
| UI-SV-01 | SINH_VIEN / StudentExamPortal | Refresh, enter/continue button, double-click row | `LIST_MY_EXAMS`, waiting/join/paper actions | reads registrations/submissions | Waiting/open integration PASS; UI NOT RUN |
| UI-SV-02 | SINH_VIEN / waiting dialog | Exit and periodic poll | `JOIN_WAITING_ROOM` | read session state | Poll moved off Tk thread with retry state; automated GUI responsiveness still NOT RUN |
| UI-SV-03 | SINH_VIEN / exam room | Question navigation buttons, option radio buttons, flag, previous/next | `SAVE_ANSWER`, `FLAG_QUESTION` | submission answers | Integration save/recovery tests PASS; click NOT RUN |
| UI-SV-04 | SINH_VIEN / exam room | Sync and submit | `SYNC_ANSWERS`, `SUBMIT_EXAM` | answer sync/result/submission | Offline sync and idempotent submit tests PASS |
| UI-RESULT-01 | SINH_VIEN / StudentResultFrame | Refresh, view detail, appeal | `GET_RESULT`, `REVIEW_REQUEST` | results/reviews | Result confidentiality issue; UI NOT RUN |
| UI-RESULT-02 | KHAO_THI/GIANG_VIEN / StaffResultFrame | Session selector, refresh, process review | `STATS_SCORE`, `REVIEW_LIST`, `REVIEW_PROCESS` | results/reviews | Scope and role boundaries not fully tested |
| UI-REPORT-01 | ADMIN/DAO_TAO/KHAO_THI / ReportAuditFrame | CSV/XLSX export, archive, audit filters | report/archive/audit actions | exports/archive/audit | Protocol download test PASS; GUI NOT RUN |
| UI-SERVER-01 | Server / ServerDashboardApp | Start/stop, client table, packet log | SocketServer lifecycle | server/runtime only | NOT RUN in this audit |

## UI-specific findings

- Trưởng Khoa reads and actions are now scoped by assigned faculty; the role's visual click-through remains unverified.
- DAO_TAO is routed to `TrainingOrganizationFrame`, which renders schedule/room/proctor controls even though Server permissions allow those operations only for KHAO_THI (BUG-P2-03).
- The waiting-room poll now uses the async helper and exposes retry status; actual Tk responsiveness and close/cancel behavior remain unverified.
- The proctor screen has five direct action buttons plus a selector; the student exam has navigation, flag, sync and submit controls. No visual click-through was done, so button-density/visibility conclusions beyond the source are not claimed.

## Required manual click script

Run on a disposable DB and local test server: log into each of the eight roles; visit every routed tab; exercise each control once in a valid state and once in an invalid/network-error state; verify Server ACK, DB row, UI refresh and user-facing error. Capture screenshots and exact action/payload evidence. Do not use the live `data\exam.db`.
