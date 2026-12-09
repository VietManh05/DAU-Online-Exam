# Backlog Vibecoding — Hoàn thiện DAU Online Exam

Backlog này tổng hợp luồng nghiệp vụ trong yêu cầu, cấu trúc project, code/test hiện có và audit tại `docs/qa/`, `docs/qa_v2/`, `QA_BACKLOG_BUGLIST.md`. Đây là task pack để giao lần lượt cho AI coding agent; không phải xác nhận mọi finding trong audit cũ vẫn còn xảy ra.

## Tóm tắt project

DAU Online Exam là ứng dụng desktop Client–Server dùng Python, Tkinter, TCP socket thuần và SQLite. Các phần chính gồm `common/` (protocol/constants), `server/` (TCP, RBAC, database, scheduler, services), `client/` (socket, autosave queue, UI), `tests/`, `docs/` và `tools/`.

### Luồng nghiệp vụ chuẩn

`GIẢNG VIÊN` đề nghị tổ chức thi + nộp ngân hàng câu hỏi → `PHÒNG ĐÀO TẠO` duyệt kế hoạch → `KHOA` xây dựng bộ đề → `TRƯỞNG KHOA` xem, duyệt và khóa phiên bản → `PHÒNG KHẢO THÍ` nhận đề, bố trí lịch/phòng/giám thị → `GIÁM THỊ` kiểm tra và mở/đóng ca → `SINH VIÊN` chờ mở ca, làm bài, nộp bài.

### Lỗi đã được nêu cụ thể cần đóng

| Mức độ | Finding | Task |
|---|---|---|
| P0 | Audit trỏ nhánh workspace sau đăng nhập ở `client/ui/auth_ui.py` khoảng dòng 285. Working tree hiện đã có route tới `FacultyWorkflowFrame`, `HeadApprovalFrame`, `ProctorDashboardFrame`; cần xác nhận GUI/runtime và mọi thao tác bên trong trước khi đóng finding. | VIBE-04 |
| P2 | Resubmit trong `server/services/exam_workflow_service.py` từng chuyển về `CHO_PDT_DUYET` mà không xóa `reject_reason`, làm hàng đợi hiển thị lý do cũ. | VIBE-02 |

Agent cần xác nhận lại vị trí/dòng code trên working tree trước khi sửa; tiêu chí xử lý hai finding này đã được đưa trực tiếp vào task tương ứng.

### Trạng thái cập nhật trong working tree

- Workspace `KHOA`, `TRUONG_KHOA`, `GIAM_THI`: route tới frame nghiệp vụ đã có trong code hiện tại; cần GUI E2E để xác nhận trải nghiệm hoàn chỉnh.
- Resubmit: đã cập nhật để xóa `reject_reason` cũ; chưa chạy test xác nhận.
- Notification: đã bổ sung cho lập lịch, phân công giám thị, xếp thí sinh, mở/đóng ca, ghi sự cố, yêu cầu/xử lý phúc khảo và publish/unpublish điểm; cần kiểm tra recipient và luồng qua GUI.
- Publish/reschedule/cancel lịch, pause/resume ca, open-window override và tạo request draft: đã đối chiếu README, demo, protocol, schema và UI; các luồng này không thuộc workflow hiện được mô tả. Quyết định phạm vi và timer được ghi ở `docs/ASSUMPTIONS.md`; không thêm command hoặc state chỉ để lấp audit gap.

### Ràng buộc cho mọi task

- Giữ Python + Tkinter + TCP + SQLite. Không chuyển sang web, HTTP(S), REST, WebSocket hoặc framework web.
- Kiểm tra quyền ở server/service; ẩn nút trên UI không thay thế RBAC.
- Trước khi sửa, đọc `git status` và diff file liên quan. Không revert, reset, format hàng loạt hoặc ghi đè thay đổi chưa commit.
- QA cũ là đầu mối tìm lỗi, không phải trạng thái hiện tại. Xác minh bằng code/test mới nhất, ghi `FIXED`, `OPEN`, `PARTIAL` hoặc `NOT REPRODUCED`, rồi mới quyết định sửa.
- Không giảm độ bền lưu bài, bỏ guard, nới assertion hoặc sửa test chỉ để làm kiểm tra xanh.

## Thứ tự task

| ID | Ưu tiên | Mục tiêu | QA cũ | Phụ thuộc |
|---|---|---|---|---|
| VIBE-00 | P0 | Xác minh hiện trạng và chốt backlog thật | BUG-001…025, TASK-001…013 | — |
| VIBE-01 | P0 | Migration, role/scope và hồ sơ người dùng | TASK-001, 002 | VIBE-00 |
| VIBE-02 | P0/P2 | Vòng đời đề, versioning, trạng thái, import câu hỏi | TASK-003, 006, 007; resubmit reason | VIBE-00, 01 |
| VIBE-03 | P0 | RBAC, lịch/phòng/giám thị/thí sinh, điểm, archive | TASK-004, 005, 008 | VIBE-00, 01 |
| VIBE-04 | P0 | Workspace cho đủ 7 vai trò và luồng UI nghiệp vụ | TASK-009; workspace KHOA/TRUONG_KHOA/GIAM_THI | VIBE-02, 03 |
| VIBE-05 | P1 | Nhiều mã đề và kế hoạch thi | TASK-010 | VIBE-02, 03 |
| VIBE-06 | P1 | Công bố/đổi/hủy lịch; pause/resume ca nếu thuộc yêu cầu | Gap vận hành lịch thi | VIBE-03, 04 |
| VIBE-07 | P1 | Notification, ổn định Tkinter async và GUI E2E | TASK-011, 013 | VIBE-04, 06 |
| VIBE-08 | P1 | Benchmark 100 client, giữ độ bền autosave | TASK-012 | VIBE-03 |
| VIBE-09 | P1 | Tài liệu, demo, release gate | QA release checklist | VIBE-01…08 |

---

## VIBE-00 — Xác minh hiện trạng và chốt backlog thật

**Prompt giao cho vibecoding agent**

> Làm baseline trước khi sửa chức năng. Đọc `git status`, diff hiện tại, README, các báo cáo `docs/qa/`, `docs/qa_v2/`, `QA_BACKLOG_BUGLIST.md` và đối chiếu từng TASK-001…013/BUG-001…025 với source/test hiện tại. Rà theo luồng common/protocol → server/router/middleware → service/database → client/UI → tests/docs/tools. Lập bảng gồm ID, trạng thái FIXED/OPEN/PARTIAL/NOT REPRODUCED, bằng chứng file/hàm/test, tác động, bước tái hiện và việc còn thiếu. Đọc code/test liên quan thay vì tin nguyên trạng audit cũ. Không sửa nghiệp vụ ở task này; chỉ cập nhật báo cáo trạng thái nếu có căn cứ. Working tree có thay đổi của người dùng: không revert, reset, format hàng loạt hoặc sửa ngoài phạm vi.

**Nghiệm thu**

- Có ma trận coverage cho module chính, 7 vai trò, workflow, database, protocol, UI, tests và docs.
- Finding cũ đã sửa không còn bị ghi OPEN; finding OPEN/PARTIAL có evidence, repro steps, file/hàm và tiêu chí đóng.
- Baseline test/command ghi kết quả thực tế; mục chưa chạy ghi `NOT RUN`.

---

## VIBE-01 — Migration database và dữ liệu tài khoản

**Prompt giao cho vibecoding agent**

> Chỉ xử lý migration và hồ sơ người dùng nếu VIBE-00 xác nhận còn lỗi. Kiểm tra nâng cấp DB cũ, role `TRUONG_KHOA`, faculty scope của Trưởng Khoa và field `lecturers.faculty`/`students.faculty` khi tạo/sửa tài khoản. Migration phải giữ dữ liệu, chạy lặp an toàn và không tự nâng quyền giảng viên thành Trưởng Khoa. Nếu code đã có, xác minh trên fixture/copy DB rồi đóng finding, không viết lại. Không chạy migration trực tiếp trên DB demo hoặc dữ liệu thật.

**Nghiệm thu**

- DB cũ lên schema hiện tại, giữ users/questions/exams/results; integrity check đạt, migration lặp không tạo dữ liệu trùng.
- Role và faculty scope hoạt động khi đăng nhập, lọc hàng đợi và duyệt đề.
- Bỏ field faculty khi cập nhật thì giữ faculty hiện tại; thay đổi role/scope xử lý đúng bảng phụ.
- Có test migration DB cũ và create/update user.

---

## VIBE-02 — Vòng đời đề, versioning và import ngân hàng

**Prompt giao cho vibecoding agent**

> Rà quy trình từ request đến handover: Giảng viên tạo/sửa/gửi lại request và ngân hàng; Đào tạo duyệt/trả; Khoa tạo đề; Trưởng Khoa duyệt/trả; Khảo thí nhận đề đã duyệt. Xác minh role, state transition, faculty scope, duration, số câu/số mã đề và liên kết request. Khi Trưởng Khoa trả đề, lần tạo lại phải sinh version mới và giữ bản cũ, lý do trả, người duyệt và lịch sử. Khi Giảng viên gửi lại yêu cầu đã được trả, xóa `reject_reason` cũ (hoặc lưu riêng vào lịch sử xử lý) để hàng đợi `CHO_PDT_DUYET` không trình bày nhầm lý do cũ như quyết định hiện tại. Rà `bank_parser.py` với mọi định dạng mẫu do `seed.py` tạo. File sai cấu trúc phải được báo rõ và không ghi dở vào DB. Giữ tương thích template đang dùng; chỉ sửa lỗi tái hiện.

**Nghiệm thu**

- Khoa không xem/từ chối request trước khi Đào tạo duyệt; không handover đề chưa được Trưởng Khoa duyệt.
- Thời lượng và thông số đề được giữ nguyên từ request qua đề/kế hoạch.
- Tạo lại sau khi bị trả giữ nguyên version cũ; list/preview/approve/handover dùng đúng version mới nhất.
- Resubmit chuyển đúng trạng thái chờ duyệt và không giữ lý do trả cũ như trạng thái hiện tại; lịch sử lý do vẫn truy vết được nếu policy yêu cầu.
- Tất cả file mẫu XLSX/CSV/DOCX parse đúng; file hỏng không làm thay đổi DB một phần.
- Có test state dương/âm, version history và các mẫu file.

---

## VIBE-03 — Phân quyền, lịch thi, kết quả và archive

**Prompt giao cho vibecoding agent**

> Kiểm tra quyền server-side và transaction cho `ROOM_ASSIGN`, `PROCTOR_ASSIGN`, `CANDIDATE_IMPORT`, mở/đóng ca, `INCIDENT_LOG`, `REVIEW_PROCESS`, publish điểm và `ARCHIVE_BUILD`. Đối chiếu `session_middleware.py`, `router.py`, service để không có action thiếu guard hoặc role/state mismatch. Xung đột phòng, giám thị, sinh viên và capacity phải được kiểm tra trong transaction bảo vệ thao tác ghi. Sinh viên không lấy đề trước khi giám thị mở ca và không xem điểm chưa publish; giảng viên không sửa phúc khảo ngoài policy. Archive chỉ tạo từ ca đóng. Làm rõ quyền Khảo thí đóng ca khẩn cấp so với Giám thị được phân công; không để middleware và service áp dụng policy khác nhau.

**Nghiệm thu**

- Request trái quyền/state trả mã lỗi phù hợp, không ghi dở dữ liệu và được audit theo policy.
- Test đồng thời chứng minh không vượt capacity và không xếp trùng giám thị/sinh viên/phòng.
- Incident, xử lý review và publish điểm đúng vai trò/phạm vi.
- Archive ca PENDING/OPEN bị chặn; ca CLOSED tạo archive có manifest/hash kiểm tra được.
- Seed/demo không lộ điểm trước quy trình duyệt/công bố.

---

## VIBE-04 — Hoàn thành UI end-to-end theo sơ đồ 7 vai trò

**Prompt giao cho vibecoding agent**

> Xác minh finding P0 workspace: code working tree hiện đã có nhánh tạo `FacultyWorkflowFrame`, `HeadApprovalFrame` và `ProctorDashboardFrame`; không tạo workspace trùng. Kiểm tra đăng nhập thật và thao tác của cả ba vai trò; sửa các route/action còn hỏng nếu tái hiện. Sau đó đi hết luồng Tkinter: (1) Giảng viên tạo request và nộp ngân hàng; (2) Đào tạo duyệt/trả; (3) Khoa tạo bộ đề và trình duyệt; (4) Trưởng Khoa xem preview rồi duyệt/trả và khóa version; (5) Khảo thí nhận đề, xếp lịch/phòng, nhập thí sinh, phân công giám thị, gán mã đề và khóa cấu hình; (6) Giám thị xem ca được giao, mở/giám sát/ghi sự cố/đóng ca; (7) Sinh viên chờ mở ca, làm bài, autosave/resume và nộp. Kiểm tra tab/button theo role, request lúc đăng nhập, lỗi `[1003]`, validation/loading/error state và refresh sau thao tác. Controls tổ chức ca/phòng thuộc Khảo thí. Giữ Tkinter và protocol hiện hữu.

**Nghiệm thu**

- `KHOA`, `TRUONG_KHOA` và `GIAM_THI` mở được workspace đúng role; không còn nhánh “Vai trò chưa hỗ trợ”.
- Khoa tạo/trình duyệt đề được; Trưởng Khoa mở preview đầy đủ trước khi duyệt/trả; Giám thị mở/đóng ca được phân công và ghi sự cố.
- Mỗi role đăng nhập không phát request trái quyền hoặc popup lỗi bất ngờ; chỉ thấy action được phép.
- Có UI/integration E2E tạo dữ liệu mới và đi qua đủ 7 vai trò, không sửa DB giữa các bước nghiệp vụ.
- Trưởng Khoa xem được preview trước khi quyết định; Khảo thí có đầy đủ thao tác tổ chức thi.
- Autosave được server xác nhận; reconnect/resume giữ câu trả lời ACK; điểm ẩn đến khi publish đúng policy.
- Đóng cửa sổ khi request nền chạy không gọi widget đã hủy hoặc tạo traceback Tcl/thread.
- Kiểm tra LAN nhiều máy/visual thủ công chưa làm thì ghi `NOT RUN`.

---

## VIBE-05 — Nhiều mã đề trên một kế hoạch

**Prompt giao cho vibecoding agent**

> Xác minh quan hệ `exam_requests` → `exam_papers` → `exam_request_papers` → `exams` → `exam_codes` → `exam_plans` → `exam_sessions`. Nếu một request có N mã đề buộc Khảo thí tạo N kế hoạch/ca riêng, đề xuất rồi triển khai model để mã đề cùng request/môn/thời lượng dùng chung workflow lập lịch, nhưng không gộp môn thi hoặc policy khác nhau. Cập nhật migration, service, protocol/UI và giữ liên kết handover. Nếu model hiện đã đáp ứng thì thêm evidence/test và đóng finding, không refactor chỉ vì backlog cũ.

**Nghiệm thu**

- Request nhiều mã đề lên lịch theo một workflow nhất quán; thí sinh nhận đúng mã đề.
- Nội dung, đáp án chấm, kết quả và báo cáo khớp mã đề đã cấp.
- Migration xử lý dữ liệu cũ; test bao phủ nhiều mã đề và request khác môn/thời lượng.

---

## VIBE-06 — Thao tác vận hành lịch thi và trạng thái ca

**Prompt giao cho vibecoding agent**

> Đối chiếu yêu cầu sản phẩm, tài liệu và code hiện tại để xác định có yêu cầu công bố lịch, đổi lịch, hủy lịch và tạm dừng/tiếp tục ca hay không. QA hiện chưa thấy luồng pause/resume; xác minh lại protocol, router, service, schema và UI. Nếu các thao tác nằm trong scope, thiết kế state machine và quyền trước khi code: ai được publish/reschedule/cancel/pause/resume, điều kiện trạng thái/thời gian, tác động đến bài đang làm và thông báo tới người dự thi/giám thị. Mọi thay đổi lịch/ca cần lưu lịch sử, lý do, actor và thời điểm; không sửa lịch đang thi theo cách làm sai deadline hoặc mất câu trả lời. Nếu tài liệu không xác định policy, ghi assumption và tiêu chí cần chốt thay vì tự suy diễn, nhưng hoàn tất phần đã được yêu cầu rõ.

**Nghiệm thu**

- Có kết luận bằng tài liệu về scope của publish/reschedule/cancel/pause/resume; nếu thuộc scope thì có UI, TCP action, RBAC/state validation, audit/history và negative tests.
- Đổi/hủy lịch không tạo xung đột phòng/giám thị/sinh viên và thông báo lịch mới/hủy đến đúng đối tượng.
- Pause/resume chỉ áp dụng trên trạng thái hợp lệ; timer/deadline/autosave/reconnect và bài đang làm có hành vi xác định, được test.
- Nếu tính năng không thuộc yêu cầu, ghi rõ evidence quyết định không triển khai và cập nhật assumption/backlog.

**Resolution for the current project:** The documented workflow includes plan creation, room/session allocation, registration, assigned-proctor open/close, and a fixed server deadline. It has no separate schedule publish/reschedule/cancel action, no pause state, and no out-of-window open override. These remain out of scope until the product requirements change; current regression coverage verifies the existing fixed-deadline and proctor-window behavior.

---

## VIBE-07 — Thông báo, Tkinter async và kiểm thử GUI end-to-end

**Prompt giao cho vibecoding agent**

> Xác minh trên phiên bản hiện tại mức độ phủ notification: tạo/gửi/trả request; duyệt request; tạo/trả/duyệt đề; handover/tiếp nhận; công bố/đổi/hủy lịch nếu có; phân công giám thị; mở/đóng/tạm dừng ca; thông báo kết quả. Mỗi handoff cần hành động của role khác phải thông báo đúng người/nhóm; notification không thay audit log. Đồng thời rà `run_async` và callback để Tk chỉ được truy cập từ main thread, kể cả khi window/tab bị hủy. Xây dựng kiểm thử GUI E2E qua socket/server thật với DB tạm, đi đủ 7 vai trò theo workflow; không cập nhật DB trực tiếp giữa các bước nghiệp vụ. Nếu tool automation hiện tại không thể xác minh tương tác GUI đầy đủ, ghi chính xác phần còn thiếu và tạo checklist thao tác thủ công.

**Nghiệm thu**

- Notification coverage matrix liệt kê event, recipient, payload tối thiểu, test và trạng thái; không gửi dữ liệu vượt scope.
- GUI E2E tạo dữ liệu mới, hoàn tất request → duyệt → tạo/duyệt đề → schedule → proctor → student exam → kết quả, qua UI/action handler và TCP.
- Có assert về workspace/role, trạng thái sau mỗi bước, preview trước duyệt, mở/đóng ca, incident, autosave và quyền xem điểm.
- Test đóng cửa sổ khi request nền chạy không tạo traceback Tcl/thread hoặc callback lên widget đã hủy.
- Các bước chưa tự động hóa ghi `NOT RUN` và có checklist manual, không tuyên bố E2E đầy đủ khi chỉ test service.

---

## VIBE-08 — Hiệu năng 100 client và độ bền autosave

**Prompt giao cho vibecoding agent**

> Đo baseline `tests/load_test.py`, tách latency client/TCP/transaction/SQLite và tìm bottleneck bằng metric trước khi sửa. Audit cũ nêu mục tiêu 100 client, 5.000 câu trả lời, 100 kết quả, `SAVE_ANSWER` trung bình dưới 100 ms; xác minh môi trường và cách đo hiện tại. Tối ưu query/index/transaction/lock theo bằng chứng. Không giảm assertion, bỏ persistence hoặc đổi SQLite durability setting mà không mô tả trade-off rõ trong `docs/ASSUMPTIONS.md`.

**Nghiệm thu**

- Đủ client/answer/result, không protocol error, mất ACK hoặc tạo kết quả trùng.
- Đạt SLA đã xác nhận; nếu chưa đạt, release gate giữ blocker và có số liệu/đề xuất SLA thay thế.
- Benchmark trước/sau cùng điều kiện; resume/restart, sequence idempotency và auto-submit vẫn đúng.

---

## VIBE-09 — Đồng bộ tài liệu và release gate

**Prompt giao cho vibecoding agent**

> Đồng bộ README, `docs/PROGRESS.md`, `docs/ASSUMPTIONS.md`, protocol/architecture, demo script, QA backlog và release checklist theo code đã xác minh. Cập nhật role/account demo, schema migration, lệnh setup/run/test và file mẫu. Tách evidence automated test, GUI một máy và LAN nhiều máy. Viết kịch bản demo theo đủ 7 vai trò, expected result từng bước. Không ghi READY khi còn blocker P0/P1 hoặc gate thiếu bằng chứng; xóa số liệu test cũ đã lỗi thời.

**Nghiệm thu**

- Hướng dẫn máy sạch, seed/reset an toàn, chạy server/client và xử lý TCP/Firewall đầy đủ.
- README/docs/source thống nhất role, account, workflow, test command và giới hạn kiến trúc.
- Release checklist có evidence gần nhất cho tests, migration, UI E2E, benchmark và LAN; phần chưa xác minh ghi `NOT RUN`.
- Không còn blocker P0/P1 mở trước khi đánh dấu sẵn sàng.

---

## Báo cáo kết thúc bắt buộc cho mỗi task

1. Finding xác nhận/đóng và bằng chứng.
2. File đã sửa, nội dung và lý do.
3. Test/command đã chạy cùng kết quả; mục chưa chạy và nguyên nhân.
4. Rủi ro migration/protocol/dữ liệu và cách rollback nếu có.
5. Tiêu chí nghiệm thu đạt/chưa đạt và việc còn lại.

Không đánh dấu task hoàn tất chỉ vì code đã sửa; cần đủ evidence nghiệm thu.
