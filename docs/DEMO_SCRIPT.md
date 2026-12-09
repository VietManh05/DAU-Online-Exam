# Kịch bản demo 10 phút

1. Seed một cơ sở dữ liệu demo sạch; mở Server và ghi nhận IP/port `5000`.
2. Mỗi tài khoản seed (`gv01`, `daotao01`, `khoa01`, `truongkhoa01`, `khaothi01`, `gt01`, `sv001`, `sv002`) bắt đầu với mật khẩu `123456`. Ở lần đăng nhập đầu tiên, đổi sang mật khẩu demo mới dài ít nhất 8 ký tự và ghi lại để dùng ở các bước sau.
3. Đăng nhập `gv01` bằng mật khẩu mới, tạo yêu cầu kỳ thi và nhập ngân hàng câu hỏi cho yêu cầu đó.
4. Đăng nhập `daotao01` bằng mật khẩu mới, duyệt yêu cầu sang Khoa.
5. Đăng nhập `khoa01` bằng mật khẩu mới, tạo bộ đề theo yêu cầu và gửi duyệt.
6. Đăng nhập `truongkhoa01` bằng mật khẩu mới, xem trước từng mã đề rồi duyệt hoặc trả bộ đề.
7. Đăng nhập lại `khoa01` bằng mật khẩu mới, bàn giao bộ đề đã được duyệt.
8. Đăng nhập `khaothi01` bằng mật khẩu mới, xác nhận nhận bàn giao, lập lịch từ yêu cầu đó, tạo phòng/ca, thêm sinh viên, phân công giám thị và khóa cấu hình.
9. Đăng nhập `gt01` bằng mật khẩu mới, mở ca thi.
10. Mở hai cửa sổ sinh viên `sv001` và `sv002`, đăng nhập bằng mật khẩu mới và vào phòng chờ; xác nhận chưa thể bắt đầu trước khi giám thị mở ca.
11. Giám thị mở ca; xác nhận Server cho phép sinh viên bắt đầu làm bài.
12. Chọn đáp án, đóng hoặc kill một Client, đăng nhập lại và kiểm tra đáp án/thời gian còn lại.
13. Nộp bài, đăng nhập Khảo thí và công bố/xem kết quả.

Chạy kịch bản trên một máy localhost chỉ là demo; nghiệm thu GUI/LAN cần thực hiện trên tối thiểu hai máy thật trong cùng mạng và lưu bằng chứng.
