# Kịch bản demo 10 phút

Kịch bản bên dưới chạy quy trình từ đầu tới cuối trên dữ liệu nền `server.seed`:

- `python -m server.seed`: tạo dữ liệu nền; tài khoản dùng mật khẩu `123456` và bắt buộc đổi ở lần đăng nhập đầu sang mật khẩu dài ít nhất 8 ký tự.

Để khám phá dữ liệu và ca thi đã dựng sẵn, có thể dùng `python tools/seed_demo_data.py --reset`; bộ này có mật khẩu chung `Dau@12345` và không bắt đổi mật khẩu. Đây là kịch bản khác vì đã có yêu cầu/đề/ca thi, không dùng các bước tạo mới bên dưới cho chính các bản ghi có sẵn. Lệnh `--reset` sao lưu rồi thay thế cơ sở dữ liệu hiện tại; không chạy trên dữ liệu thật.

1. Chạy `python -m server.seed`; mở Server và ghi nhận IP/port `5000`.
2. Đăng nhập các tài khoản demo (`gv01`, `daotao01`, `khoa01`, `truongkhoa01`, `khaothi01`, `gt01`, `sv001`, `sv002`) bằng `123456`; ở lần đăng nhập đầu, đặt mật khẩu mới và ghi lại để dùng ở các bước sau.
3. Đăng nhập `gv01` bằng mật khẩu đã đặt, tạo yêu cầu kỳ thi và nhập ngân hàng câu hỏi cho yêu cầu đó.
4. Đăng nhập `daotao01` bằng mật khẩu đã đặt, duyệt yêu cầu sang Khoa.
5. Đăng nhập `khoa01` bằng mật khẩu đã đặt, tạo bộ đề theo yêu cầu và gửi duyệt.
6. Đăng nhập `truongkhoa01` bằng mật khẩu đã đặt, xem trước từng mã đề rồi duyệt hoặc trả bộ đề.
7. Đăng nhập lại `khoa01` bằng mật khẩu đã đặt, bàn giao bộ đề đã được duyệt.
8. Đăng nhập `khaothi01` bằng mật khẩu đã đặt, xác nhận nhận bàn giao, lập lịch từ yêu cầu đó, tạo phòng/ca, thêm sinh viên, phân công giám thị và khóa cấu hình.
9. Đăng nhập `gt01` bằng mật khẩu đã đặt, mở ca thi.
10. Mở hai cửa sổ sinh viên `sv001` và `sv002`, đăng nhập bằng mật khẩu đã đặt và vào phòng chờ; xác nhận chưa thể bắt đầu trước khi giám thị mở ca.
11. Giám thị mở ca; xác nhận Server cho phép sinh viên bắt đầu làm bài.
12. Chọn đáp án, đóng hoặc kill một Client, đăng nhập lại và kiểm tra đáp án/thời gian còn lại.
13. Nộp bài, đăng nhập Khảo thí và công bố/xem kết quả.

Chạy kịch bản trên một máy localhost chỉ là demo; nghiệm thu GUI/LAN cần thực hiện trên tối thiểu hai máy thật trong cùng mạng và lưu bằng chứng.
