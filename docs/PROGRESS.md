# TIẾN ĐỘ PHASE

## Phase 0 – Khung dự án
- Trạng thái: hoàn thành
- Đã có khung JSON 4-byte length/big-endian và truyền file chunk ở `common/protocol.py`.
- Đã thêm vai trò `KHOA`, `config.json`, `.gitignore` và giả định mặc định.
- Xác minh: `tests/test_protocol.py` 6 test xanh; `tests/check_no_web.py` PASS.
