# Kịch bản Demo 15 Phút & Hướng dẫn Trình bày

## Chuẩn bị trước buổi bảo vệ
1. Chạy `python -m server.seed` để có dữ liệu sạch (tài khoản, 100+ câu hỏi, ca thi mẫu `Ca 1 - Phòng PM-301`).
2. Trên máy Server: chạy `python -m server.main_server`. Ghi nhớ địa chỉ IP hiển thị lớn trên **Server Dashboard** (VD: `192.168.1.20`, Port `5000`).
3. Trên 2–3 máy Client trong cùng LAN/hotspot: chạy `python -m client.main_client`.
4. Mở sẵn **Wireshark** trên máy Server, đặt bộ lọc `tcp.port == 5000`.

---

## Kịch bản Demo chi tiết (15 phút)

| Thời gian | Người thao tác | Bước thực hiện | Điểm nhấn chứng minh cho Giảng viên |
|---|---|---|---|
| **0:00 – 1:00** | Server | Chỉ vào banner trên **Server Dashboard** | Đạt **R3**: Server hiển thị rõ **IP máy**, **Socket/Port 5000**, **Giao thức TCP**, Bind `0.0.0.0:5000`. |
| **1:00 – 3:00** | 3 máy Client | Nhập IP Server + Port `5000`, kết nối và đăng nhập: `gv01`, `gt01`, `sv001` | Đạt **R1, R4**: 3 Client chạy độc lập trên các máy khác nhau; bảng **Client đang kết nối** hiện đủ 3 dòng kèm tài khoản/vai trò. |
| **3:00 – 5:00** | Giảng viên (`gv01`) | Vào tab Ngân hàng câu hỏi -> **Nhập từ file** `data/samples/cau_hoi_mau_15.xlsx` | Đạt **R5, R6**: Thanh tiến độ truyền khối 64 KB; Log Server hiện `FILE_BEGIN -> FILE CHUNK -> FILE_END -> TRẢ OK(imported=15)`. |
| **5:00 – 6:00** | Giảng viên (`gv01`) / Khảo thí | Cho xem tab Tạo đề (tỉ lệ 50/30/20) và Ca 1 đã có mã đề 101/102 gán cho `sv001..sv010` | Hệ thống trộn câu & đáp án theo Fisher–Yates, giữ ánh xạ chấm điểm. |
| **6:00 – 7:00** | Giám thị (`gt01`) | Chọn Ca 1 -> bấm **Bắt đầu ca thi** | Đạt **R8**: Server đặt `started_at` và `end_at` theo đồng hồ Server. |
| **7:00 – 10:00** | Sinh viên (`sv001`) | Bấm **Vào thi**, chọn đáp án câu 1..5, đánh dấu phân vân câu 2 | Đạt **R7, R6**: Log Server hiện ngay `<- NHẬN SAVE_ANSWER -> TRẢ OK` sau **mỗi lần click**; thanh chỉ báo hiện `✔ Đã lưu lúc hh:mm:ss`; bảng Giám thị cập nhật số câu đã làm tăng theo thời gian thực. |
| **10:00 – 11:00** | Sinh viên (`sv001`) | **Tắt đột ngột cửa sổ Client** -> mở lại -> đăng nhập `sv001` -> vào lại Ca 1 | Đạt **R7**: Phục hồi nguyên vẹn 5 đáp án đã chọn, dấu phân vân, và đồng hồ đếm ngược không bị reset. |
| **11:00 – 12:00** | Sinh viên (`sv001`) | Tắt Wi-Fi / rút mạng 10 giây, chọn tiếp câu 6–7 -> bật lại mạng | Giao diện báo `⚠ Mất kết nối — đang thử lại (còn 2 câu chưa lưu)` rồi tự nối lại và đồng bộ đủ lên Server. |
| **12:00 – 13:00** | Sinh viên (`sv001`) | Bấm **Nộp bài thi** -> xem điểm trả về | Đạt **R6, R8**: Server chấm điểm theo ánh xạ mã đề trong 1 transaction (nộp lại lần 2 vẫn idempotent). |
| **13:00 – 14:00** | Giám thị / Khảo thí | Bấm **Xuất biên bản (.csv)** hoặc **Tải bảng điểm .CSV** | Đạt **R5**: Minh họa truyền file chiều ngược lại **Server -> Client** qua TCP socket. |
| **14:00 – 15:00** | Server | Chuyển qua **Wireshark** (`tcp.port == 5000`) & chạy `python tests/check_no_web.py` | Đạt **2.2**: Chỉ có gói TCP chứa header `[4B len][0x01][JSON]`, không HTTP/TLS; script báo `PASS: không có thư viện/giao thức web`. |
