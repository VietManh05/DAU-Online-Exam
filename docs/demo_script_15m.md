# Kịch bản Demo 15 Phút & Hướng dẫn Trình bày

## Chuẩn bị trước buổi bảo vệ
1. Chạy `python tools/seed_demo_data.py --reset` để có dữ liệu demo đầy đủ (tài khoản, ngân hàng câu hỏi, các yêu cầu ở nhiều trạng thái và ca thi mẫu `Ca 1 - Phòng PM-301`); mật khẩu chung `Dau@12345`, không bắt đổi lần đầu. Lệnh này sao lưu rồi thay thế CSDL demo hiện có; không dùng trên dữ liệu thật. `python -m server.seed` tạo dữ liệu nền với mật khẩu `123456` và bắt đổi mật khẩu khi đăng nhập lần đầu.
2. Trên máy Server: chạy `python -m server.main_server`. Ghi nhớ địa chỉ IP hiển thị lớn trên **Server Dashboard** (VD: `192.168.1.20`, Port `5000`).
3. Trên 2–3 máy Client trong cùng LAN/hotspot: chạy `python -m client.main_client`.
4. Mở sẵn **Wireshark** trên máy Server, đặt bộ lọc `tcp.port == 5000`.

---

## Kịch bản Demo chi tiết (15 phút)

| Thời gian | Người thao tác | Bước thực hiện | Điểm nhấn chứng minh cho Giảng viên |
|---|---|---|---|
| **0:00 – 1:00** | Server | Chỉ vào banner trên **Server Dashboard** | Đạt **R3**: Server hiển thị rõ **IP máy**, **Socket/Port 5000**, **Giao thức TCP**, Bind `0.0.0.0:5000`. |
| **1:00 – 3:00** | 3 máy Client | Nhập IP Server + Port `5000`, kết nối và đăng nhập: `gv01`, `gt01`, `sv001` | Đạt **R1, R4**: 3 Client chạy độc lập trên các máy khác nhau; bảng **Client đang kết nối** hiện đủ 3 dòng kèm tài khoản/vai trò. |
| **3:00 – 5:00** | Giảng viên (`gv01`) | Mở ngân hàng câu hỏi và yêu cầu được giao; nếu demo nhập file, chọn file mẫu chưa nhập hoặc một file riêng dùng một lần | Xác nhận câu hỏi gắn với đúng học phần/yêu cầu và trạng thái import trên giao diện. Không kỳ vọng số lượng `imported=15` nếu file đã có trong seed. |
| **5:00 – 7:00** | Khoa (`khoa01`) / Trưởng Khoa (`truongkhoa01`) | Mở yêu cầu đang chờ duyệt đề; Khoa tạo/gửi phiên bản đề, Trưởng Khoa xem trước từng mã đề rồi duyệt hoặc trả lại | Minh họa luồng duyệt hiện hành và lịch sử phiên bản; không dùng chức năng tạo đề trực tiếp của vai trò Giảng viên/Khảo thí. |
| **7:00 – 8:00** | Khảo thí (`khaothi01`) | Mở ca thi mẫu `Ca 1 - Phòng PM-301`; xem lịch, danh sách thí sinh và mã đề `P01`/`P02` đã gán cho `sv001..sv010` | Ca mẫu được seed sẵn; không tạo lịch trùng cho các thí sinh đã đăng ký. |
| **8:00 – 9:00** | Giám thị (`gt01`) | Chọn ca được phân công và mở ca thi | Server ghi nhận thời điểm mở ca; xác nhận ca chỉ được mở trong khung cho phép. |
| **9:00 – 11:00** | Sinh viên (`sv001`) | Vào phòng chờ, bắt đầu sau khi giám thị mở ca, chọn đáp án và đánh dấu phân vân | Xác nhận ACK lưu đáp án trên Client và số câu đã làm cập nhật ở giao diện giám thị. |
| **11:00 – 12:00** | Sinh viên (`sv001`) | Đăng xuất/đóng Client, kết nối lại và tiếp tục bài thi | Kiểm tra đáp án và thời gian còn lại được khôi phục từ Server. Thực hiện trên ca demo dùng một lần. |
| **12:00 – 13:00** | Sinh viên (`sv001`) | Nộp bài | Điểm được chấm ở Server; kết quả chưa hiển thị cho sinh viên trước khi Khảo thí công bố. |
| **13:00 – 14:00** | Khảo thí (`khaothi01`) / Sinh viên (`sv001`) | Khảo thí công bố kết quả; sinh viên mở kết quả và gửi phúc khảo nếu cần | Xác nhận quyền xem theo trạng thái công bố và thông báo tới người nhận. |
| **14:00 – 15:00** | Server | Chạy `python tests/check_no_web.py`; nếu có capture, lọc Wireshark theo `tcp.port == 5000` | Script xác nhận đường Client/Server không dùng thư viện/giao thức web. Chỉ kết luận từ Wireshark cho gói tin thực sự đã capture. |
