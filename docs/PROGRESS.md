# TIẾN ĐỘ PHASE

## Phase 0 – Khung dự án
- Trạng thái: hoàn thành
- Đã có khung JSON 4-byte length/big-endian và truyền file chunk ở `common/protocol.py`.
- Đã thêm vai trò `KHOA`, đọc `config.json`, `.gitignore` và giả định mặc định.
- Xác minh: `tests/test_protocol.py` 6 test xanh; `tests/check_no_web.py` PASS.

## Phase 1 – Server nền tảng
- Trạng thái: hoàn thành
- WAL, SQLite, login, RBAC, phiên một tài khoản một phiên và vai trò `KHOA` đã được xác minh.

## Phase 2 – Ngân hàng
- Trạng thái: hoàn thành
- Parser `.xlsx/.csv/.docx`, validate dòng, thống kê mức độ và generator 1000 câu đã được tạo.

## Phase 3 – Luồng duyệt
- Trạng thái: hoàn thành
- Yêu cầu kỳ thi có state `NHAP -> CHO_PDT_DUYET -> DA_DUYET -> DA_TAO_DE` và nhánh `BI_TU_CHOI`.

## Phase 4 – Tạo đề
- Trạng thái: hoàn thành
- Tỉ lệ làm tròn 30/50 câu, sinh 4–6 đề, seed và xáo thứ tự đã có test.

## Phase 5 – Xếp lịch
- Trạng thái: hoàn thành
- Kế hoạch, phòng/ca, giám thị, gán sinh viên và chống trùng lịch đã dùng service hiện có.

## Phase 6 – Thi và tự lưu
- Trạng thái: hoàn thành
- Phòng chờ, mở ca, gán mã đề cố định, lưu/ACK, heartbeat, khôi phục bài và hết giờ tự nộp đã được xác minh.

## Phase 7 – Giám sát và kết quả
- Trạng thái: hoàn thành
- Giám sát phòng, đóng ca, chấm và xuất báo cáo có trong hệ thống.

## Phase 8 – Kiểm thử và tài liệu
- Trạng thái: hoàn thành
- Lệnh seed:
  `python -m server.seed`
- Mô phỏng 30 Client:
  `python -m tools.simulate_students` -> `{'clients': 30, 'errors': 0}`
- Kiểm tra giao thức web:
  `python tests/check_no_web.py` -> PASS
- Kiểm thử:
  `python -m pytest -q` -> `22 passed`
