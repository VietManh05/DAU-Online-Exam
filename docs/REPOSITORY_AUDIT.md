# Repository Audit

## 1. Baseline đã xác minh

- Repository có kiến trúc Python + TCP socket thuần + Tkinter + SQLite.
- Server sử dụng file framing JSON/khối file, socket đa luồng và SQLite WAL.
- Baseline test: `21 passed` bằng `python -m pytest -q`.
- Kiểm tra không dùng giao thức web: PASS.
- Database live: `PRAGMA integrity_check` trả `ok`; `foreign_key_check` không có lỗi.
- Nhánh `main` đồng bộ remote tại lúc audit.

## 2. Kiến trúc hiện tại

- `common/`: hằng số, framing giao thức, tiện ích chung.
- `server/socket_server.py`: accept socket, đọc frame, dispatch request.
- `server/router.py`: ánh xạ action sang service.
- `server/services/`: nghiệp vụ tài khoản, học phần, đề thi, xếp lịch, coi thi, chấm điểm, lưu trữ.
- `client/socket_client.py`: kết nối, heartbeat, reconnect, request/response.
- `client/local_queue.py`: hàng đợi lưu bài khi mất mạng.
- `client/ui/`: giao diện Tkinter theo vai trò.

## 3. Bảng trạng thái

| Module | Chức năng | Trạng thái | Vấn đề/bằng chứng |
|---|---|---|---|
| `exam_request` | Tạo/duyệt/chuyển đề | PARTIAL | Đã nối sang `exams/exam_codes`, nhưng thiếu Trưởng Khoa và trạng thái chi tiết |
| `question_bank` | Import và trùng câu | PARTIAL | Trùng được xử lý; chưa có versioning và gắn đúng ngân hàng theo nghiệp vụ |
| `exam_paper` | Sinh nhiều đề | PARTIAL | Đã có 4–6 đề nhưng chưa có quy trình phê duyệt Trưởng Khoa |
| `handover` | Bàn giao Khảo thí | PARTIAL | Có audit/handover; chưa có phiếu tiếp nhận và khóa phiên bản đầy đủ |
| `scheduling` | Kế hoạch/phòng/giám thị | PARTIAL | Có trùng lịch sinh viên, còn thiếu trùng phòng/giám thị hoàn chỉnh |
| `exam_execution` | Mở ca/làm bài | PARTIAL | Có mở ca/lưu bài; thiếu opened_at policy và waiting-room đầy đủ |
| `resume` | Auto-save/resume | DONE/PARTIAL | Có UPSERT/ACK/offline queue, cần test restart và device takeover |
| `grading` | Chấm/phúc khảo/công bố | DONE/PARTIAL | Có chấm và phúc khảo; cần kiểm thử quyền và state đầy đủ |
| `Tkinter UI` | Giao diện theo vai trò | NEEDS_UI_REFINEMENT | Đủ khung chức năng, cần loading/theme/empty-state/role clarity |
| `security` | RBAC/upload/session | PARTIAL | RBAC Server tồn tại; còn thiếu role Trưởng Khoa riêng, scope và một số validation |

## 4. Phát hiện P0 cần xử lý trước

1. Cần xác nhận role `TRUONG_KHOA` riêng thay thế hoàn toàn cờ phê duyệt legacy.
2. `join_exam` chưa có chính sách nhập muộn nhất quán dựa trên `started_at/opened_at`.
3. `open_session` cần bắt buộc giám thị phân công và kiểm tra khung giờ.
4. Luồng bàn giao chưa bắt buộc Trưởng Khoa duyệt.
5. Kế hoạch chưa truy ngược đủ về yêu cầu và trạng thái xếp lịch.
6. Cần thêm test xuyên suốt mới và role-specific negative test.

## 5. Rủi ro đang theo dõi

- Token chạy dạng rõ trên TCP LAN.
- Cấu trúc router dài và dùng nhiều `assert`.
- Chưa có kiểm thử GUI thực tế trên nhiều màn hình.
- Chưa xác minh restart Server bằng bài thi đang làm qua GUI.
- State chi tiết của yêu cầu/kế hoạch còn đang dùng tên trạng thái tương thích; chưa tạo migration kiểm tra toàn bộ trạng thái chuẩn đề xuất trong backlog.
- Cần kiểm thử GUI thực tế trên nhiều máy LAN; test hiện chủ yếu xác minh service/protocol và luồng load localhost.
