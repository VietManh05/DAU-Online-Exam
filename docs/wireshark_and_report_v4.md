# Đối chiếu Báo cáo v4, Bằng chứng Wireshark & Bộ câu hỏi Bảo vệ

## 1. Bảng đối chiếu yêu cầu Giảng viên ↔ Hiện thực trong Mã nguồn

| Yêu cầu của Giảng viên | Hiện thực trong hệ thống | File / Module chứng minh |
|---|---|---|
| **R1.** Mô hình Client–Server standalone | Hai ứng dụng tách biệt (`server.main_server` và `client.main_client`) chạy trên nhiều máy LAN | `server/main_server.py`, `client/main_client.py` |
| **R2.** Giao tiếp TCP socket tự lập trình | Dùng `socket.socket(AF_INET, SOCK_STREAM)` thuần, khung `[4B độ dài BE][1B loại][nội dung]` | `common/protocol.py`, `server/socket_server.py`, `client/socket_client.py` |
| **R3.** Server thể hiện IP và cổng/socket | Server Dashboard hiển thị nổi bật IP LAN (`192.168.x.x`), cổng `5000`, tất cả IP máy, trạng thái Bind | `common/utils.py` (`get_local_ips`), `server/server_gui.py` |
| **R4.** Tiếp nhận nhiều Client đồng thời | Mỗi kết nối Client chạy 1 daemon thread `ClientHandler`, bảng "Client đang kết nối" cập nhật mỗi giây | `server/socket_server.py`, `server/server_gui.py` |
| **R5.** Gói tin dạng chuỗi & dạng file | Loại `0x01` = chuỗi JSON UTF-8; Loại `0x02` = khối file nhị phân 64 KB + kiểm tra SHA-256 (upload đề & download báo cáo) | `common/protocol.py`, `server/file_transfer.py` |
| **R6.** Server nhận -> xử lý -> trả kết quả | Luồng `recv_frame -> decode_msg -> session_middleware -> router -> service -> send_frame`, log thời gian thực | `server/router.py`, `server/socket_server.py` |
| **R7.** Thi trên máy, làm đến đâu lưu đến đấy | `SAVE_ANSWER` gửi ngay khi chọn; DB `UPSERT` theo `seq`; hàng đợi cục bộ `local_queue.py`; `SYNC_ANSWERS`; tự thu bài hết giờ | `client/local_queue.py`, `server/services/exam_execution_service.py`, `server/scheduler.py` |
| **R8.** Server là nguồn chuẩn thời gian & đáp án | `end_at` lưu theo đồng hồ Server; `GET_EXAM_PAPER` loại bỏ hoàn toàn `is_correct`; RBAC kiểm tra tại Server | `server/services/exam_execution_service.py`, `server/session_middleware.py` |
| **Cấm HTTP/HTTPS/API/Microservice** | Một tiến trình Server duy nhất, không dùng thư viện web nào; kiểm chứng tự động + Wireshark | `tests/check_no_web.py` |

---

## 2. Hướng dẫn bắt gói Wireshark chứng minh chỉ dùng TCP thuần

1. Mở Wireshark, chọn card mạng đang dùng để demo (Loopback `Adapter for loopback traffic capture` nếu test 1 máy, hoặc Wi-Fi/Ethernet nếu demo nhiều máy).
2. Nhập bộ lọc hiển thị:
   ```text
   tcp.port == 5000
   ```
3. Thực hiện đăng nhập + chọn đáp án trên Client.
4. Nhấp chuột phải vào một gói `[PSH, ACK]` chiều Client -> Server, chọn **Follow → TCP Stream**:
   - Sẽ thấy 4 byte độ dài + 1 byte `0x01` + chuỗi JSON `{"v":1,"req_id":"...","action":"SAVE_ANSWER",...}`.
   - **Không có** `GET /`, `POST /`, `HTTP/1.1`, `Host:`, `Content-Type:` hay bắt tay TLS.
   - Chiều `GET_EXAM_PAPER` trả về chỉ chứa nội dung câu hỏi và `option_id`, **tuyệt đối không có** `is_correct`.
5. Chụp ảnh màn hình luồng TCP Stream này đưa vào Chương Kiểm thử của báo cáo v4.

---

## 3. Câu hỏi phản biện dự kiến & Gợi ý trả lời

1. **Dòng nào tạo socket lắng nghe? Vì sao bind `0.0.0.0`?**
   - Trong `server/socket_server.py`: `socket.socket(socket.AF_INET, socket.SOCK_STREAM)`, `bind(("0.0.0.0", self.port))`, `listen(100)`.
   - Bind `0.0.0.0` giúp Server nhận kết nối từ mọi card mạng của máy (cả `127.0.0.1`, Wi-Fi LAN `192.168.x.x`, Ethernet).
2. **Nếu hai gói tin bị dính nhau hoặc cắt mảnh trên TCP stream thì sao?**
   - Dùng framing 4 byte độ dài uint32 big-endian + `recv_exact(sock, n)` trong `common/protocol.py` để đọc đủ chính xác số byte của từng khung.
3. **Nếu rớt mạng khi đang làm câu 25, bài làm có mất không?**
   - Câu 1..24 đã được Server `COMMIT` vào SQLite (chế độ `WAL`, `synchronous=FULL`). Câu 25 được lưu trong `PendingAnswerQueue` (`~/.dau_exam/pending_*.json`), thử gửi lại mỗi 3 giây và đồng bộ ngay khi tự kết nối lại.
4. **Làm sao chống gian lận đáp án hoặc chỉnh đồng hồ máy Client?**
   - `GET_EXAM_PAPER` không trả trường `is_correct` hay `correct_option_id`. Thời gian kết thúc `end_at` lưu cố định trên Server; Client đếm ngược bằng `time.monotonic()` từ `remaining_sec` và chỉnh lại theo mọi phản hồi Server.
5. **Nếu nhiều sinh viên nộp bài hoặc lưu câu trả lời cùng lúc có bị `database is locked`?**
   - Mỗi thread dùng 1 kết nối SQLite riêng (`threading.local`), bật `WAL` + `busy_timeout=5000` + transaction ngắn `BEGIN IMMEDIATE`. Đã kiểm chứng qua test 20 thread ghi đồng thời và load test 100 Client.
6. **Nếu giảng viên hỏi "JSON có phải là REST API không?"**
   - JSON chỉ là định dạng tuần tự hóa chuỗi ký tự nằm bên trong payload khung TCP tự định nghĩa (giống như truyền struct/text), không hề chạy trên giao thức HTTP, không có URL/Method/Status HTTP. Nếu cần, có thể thay hàm `encode_msg/decode_msg` sang văn bản phân tách dấu `|` mà không đổi logic nghiệp vụ.
