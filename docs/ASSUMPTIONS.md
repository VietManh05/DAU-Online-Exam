# ASSUMPTIONS

- `SO_CAU=30`, `SO_DE=5`, thời lượng mặc định 45 phút.
- Cấu hình thi đọc từ `config.json`: `so_cau`, `so_de`, `duration_minutes`, `ratios`, `max_overlap`, `late_entry_minutes`.
- Cho phép vào muộn trong 10 phút đầu; mọi thí sinh kết thúc cùng `ends_at` của ca.
- Một tài khoản chỉ giữ một phiên; phiên mới ngắt phiên cũ.
- Điểm chỉ hiển thị khi `show_result=1`; cấu hình mặc định bật.
- Dữ liệu seed có một tài khoản cho mỗi role, 30 sinh viên và ngân hàng 1000 câu.
- Vai trò PĐT là `DAO_TAO`, vai trò Khoa là `KHOA`.
