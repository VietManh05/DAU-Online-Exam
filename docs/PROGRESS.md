# Tiến độ hệ thống

**Cập nhật:** 2026-12-09
**Trạng thái phát hành:** `NOT READY` — automated regression and paced 100-client save gate pass; manual role-by-role GUI and physical two-machine LAN acceptance remain open.

## Trạng thái theo nhóm

- **Nền tảng:** Client/Server Python qua TCP, framing JSON, SQLite WAL, phiên đăng nhập và RBAC.
- **Ngân hàng câu hỏi:** import CSV/XLSX/DOCX, kiểm tra dữ liệu, phân loại độ khó và sinh đề theo tỷ lệ.
- **Duyệt yêu cầu và đề:** luồng Giảng viên → Phòng Đào tạo → Khoa → Trưởng Khoa; đề có version và lịch sử sinh.
- **Tổ chức thi:** Khảo thí lập lịch từ yêu cầu đã tiếp nhận, bố trí phòng/ca, thí sinh và giám thị; có kiểm tra trùng lịch/sức chứa và khóa cấu hình.
- **Làm bài:** phòng chờ, giám thị mở ca, lưu đáp án có ACK, khôi phục bài và tự nộp khi hết giờ.
- **Kết quả:** chấm ở Server, duyệt/công bố điểm, phúc khảo, báo cáo và lưu trữ ca đã đóng.
- **Tài khoản:** có migration role Trưởng Khoa, phạm vi Khoa, lockout theo tài khoản và nhập danh sách qua giao diện Phòng Đào tạo.

Các điểm trên mô tả implementation trong working tree, không thay thế kết quả nghiệm thu. Bảng đối chiếu finding hiện tại nằm ở [QA v2 reconciliation](qa_v2/11_CURRENT_WORKTREE_RECONCILIATION.md); các báo cáo `docs/qa_v2/00`–`10` giữ lại snapshot trước đó.

## Kiểm tra và bằng chứng

- `python tests/check_no_web.py`: PASS — đường Client/Server không dùng giao thức web; AI provider outbound vẫn nằm riêng ở Server.
- `python -m pytest -q`: **61 passed** trên working tree hiện tại (lần chạy gần nhất 58.42s), gồm workflow TCP, migration, classification, lifecycle GUI và test tải tích hợp.
- `python -m tests.load_test` các lần chạy gần nhất: **100 clients, 5,000 SAVE_ANSWER, 100 results mỗi lần; average 5.70–6.64 ms, p95 11.26–14.86 ms, 23.78–24.08 s** (khoảng 208–210 lần lưu/giây). Ngưỡng average `< 100 ms` đạt ổn định trên máy rảnh. Bài tải dùng nhịp trả lời tuần tự 360–480 ms để giữ request rate ổn định; durability vẫn `synchronous=FULL`, không gom ACK. Lỗi nội bộ gián đoạn gặp trước đó không tái hiện trong 11 lần chạy độc lập và không bắt được traceback; cần theo dõi nếu máy chủ chịu tải CPU nặng đồng thời.
- Hồi quy release-blocker: nội dung đề đã duyệt/bàn giao đọc từ snapshot bất biến (schema v16) và không đổi khi câu hỏi/phương án sống bị sửa, kể cả dữ liệu đề cũ được backfill khi nâng cấp từ v15; giảng viên chỉ thao tác học phần hiện được phân công (kể cả `QUESTION_IMPORT`); tài khoản gắn cờ `must_change_password` bị chặn nghiệp vụ tới khi đổi mật khẩu, bao gồm tài khoản legacy còn dùng mật khẩu mặc định; cả hai AI provider từ chối endpoint không phải HTTPS. Các case nằm trong `tests/test_exam_workflow.py`, `tests/test_exam_flow.py` và `tests/test_release_blockers.py`.
- GUI smoke luồng AI (FakeProvider, không phải AI thật): Khoa tạo/chạy job, Giảng viên mở cửa sổ duyệt và xác nhận gợi ý; DB ghi nhận `AI_CONFIRMED`. Đây là kiểm thử tự động, không thay thế click-through thủ công.
- Dữ liệu demo: `python tools/seed_demo_data.py --reset` tạo 39 tài khoản (mật khẩu chung `Dau@12345`, không bắt đổi), 1.060 câu hỏi, 3 yêu cầu thi (1 đã tới ca thi, 1 chờ Trưởng Khoa duyệt đề, 1 chờ Phòng Đào tạo duyệt), 4 bộ đề, 1 ca thi `PENDING` đã khóa cấu hình với 10 thí sinh và 2 mã đề. Đăng nhập API cho 7 vai trò trả `must_change_password=False` và danh sách dữ liệu tương ứng; đây là kiểm tra dữ liệu, chưa phải nghiệm thu GUI.
- Test Tk lifecycle và E2E TCP tự động đã chạy trong suite. Localhost GUI login smoke có audit evidence cho 6 tài khoản, nhưng chưa hoàn tất đổi mật khẩu/workflow, chưa chụp ảnh UI, và chưa chạy trên hai máy LAN.

## Mục còn mở

- Hoàn tất click-through GUI đủ tám vai trò và xác nhận recipient thông báo trên UI theo [checklist nghiệm thu thủ công](qa_v2/13_MANUAL_ACCEPTANCE.md).
- Nghiệm thu LAN vật lý trên hai máy theo checklist đó.
- Pause/resume, mở ca ngoài khung giờ, lưu nháp yêu cầu, và publish/reschedule/cancel lịch được ghi nhận ngoài scope của workflow hiện tại trong [assumptions](ASSUMPTIONS.md); cần đặc tả sản phẩm nếu scope thay đổi.
- Huy hiệu số chưa đọc đã có trong header; xác nhận recipient cho toàn bộ workflow qua GUI vẫn chưa chạy.

Không đánh dấu sẵn sàng phát hành cho tới khi các gate trên có bằng chứng mới và không còn blocker.
