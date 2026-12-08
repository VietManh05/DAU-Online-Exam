# Hệ thống Thi Trắc Nghiệm Trực Tuyến cho Sinh viên DAU (Client – Server TCP Thuần)

**Repository:** DAU-Online-Exam

Ứng dụng **Client – Server độc lập (standalone)** phục vụ đồ án Lập trình mạng, sử dụng **Python 3.10+**, **TCP Socket thuần (`socket`)**, **Tkinter**, và **SQLite (WAL)**.  
**Cam kết:** Không sử dụng HTTP/HTTPS, REST API, GraphQL, gRPC, WebSocket hay bất kỳ thư viện/framework web nào.

---

## 1. Cấu trúc thư mục

```text
.
├─ common/              # Hằng số, tiện ích IP/SHA-256, đặc tả giao thức TCP Framing & JSON
├─ server/              # TCP Server đa luồng, Server Dashboard (Tkinter/--nogui), SQLite DAL, Scheduler & 7 Services
├─ client/              # Socket Client (tự kết nối lại, heartbeat), hàng đợi lưu bài cục bộ, 5 màn hình Tkinter
├─ data/                # CSDL exam.db, file mẫu import (samples/), uploads/, exports/, backups/, logs/, archives/
├─ tests/               # Kiểm thử giao thức, nghiệp vụ, bảo mật, tải 100 client và check_no_web.py
├─ docs/                # Sơ đồ kiến trúc/tuần tự, kịch bản demo 15 phút, hướng dẫn Wireshark & cập nhật báo cáo v4
└─ requirements.txt
```

---

## 2. Cài đặt môi trường trên máy sạch

Yêu cầu Python **3.10 trở lên** (đã có sẵn `tkinter`, `sqlite3`, `socket`).

```bash
pip install -r requirements.txt
```

Thư viện bên ngoài chỉ gồm `openpyxl`, `python-docx` (đọc/xuất file đề thi & bảng điểm) và `pytest` (chạy kiểm thử).

---

## 3. Khởi tạo dữ liệu mẫu (Seed)

```bash
python -m server.seed
```

Lệnh này tạo `data/exam.db` cùng bộ file mẫu tại `data/samples/` (15 câu hỏi `.xlsx`, `.csv`, `.docx` bảng/văn bản và danh sách sinh viên `.csv`).

### Tài khoản demo mặc định (mật khẩu chung: `123456`)

| Tài khoản | Vai trò | Ghi chú |
|---|---|---|
| `admin` | Quản trị (`ADMIN`) | Quản trị tài khoản, phân quyền, audit log |
| `daotao01` | Đào tạo (`DAO_TAO`) | Học phần, kế hoạch, phòng/ca thi, danh sách SV |
| `khoa01` | Khoa (`KHOA`) | Tạo đề, duyệt luồng Khoa, chuyển đề sang Khảo thí |
| `khaothi01` | Khảo thí (`KHAO_THI`) | Tiếp nhận bàn giao đề, sinh mã đề, công bố điểm, lưu trữ |F544-917A
| `gv01` | Giảng viên (`GIANG_VIEN`) | Cờ **Trưởng Bộ môn** (nhập câu hỏi, tạo đề & phê duyệt đề) |
| `gv02` | Giảng viên (`GIANG_VIEN`) | Nhập câu hỏi, tạo đề, gửi phản biện |
| `gt01` | Giám thị (`GIAM_THI`) | Mở/đóng ca thi, giám sát thời gian thực, ghi sự cố |
| `sv001` .. `sv030` | Sinh viên (`SINH_VIEN`) | `sv001..sv010` đã được xếp sẵn vào Ca 1 demo |

---

## 4. Chạy Server & Client

### Chạy trên cùng một máy hoặc nhiều máy trong mạng LAN

1. **Trên máy Server:**
   ```bash
   python -m server.main_server
   ```
   *(Hoặc chế độ không giao diện: `python -m server.main_server --nogui`)*  
   Server Dashboard sẽ hiển thị nổi bật **IP LAN của máy** (ví dụ `192.168.1.20`), **Socket/Port `5000`**, bảng **Client đang kết nối** và **Log gói tin thời gian thực**.

   > **Lưu ý Windows Firewall khi chạy qua LAN:** Mở cổng TCP `5000` Inbound hoặc cho phép `python.exe` trên Private/Public network:
   > ```powershell
   > New-NetFirewallRule -DisplayName "DAU Exam TCP 5000" -Direction Inbound -Protocol TCP -LocalPort 5000 -Action Allow
   > ```

2. **Trên các máy Client:**
   ```bash
   python -m client.main_client
   ```
   Nhập **IP Server** hiển thị trên Server Dashboard và cổng `5000`, bấm **Kiểm tra / Kết nối TCP**, sau đó đăng nhập.

---

## 5. Chạy kiểm thử & chứng minh không dùng giao thức web

```bash
python tests/check_no_web.py
python -m pytest -v
python -m tests.load_test
```

Chi tiết kịch bản demo 15 phút, sơ đồ kiến trúc/tuần tự và hướng dẫn bắt gói Wireshark xem trong thư mục [docs/](docs/).
