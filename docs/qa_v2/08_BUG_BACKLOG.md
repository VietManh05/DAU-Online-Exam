# Phase 8 — Bug Backlog (P0 → P3)

> All bugs below were verified directly on the current working tree (`main` @ `f9eee42` + uncommitted workspace edits). Every bug includes file/function/line evidence, reproduction steps, and observed output.

---

## P0 — Critical

```text
BUG-ID: BUG-001
Title: Khảo thí không có UI tạo phòng/ca, thêm thí sinh và phân công giám thị; Phòng Đào tạo vẫn giữ các nút này và bị Server từ chối
Priority: P0
Severity/Impact: Blocker — quy trình lập lịch thi không thể thực hiện qua giao diện Desktop
Affected role(s): KHAO_THI, DAO_TAO
Affected workflow: Bước 7 — Lập lịch, xếp phòng, phân công giám thị, gán thí sinh
Environment/commit: main @ f9eee42 + uncommitted edits (Python 3.15.2, Tk 9.0.4)
Source evidence: client/ui/admin_manager_ui.py — TrainingOrganizationFrame._build_ui (L313-315), ExamOfficeFrame._build_ui (L542-578); server/session_middleware.py (L110-118)
Preconditions: Đăng nhập daotao01 hoặc khaothi01 trên ClientMainApp
Steps to reproduce:
  1. Đăng nhập daotao01, mở tab "Kế hoạch, Phòng & Ca thi".
  2. Chọn kế hoạch/ca thi và bấm "+ Xếp phòng & Tạo ca", "Thêm thí sinh vào ca", hoặc "Phân công Giám thị".
  3. Đăng nhập khaothi01, mở tab "Bàn giao đề, Mã đề & Công bố" để tìm nút tạo phòng/ca, thêm SV hoặc phân công giám thị.
Expected result: Chỉ KHAO_THI có các nút tạo phòng/ca, thêm thí sinh, phân công giám thị và thực thi thành công; DAO_TAO không hiển thị các nút xếp lịch trái quyền.
Actual result: daotao01 bấm "+ Xếp phòng & Tạo ca" và "Thêm thí sinh vào ca" nhận lỗi "[1003] Vai trò DAO_TAO không có quyền thực hiện ROOM_ASSIGN / CANDIDATE_IMPORT"; khaothi01 hoàn toàn không có nút tạo phòng/ca, thêm SV hay phân công giám thị trên UI.
Evidence: audit_ui_buttons.py output: ('daotao01 TrainingOrganizationFrame._assign_room_dialog', [('ERROR', 'Thông báo lỗi', '[1003] Vai trò DAO_TAO không có quyền thực hiện ROOM_ASSIGN')]) và audit_ui.py widget tree của ExamOfficeFrame.
Root cause (confirmed or suspected): Confirmed — Server đã tách RBAC sang KHAO_THI nhưng UI vẫn để nút ở TrainingOrganizationFrame của DAO_TAO và chưa chuyển sang ExamOfficeFrame của KHAO_THI.
Related protocol command: ROOM_ASSIGN, CANDIDATE_IMPORT, PROCTOR_ASSIGN
Related DB table/record: exam_rooms, exam_sessions, exam_registrations
Regression test needed: Tkinter UI test cho KHAO_THI tạo phòng/ca, thêm SV, phân công GT và verify DAO_TAO không còn nút trái quyền.
Suggested fix: Di chuyển/xây dựng quản lý phòng, ca, danh sách thí sinh và phân công giám thị vào ExamOfficeFrame (KHAO_THI) và gỡ khỏi TrainingOrganizationFrame (DAO_TAO).
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-002
Title: ROOM_ASSIGN bỏ qua kiểm tra trùng lịch Giám thị khi truyền proctor_id
Priority: P0
Severity/Impact: Critical — một giám thị có thể bị phân công coi hai ca chồng lấn giờ
Affected role(s): KHAO_THI, GIAM_THI
Affected workflow: Bước 7 — Xếp phòng & phân công giám thị
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/services/scheduling_security_service.py — SchedulingSecurityService.assign_room (L291-297) vs assign_proctor (L386-402)
Preconditions: Giám thị gt01 đã được gán cho Ca 1 tại thời điểm T
Steps to reproduce:
  1. Tạo kế hoạch thi thứ 2 có scheduled_at trùng khoảng thời gian Ca 1.
  2. Gọi ROOM_ASSIGN với plan_id=2, room_name="PM-OVERLAP-CHECK", proctor_id=gt01.id.
Expected result: Server từ chối với ERR.SCHEDULE_CONFLICT (2006).
Actual result: Server tạo thành công ca thi thứ 2 vẫn gán proctor_id=gt01.
Evidence: audit_e2e_security_net.py -> "room_assign_with_conflicting_proctor_id": "ALLOWED (BUG!): created session 2"
Root cause (confirmed or suspected): Confirmed — assign_room chỉ check role_code == ROLE_GIAM_THI (L296), không gọi kiểm tra overlap thời gian trên exam_sessions như assign_proctor.
Related protocol command: ROOM_ASSIGN
Related DB table/record: exam_sessions, exam_plans
Regression test needed: Test ROOM_ASSIGN với proctor_id đang trùng ca khác phải trả ERR.SCHEDULE_CONFLICT.
Suggested fix: Trích xuất helper _ensure_proctor_available(conn, proctor_id, start, end, exclude_session_id=None) dùng chung cho cả assign_room và assign_proctor bên trong transaction.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-003
Title: Race condition trong import_candidates cho phép vượt quá sức chứa phòng thi
Priority: P0
Severity/Impact: Critical — phòng thi có thể bị gán vượt số máy/sức chứa thực tế
Affected role(s): KHAO_THI
Affected workflow: Bước 7 — Phân bổ thí sinh vào phòng/ca
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/services/scheduling_security_service.py — SchedulingSecurityService.import_candidates (L441-457)
Preconditions: Tạo phòng thi có capacity = 2
Steps to reproduce:
  1. Hai luồng đồng thời gọi import_candidates() cho cùng session_id (luồng 1 thêm 2 SV, luồng 2 thêm 2 SV khác).
Expected result: Một luồng thành công (2 SV), luồng còn lại bị từ chối vì vượt sức chứa (capacity=2).
Actual result: Cả hai luồng đều trả OK và chèn 4 thí sinh vào phòng sức chứa 2.
Evidence: audit_e2e_security_net.py -> "concurrent_candidate_import_capacity_race": {"capacity": 2, "actual_registered": 4, "outcomes": ["OK", "OK"]}
Root cause (confirmed or suspected): Confirmed — Truy vấn existing_cnt (L442-450) chạy ngoài `with self.db.transaction() as conn:` trước khi lấy `_write_lock`.
Related protocol command: CANDIDATE_IMPORT, ASSIGN_STUDENTS
Related DB table/record: exam_registrations, exam_rooms
Regression test needed: Concurrent 2-thread barrier test cho import_candidates với capacity giới hạn.
Suggested fix: Đưa toàn bộ kiểm tra capacity, giải quyết student_ids và đếm thí sinh thực sự mới vào bên trong `with self.db.transaction() as conn:`.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-004
Title: GENERATE_PAPERS xóa trắng toàn bộ đề cũ và lịch sử trả đề của Trưởng Khoa khi tạo lại
Priority: P0
Severity/Impact: Critical — mất truy vết phiên bản đề thi và nhận xét trả đề; vi phạm quy tắc bảo toàn lịch sử đề
Affected role(s): KHOA, TRUONG_KHOA
Affected workflow: Bước 4 & 5 — Tạo đề, trả đề và sửa lại đề
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/services/exam_workflow_service.py — ExamWorkflowService.generate_papers (L468-485); server/schema.sql (L347-359)
Preconditions: Khoa đã tạo đề, Trưởng Khoa gọi RETURN_PAPERS với lý do trả đề
Steps to reproduce:
  1. Khoa gọi GENERATE_PAPERS cho request_id -> sinh paper IDs [1,2,3,4].
  2. Trưởng Khoa gọi RETURN_PAPERS(reason="Cần sửa câu 1").
  3. Khoa gọi GENERATE_PAPERS lần 2 cho cùng request_id.
Expected result: Phiên bản đề cũ được giữ lại với trạng thái SUPERSEDED/ARCHIVED và lịch sử return_reason còn nguyên; phiên bản mới tăng version_no.
Actual result: Lệnh `DELETE FROM exam_papers WHERE request_id = ?` xóa sạch các bản ghi paper [1,2,3,4] và toàn bộ return_reason/approved_by/approved_at.
Evidence: audit_e2e_security_net.py -> "regenerate_preserves_old_paper_versions": {"old_ids": [1, 2, 3, 4], "new_ids": [5, 6, 7, 8], "old_count_remaining": 0}
Root cause (confirmed or suspected): Confirmed — Bảng exam_papers chỉ có `UNIQUE(request_id, paper_no)` (không có `version_no`) và `generate_papers` dùng `DELETE FROM exam_papers WHERE request_id = ?` (L469).
Related protocol command: GENERATE_PAPERS, RETURN_PAPERS
Related DB table/record: exam_papers, exam_paper_questions
Regression test needed: Test trả đề rồi tạo lại phải giữ nguyên bản ghi version cũ (SUPERSEDED) và tạo version mới.
Suggested fix: Thêm cột `version_no`, `is_active` hoặc `status='SUPERSEDED'` trong `exam_papers`, đổi unique thành `(request_id, version_no, paper_no)`, đánh dấu bản cũ `SUPERSEDED` thay vì `DELETE`.
Dependencies/blockers: Schema migration
Status: CONFIRMED
```

```text
BUG-ID: BUG-005
Title: GIANG_VIEN bất kỳ có thể gọi REVIEW_PROCESS để sửa điểm của sinh viên không thuộc học phần/yêu cầu của mình
Priority: P0
Severity/Impact: Critical — lỗ hổng nâng/sửa điểm trái phép
Affected role(s): GIANG_VIEN, SINH_VIEN, KHAO_THI
Affected workflow: Bước 11 — Phúc khảo và điều chỉnh điểm
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/session_middleware.py (L139); server/services/grading_archive_service.py — process_review (L336-388)
Preconditions: Có một review_request PENDING của sv001 ở ca thi LTM
Steps to reproduce:
  1. Đăng nhập bằng tài khoản giảng viên khác (`gv02`, không liên quan đến đề/yêu cầu/ca thi).
  2. Gửi command REVIEW_PROCESS với review_request_id, decision="APPROVED", new_score=10.0.
Expected result: Server từ chối vì giảng viên không thuộc phạm vi chấm/phúc khảo ca thi (hoặc chỉ KHAO_THI / hội đồng chấm được phân công mới xử lý).
Actual result: gv02 cập nhật thành công điểm sv001 thành 10.0.
Evidence: audit_e2e_security_net.py -> "unrelated_gv_process_review": "ALLOWED (BUG!)"
Root cause (confirmed or suspected): Confirmed — ACTION_PERMISSIONS[REVIEW_PROCESS] cấp {ROLE_KHAO_THI, ROLE_GIANG_VIEN} và process_review() không kiểm tra bất kỳ quan hệ/phạm vi nào của actor khi actor là GIANG_VIEN.
Related protocol command: REVIEW_PROCESS, REVIEW_LIST
Related DB table/record: review_requests, results, review_history
Regression test needed: Negative test gv02/gv ngoài phạm vi gọi REVIEW_PROCESS phải bị ERR.FORBIDDEN.
Suggested fix: Chỉ cho phép ROLE_KHAO_THI xử lý REVIEW_PROCESS hoặc kiểm tra chặt phân công giảng viên chấm phúc khảo theo học phần/yêu cầu.
Dependencies/blockers: Cần chốt chính sách phân quyền phúc khảo giữa KHAO_THI và GIANG_VIEN
Status: CONFIRMED
```

```text
BUG-ID: BUG-006
Title: Admin tạo hoặc sửa tài khoản Giảng viên qua UI làm mất lecturers.faculty, làm hỏng phạm vi duyệt của Trưởng Khoa
Priority: P0
Severity/Impact: Critical — Trưởng Khoa mất quyền thấy và duyệt đề của Giảng viên vừa tạo/cập nhật
Affected role(s): ADMIN, GIANG_VIEN, TRUONG_KHOA
Affected workflow: Quản trị tài khoản & Bước 5 — Trưởng Khoa duyệt đề
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: client/ui/admin_manager_ui.py — _open_create_dialog (L137-148), _open_edit_dialog (L192-203); server/services/user_service.py — update_user (L468-480)
Preconditions: gv01 đang có lecturers.faculty = 'Công nghệ thông tin'
Steps to reproduce:
  1. Đăng nhập admin, mở AdminUsersFrame, chọn gv01 -> bấm "Sửa / Khóa TK" -> bấm "Lưu thay đổi".
  2. Hoặc bấm "+ Thêm tài khoản" tạo GIANG_VIEN mới.
Expected result: lecturers.faculty của gv01 được giữ nguyên (hoặc cho phép nhập/chọn Khoa).
Actual result: Payload từ UI không có key "faculty"; user_service.update_user gán `fac = str(data.get("faculty", "")).strip()` -> ghi đè `lecturers.faculty = ''`.
Evidence: Chạy kiểm thử trực tiếp: `gv01 faculty before: {'faculty': 'Công nghệ thông tin'} after AdminUsersFrame-style update: {'faculty': ''}`
Root cause (confirmed or suspected): Confirmed — UI không có trường Khoa cho GV/SV và backend update_user mặc định `""` thay vì giữ giá trị cũ khi `"faculty"` không có trong payload.
Related protocol command: USER_CREATE, USER_UPDATE
Related DB table/record: lecturers, head_faculty_scopes
Regression test needed: Test USER_UPDATE không truyền "faculty" không được xóa faculty cũ; UI phải có trường chọn Khoa cho GV/SV.
Suggested fix: Thêm trường Khoa vào dialog tạo/sửa user cho GV/SV; trong `user_service.update_user`, giữ `existing_faculty` nếu key `"faculty"` không có trong `data`.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-007
Title: Migration từ data/exam.db hiện hữu (user_version=2) không thêm role TRUONG_KHOA và giữ nguyên cờ legacy gv01.is_head_of_dept=1
Priority: P0
Severity/Impact: Critical — DB thực tế của dự án không hoạt động đúng với quy trình Trưởng Khoa mới và còn cờ Trưởng Bộ môn cũ
Affected role(s): TRUONG_KHOA, GIANG_VIEN, ADMIN
Affected workflow: Xác thực & Bước 5 — Trưởng Khoa duyệt đề
Environment/commit: main @ f9eee42 + uncommitted edits; data/exam.db (user_version=2)
Source evidence: server/db_manager.py — _apply_migrations (L76-159); data/exam.db
Preconditions: Khởi chạy server với data/exam.db hiện hữu (bản sao test)
Steps to reproduce:
  1. Sao chép `data/exam.db` sang file tạm, gọi `DatabaseManager(copy_path).init_schema()`.
  2. Kiểm tra bảng `roles`, `users`, `head_faculty_scopes`.
Expected result: Bảng `roles` có `TRUONG_KHOA`, không còn user nào có `is_head_of_dept=1`, hệ thống sẵn sàng cho vai trò Trưởng Khoa.
Actual result: `roles_after_init_schema = ['ADMIN', 'DAO_TAO', 'KHAO_THI', 'GIANG_VIEN', 'GIAM_THI', 'SINH_VIEN', 'KHOA']` (thiếu `TRUONG_KHOA`), `gv01.is_head_of_dept = 1`, không có `truongkhoa01`.
Evidence: audit_e2e_security_net.py (`live_db_migration_copy`) và truy vấn copy `data/exam.db`.
Root cause (confirmed or suspected): Confirmed — `_apply_migrations` chỉ thêm cột/bảng, không đồng bộ dữ liệu bảng `roles` và không dọn cờ `is_head_of_dept = 0`.
Related protocol command: LOGIN, APPROVE_PAPERS
Related DB table/record: roles, users, head_faculty_scopes
Regression test needed: Test migration từ schema v2 copy đảm bảo có role `TRUONG_KHOA` và reset `is_head_of_dept = 0`.
Suggested fix: Trong `_apply_migrations`, thêm `INSERT OR IGNORE INTO roles` cho toàn bộ `ALL_ROLES` và reset `UPDATE users SET is_head_of_dept = 0 WHERE is_head_of_dept != 0`, kèm hướng dẫn/script gán tài khoản Trưởng Khoa cho DB cũ.
Dependencies/blockers: None
Status: CONFIRMED
```

---

## P1 — High

```text
BUG-ID: BUG-008
Title: KHOA, TRUONG_KHOA và GIANG_VIEN bị bật popup lỗi [1003] FORBIDDEN ngay khi đăng nhập vào giao diện Tkinter
Priority: P1
Severity/Impact: High — gây nhiễu nghiêm trọng và làm các tab chính của Khoa/Trưởng Khoa bị rỗng hoàn toàn
Affected role(s): KHOA, TRUONG_KHOA, GIANG_VIEN
Affected workflow: Đăng nhập và sử dụng workspace trên Tkinter Client
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: client/ui/auth_ui.py (L308-321), client/ui/question_exam_ui.py (L348-350), client/ui/result_report_ui.py (L182-184, L309-312)
Preconditions: Khởi động SocketServer và đăng nhập qua ClientMainApp
Steps to reproduce:
  1. Đăng nhập `khoa01` hoặc `truongkhoa01` -> quan sát các messagebox bật lên.
  2. Đăng nhập `gv01` -> quan sát messagebox bật lên.
Expected result: Không có lỗi [1003] khi mở màn hình mặc định; mỗi vai trò chỉ gọi các API được phân quyền.
Actual result: `khoa01` và `truongkhoa01` bị 5 popup `[1003]` (`SUBJECT_LIST`, `EXAM_LIST`, `SESSION_LIST`, `EXAM_HISTORY_LIST`, `AUDIT_LIST`); `gv01` bị 1 popup `[1003]` (`SESSION_LIST`).
Evidence: audit_ui_probe2.py output:
  ROLE=khoa01 -> 5 ERROR popups [1003]
  ROLE=truongkhoa01 -> 5 ERROR popups [1003]
  ROLE=gv01 -> 1 ERROR popup [1003]
Root cause (confirmed or suspected): Confirmed — auth_ui.py gắn ReportAuditFrame cho KHOA/TRUONG_KHOA và StaffResultFrame cho GIANG_VIEN dù không có quyền; ExamBuilderFrame.refresh() gọi SUBJECT_LIST & EXAM_LIST mà KHOA/TRUONG_KHOA không được cấp quyền.
Related protocol command: SUBJECT_LIST, EXAM_LIST, SESSION_LIST, EXAM_HISTORY_LIST, AUDIT_LIST
Related DB table/record: N/A
Regression test needed: UI smoke test mở workspace cả 8 role phải có 0 popup lỗi khi khởi tạo.
Suggested fix: Gỡ ReportAuditFrame khỏi KHOA/TRUONG_KHOA (hoặc tạo view audit phạm vi Khoa riêng); sửa StaffResultFrame cho GV hoặc tách view; sửa ExamBuilderFrame hiển thị danh sách exam_requests & exam_papers phù hợp từng role.
Dependencies/blockers: BUG-009
Status: CONFIRMED
```

```text
BUG-ID: BUG-009
Title: Giao diện Khoa/Trưởng Khoa/Đào tạo trên ExamBuilderFrame sai ngữ cảnh, không xem được câu hỏi đề khi duyệt và hardcode tham số sinh đề
Priority: P1
Severity/Impact: High — Trưởng Khoa phải duyệt mù không thấy câu hỏi/đáp án; Khoa không nhập được số câu/mã đề theo request; Đào tạo thấy nút "Tạo yêu cầu"
Affected role(s): DAO_TAO, KHOA, TRUONG_KHOA
Affected workflow: Bước 2, 4, 5 — Duyệt yêu cầu, sinh đề, duyệt đề
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: client/ui/question_exam_ui.py — ExamBuilderFrame._build_ui (L292-304), _generate_workflow_papers (L649-666), _process_papers_for_approval (L696-738)
Preconditions: Đăng nhập DAO_TAO, KHOA hoặc TRUONG_KHOA
Steps to reproduce:
  1. Đăng nhập `daotao01` -> mở tab "Phòng Đào tạo - Duyệt yêu cầu kỳ thi" -> nút chính là "Tạo yêu cầu".
  2. Đăng nhập `khoa01` -> bấm "Sinh 4–6 đề" -> gọi GENERATE_PAPERS luôn với `so_cau=30, so_de=5`.
  3. Đăng nhập `truongkhoa01` -> bấm "Xem và duyệt đề" -> chỉ hiện combobox `request_id - title` và 2 nút Duyệt/Trả đề.
Expected result: DAO_TAO có màn hình chi tiết yêu cầu; KHOA xem được request/paper và sinh theo `expected_question_count`/`expected_paper_count`; TRUONG_KHOA gọi LIST_PAPERS & PREVIEW_PAPER để xem đủ câu hỏi/đáp án trước khi duyệt/trả.
Actual result: `LIST_PAPERS` và `PREVIEW_PAPER` không hề được gọi ở `client/`; DAO_TAO có nút chính "Tạo yêu cầu" bị 1003; KHOA hardcode 30/5.
Evidence: audit_rbac_and_races.py (`LIST_PAPERS`, `PREVIEW_PAPER` trong danh sách ACTIONS không xuất hiện ở `client/`); audit_ui_buttons.py (`daotao01 ExamBuilderFrame primary button text: 'Tạo yêu cầu'`).
Root cause (confirmed or suspected): Confirmed — ExamBuilderFrame thiết kế cho luồng cũ `exams`, chưa chuyển sang bảng `exam_requests` / `exam_papers` và chưa tích hợp `PREVIEW_PAPER`.
Related protocol command: LIST_PAPERS, PREVIEW_PAPER, GENERATE_PAPERS, CREATE_EXAM_REQUEST
Related DB table/record: exam_requests, exam_papers, exam_paper_questions
Regression test needed: UI test cho TRUONG_KHOA xem preview nội dung đề trước khi duyệt; KHOA sinh đề đúng số câu/số đề của request.
Suggested fix: Tách hoặc cấu hình lại ExamBuilderFrame theo role: bỏ tab ExamBuilderFrame khỏi DAO_TAO (hoặc chỉ giữ review queue), thêm danh sách `exam_papers` + modal preview câu hỏi/đáp án/tổng điểm cho KHOA & TRUONG_KHOA.
Dependencies/blockers: BUG-008
Status: CONFIRMED
```

```text
BUG-ID: BUG-010
Title: KHOA có thể từ chối (REJECT_EXAM) yêu cầu đang chờ Phòng Đào tạo duyệt (CHO_PDT_DUYET)
Priority: P1
Severity/Impact: High — vượt quy trình: Khoa can thiệp/hủy yêu cầu trước khi Phòng Đào tạo tiếp nhận và duyệt
Affected role(s): KHOA, DAO_TAO, GIANG_VIEN
Affected workflow: Bước 2 — Phòng Đào tạo duyệt yêu cầu
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/services/exam_workflow_service.py — ExamWorkflowService.reject (L346-361), list_pending (L226)
Preconditions: Giảng viên vừa tạo yêu cầu trạng thái `CHO_PDT_DUYET`
Steps to reproduce:
  1. Đăng nhập `khoa01`.
  2. Gọi TCP command `REJECT_EXAM` với `request_id` đang ở trạng thái `CHO_PDT_DUYET` và `reason`.
Expected result: Server từ chối với ERR.FORBIDDEN hoặc ERR.INVALID_STATE (chỉ DAO_TAO xử lý `CHO_PDT_DUYET`).
Actual result: Server chuyển `exam_requests.status = 'BI_TU_CHOI'`.
Evidence: audit_e2e_security_net.py -> "khoa_reject_cho_pdt_duyet": "ALLOWED (BUG!)"
Root cause (confirmed or suspected): Confirmed — `reject()` chỉ check `actor.role in (ROLE_DAO_TAO, ROLE_KHOA)` và `row["status"] in ("CHO_PDT_DUYET", "DA_DUYET")` mà không ràng buộc `DAO_TAO` cho `CHO_PDT_DUYET` và `KHOA` cho `DA_DUYET`.
Related protocol command: REJECT_EXAM, LIST_PENDING_EXAMS
Related DB table/record: exam_requests
Regression test needed: Negative test `KHOA` gọi `REJECT_EXAM` trên `CHO_PDT_DUYET` phải bị từ chối.
Suggested fix: Chặn `ROLE_KHOA` không xem và không thao tác trên trạng thái `CHO_PDT_DUYET` trong `list_pending()` và `reject()`.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-011
Title: send_to_khaothi gán cứng thời lượng 45 phút vào bảng exams thay vì lấy duration_minutes của yêu cầu thi
Priority: P1
Severity/Impact: High — sai thời lượng thi thực tế nếu yêu cầu khác 45 phút (ví dụ 30, 60, 90 phút)
Affected role(s): KHOA, KHAO_THI
Affected workflow: Bước 6 — Bàn giao đề sang Phòng Khảo thí
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/services/exam_workflow_service.py — send_to_khaothi (L698)
Preconditions: Yêu cầu thi có `duration_minutes = 30`, đã được Trưởng Khoa duyệt đề
Steps to reproduce:
  1. Tạo yêu cầu với `duration_minutes = 30`, qua các bước tới khi `SEND_TO_KHAOTHI`.
  2. Truy vấn `SELECT duration_minutes FROM exams WHERE id = ...`.
Expected result: `exams.duration_minutes == 30`.
Actual result: `exams.duration_minutes == 45` (giá trị `DEFAULT_EXAM_DURATION_MINUTES`).
Evidence: audit_e2e_security_net.py -> "send_to_khaothi_exam_duration": {"request_duration": 30, "created_exam_duration": 45}
Root cause (confirmed or suspected): Confirmed — Dòng 698 truyền `DEFAULT_EXAM_DURATION_MINUTES` thay vì `row["duration_minutes"]`.
Related protocol command: SEND_TO_KHAOTHI
Related DB table/record: exams, exam_requests
Regression test needed: Test `send_to_khaothi` với request `duration_minutes=60` kiểm tra `exams.duration_minutes == 60`.
Suggested fix: Thay `DEFAULT_EXAM_DURATION_MINUTES` bằng `int(row["duration_minutes"])` tại `exam_workflow_service.py:698`.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-012
Title: 3/4 file câu hỏi mẫu do server/seed.py tạo bị parse_bank_file() từ chối do lệch tên cột header ("Câu hỏi" vs "Nội dung")
Priority: P1
Severity/Impact: High — giảng viên nhập file mẫu của chính hệ thống vào luồng UPLOAD_BANK đều thất bại
Affected role(s): GIANG_VIEN
Affected workflow: Bước 3 — Nhập ngân hàng câu hỏi gắn yêu cầu thi
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/seed.py (L66, L74, L82); server/services/bank_parser.py (L15, L41-47); server/services/subject_exam_service.py (L480-492)
Preconditions: Đã chạy `python -m server.seed` tạo `data/samples/`
Steps to reproduce:
  1. Gọi `parse_bank_file("data/samples/cau_hoi_mau_15.xlsx")` (hoặc `.csv`, `_bang.docx`), hoặc upload qua UI có nhập `request_id`.
Expected result: Parse thành công 15 câu hỏi hợp lệ.
Actual result: Trả `valid=False`, `errors=[{'row': 2, 'message': 'Thiếu dữ liệu: Nội dung'}, ...]` (15 lỗi).
Evidence: audit_e2e_security_net.py (`sample_files_bank_parser`): `cau_hoi_mau_15.xlsx`, `cau_hoi_mau_15.csv`, `cau_hoi_mau_15_bang.docx` đều fail với `err_count: 15`.
Root cause (confirmed or suspected): Confirmed — `seed.py` viết cột 2 là `"Câu hỏi"` còn `bank_parser.py` bắt buộc key `"Nội dung"`, trong khi `SubjectExamService.import_questions_from_file` đọc theo vị trí cột.
Related protocol command: FILE_BEGIN / FILE_END (UPLOAD_BANK)
Related DB table/record: question_bank, exam_request_bank_questions
Regression test needed: Test `parse_bank_file` trên tất cả file sinh bởi `generate_sample_files()`.
Suggested fix: Hỗ trợ alias cột (`"Nội dung"` / `"Câu hỏi"` / `"content"`) trong `bank_parser.py` và đồng nhất header mẫu trong `seed.py`.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-013
Title: Load test 100 client thất bại ngưỡng độ trễ SAVE_ANSWER (< 100 ms): đạt 138.16–141.41 ms
Priority: P1
Severity/Impact: High — bài kiểm thử tải chính thức của dự án FAIL trong cả pytest và chạy độc lập
Affected role(s): SINH_VIEN, Server
Affected workflow: Bước 10 — Lưu đáp án đồng thời quy mô lớn
Environment/commit: main @ f9eee42 + uncommitted edits (Windows, Python 3.15.2)
Source evidence: tests/load_test.py (L222); server/db_manager.py (L31, L43, L163-167)
Preconditions: Chạy `python -m pytest -v` hoặc `python -m tests.load_test`
Steps to reproduce:
  1. Chạy `python -m tests.load_test`.
Expected result: 100 client lưu 5000 câu với `avg_ms < 100.0`.
Actual result: `AssertionError: Độ trễ SAVE_ANSWER trung bình 138.16 ms >= 100 ms` (và `141.41 ms` trong `pytest -v`).
Evidence: Task-83 và Task-89 logs.
Root cause (confirmed or suspected): Suspected — `PRAGMA synchronous = FULL` trên mỗi `COMMIT` kết hợp `_write_lock` tuần tự hóa 5000 giao dịch ghi riêng lẻ từ 100 thread trên ổ đĩa Windows gây nghẽn fsync.
Related protocol command: SAVE_ANSWER
Related DB table/record: submission_answers, submissions
Regression test needed: `pytest tests/load_test.py`
Suggested fix: Đánh giá `PRAGMA synchronous = NORMAL` (an toàn tiêu chuẩn với SQLite WAL khỏi crash app, hoặc tối ưu batching/giảm write lock contention cho `SAVE_ANSWER`), đo lại latency trên cùng môi trường.
Dependencies/blockers: Cần xác nhận yêu cầu an toàn điện/crash so với mục tiêu latency
Status: CONFIRMED
```

```text
BUG-ID: BUG-014
Title: seed.py đặt sẵn results_published=1 trên Ca 1 demo làm lộ điểm chưa duyệt ngay khi sinh viên nộp bài
Priority: P1
Severity/Impact: High — sinh viên xem được điểm ngay lúc nộp bài khi kết quả đang `approval_status='PENDING'`
Affected role(s): SINH_VIEN, KHAO_THI
Affected workflow: Bước 11 — Chấm điểm, duyệt kết quả và công bố
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/seed.py (L330); server/services/exam_execution_service.py (L878); server/services/grading_archive_service.py (L153, L180-196)
Preconditions: Khởi tạo DB bằng `seed_database()`, mở ca 1, sv001 làm bài và nộp bài
Steps to reproduce:
  1. `gt01` mở ca 1 mặc định sau seed.
  2. `sv001` vào thi và bấm nộp bài.
Expected result: Điểm chưa được công bố (`published=0`) cho đến khi Khảo thí bấm `APPROVE_RESULTS` và `PUBLISH_RESULTS`.
Actual result: `sv001` nhận ngay điểm số trong phản hồi `SUBMIT_EXAM` và DB ghi `results.published = 1` dù `results.approval_status = 'PENDING'`.
Evidence: audit_ui_buttons.py -> `('sv001 submit popups', [('INFO', 'Hoàn thành bài thi', '...Điểm số: 0.0')])` và `DB results: [{'published': 1, 'approval_status': 'PENDING', ...}]`
Root cause (confirmed or suspected): Confirmed — `seed.py:330` chèn `results_published=1` và `submit_exam:878` truyền thẳng `published=int(sub["results_published"])` vào `grade_submission_in_tx()`.
Related protocol command: SUBMIT_EXAM, APPROVE_RESULTS, PUBLISH_RESULTS
Related DB table/record: exam_sessions, results
Regression test needed: Test nộp bài trên ca demo mới tạo phải có `published=0` trước khi `APPROVE_RESULTS` + `PUBLISH_RESULTS`.
Suggested fix: Đặt `results_published = 0` trong `seed.py` và chỉ đặt `results.published = 1` khi `PUBLISH_RESULTS` chạy sau `APPROVE_RESULTS`.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-015
Title: ARCHIVE_BUILD cho phép đóng gói và đổi trạng thái ca thi PENDING/OPEN sang ARCHIVED
Priority: P1
Severity/Impact: High — có thể vô hiệu hóa/đóng băng ca thi chưa thi hoặc đang thi giữa chừng
Affected role(s): ADMIN, DAO_TAO, KHAO_THI
Affected workflow: Lưu trữ hồ sơ ca thi & vòng đời ExamSession
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/services/grading_archive_service.py — build_archive (L571-647)
Preconditions: Ca thi đang ở trạng thái `PENDING` hoặc `OPEN`
Steps to reproduce:
  1. Đăng nhập `daotao01` (hoặc `admin`, `khaothi01`).
  2. Gọi `ARCHIVE_BUILD` với `exam_session_id = 1` khi ca 1 đang `PENDING`.
Expected result: Server từ chối với `ERR.INVALID_STATE` vì ca thi chưa `CLOSED`.
Actual result: Server tạo file zip và cập nhật `exam_sessions.status = 'ARCHIVED'`.
Evidence: audit_e2e_security_net.py -> "daotao_archive_pending_session": "ALLOWED (BUG!): status=ARCHIVED"
Root cause (confirmed or suspected): Confirmed — `build_archive` không kiểm tra `sess["status"] == "CLOSED"`.
Related protocol command: ARCHIVE_BUILD
Related DB table/record: exam_sessions
Regression test needed: Negative test gọi `ARCHIVE_BUILD` trên ca `PENDING` và `OPEN` phải bị `ERR.INVALID_STATE`.
Suggested fix: Thêm guard `if sess["status"] != "CLOSED": raise ProtocolError(ERR.INVALID_STATE, ...)` trong `build_archive`.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-016
Title: Giám thị không được phân công vẫn có thể ghi sự cố (INCIDENT_LOG) vào ca thi của giám thị khác
Priority: P1
Severity/Impact: High — vi phạm kiểm soát phạm vi giám thị ca thi
Affected role(s): GIAM_THI
Affected workflow: Bước 9 — Coi thi & ghi nhận sự cố
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/services/exam_execution_service.py — log_incident (L238-261)
Preconditions: Ca 1 được phân công cho `gt01`; tồn tại tài khoản giám thị `gt02`
Steps to reproduce:
  1. Đăng nhập `gt02`.
  2. Gọi `INCIDENT_LOG` với `exam_session_id = 1`.
Expected result: Server từ chối với `ERR.FORBIDDEN` (1003).
Actual result: Server ghi bản ghi vào `incidents` thành công.
Evidence: audit_e2e_security_net.py -> "unassigned_proctor_log_incident": "ALLOWED (BUG!): id=1"
Root cause (confirmed or suspected): Confirmed — `log_incident` chỉ check tồn tại `exam_sessions.id`, không check `sess["proctor_id"] == actor.user_id`.
Related protocol command: INCIDENT_LOG
Related DB table/record: incidents, exam_sessions
Regression test needed: Negative test `gt02` gọi `INCIDENT_LOG` trên ca của `gt01` phải bị 1003.
Suggested fix: Kiểm tra `if sess["proctor_id"] != actor.user_id: raise ProtocolError(ERR.FORBIDDEN, ...)` trong `log_incident`.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-017
Title: Một ExamRequest nhiều mã đề sinh ra N bản ghi exams rời rạc, buộc Khảo thí lập N kế hoạch thi tách biệt
Priority: P1
Severity/Impact: High — quy trình lập lịch không tự nhiên khi 1 kỳ thi có 4–6 mã đề nhưng 1 kế hoạch chỉ gắn được 1 `exam_id`
Affected role(s): KHOA, KHAO_THI
Affected workflow: Bước 6 & 7 — Bàn giao và lập lịch thi
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/services/exam_workflow_service.py — send_to_khaothi (L676-748); server/services/scheduling_security_service.py — create_plan (L171-232); server/schema.sql (L148-160)
Preconditions: Khoa tạo 5 đề (`GENERATE_PAPERS` `so_de=5`) và bàn giao sang Khảo thí
Steps to reproduce:
  1. Hoàn tất duyệt 5 đề và gọi `SEND_TO_KHAOTHI`.
  2. Đăng nhập `khaothi01`, kiểm tra `SCHEDULABLE_PAPERS_LIST`.
Expected result: Một kỳ thi có thể lập 1 kế hoạch thi gắn bộ đề đã duyệt (hoặc gán 5 mã đề vào cùng 1 kế hoạch/ca thi).
Actual result: `send_to_khaothi` tạo 5 bản ghi `exams` độc lập (mỗi bản ghi chỉ có 1 `exam_codes`: `P01`..`P05`), khiến Khảo thí phải tạo 5 kế hoạch thi riêng lẻ mới chuyển được request sang `DA_XEP_LICH`.
Evidence: `test_exam_workflow.py:171-189` và `exam_workflow_service.py:676-748`.
Root cause (confirmed or suspected): Confirmed — Bảng cầu nối `exam_request_papers` map 1-1 `paper_id -> exam_id` và `exam_plans` chỉ có 1 cột `exam_id`.
Related protocol command: SEND_TO_KHAOTHI, SCHEDULABLE_PAPERS_LIST, PLAN_CREATE
Related DB table/record: exam_request_papers, exams, exam_codes, exam_plans
Regression test needed: Test lập 1 kế hoạch thi cho request có 5 mã đề và gán đủ 5 mã đề cho sinh viên trong cùng ca.
Suggested fix: Cho phép gom các đề của 1 request (hoặc 1 đề gốc + N mã đề `P01..P05` trong 1 `exam_id`) hoặc hỗ trợ bảng liên kết `exam_plan_papers` tùy chọn nghiệp vụ.
Dependencies/blockers: Quyết định thiết kế dữ liệu
Status: CONFIRMED
```

---

## P2 — Medium

```text
BUG-ID: BUG-018
Title: CLOSE_EXAM cấp quyền KHAO_THI trong ACTION_PERMISSIONS nhưng service close_session lại từ chối KHAO_THI
Priority: P2
Severity/Impact: Medium — Khảo thí gọi lệnh đóng ca hợp lệ theo RBAC luôn bị lỗi 1003
Affected role(s): KHAO_THI
Affected workflow: Bước 9 — Đóng ca thi
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/session_middleware.py (L83); server/services/exam_execution_service.py — close_session (L222-223)
Preconditions: Ca 1 đang có `proctor_id = gt01`
Steps to reproduce:
  1. Đăng nhập `khaothi01`, gọi `CLOSE_EXAM` với `exam_session_id = 1`.
Expected result: Nhất quán giữa middleware và service (hoặc cho phép Khảo thí đóng ca, hoặc bỏ `ROLE_KHAO_THI` khỏi `CLOSE_EXAM`).
Actual result: Server trả `1003: Bạn không phải Giám thị của ca thi này`. Also nếu `proctor_id IS NULL`, mọi `GIAM_THI` bất kỳ đều đóng được ca!
Evidence: audit_e2e_security_net.py -> "khaothi_close_exam": "DENIED 1003: Bạn không phải Giám thị của ca thi này"
Root cause (confirmed or suspected): Confirmed — Điều kiện `if sess["proctor_id"] is not None and sess["proctor_id"] != actor.user_id:` không xét `actor.role == ROLE_KHAO_THI` và bỏ lọt `proctor_id IS NULL`.
Related protocol command: CLOSE_EXAM, SESSION_CLOSE
Related DB table/record: exam_sessions
Regression test needed: Test phân quyền đóng ca cho đúng giám thị được phân công và vai trò Khảo thí theo policy.
Suggested fix: Xác định rõ chỉ giám thị được phân công đóng ca hay Khảo thí được đóng khẩn cấp, và từ chối nếu `proctor_id is None` đối với `GIAM_THI`.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-019
Title: Đọc StringVar trong background thread và widget.after chỉ bắt TclError gây lỗi RuntimeError khi đóng cửa sổ
Priority: P2
Severity/Impact: Medium — có thể gây exception luồng nền trên Python 3.15 / Tk 9.0
Affected role(s): All UI users
Affected workflow: Mọi thao tác bất đồng bộ trên UI
Environment/commit: main @ f9eee42 + uncommitted edits (Python 3.15.2, Tk 9.0.4)
Source evidence: client/ui/result_report_ui.py (L332-336); client/ui/helpers.py (L32-42)
Preconditions: Gọi `_load_audits` hoặc đóng cửa sổ khi tác vụ `run_async` đang chạy
Steps to reproduce:
  1. Trong `ReportAuditFrame._load_audits()`, `self.var_au_user.get()` và `self.var_au_act.get()` được gọi trong `lambda` của `run_async`.
  2. Đóng cửa sổ khi các thread `run_async` đang hoàn tất.
Expected result: Giá trị `StringVar` được đọc trên Tk main thread trước `run_async`; `helpers.py` bắt cả `(tk.TclError, RuntimeError)`.
Actual result: Exception `RuntimeError: main thread is not in main loop` xuất hiện ở thread nền khi mainloop dừng.
Evidence: task-95 & task-102 logs (`result_report_ui.py:333`, `helpers.py:33,40`).
Root cause (confirmed or suspected): Confirmed — đọc biến Tk trong worker thread và thiếu `RuntimeError` trong `except`.
Related protocol command: AUDIT_LIST, tất cả lệnh từ UI
Related DB table/record: N/A
Regression test needed: Kiểm tra không truy cập biến Tk ngoài main thread.
Suggested fix: Đọc `username` và `action` trước khi gọi `run_async`; đổi `except tk.TclError:` thành `except (tk.TclError, RuntimeError):` trong `helpers.py`.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-020
Title: Thiếu chức năng nghiệp vụ nâng cao: Tạm dừng/Tiếp tục ca thi (PAUSED), Mở ca override, Lưu nháp yêu cầu, Công bố/Đổi lịch thi
Priority: P2
Severity/Impact: Medium — thiếu các nhánh xử lý ngoại lệ thực tế trong tổ chức thi đại học
Affected role(s): GIAM_THI, GIANG_VIEN, KHAO_THI
Affected workflow: Bước 1, 7, 9, 10
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/schema.sql (L177, L320); server/services/exam_execution_service.py; server/services/exam_workflow_service.py; server/services/scheduling_security_service.py
Preconditions: Kiểm tra đối chiếu quy trình chuẩn Phần II & Phần V
Steps to reproduce:
  1. Tìm trạng thái `PAUSED`, lệnh `PAUSE_SESSION`/`RESUME_SESSION`, override mở ca ngoài khung giờ, công bố/đổi lịch thi, nút "Lưu nháp" khi tạo yêu cầu.
Expected result: Có luồng xử lý rõ ràng theo chính sách đại học.
Actual result: Không tồn tại trong code hiện tại (`NOT FOUND`).
Evidence: Đọc toàn bộ `common/protocol.py`, `server/schema.sql`, `server/services/*.py`.
Root cause (confirmed or suspected): Confirmed — chưa triển khai các tính năng mở rộng này.
Related protocol command: N/A (chưa có)
Related DB table/record: exam_sessions, exam_plans, exam_requests
Regression test needed: Test cho từng trạng thái/lệnh mới khi bổ sung.
Suggested fix: Bổ sung theo thứ tự ưu tiên nghiệp vụ nếu nằm trong phạm vi nghiệm thu đồ án.
Dependencies/blockers: Xác nhận phạm vi BA
Status: CONFIRMED
```

```text
BUG-ID: BUG-021
Title: Notification chưa bao phủ hết chuỗi quy trình (Khoa, Trưởng Khoa, Khảo thí, Giám thị, Sinh viên) và UI thiếu huy hiệu số chưa đọc
Priority: P2
Severity/Impact: Medium — các vai trò sau PĐT không nhận được thông báo trong hệ thống
Affected role(s): KHOA, TRUONG_KHOA, KHAO_THI, GIAM_THI, SINH_VIEN
Affected workflow: Toàn bộ quy trình Bước 2–11
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/services/exam_workflow_service.py (L189-201, L379-386, L408-420); client/ui/auth_ui.py (L75-87)
Preconditions: Chạy hết luồng từ PĐT duyệt đến công bố điểm
Steps to reproduce:
  1. PĐT duyệt -> Khoa tạo đề -> Trưởng Khoa duyệt/trả -> Bàn giao Khảo thí -> Xếp lịch -> Mở ca -> Công bố điểm.
  2. Kiểm tra bảng `notifications` cho các role tương ứng.
Expected result: Mỗi bước chuyển giao tạo thông báo cho đơn vị tiếp theo.
Actual result: `create_notification` chỉ được gọi ở `create_request`, `return_request`, `resubmit_request`.
Evidence: Tìm kiếm `create_notification` toàn repo.
Root cause (confirmed or suspected): Confirmed — mới gắn notification ở 3 hàm đầu quy trình yêu cầu.
Related protocol command: NOTIFICATION_LIST, NOTIFICATION_READ
Related DB table/record: notifications
Regression test needed: Test kiểm tra thông báo sinh ra tại các mốc duyệt đề, bàn giao, xếp lịch, công bố điểm.
Suggested fix: Bổ sung `create_notification` tại `approve`, `submit_papers_for_approval`, `approve_papers`, `return_papers`, `send_to_khaothi`, `accept_handover`, `publish_results`.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-022
Title: Bảng login_failures / login_lockouts trong SQLite bị bỏ trống; cơ chế khóa dò mật khẩu chỉ nằm trong RAM
Priority: P2
Severity/Impact: Medium — khởi động lại Server sẽ xóa sạch bộ đếm brute-force lockout
Affected role(s): All users
Affected workflow: Xác thực đăng nhập
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/schema.sql (L67-80); server/services/user_service.py (L63-66, L128-174)
Preconditions: Tài khoản bị khóa tạm 5 phút sau 5 lần sai mật khẩu
Steps to reproduce:
  1. Đăng nhập sai 5 lần -> bị khóa.
  2. Khởi động lại Server -> thử đăng nhập lại ngay.
Expected result: Trạng thái khóa vẫn có hiệu lực nếu lưu DB.
Actual result: Bộ đếm nằm trong dict RAM nên reset khi Server restart; hai bảng `login_failures`/`login_lockouts` không được ghi/đọc ở đâu.
Evidence: Kiểm tra toàn bộ `user_service.py`.
Root cause (confirmed or suspected): Confirmed — dùng in-memory deque/dict dù schema đã có bảng.
Related protocol command: LOGIN
Related DB table/record: login_failures, login_lockouts
Regression test needed: Test lockout vẫn giữ sau khi tạo `UserService` mới trên cùng DB.
Suggested fix: Đọc/ghi `login_failures` và `login_lockouts` trong `UserService` hoặc dọn bảng thừa nếu chủ đích in-memory.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-023
Title: Tài liệu nội bộ (README, DEMO_SCRIPT, demo_script_15m, ASSUMPTIONS, PROGRESS, REPOSITORY_AUDIT) lệch với thực tế code & test
Priority: P2
Severity/Impact: Medium — gây hiểu nhầm khi vận hành, demo và nghiệm thu
Affected role(s): Operators, Reviewers
Affected workflow: Tài liệu & vận hành
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: README.md (L50, L55); docs/ASSUMPTIONS.md (L9); docs/demo_script_15m.md (L17-18); docs/PROGRESS.md (L46); docs/REPOSITORY_AUDIT.md (L7, L34)
Preconditions: Đọc đối chiếu tài liệu và code hiện tại
Steps to reproduce:
  1. So sánh README L50 (`daotao01`: kế hoạch, phòng/ca thi) với `session_middleware.py`.
  2. So sánh `docs/ASSUMPTIONS.md` L9 (nêu 2 vai trò `DAO_TAO` và `KHOA`, bỏ sót `TRUONG_KHOA`, `KHAO_THI`, v.v.).
  3. So sánh `docs/PROGRESS.md` L46 (`24 passed`) và `docs/qa/00_EXECUTIVE_SUMMARY.md` (`33 passed, load_test avg 5.64ms`) với kết quả chạy thật hiện tại (`33 passed, 1 failed` — `load_test avg 141.41ms`).
Expected result: Tài liệu phản ánh chính xác phân quyền, tài khoản và kết quả test thực tế.
Actual result: Nhiều tài liệu đã lỗi thời hoặc mâu thuẫn nhau.
Evidence: Đối chiếu trực tiếp từng file và kết quả chạy `pytest -v`.
Root cause (confirmed or suspected): Confirmed — tài liệu không được cập nhật đồng bộ sau các đợt thay đổi code.
Related protocol command: N/A
Related DB table/record: N/A
Regression test needed: Review tài liệu trước release.
Suggested fix: Cập nhật đồng bộ toàn bộ `README.md` và `docs/` sau khi sửa xong các bug P0/P1.
Dependencies/blockers: Các task sửa code P0/P1
Status: CONFIRMED
```

---

## P3 — Low

```text
BUG-ID: BUG-024
Title: Nhãn giao diện đăng nhập thiếu tài khoản mẫu và thông báo đổi mật khẩu sai độ dài tối thiểu
Priority: P3
Severity/Impact: Low — gây bối rối nhỏ cho người dùng mới / demo
Affected role(s): All users
Affected workflow: Đăng nhập & Đổi mật khẩu
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: client/ui/auth_ui.py (L206, L394); server/services/user_service.py (L290)
Preconditions: Mở ClientMainApp
Steps to reproduce:
  1. Xem dòng gợi ý tài khoản ở màn hình đăng nhập: thiếu `khoa01` và `truongkhoa01`.
  2. Bấm "Đổi mật khẩu": popup hỏi `"Mật khẩu mới (>= 4 ký tự):"`, nhập 5 ký tự -> Server từ chối `"Mật khẩu mới phải có ít nhất 8 ký tự"`.
Expected result: Hiển thị đủ tài khoản mẫu và đúng yêu cầu `>= 8 ký tự`.
Actual result: Thiếu 2 role và lệch thông báo 4 vs 8 ký tự.
Evidence: `client/ui/auth_ui.py:206,394` vs `server/services/user_service.py:290`.
Root cause (confirmed or suspected): Confirmed — text UI chưa cập nhật theo rule mới.
Related protocol command: CHANGE_PASSWORD
Related DB table/record: users
Regression test needed: Kiểm tra text label/dialog.
Suggested fix: Cập nhật chuỗi hiển thị tại `auth_ui.py:206` và `auth_ui.py:394`.
Dependencies/blockers: None
Status: CONFIRMED
```

```text
BUG-ID: BUG-025
Title: Nút "Nhập SV từ CSV/XLSX" chỉ có trên AdminUsersFrame dù DAO_TAO có quyền, và thiếu nút sửa học phần (SUBJECT_UPDATE) trên UI
Priority: P3
Severity/Impact: Low — tính năng phụ chưa đủ trên UI
Affected role(s): DAO_TAO
Affected workflow: Quản trị danh sách SV & Học phần
Environment/commit: main @ f9eee42 + uncommitted edits
Source evidence: server/session_middleware.py (L50, L55); client/ui/admin_manager_ui.py (L288-302)
Preconditions: Đăng nhập `daotao01`
Steps to reproduce:
  1. Kiểm tra `TrainingOrganizationFrame` Tab 1 (chỉ có Thêm/Xóa học phần, không có Sửa học phần dù `SUBJECT_UPDATE` tồn tại ở Server) và không có nút nhập SV hàng loạt dù `STUDENT_IMPORT_FILE` cấp cho `DAO_TAO`.
Expected result: Có nút Sửa học phần (và Nhập SV nếu quy trình PĐT cần).
Actual result: Chưa có nút trên UI `TrainingOrganizationFrame`.
Evidence: `audit_ui.py` widget dump cho `daotao01` & `audit_rbac_and_races.py` (`SUBJECT_UPDATE` unused in `client/`).
Root cause (confirmed or suspected): Confirmed — chưa nối UI cho `SUBJECT_UPDATE`.
Related protocol command: SUBJECT_UPDATE, STUDENT_IMPORT_FILE
Related DB table/record: subjects, students
Regression test needed: UI test cho sửa học phần.
Suggested fix: Thêm nút `Sửa học phần` vào `TrainingOrganizationFrame`.
Dependencies/blockers: None
Status: CONFIRMED
```
