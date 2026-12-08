# Repository Audit

## 1. Baseline đã xác minh

- Repository có kiến trúc Python + TCP socket thuần + Tkinter + SQLite.
- Server sử dụng file framing JSON/khối file, socket đa luồng và SQLite WAL.
- Baseline test hiện tại: `24 passed` bằng `python -m pytest -q`.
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
| `exam_request` | Tạo/duyệt/trả lại/gửi lại | IMPLEMENTED/PARTIAL TEST | Có thông tin tổ chức, LIST_MY_REQUESTS, return/resubmit và notification |
| `question_bank` | Import/trùng/gắn yêu cầu | IMPLEMENTED/PARTIAL TEST | Trùng được loại bỏ; còn thiếu versioning ngân hàng đầy đủ |
| `exam_paper` | Sinh nhiều đề + Trưởng Khoa duyệt | IMPLEMENTED/PARTIAL TEST | Có 4–6 đề, approve/return paper và chặn bàn giao chưa duyệt |
| `handover` | Bàn giao và chuyển sang luồng thi | IMPLEMENTED/PARTIAL TEST | Chuyển papers sang exams/codes; còn thiếu receipt/phiếu tiếp nhận riêng |
| `scheduling` | Kế hoạch/phòng/giám thị | IMPLEMENTED/PARTIAL TEST | Có request_id, kiểm tra trùng phòng/giám thị và phân quyền Khảo thí |
| `exam_execution` | Mở ca/phòng chờ/làm bài | IMPLEMENTED/PARTIAL TEST | Có opened_at, proctor assignment, late entry và phòng chờ; cần GUI nhiều máy |
| `resume` | Auto-save/resume | IMPLEMENTED/PARTIAL TEST | Có UPSERT/ACK/offline queue/SYNC; cần restart/device takeover toàn diện |
| `grading` | Chấm/phúc khảo/công bố | IMPLEMENTED/PARTIAL TEST | Có chấm, phúc khảo, duyệt kết quả trước publish |
| `Tkinter UI` | Giao diện theo vai trò | IMPLEMENTED/PARTIAL UX TEST | Có role UI và menu ít nút; chưa có kiểm tra GUI thực tế qua LAN |
| `security` | RBAC/upload/session | IMPLEMENTED/PARTIAL TEST | RBAC, upload purpose, FULL, lockout IP/username; token/TLS LAN là giới hạn kiến trúc |

## 4. Phát hiện P0 cần xử lý trước

1. Giữ kiểm tra end-to-end GUI nhiều máy LAN để xác nhận phòng chờ/thông báo trên thực tế.
2. Hoàn thiện versioning ngân hàng/câu hỏi và phiếu tiếp nhận bàn giao riêng nếu nghiệm thu yêu cầu truy vết dạng thực thể.
3. Thêm negative test cho room/proctor conflict và publish-before-approval.
4. Kiểm chứng server restart/reconnect hai thiết bị bằng test service/socket riêng.

## 5. Rủi ro đang theo dõi

- Token chạy dạng rõ trên TCP LAN.
- Cấu trúc router dài và dùng nhiều `assert`.
- Chưa có kiểm thử GUI thực tế trên nhiều màn hình.
- Chưa xác minh restart Server bằng bài thi đang làm qua GUI.
- State chi tiết của yêu cầu/kế hoạch còn đang dùng tên trạng thái tương thích; chưa tạo migration kiểm tra toàn bộ trạng thái chuẩn đề xuất trong backlog.
- Cần kiểm thử GUI thực tế trên nhiều máy LAN; test hiện chủ yếu xác minh service/protocol và luồng load localhost.
