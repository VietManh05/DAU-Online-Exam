# Phase 4 & 7 — UI Screen & Button Inventory + UX Findings

> **Verification basis:** Static trace across `client/ui/*.py` + `server/server_gui.py`, combined with automated Tkinter runtime inspection (`audit_ui.py`, `audit_ui_probe2.py`, `audit_ui_buttons.py`) running `ClientMainApp` with real `mainloop()` against localhost `SocketServer`. Controls marked `PASS (Runtime)` were invoked in Tk and verified to Server/DB; controls marked `FAIL (Runtime)` failed in Tk execution; controls marked `STATIC ONLY` were traced in source without runtime modal click-through.

## 1. Common Chrome (`ClientMainApp` — `client/ui/auth_ui.py`)

| UI ID | Role | Screen | Control / Label | Expected State | Handler | TCP Command | Server Service | DB Effect | Test Result | Evidence |
|---|---|---|---|---|---|---|---|---|---|---|
| `UI-AUTH-001` | All | Connect & Login | Button `Kiểm tra / Kết nối TCP` | Enabled | `_connect_clicked` | `GET_SERVER_INFO` | `Router.dispatch` | None | **PASS (Runtime)** | `ClientMainApp` connected to `127.0.0.1:srv.port` |
| `UI-AUTH-002` | All | Connect & Login | Button `Đăng nhập hệ thống` + `<Return>` | Enabled | `_login_clicked` | `LOGIN` | `UserService.login` | `audit_logs` (`LOGIN_SUCCESS`/`FAILED`) | **PASS (Runtime)** | Verified for all 8 roles |
| `UI-AUTH-003` | Logged in | Header Bar | Button `Thông báo` | Visible when logged in | `_open_notifications` | `NOTIFICATION_LIST`, `NOTIFICATION_READ` | `UserService.list_notifications`, `mark_notification_read` | `notifications.is_read` | **STATIC ONLY** | Missing unread count badge; hint label on login screen omits `khoa01`, `truongkhoa01` |
| `UI-AUTH-004` | Logged in | Header Bar | Button `Đổi mật khẩu` | Visible when logged in | `_change_password` | `CHANGE_PASSWORD` | `UserService.change_password` | `users.password_hash`, `audit_logs` | **STATIC ONLY** | Prompt text says `>= 4 ký tự` (`auth_ui.py:394`) while Server requires `>= 8` (`user_service.py:290`) |
| `UI-AUTH-005` | Logged in | Header Bar | Button `Đăng xuất` | Visible when logged in | `_logout` | `LOGOUT` | `UserService.logout` | `audit_logs` | **PASS (Runtime)** | `audit_ui_probe2.py` |

## 2. Admin (`ADMIN` — `AdminUsersFrame`, `ReportAuditFrame`)

| UI ID | Role | Screen | Control / Label | Expected State | Handler | TCP Command | Server Service | DB Effect | Test Result | Evidence |
|---|---|---|---|---|---|---|---|---|---|---|
| `UI-ADM-001` | `ADMIN` | `AdminUsersFrame` | `Lọc / Tải lại` | Enabled | `refresh` | `USER_LIST` | `UserService.list_users` | Read `users` | **PASS (Runtime)** | Populates `tree` on login |
| `UI-ADM-002` | `ADMIN` | `AdminUsersFrame` | `+ Thêm tài khoản` -> `Tạo tài khoản` | Enabled | `_open_create_dialog` | `USER_CREATE` | `UserService.create_user` | `users`, `students`/`lecturers`/`head_faculty_scopes` | **FAIL (Static/Logic)** | Dialog lacks `faculty` field for `GIANG_VIEN` & `SINH_VIEN`; new GV gets `faculty=''` |
| `UI-ADM-003` | `ADMIN` | `AdminUsersFrame` | `Sửa / Khóa TK` -> `Lưu thay đổi` | Enabled on selection | `_open_edit_dialog` | `USER_UPDATE` | `UserService.update_user` | `users`, `lecturers`, `students` | **FAIL (Verified Service)** | Dialog omits `faculty`; `update_user` overwrites `lecturers.faculty=''` (verified on `gv01`) |
| `UI-ADM-004` | `ADMIN` | `AdminUsersFrame` | `Gán vai trò` -> `Áp dụng` | Enabled on selection | `_open_role_dialog` | `ROLE_ASSIGN` | `UserService.assign_role` | `users.role_id`, `head_faculty_scopes` | **STATIC ONLY** | Hardcodes `"is_head_of_dept": False` |
| `UI-ADM-005` | `ADMIN` | `AdminUsersFrame` | `Xóa TK` | Enabled on selection | `_delete_selected` | `USER_DELETE` | `UserService.delete_user` | `users` | **STATIC ONLY** | Blocks self-delete & last active admin |
| `UI-ADM-006` | `ADMIN` | `AdminUsersFrame` | `Nhập SV từ CSV/XLSX` | Enabled | `_import_students_file` | `FILE_BEGIN/0x02/FILE_END` (`STUDENT_IMPORT`) | `UserService.import_students_from_file` | `users`, `students` | **STATIC ONLY** | `DAO_TAO` also has RBAC permission, no UI button |

## 3. Phòng Đào tạo (`DAO_TAO` — `TrainingOrganizationFrame`, `ExamBuilderFrame`, `ReportAuditFrame`)

| UI ID | Role | Screen | Control / Label | Expected State | Handler | TCP Command | Server Service | DB Effect | Test Result | Evidence |
|---|---|---|---|---|---|---|---|---|---|---|
| `UI-PDT-001` | `DAO_TAO` | `TrainingOrganizationFrame` Tab 1 | `Tải lại`, `+ Thêm học phần`, `Xóa học phần` | Enabled | `_load_subjects`, `_add_subject`, `_delete_subject` | `SUBJECT_LIST`, `SUBJECT_CREATE`, `SUBJECT_DELETE` | `SubjectExamService.*` | `subjects` | **PASS (Load)** | Missing `SUBJECT_UPDATE` UI |
| `UI-PDT-002` | `DAO_TAO` | `TrainingOrganizationFrame` Tab 2 | `Duyệt yêu cầu kỳ thi`, `Trả lại yêu cầu`, `Từ chối yêu cầu kỳ thi` | Enabled | `_approve_exam_request`, `_return_exam_request`, `_reject_exam_request` | `LIST_PENDING_EXAMS`, `APPROVE_EXAM`, `RETURN_EXAM_REQUEST`, `REJECT_EXAM` | `ExamWorkflowService.*` | `exam_requests`, `audit_logs` | **PASS (Static + Service)** | Dialog only shows `id - title`, does not show full request metadata (semester, year, student/q/paper count, suggested date) before approving! |
| `UI-PDT-003` | `DAO_TAO` | `TrainingOrganizationFrame` Tab 2 | `+ Xếp phòng & Tạo ca` | **SHOULD NOT EXIST for DAO_TAO** | `_assign_room_dialog` | `ROOM_ASSIGN` | Denied at middleware | None | **FAIL (Runtime)** | `audit_ui_buttons.py`: `[1003] Vai trò DAO_TAO không có quyền thực hiện ROOM_ASSIGN` |
| `UI-PDT-004` | `DAO_TAO` | `TrainingOrganizationFrame` Tab 2 | `Thêm thí sinh vào ca` | **SHOULD NOT EXIST for DAO_TAO** | `_import_candidates_dialog` | `CANDIDATE_IMPORT` | Denied at middleware | None | **FAIL (Runtime)** | `audit_ui_buttons.py`: `[1003] Vai trò DAO_TAO không có quyền thực hiện CANDIDATE_IMPORT` |
| `UI-PDT-005` | `DAO_TAO` | `TrainingOrganizationFrame` Tab 2 | `Phân công Giám thị` | **SHOULD NOT EXIST for DAO_TAO** | `_assign_proctor_dialog` | `PROCTOR_ASSIGN` | Denied at middleware | None | **FAIL (Static/RBAC)** | RBAC allows only `KHAO_THI` |
| `UI-PDT-006` | `DAO_TAO` | `ExamBuilderFrame` (Tab 2) | Primary button `Tạo yêu cầu` | **WRONG ROLE CONTROL** | `_create_exam_request` | `CREATE_EXAM_REQUEST` | Denied at middleware | None | **FAIL (Runtime)** | `audit_ui_buttons.py`: primary button text is `'Tạo yêu cầu'` for `daotao01`! |

## 4. Giảng viên (`GIANG_VIEN` — `QuestionBankFrame`, `ExamBuilderFrame`, `StaffResultFrame`)

| UI ID | Role | Screen | Control / Label | Expected State | Handler | TCP Command | Server Service | DB Effect | Test Result | Evidence |
|---|---|---|---|---|---|---|---|---|---|---|
| `UI-GV-001` | `GIANG_VIEN` | `QuestionBankFrame` | `Lọc`, `+ Thêm câu hỏi`, `Sửa`, `Xóa` | Enabled | `refresh`, `_add_question`, `_edit_question`, `_delete_question` | `SUBJECT_LIST`, `QUESTION_*` | `SubjectExamService.*` | `question_bank`, `question_options` | **PASS (Load: 200 rows)** | `audit_ui_buttons.py` |
| `UI-GV-002` | `GIANG_VIEN` | `QuestionBankFrame` | `Nhập từ file (.xlsx/.csv/.docx)` | Enabled | `_import_file` | `FILE_BEGIN/0x02/FILE_END` (`UPLOAD_BANK` or `QUESTION_IMPORT`) | `ExamWorkflowService.import_bank` / `SubjectExamService.import_questions_from_file` | `question_bank`, `exam_request_bank_questions` | **PARTIAL** | Error popup format mismatch & `seed.py` sample files fail `UPLOAD_BANK` (`bank_parser`) |
| `UI-GV-003` | `GIANG_VIEN` | `ExamBuilderFrame` | Primary button `Tạo yêu cầu` | Enabled | `_create_exam_request` | `CREATE_EXAM_REQUEST` | `ExamWorkflowService.create_request` | `exam_requests` (`CHO_PDT_DUYET`) | **PASS (Static + TCP)** | No "Lưu nháp" option on creation |
| `UI-GV-004` | `GIANG_VIEN` | `ExamBuilderFrame` `⋯` | `Yêu cầu thi của tôi`, `Gửi lại yêu cầu đã trả`, `Làm mới`, `Xem chi tiết đề`, `Lịch sử phiên bản` | Enabled | `_view_my_requests`, `_resubmit_my_request`, `refresh`, `_view_detail`, `_view_versions` | `LIST_MY_REQUESTS`, `UPDATE_EXAM_REQUEST`, `RESUBMIT_EXAM_REQUEST`, `EXAM_DETAIL`, `EXAM_VERSIONS` | `ExamWorkflowService.*`, `SubjectExamService.*` | `exam_requests` | **PASS (Static + TCP)** | `StaffResultFrame` tab below causes login popup! |
| `UI-GV-005` | `GIANG_VIEN` | `StaffResultFrame` | Tab init + Combobox + `Chấp nhận & Điều chỉnh điểm` / `Từ chối phúc khảo` | Broken permissions on load | `refresh`, `_load_session_stats`, `_process_review` | `SESSION_LIST`, `STATS_SCORE`, `GET_RESULT`, `REVIEW_LIST`, `REVIEW_PROCESS` | Denied for first 3; unscoped allow for `REVIEW_PROCESS` | `results`, `review_history` | **FAIL (Runtime)** | `audit_ui_probe2.py`: `gv01` pops `[1003] Vai trò GIANG_VIEN không có quyền thực hiện SESSION_LIST` on login |

## 5. Khoa & Trưởng Khoa (`KHOA`, `TRUONG_KHOA` — `ExamBuilderFrame`, `ReportAuditFrame`)

| UI ID | Role | Screen | Control / Label | Expected State | Handler | TCP Command | Server Service | DB Effect | Test Result | Evidence |
|---|---|---|---|---|---|---|---|---|---|---|
| `UI-KH-001` | `KHOA` | `ExamBuilderFrame` | On-load `refresh()` + `Sinh 4–6 đề` + `⋯` (`Duyệt yêu cầu đã tiếp nhận`, `Trình Trưởng Khoa duyệt`, `Chuyển đề sang Khảo thí`, `Xem chi tiết đề`, `Lịch sử phiên bản`) | Broken on load | `refresh`, `_generate_workflow_papers`, `_approve_pending_request`, `_submit_papers_for_approval`, `_send_workflow_request` | Calls forbidden `SUBJECT_LIST`, `EXAM_LIST` on init; workflow commands ok | `ExamWorkflowService.*` | `exam_papers`, `exam_requests`, `exams` | **FAIL (Runtime)** | `audit_ui_probe2.py`: `khoa01` pops `[1003]` for `SUBJECT_LIST` & `EXAM_LIST` on load; treeview always empty; hardcodes `30` questions / `5` papers; `LIST_PAPERS`/`PREVIEW_PAPER` never called |
| `UI-KH-002` | `KHOA` | `ReportAuditFrame` | Entire Tab `Báo cáo & Audit` | **SHOULD NOT EXIST for KHOA** | `refresh`, `_export`, `_archive`, `_load_audits` | `SESSION_LIST`, `EXAM_HISTORY_LIST`, `AUDIT_LIST`, `REPORT_EXPORT`, `ARCHIVE_BUILD` | All **DENIED** | None | **FAIL (Runtime)** | `audit_ui_probe2.py`: 3 `[1003]` popups immediately on login |
| `UI-TK-001` | `TRUONG_KHOA` | `ExamBuilderFrame` | On-load `refresh()` + `Xem và duyệt đề` -> `Duyệt đề` / `Trả đề` | Broken on load; missing preview | `refresh`, `_process_papers_for_approval` | `SUBJECT_LIST` (1003), `EXAM_LIST` (1003), `LIST_PENDING_EXAMS`, `APPROVE_PAPERS`, `RETURN_PAPERS` | `ExamWorkflowService.*` | `exam_papers`, `audit_logs` | **FAIL (Runtime / UX)** | Pops 2 `[1003]` errors on load; treeview empty; never calls `LIST_PAPERS`/`PREVIEW_PAPER` so Trưởng Khoa approves blind without seeing questions/answers! |
| `UI-TK-002` | `TRUONG_KHOA` | `ReportAuditFrame` | Entire Tab `Audit phê duyệt` | **SHOULD NOT EXIST for TRUONG_KHOA** | `refresh`, `_export`, `_archive`, `_load_audits` | `SESSION_LIST`, `EXAM_HISTORY_LIST`, `AUDIT_LIST` | All **DENIED** | None | **FAIL (Runtime)** | `audit_ui_probe2.py`: 3 `[1003]` popups immediately on login |

## 6. Phòng Khảo thí (`KHAO_THI` — `ExamOfficeFrame`, `StaffResultFrame`, `ReportAuditFrame`)

| UI ID | Role | Screen | Control / Label | Expected State | Handler | TCP Command | Server Service | DB Effect | Test Result | Evidence |
|---|---|---|---|---|---|---|---|---|---|---|
| `UI-KT-001` | `KHAO_THI` | `ExamOfficeFrame` | `Tải lại`, `Nhận đề bàn giao`, `Lập lịch đề đã nhận`, `Sinh mã đề trộn (4 mã)`, `Gán mã đề cho thí sinh`, `Khóa cấu hình trước giờ thi`, `Duyệt kết quả ca thi`, `Công bố điểm ca thi`, `Ẩn điểm` | Enabled | `refresh`, `_accept_pending_handover`, `_schedule_accepted_paper`, `_generate_codes`, `_assign_codes`, `_lock_session`, `_approve_results`, `_publish` | `EXAM_LIST`, `SESSION_LIST`, `HANDOVER_LIST`, `HANDOVER_ACCEPT`, `SCHEDULABLE_PAPERS_LIST`, `PLAN_CREATE`, `GENERATE_CODES`, `ASSIGN_EXAM_CODES`, `LOCK_SESSION_CONFIG`, `APPROVE_RESULTS`, `PUBLISH_RESULTS` | `SchedulingSecurityService.*`, `GradingArchiveService.*` | `exam_plans`, `exam_codes`, `exam_registrations`, `exam_sessions`, `results` | **PARTIAL / MISSING UI** | **CRITICAL GAP:** Missing buttons for `ROOM_ASSIGN`, `CANDIDATE_IMPORT`, `PROCTOR_ASSIGN` (stuck in `DAO_TAO` UI)! Also `ReportAuditFrame` tab works cleanly |
| `UI-KT-002` | `KHAO_THI` | `StaffResultFrame` | Session dropdown, `Làm mới`, `Chấp nhận & Điều chỉnh điểm`, `Từ chối phúc khảo` | Enabled | `refresh`, `_load_session_stats`, `_process_review` | `SESSION_LIST`, `STATS_SCORE`, `GET_RESULT`, `REVIEW_LIST`, `REVIEW_PROCESS` | `GradingArchiveService.*` | `results`, `review_requests`, `review_history` | **PASS (Load)** | `audit_ui_probe2.py`: 0 popups |
| `UI-KT-003` | `KHAO_THI` / `DAO_TAO` / `ADMIN` | `ReportAuditFrame` | `Tải bảng điểm .CSV`, `Tải bảng điểm .XLSX`, `Đóng gói hồ sơ (.ZIP + SHA-256)`, `Lọc Audit Log` | Enabled | `_export`, `_archive`, `_load_audits` | `REPORT_EXPORT`, `ARCHIVE_BUILD`, `AUDIT_LIST` | `GradingArchiveService.*` | `exam_sessions`, `audit_logs` | **PASS (Load) / BUG (Thread & State)** | Thread-unsafe `self.var_au_user.get()` inside `run_async` lambda (`result_report_ui.py:333`); `_archive` works even on `PENDING`/`OPEN` sessions |

## 7. Giám thị (`GIAM_THI` — `ProctorDashboardFrame`)

| UI ID | Role | Screen | Control / Label | Expected State | Handler | TCP Command | Server Service | DB Effect | Test Result | Evidence |
|---|---|---|---|---|---|---|---|---|---|---|
| `UI-GT-001` | `GIAM_THI` | `ProctorDashboardFrame` | Combobox `Ca thi`, `Tải lại DS`, `▶ Bắt đầu ca thi`, `■ Đóng ca & Thu bài`, `Ghi nhận sự cố`, `Xuất biên bản (.csv)` | Enabled | `_load_sessions`, `refresh_status`, `_open_session`, `_close_session`, `_log_incident`, `_export_proctor_report` | `SESSION_LIST`, `SESSION_STATUS`, `SESSION_OPEN`, `SESSION_CLOSE`, `INCIDENT_LOG`, `PROCTOR_REPORT_EXPORT` | `ExamExecutionService.*`, `GradingArchiveService.*` | `exam_sessions`, `incidents`, `submissions`, `results` | **PASS (Runtime)** | `audit_ui_buttons.py`: `▶ Bắt đầu ca thi` opened session 1 and updated DB `opened_at`/`started_at`/`end_at`. Missing Pause/Resume UI & backend |

## 8. Sinh viên (`SINH_VIEN` — `StudentExamPortal`, `_ExamRoomView`, `StudentResultFrame`)

| UI ID | Role | Screen | Control / Label | Expected State | Handler | TCP Command | Server Service | DB Effect | Test Result | Evidence |
|---|---|---|---|---|---|---|---|---|---|---|
| `UI-SV-001` | `SINH_VIEN` | `StudentExamPortal` | `Làm mới`, `Vào thi / Tiếp tục làm bài`, Double-click row | Enabled | `refresh`, `_enter_selected_exam` | `LIST_MY_EXAMS`, `JOIN_WAITING_ROOM`, `JOIN_EXAM`, `GET_EXAM_PAPER` | `ExamExecutionService.*` | `submissions` (only after `OPEN`) | **PASS (Runtime)** | `audit_ui_buttons.py`: opens waiting room `Phòng chờ kỳ thi` when `PENDING`, enters `_ExamRoomView` when `OPEN` |
| `UI-SV-002` | `SINH_VIEN` | `_ExamRoomView` | Question grid buttons (`1..N`), 4 option Radiobuttons, `⚑ Đánh dấu phân vân`, `← Câu trước`, `Câu tiếp theo →`, `Đồng bộ ngay`, `Nộp bài thi` | Enabled during `IN_PROGRESS` | `_render_question`, `_on_option_selected`, `_on_flag_toggled`, `_prev_q`, `_next_q`, `sync_now`, `_submit_clicked` | `SAVE_ANSWER`, `FLAG_QUESTION`, `SYNC_ANSWERS`, `SUBMIT_EXAM` | `ExamExecutionService.*`, `grade_submission_in_tx` | `submission_answers`, `submissions`, `results` | **PASS (Runtime)** | `audit_ui_buttons.py`: saved answer & flag to DB, updated status label `✔ Đã lưu lúc ...`, submitted & graded |
| `UI-SV-003` | `SINH_VIEN` | `StudentResultFrame` | `Làm mới`, `Xem chi tiết bài làm`, `Gửi yêu cầu phúc khảo` | Enabled | `refresh`, `_view_detail`, `_send_review` | `GET_RESULT`, `REVIEW_LIST`, `REVIEW_REQUEST` | `GradingArchiveService.*` | `review_requests` | **PASS (Load)** | `audit_ui_probe2.py` |

## 9. Server GUI (`ServerDashboardApp` — `server/server_gui.py`)

| UI ID | Role | Screen | Control / Label | Expected State | Handler | Effect | Test Result | Evidence |
|---|---|---|---|---|---|---|---|---|
| `UI-SRV-001` | Operator | `ServerDashboardApp` | Entry `Cổng TCP`, `Bắt đầu Server`/`Dừng Server`, `Sao lưu DB ngay`, `Làm mới IP`, `Lọc`, `Xóa log`, `Xuất log (.txt)` | Enabled | `_toggle_server`, `_backup_now`, `_refresh_ips`, `_rerender_logs`, `_clear_logs`, `_export_logs` | Controls `SocketServer`, `ServerScheduler`, `db.backup_to()` | **STATIC ONLY** | Code verified in `server/server_gui.py` |

## 10. UI/UX Complexity & Button-Reduction Audit

1. **Duplicate / misplaced tab reuse (`ExamBuilderFrame`, `ReportAuditFrame`, `StaffResultFrame`):** Reusing generic multi-role frames caused forbidden API calls on login (`KHOA`, `TRUONG_KHOA`, `GIANG_VIEN`) and exposed irrelevant or forbidden buttons (`DAO_TAO` sees `Tạo yêu cầu` and `Xếp phòng/Thêm SV/Phân công GT`; `KHOA` & `TRUONG_KHOA` see `Xuất bảng điểm/Đóng gói ZIP`).
2. **Broken visibility of workflow entities:** `ExamBuilderFrame`'s main table shows `exams` (which are empty until `SEND_TO_KHAOTHI`!) instead of `exam_requests` and `exam_papers`, forcing `KHOA`, `TRUONG_KHOA`, and `GIANG_VIEN` to use tiny dropdown modal popups (`_pick_request_and_act`) with zero details.
3. **Missing detail/preview dialogs:** `DAO_TAO` approves/returns/rejects requests via a 1-line `id - title` combobox without seeing semester, year, student count, question count, or suggested time; `TRUONG_KHOA` approves/returns papers via a 1-line `id - title` combobox without previewing questions or answers.
4. **Misleading `QuestionBankFrame` import modal:** Clicking `Nhập từ file` immediately prompts an integer `request_id` (`simpledialog.askinteger`) instead of letting the Lecturer pick from a dropdown of their active requests!
5. **`_ExamRoomView` UX is clean:** Single clear primary action (`Nộp bài thi`), clear progress/save status banner, numbered question palette, color-coded save/flag legend, and keyboard/mouse navigation.
