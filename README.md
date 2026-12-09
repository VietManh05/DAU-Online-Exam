# Hệ thống Thi Trắc Nghiệm Trực Tuyến cho Sinh viên DAU (Client – Server TCP Thuần)

**Repository:** DAU-Online-Exam

Ứng dụng **Client – Server độc lập (standalone)** phục vụ đồ án Lập trình mạng, sử dụng **Python 3.10+**, **TCP Socket thuần (`socket`)**, **Tkinter**, và **SQLite (WAL)**. Client và Server trao đổi nghiệp vụ qua giao thức TCP hiện tại. Tích hợp AI là kết nối HTTPS outbound riêng từ Server tới provider; Client không gọi provider và không nhận API key.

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

### Bộ dữ liệu demo đầy đủ (khuyến nghị cho GUI)

```bash
python tools/seed_demo_data.py --reset
```

Lệnh này sao lưu CSDL cũ vào `data/backups/demo_reset_*`, tạo lại `data/exam.db`, đặt mật khẩu demo chung **`Dau@12345`** (không bắt đổi mật khẩu) và dựng sẵn:

- 3 yêu cầu thi: 1 yêu cầu đã chạy tới ca thi, 1 yêu cầu chờ Trưởng Khoa duyệt đề, 1 yêu cầu chờ Phòng Đào tạo duyệt.
- Bộ đề đã duyệt và bàn giao cho yêu cầu chính, kèm 2 mã đề `P01`/`P02`.
- 1 ca thi `PENDING` đã khóa cấu hình, giám thị `gt01`, 10 thí sinh `sv001..sv010` đã được gán mã đề.

Ca demo được xếp lịch theo UTC, bắt đầu sau 5 phút nên giám thị có thể mở ngay trong khung cho phép. Mật khẩu của mọi tài khoản seed sau khi chạy script là `Dau@12345`.

### Tài khoản demo của `server.seed` (mật khẩu chung: `123456`)

Tài khoản seed yêu cầu đổi mật khẩu ở lần đăng nhập đầu tiên; mật khẩu mới phải có ít nhất 8 ký tự. Sau khi seed dữ liệu sạch, hãy chọn và ghi lại mật khẩu demo mới cho từng tài khoản trước khi chạy các bước tiếp theo. Không dùng mật khẩu demo trong môi trường thật.

| Tài khoản | Vai trò | Ghi chú |
|---|---|---|
| `admin` | Quản trị (`ADMIN`) | Quản trị tài khoản, phân quyền, audit log |
| `daotao01` | Đào tạo (`DAO_TAO`) | Quản lý học phần/tài khoản và duyệt yêu cầu thi |
| `gv01` | Giảng viên (`GIANG_VIEN`) | Tạo yêu cầu thi, nhập ngân hàng câu hỏi và theo dõi yêu cầu |
| `khoa01` | Khoa (`KHOA`) | Tạo bộ đề từ yêu cầu đã duyệt, gửi Trưởng Khoa duyệt, bàn giao đề |
| `truongkhoa01` | Trưởng Khoa (`TRUONG_KHOA`) | Duyệt hoặc trả bộ đề của Khoa |
| `khaothi01` | Khảo thí (`KHAO_THI`) | Nhận bàn giao, lập lịch từ yêu cầu, xếp phòng/ca, thí sinh và giám thị |
| `gt01` | Giám thị (`GIAM_THI`) | Mở/đóng ca thi, giám sát thời gian thực, ghi sự cố |
| `sv001` .. `sv030` | Sinh viên (`SINH_VIEN`) | `sv001..sv010` đã được xếp sẵn vào Ca 1 demo |

### Quy trình tạo và tổ chức kỳ thi

1. Giảng viên tạo yêu cầu và nhập ngân hàng câu hỏi gắn với yêu cầu đó.
2. Phòng Đào tạo duyệt yêu cầu; Khoa tạo bộ đề; Trưởng Khoa duyệt hoặc trả bộ đề.
3. Khoa bàn giao bộ đề đã duyệt; Phòng Khảo thí xác nhận tiếp nhận rồi mới lập lịch.
4. Khảo thí tạo phòng/ca, thêm thí sinh, phân công giám thị và khóa cấu hình.
5. Sinh viên chỉ vào phòng chờ; Server chỉ cho bắt đầu làm bài sau khi giám thị mở ca.

Các lệnh tạo đề trực tiếp và lập lịch không gắn yêu cầu không còn được cấp quyền. Lịch thi được tạo từ danh sách yêu cầu đã bàn giao và tiếp nhận.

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

   Trước khi chạy GUI từ máy Client, có thể kiểm tra đường TCP từ máy thứ hai bằng:
   ```bash
   python -m tools.lan_smoke_client 192.168.1.20 --port 5000
   ```
   Thay địa chỉ ví dụ bằng IPv4 LAN thực tế của Server. `PASS` chỉ xác nhận TCP và `GET_SERVER_INFO`; nghiệm thu đầy đủ cần tiếp tục đăng nhập trên GUI, chạy một luồng nghiệp vụ, và xác nhận Client xuất hiện trong Server Dashboard. Nếu probe thất bại, kiểm tra hai máy cùng mạng, Windows Firewall inbound TCP 5000 và địa chỉ bind của Server.

---

## 5. Cấu hình AI phân loại độ khó (chỉ trên Server)

AI provider chạy ở Server, tách khỏi giao thức TCP giữa Client và Server. Trước khi khởi động Server, cấu hình các biến môi trường trong phiên chạy Server:

```powershell
$env:DAU_AI_PROVIDER = "google-gemini"
$env:DAU_AI_API_KEY = "<server-only-secret>"
$env:DAU_AI_MODEL = "gemini-flash-latest"
# Tùy chọn; mặc định gọi Gemini generateContent qua HTTPS.
# $env:DAU_AI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent"
$env:DAU_AI_RATE_LIMIT_PER_MINUTE = "30"
```

Gemini dùng `generateContent` với JSON response mode. Có thể chọn `openai-compatible` thay thế và cấu hình model/endpoint tương thích riêng. Không lưu API key trong `config.json`, mã nguồn hoặc gói cài đặt Client. Nếu thiếu provider hoặc credential, Server từ chối khởi chạy job AI và giữ nguyên dữ liệu phân loại hiện tại. Có thể phân loại thủ công bằng Giảng viên. Job được tạo bởi Khoa sau khi yêu cầu thi được Phòng Đào tạo duyệt; Giảng viên xác nhận đề xuất riêng trong màn hình ngân hàng câu hỏi.

## 6. Chạy kiểm thử giao thức và regression

```bash
python tests/check_no_web.py
python -m pytest -v
python -m tests.load_test
```

Không coi test TCP/localhost là xác nhận GUI click-through hoặc LAN nhiều máy; cần chạy thủ công trên ít nhất hai máy để nghiệm thu các phần đó.

Chi tiết kịch bản demo 15 phút, sơ đồ kiến trúc/tuần tự và hướng dẫn bắt gói Wireshark xem trong thư mục [docs/](docs/).
