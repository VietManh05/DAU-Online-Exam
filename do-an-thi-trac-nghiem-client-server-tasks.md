# ĐỒ ÁN LẬP TRÌNH MẠNG — HỆ THỐNG THI TRẮC NGHIỆM TRỰC TUYẾN CHO SINH VIÊN DAU (CLIENT – SERVER)

> **Prompt + kế hoạch task chi tiết** để hiệu chỉnh đồ án theo yêu cầu mới của giảng viên và báo cáo lại.
> Dựa trên báo cáo `Bao_Cao_Do_An_Lap_Trinh_Mang_Thi_Trac_Nghiem_v3.docx` (Python · Tkinter · SQLite · TCP Socket · JSON + Framing · cổng 5000 · đa luồng · 8 phân hệ SUB-01…SUB-08 · 37 mô-đun MOD-01-01…MOD-08-06).

---

## 0. Cách dùng file này

1. Đọc **mục 1–3** để nắm yêu cầu bắt buộc và những chỗ báo cáo v3 cần sửa.
2. Làm tuần tự **mục 8 (Phase 0 → 14)**. Mỗi task có *Việc · Đầu ra · Nghiệm thu*. Đánh dấu `[x]` khi xong.
3. Muốn nhờ AI viết code: dán **Phụ lục B** (prompt tổng) hoặc **Phụ lục A** (prompt từng phase) vào Claude.
4. Ký hiệu: 🔴 bắt buộc · 🟡 nên có · 🟢 nâng cao.

### Bảng theo dõi tiến độ

| Phase | Nội dung | Task | Xong |
|---|---|---|---|
| 0 | Phân tích & chốt phạm vi | 5 | ☐ |
| 1 | Khung dự án & môi trường | 5 | ☐ |
| 2 | Giao thức TCP + Framing (chuỗi & file) | 9 | ☐ |
| 3 | Server socket đa luồng + màn hình hiển thị IP/Port | 10 | ☐ |
| 4 | CSDL SQLite & DAL | 7 | ☐ |
| 5 | Xác thực, session, phân quyền RBAC | 7 | ☐ |
| 6 | Client socket, tự kết nối lại | 6 | ☐ |
| 7 | Quản trị người dùng & học phần (SUB-01, 02) | 6 | ☐ |
| 8 | Ngân hàng câu hỏi & đề thi, nhập file qua socket (SUB-03) | 10 | ☐ |
| 9 | Kế hoạch, mã đề, phòng thi, bàn giao đề (SUB-04, 05) | 8 | ☐ |
| 10 | **Coi thi & làm bài — làm đến đâu lưu đến đấy (SUB-06)** | 13 | ☐ |
| 11 | Chấm điểm, kết quả, phúc khảo (SUB-07) | 7 | ☐ |
| 12 | Hồ sơ, báo cáo, nhật ký, tải file về Client (SUB-08) | 6 | ☐ |
| 13 | Kiểm thử mạng, tải, sự cố, bảo mật | 9 | ☐ |
| 14 | Chuẩn bị báo cáo & demo | 7 | ☐ |

---

## 1. Bối cảnh & mục tiêu

Giảng viên yêu cầu các nhóm **hiệu chỉnh và trình bày lại** đồ án "Xây dựng hệ thống thi trắc nghiệm trực tuyến cho sinh viên DAU" theo đúng nguyên lý ứng dụng **Client – Server (standalone)**:

- Sinh viên **thi trên máy**, **làm đến đâu lưu đến đấy** lên Server.
- **Server phải thể hiện được địa chỉ IP và socket (cổng) đang phục vụ.**
- Server **tiếp nhận kết nối từ Client**, nhận **gói tin (chuỗi hoặc file)**, **xử lý** và **trả kết quả về cho Client**.
- **Tuyệt đối không dùng giao thức web (HTTP, HTTPS), API, microservice.**

---

## 2. Ràng buộc bắt buộc (vi phạm = mất điểm)

### 2.1 PHẢI có

| # | Yêu cầu | Cách thể hiện được khi báo cáo |
|---|---|---|
| R1 | Kiến trúc Client–Server chạy độc lập (standalone), hai chương trình riêng | Chạy `server` ở 1 máy, `client` ở máy khác |
| R2 | Giao tiếp bằng **TCP socket tự lập trình** (`socket` của Python) | Mở code `socket_server.py`, `socket_client.py` |
| R3 | Server **hiển thị IP + cổng** đang lắng nghe (giao diện hoặc console) | Màn hình Server luôn hiện `IP:5000` |
| R4 | Server **tiếp nhận nhiều Client** đồng thời, hiển thị danh sách kết nối | Bảng "Client đang kết nối" (IP:port, user, giờ kết nối) |
| R5 | Gói tin dạng **chuỗi** (JSON text) **và dạng file** (nhập ngân hàng câu hỏi lên; tải báo cáo về) | Demo gửi file `.xlsx/.docx` từ Client lên Server |
| R6 | Server **xử lý rồi trả kết quả** cho Client | Log Server hiện "nhận → xử lý → trả" |
| R7 | **Làm đến đâu lưu đến đấy**: mỗi lần chọn đáp án được gửi và lưu vào DB Server | Tắt Client giữa chừng, đăng nhập lại vẫn còn bài làm |
| R8 | Server là nguồn chuẩn về **thời gian** và **đáp án đúng** | Đổi giờ máy Client không ảnh hưởng; gói tin không chứa đáp án đúng |

### 2.2 TUYỆT ĐỐI KHÔNG

- ❌ `http.server`, `http.client`, `urllib`, `urllib3`, `requests`, `httpx`, `aiohttp`
- ❌ `flask`, `django`, `fastapi`, `bottle`, `tornado`, `socketio`, `websockets` (WebSocket khởi đầu bằng HTTP)
- ❌ REST API, GraphQL, gRPC, XML-RPC, JSON-RPC over HTTP, webhook
- ❌ Microservice, nhiều service tách rời gọi nhau, API gateway, Docker compose nhiều service, message broker
- ❌ Giao diện web/trình duyệt cho Client (Client dùng **Tkinter**)
- ❌ Cơ sở dữ liệu truy cập từ xa (Client **không** được mở trực tiếp SQLite/MySQL của Server; mọi dữ liệu đi qua socket của Server)

> **Lưu ý về JSON:** JSON ở đây chỉ là *cách mã hóa chuỗi* trong gói tin TCP do nhóm tự quy định, **không phải API web**. Phụ lục D nêu phương án dự phòng nếu giảng viên muốn định dạng văn bản thuần.

---

## 3. Phân tích chênh lệch: báo cáo v3 ↔ yêu cầu mới

| Yêu cầu mới | Báo cáo v3 đã có | Cần hiệu chỉnh / bổ sung |
|---|---|---|
| Thi trên máy, làm đến đâu lưu đến đấy | Có `SAVE_ANSWER` lưu `submissions`, `submission_answers`; tải lại trạng thái khi đăng nhập lại | Bổ sung **ack + số thứ tự (seq) + hàng đợi gửi lại + tự kết nối lại + chỉ báo "Đã lưu hh:mm:ss"**; Server tự thu bài khi hết giờ dù Client mất kết nối |
| Chuẩn Client–Server standalone | Có TCP socket `0.0.0.0:5000`, đa luồng | Giữ nguyên; vẽ sơ đồ triển khai, nêu rõ không dùng giao thức web |
| Server thể hiện IP & socket | Chỉ ghi `0.0.0.0:5000` trong tài liệu | **Thêm Server Dashboard** hiện IP thật của máy (192.168.x.x), cổng, trạng thái, số Client, log gói tin |
| Nhận gói tin chuỗi hoặc file | Chỉ có gói JSON (chuỗi) | **Thêm truyền file** (nhập ngân hàng câu hỏi, xuất báo cáo/điểm) chia khối + kiểm tra SHA-256 |
| Xử lý và trả kết quả | Có luồng 5 bước | Chuẩn hóa mọi lệnh đều có phản hồi `status/code/message/data` |
| Không HTTP/API/microservice | Dùng TCP thuần (đúng hướng) | Thêm **cam kết + công cụ kiểm tra** (quét import, bắt gói Wireshark) |
| Trình bày lại | — | Slide + kịch bản demo + bảng đối chiếu yêu cầu (mục 10) |

---

## 4. Kiến trúc tổng thể

```
┌────────────── MÁY SINH VIÊN / GIÁM THỊ / GIẢNG VIÊN ──────────────┐
│  Client (Tkinter)                                                  │
│  auth_ui · admin_manager_ui · question_exam_ui                     │
│  exam_room_ui · result_report_ui                                   │
│        │                                                           │
│  socket_client + protocol_framing + local_queue (hàng đợi lưu bài) │
└────────┬───────────────────────────────────────────────────────────┘
         │  TCP thô (không HTTP) — khung: [độ dài][loại][nội dung]
         ▼
┌────────────────────────── MÁY SERVER ──────────────────────────────┐
│  Server Dashboard (Tkinter): IP · Port · Client · Log gói tin      │
│  socket_server (bind 0.0.0.0:5000) — 1 thread / client             │
│  protocol_framing → session_middleware (token + RBAC) → router     │
│  ┌ user_service │ subject_exam_service │ scheduling_security_service ┐
│  └ exam_execution_service │ grading_archive_service │ file_transfer ┘
│  scheduler (thu bài tự động) · db_manager (DAL) → SQLite (WAL)     │
└────────────────────────────────────────────────────────────────────┘
```

**Nguyên tắc:** một tiến trình Server duy nhất (monolith), một cổng, một giao thức tự định nghĩa.

### 4.1 Cấu trúc thư mục

```
dau_online_exam/
├─ common/
│  ├─ protocol.py          # đóng/mở khung, mã lệnh, mã lỗi
│  ├─ constants.py         # PORT=5000, MAX_FRAME, CHUNK_SIZE, ...
│  └─ utils.py             # get_local_ips(), hash, thời gian
├─ server/
│  ├─ main_server.py       # điểm khởi chạy
│  ├─ server_gui.py        # dashboard IP/Port/Client/Log
│  ├─ socket_server.py     # accept + thread từng client
│  ├─ session_middleware.py
│  ├─ router.py            # action -> handler
│  ├─ file_transfer.py     # nhận/gửi file theo khối
│  ├─ scheduler.py         # thread thu bài hết giờ, backup
│  ├─ db_manager.py        # DAL SQLite
│  ├─ schema.sql
│  └─ services/ user_service.py · subject_exam_service.py ·
│               scheduling_security_service.py · exam_execution_service.py ·
│               grading_archive_service.py
├─ client/
│  ├─ main_client.py
│  ├─ socket_client.py     # kết nối, gửi/nhận, tự kết nối lại
│  ├─ local_queue.py       # hàng đợi câu trả lời chưa được xác nhận
│  └─ ui/ auth_ui.py · admin_manager_ui.py · question_exam_ui.py ·
│         exam_room_ui.py · result_report_ui.py
├─ data/ exam.db · uploads/ · exports/ · backups/ · logs/
├─ tests/
└─ docs/ (sơ đồ, slide, kịch bản demo)
```

---

## 5. Đặc tả giao thức (TCP tự định nghĩa)

### 5.1 Khung gói tin (framing)

```
+----------------+------------+--------------------+
| 4 byte độ dài  | 1 byte loại| nội dung           |
| (uint32, BE)   |            | (độ dài-1 byte)    |
+----------------+------------+--------------------+
Loại 0x01 = JSON (chuỗi UTF-8)
Loại 0x02 = khối file (nhị phân)
```

```python
import struct, socket

MAX_FRAME = 1 * 1024 * 1024     # chặn gói quá lớn

def recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        part = sock.recv(n - len(buf))
        if not part:
            raise ConnectionError("Đối tác đã đóng kết nối")
        buf += part
    return bytes(buf)

def send_frame(sock, ftype: int, payload: bytes) -> None:
    if len(payload) + 1 > MAX_FRAME:
        raise ValueError("Gói tin quá lớn")
    sock.sendall(struct.pack(">IB", len(payload) + 1, ftype) + payload)

def recv_frame(sock):
    (length,) = struct.unpack(">I", recv_exact(sock, 4))
    if length < 1 or length > MAX_FRAME:
        raise ValueError("Độ dài gói tin không hợp lệ")
    data = recv_exact(sock, length)
    return data[0], data[1:]
```

### 5.2 Bản tin JSON

Yêu cầu (Client → Server):
```json
{"v":1,"req_id":"c-000123","action":"SAVE_ANSWER","token":"<phiên>","data":{"exam_code_id":7,"question_id":412,"option_id":1650,"seq":58}}
```
Phản hồi (Server → Client):
```json
{"v":1,"req_id":"c-000123","status":"OK","code":0,"message":"Đã lưu","data":{"saved_seq":58,"remaining_sec":2412}}
```
Quy ước: mọi yêu cầu **đều có phản hồi** cùng `req_id`. `status` ∈ `OK | ERROR`. Mã lỗi: 1000 chung · 1001 sai tham số · 1002 chưa đăng nhập · 1003 không đủ quyền · 1004 sai thông tin đăng nhập · 1005 hết hạn phiên · 2001 chưa đến giờ thi · 2002 đã hết giờ · 2003 đã nộp bài · 2004 không thuộc phòng thi · 3001 file sai định dạng · 3002 file sai checksum · 9000 lỗi máy chủ.

### 5.3 Truyền file (theo khối)

| Bước | Hướng | Gói |
|---|---|---|
| 1 | C → S | JSON `FILE_BEGIN {transfer_id, name, size, sha256, purpose}` |
| 2 | S → C | JSON `OK` (chấp nhận) hoặc lỗi (đuôi file không cho phép, quá dung lượng) |
| 3 | C → S | Nhiều khung loại `0x02`: `[transfer_id 4B][offset 8B][dữ liệu ≤ 64 KB]` |
| 4 | C → S | JSON `FILE_END {transfer_id}` |
| 5 | S → C | JSON `FILE_RESULT` (đã kiểm SHA-256, kết quả xử lý: số câu nhập, số lỗi…) |

Tải file về (báo cáo, bảng điểm) dùng cùng cơ chế theo chiều ngược lại.

### 5.4 Danh sách lệnh (action)

| Nhóm | Lệnh |
|---|---|
| Hệ thống | `PING`, `GET_SERVER_INFO` |
| Tài khoản | `LOGIN`, `LOGOUT`, `CHANGE_PASSWORD`, `USER_LIST/CREATE/UPDATE/DELETE`, `ROLE_ASSIGN` |
| Học phần | `SUBJECT_LIST/CREATE/UPDATE/DELETE` |
| Câu hỏi/đề | `QUESTION_LIST/CREATE/UPDATE/DELETE`, `QUESTION_IMPORT_FILE` (file), `EXAM_CREATE/UPDATE`, `EXAM_SUBMIT_REVIEW`, `EXAM_APPROVE/REJECT` |
| Tổ chức | `PLAN_CREATE/LIST`, `ROOM_ASSIGN`, `CANDIDATE_IMPORT`, `GENERATE_CODES`, `HANDOVER_CONFIRM` |
| Coi thi | `PROCTOR_ASSIGN`, `SESSION_OPEN`, `SESSION_STATUS`, `SESSION_CLOSE`, `INCIDENT_LOG` |
| Làm bài | `LIST_MY_EXAMS`, `JOIN_EXAM`, `GET_EXAM_PAPER`, `SAVE_ANSWER`, `SYNC_ANSWERS`, `FLAG_QUESTION`, `GET_PROGRESS`, `SUBMIT_EXAM` |
| Kết quả | `GET_RESULT`, `STATS_SCORE`, `REVIEW_REQUEST`, `REVIEW_PROCESS` |
| Báo cáo | `ARCHIVE_BUILD`, `AUDIT_LIST`, `REPORT_EXPORT` (trả file) |

---

## 6. Cơ sở dữ liệu (SQLite, bật WAL)

```sql
PRAGMA journal_mode = WAL;
PRAGMA synchronous  = FULL;       -- lưu bền khi mất điện
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
```

| Bảng | Ý nghĩa chính |
|---|---|
| `roles`, `users`, `students`, `lecturers` | Tài khoản (mật khẩu băm PBKDF2 + salt), hồ sơ |
| `subjects` | Học phần |
| `question_bank`, `question_options` | Câu hỏi (chủ đề, mức độ dễ/TB/khó), 4 lựa chọn, `is_correct` |
| `exams`, `exam_versions` | Đề thi, trạng thái nháp → chờ duyệt → đã duyệt/khóa |
| `exam_codes`, `exam_code_questions` | Mã đề, thứ tự câu và thứ tự đáp án đã trộn |
| `exam_plans`, `exam_rooms`, `exam_sessions`, `exam_registrations` | Kế hoạch, phòng, ca thi (`started_at`, `end_at`), danh sách dự thi |
| `handover_logs` | Bàn giao đề (người giao/nhận/giờ) |
| `submissions`, `submission_answers` | Bài làm: `status` (đang làm/đã nộp/tự thu), câu trả lời, `last_seq`, `saved_at` |
| `results`, `review_requests`, `review_history` | Điểm, phúc khảo, lịch sử điều chỉnh |
| `incidents`, `audit_logs` | Sự cố coi thi, nhật ký hệ thống |

Ràng buộc quan trọng:
- `submissions UNIQUE(exam_session_id, student_id)` → mỗi thí sinh một bài.
- `submission_answers UNIQUE(submission_id, question_id)` → ghi đè theo `seq` lớn hơn.
- `results UNIQUE(submission_id)` → chống chấm trùng.

---

## 7. Ma trận phân quyền (RBAC kiểm tra ở Server)

| Chức năng | Admin | Đào tạo | Khảo thí | Giảng viên | Giám thị | Sinh viên |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| Quản lý tài khoản/phân quyền | ✔ | | | | | |
| Học phần | | ✔ | | xem | | |
| Câu hỏi, tạo/sửa đề, gửi duyệt | | | | ✔ | | |
| Phê duyệt đề (Trưởng BM) | | | | ✔* | | |
| Kế hoạch, lịch, phòng, danh sách thi | | ✔ | ✔ | | | |
| Tiếp nhận đề, tạo mã đề | | | ✔ | | | |
| Mở/đóng ca thi, ghi sự cố | | | | | ✔ | |
| Làm bài, nộp bài | | | | | | ✔ |
| Xem điểm cá nhân, gửi phúc khảo | | | | | | ✔ |
| Xử lý phúc khảo | | | ✔ | ✔ | | |
| Báo cáo, lưu trữ, nhật ký | ✔ | ✔ | ✔ | | | |

\* Giảng viên có cờ "Trưởng Bộ môn/Khoa".

---

## 8. DANH SÁCH TASK CHI TIẾT

### PHASE 0 — Phân tích & chốt phạm vi

- [ ] **0.1 🔴 Đối chiếu báo cáo v3 với yêu cầu mới** — Việc: điền bảng mục 3, gạch phần phải sửa trong báo cáo. Đầu ra: bảng chênh lệch hoàn chỉnh. Nghiệm thu: mỗi yêu cầu R1–R8 có ghi "đáp ứng ở module nào".
- [ ] **0.2 🔴 Chốt phạm vi demo (MVP)** — Việc: chọn luồng bắt buộc chạy được: Đăng nhập → Giám thị mở ca → Sinh viên làm bài (lưu từng câu) → Nộp → Chấm → Xem điểm. Nghiệm thu: danh sách "phải chạy được" được cả nhóm đồng ý.
- [ ] **0.3 🔴 Phân công nhóm** — Việc: chia theo tầng: (a) mạng/giao thức, (b) Server nghiệp vụ + DB, (c) Client UI, (d) kiểm thử + báo cáo. Nghiệm thu: mỗi task trong file này có tên người phụ trách.
- [ ] **0.4 🔴 Chốt môi trường** — Python ≥ 3.10, Tkinter, SQLite (có sẵn), thư viện cho phép: `openpyxl`, `python-docx` (chỉ để đọc file); **cấm** thư viện web (mục 2.2). Nghiệm thu: có `requirements.txt`.
- [ ] **0.5 🟡 Vẽ sơ đồ** — Sơ đồ triển khai (Server + n Client trong LAN), sơ đồ tuần tự `LOGIN`, `SAVE_ANSWER`, `SUBMIT_EXAM`, `FILE_UPLOAD`. Nghiệm thu: 4 sơ đồ dùng được trong slide.

---

### PHASE 1 — Khung dự án & môi trường

- [ ] **1.1 🔴 Tạo cấu trúc thư mục** theo mục 4.1, thêm `__init__.py`. Nghiệm thu: `python -m server.main_server` và `python -m client.main_client` chạy được (cửa sổ trống).
- [ ] **1.2 🔴 `constants.py`** — `PORT=5000`, `MAX_FRAME=1MB`, `CHUNK_SIZE=64KB`, `HEARTBEAT_SEC=10`, `SESSION_TTL`, `ALLOWED_UPLOAD_EXT`. Nghiệm thu: không còn số "ma thuật" trong code.
- [ ] **1.3 🔴 Hàm `get_local_ips()`** — liệt kê IP IPv4 của máy Server (dùng cho task 3.5). Nghiệm thu: máy có Wi-Fi/LAN trả đúng `192.168.x.x`, luôn kèm `127.0.0.1`.

```python
def get_local_ips():
    ips = {"127.0.0.1"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))   # UDP connect: không gửi gói tin thật
        ips.add(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    return sorted(ips)
```

- [ ] **1.4 🔴 Logging** — ghi file `data/logs/server.log`, `client.log` (giờ, mức, nội dung). Nghiệm thu: mỗi lần chạy có log, không in mật khẩu/token.
- [ ] **1.5 🟡 Script kiểm tra "không dùng giao thức web"** — `tests/check_no_web.py` quét toàn bộ `.py` + `requirements.txt` tìm từ khóa cấm (mục 2.2), thoát mã ≠ 0 nếu phát hiện. Nghiệm thu: chạy ra "PASS: không có thư viện/giao thức web".

---

### PHASE 2 — Giao thức TCP + Framing (chuỗi & file)

- [ ] **2.1 🔴 `send_frame` / `recv_frame` / `recv_exact`** (mục 5.1). Nghiệm thu: test gửi 10.000 gói ngẫu nhiên kích thước 1 B–500 KB qua `socketpair()`, nhận đủ, không dính/mất gói.
- [ ] **2.2 🔴 Mã hóa/giải mã JSON** — `encode_msg(dict) -> bytes`, `decode_msg(bytes) -> dict`, UTF-8, kiểm tra trường bắt buộc (`v`, `req_id`, `action`). Nghiệm thu: gói thiếu trường trả lỗi 1001, không làm sập luồng.
- [ ] **2.3 🔴 Bảng mã lệnh & mã lỗi** — `ACTIONS`, `ERR` ở `protocol.py`. Nghiệm thu: Client và Server dùng chung 1 file.
- [ ] **2.4 🔴 Chống gói xấu** — chặn độ dài > `MAX_FRAME`, JSON hỏng, loại khung lạ; **timeout** đọc (30 giây) → đóng kết nối. Nghiệm thu: gửi dữ liệu rác bằng `netcat` → Server ghi log và đóng kết nối, các Client khác không bị ảnh hưởng.
- [ ] **2.5 🔴 Truyền file — phía gửi** — `send_file(sock, path, purpose)`: tính SHA-256, gửi `FILE_BEGIN`, các khối 64 KB, `FILE_END`. Nghiệm thu: gửi file 20 MB thành công.
- [ ] **2.6 🔴 Truyền file — phía nhận** (`file_transfer.py`) — ghi vào `data/uploads/<transfer_id>.part`, đủ dung lượng + đúng SHA-256 mới đổi tên; kiểm tra đuôi file, dung lượng tối đa (ví dụ 20 MB), chống ghi đè/đường dẫn `../`. Nghiệm thu: file hỏng 1 byte → lỗi 3002 và xóa file tạm.
- [ ] **2.7 🟡 Hiển thị tiến độ truyền file** (thanh % ở Client, dòng log ở Server). Nghiệm thu: thấy % tăng theo khối.
- [ ] **2.8 🟡 Tải file về Client** (`REPORT_EXPORT`) — Server gửi ngược chiều theo đúng quy trình 5.3. Nghiệm thu: Client lưu được file `.csv` điểm vào thư mục chọn.
- [ ] **2.9 🔴 Test đơn vị giao thức** — `tests/test_protocol.py` phủ 2.1–2.6. Nghiệm thu: tất cả PASS.

---

### PHASE 3 — Server socket đa luồng + màn hình hiển thị IP/Port

- [ ] **3.1 🔴 Tạo socket lắng nghe** — `socket(AF_INET, SOCK_STREAM)`, `setsockopt(SO_REUSEADDR)`, `bind(("0.0.0.0", PORT))`, `listen(100)`. Nghiệm thu: cổng 5000 ở trạng thái LISTEN (`netstat -an`).
- [ ] **3.2 🔴 Vòng lặp `accept()` trong thread riêng** — mỗi Client một `ClientHandler` thread (daemon), đặt `settimeout`, bật `TCP_NODELAY` và `SO_KEEPALIVE`. Nghiệm thu: 5 Client kết nối đồng thời, không chặn lẫn nhau.
- [ ] **3.3 🔴 Vòng đọc–xử lý–trả lời của `ClientHandler`** — `recv_frame → decode → middleware → router → handler → encode → send_frame`; bắt mọi ngoại lệ, trả lỗi 9000 thay vì sập thread. Nghiệm thu: handler cố ý ném lỗi → Client nhận lỗi, kết nối còn sống.
- [ ] **3.4 🔴 Bảng quản lý kết nối** — dict `{conn_id: {addr, user, role, connected_at, last_seen, bytes_in, bytes_out}}` có khóa `threading.Lock`. Nghiệm thu: đóng Client đột ngột thì bản ghi bị xóa trong ≤ `HEARTBEAT_SEC*3`.
- [ ] **3.5 🔴 Server Dashboard (Tkinter) — hiển thị IP & socket** — khu vực đầu cửa sổ hiển thị lớn:
  ```
  ĐANG PHỤC VỤ  ●   IP: 192.168.1.20   |   Socket/Port: 5000   |   Giao thức: TCP
  Tất cả IP của máy: 192.168.1.20, 127.0.0.1      Bind: 0.0.0.0:5000
  Số Client đang kết nối: 3        Gói nhận: 1.245      Gói gửi: 1.245
  ```
  Nghiệm thu: IP hiển thị đúng với `ipconfig`/`ifconfig`; **đây là điểm giảng viên yêu cầu nên phải nổi bật**.
- [ ] **3.6 🔴 Bảng "Client đang kết nối"** — cột: IP:port Client · tài khoản · vai trò · giờ kết nối · hoạt động cuối · trạng thái (đang thi/đã nộp). Tự cập nhật mỗi giây. Nghiệm thu: sinh viên đăng nhập → dòng hiện tên.
- [ ] **3.7 🔴 Khung log gói tin thời gian thực** — mỗi dòng: `giờ | IP:port | ← NHẬN action (n byte)` và `→ TRẢ status (n byte)`; có bộ lọc theo Client/action, nút xóa/xuất log. Nghiệm thu: thao tác ở Client xuất hiện ngay trên Server — **đây là bằng chứng "tiếp nhận – xử lý – trả kết quả"**.
- [ ] **3.8 🔴 Nút Bắt đầu / Dừng Server, đổi cổng** — dừng sạch: đóng listener, thông báo `SERVER_SHUTDOWN` tới Client, đóng thread. Nghiệm thu: dừng/chạy lại nhiều lần không lỗi "address already in use".
- [ ] **3.9 🟡 Lệnh `GET_SERVER_INFO`** — Client lấy được IP, cổng, giờ Server, phiên bản giao thức; dùng cho màn hình kết nối. Nghiệm thu: Client hiện "Đã kết nối tới 192.168.1.20:5000".
- [ ] **3.10 🟡 Chế độ console** — `python -m server.main_server --nogui` in cùng thông tin ra terminal. Nghiệm thu: chạy được trên máy không có màn hình.

---

### PHASE 4 — CSDL SQLite & DAL

- [ ] **4.1 🔴 Viết `schema.sql`** đủ bảng mục 6, khóa ngoại, UNIQUE, CHECK (mức độ ∈ de/tb/kho, đáp án 1–4…). Nghiệm thu: tạo DB mới không lỗi.
- [ ] **4.2 🔴 `db_manager.py`** — mỗi thread một kết nối (`threading.local`), `row_factory=sqlite3.Row`, hàm `execute/query/transaction()` dạng context manager (tự commit/rollback). Nghiệm thu: 20 thread ghi đồng thời không lỗi "database is locked".
- [ ] **4.3 🔴 Bật WAL + `synchronous=FULL` + `busy_timeout`** (mục 6). Nghiệm thu: rút điện giả lập (kill -9) giữa lúc ghi, mở lại DB không hỏng.
- [ ] **4.4 🔴 Dữ liệu khởi tạo (seed)** — 6 vai trò; tài khoản thử: `admin`, `daotao01`, `khaothi01`, `gv01`, `gt01`, 30 sinh viên `sv001…sv030`; 2 học phần; 100 câu hỏi mẫu (50/30/20). Nghiệm thu: chạy `python -m server.seed` một lần là có đủ dữ liệu demo.
- [ ] **4.5 🔴 Truy vấn tham số hóa** — **cấm** ghép chuỗi SQL (chống SQL injection). Nghiệm thu: đăng nhập với `' OR 1=1 --` không vượt được.
- [ ] **4.6 🟡 Sao lưu định kỳ** — dùng `sqlite3.Connection.backup()` mỗi 15 phút vào `data/backups/`, giữ 10 bản gần nhất. Nghiệm thu: có file backup mở được.
- [ ] **4.7 🟡 Di trú phiên bản schema** (`PRAGMA user_version`). Nghiệm thu: nâng schema không mất dữ liệu.

---

### PHASE 5 — Xác thực, session, phân quyền RBAC

- [ ] **5.1 🔴 Băm mật khẩu** — `hashlib.pbkdf2_hmac('sha256', pw, salt, 200_000)`, lưu `salt$hash`; so sánh bằng `hmac.compare_digest`. Nghiệm thu: DB không chứa mật khẩu thô.
- [ ] **5.2 🔴 `LOGIN`** — kiểm tra user/mật khẩu, tạo `token` ngẫu nhiên (`secrets.token_urlsafe(32)`), lưu bảng phiên trong bộ nhớ Server `{token: (user_id, role, expire, conn_id)}`, trả vai trò để Client mở đúng giao diện. Nghiệm thu: đăng nhập đúng/sai đều trả phản hồi đúng mã.
- [ ] **5.3 🔴 Chống dò mật khẩu** — sai ≥ 5 lần/10 phút → khóa tạm 5 phút (theo tài khoản + IP). Nghiệm thu: lần thứ 6 báo bị khóa.
- [ ] **5.4 🔴 `session_middleware`** — trước mỗi action (trừ `LOGIN`, `PING`, `GET_SERVER_INFO`): kiểm tra token, hạn phiên, kiểm quyền theo bảng `ACTION_PERMISSIONS` (mục 7). Nghiệm thu: sinh viên gọi `EXAM_APPROVE` → lỗi 1003; không token → 1002.
- [ ] **5.5 🔴 Một tài khoản – một phiên thi** — đăng nhập trên máy thứ hai: đá phiên cũ (hoặc từ chối) và ghi `audit_logs`. Nghiệm thu: hành vi nhất quán, có log.
- [ ] **5.6 🔴 `LOGOUT`, `CHANGE_PASSWORD`, hết hạn phiên** (gia hạn khi có hoạt động). Nghiệm thu: sau LOGOUT token cũ vô hiệu.
- [ ] **5.7 🟡 Ghi `audit_logs` cho đăng nhập/đăng xuất/lỗi quyền**. Nghiệm thu: truy vết được "ai – lúc nào – IP nào".

---

### PHASE 6 — Client socket, tự kết nối lại

- [ ] **6.1 🔴 `socket_client.py`** — `connect(host, port)`, `request(action, data, timeout)` đồng bộ theo `req_id`, thread nhận nền ghép phản hồi với yêu cầu. Nghiệm thu: gọi `PING` nhận phản hồi < 50 ms trong LAN.
- [ ] **6.2 🔴 Màn hình kết nối Server** — ô nhập **IP Server** và **Port** (mặc định 5000), nút Kết nối/Kiểm tra, lưu lại IP lần trước trong file cấu hình cục bộ. Nghiệm thu: nhập sai IP báo lỗi rõ, không treo giao diện (kết nối trong thread, timeout 5 giây).
- [ ] **6.3 🔴 Tự kết nối lại (auto-reconnect)** — khi đứt: thử lại theo bước 1-2-4-8 giây (tối đa 30 giây), tự `LOGIN` lại bằng token cũ (`RESUME`) hoặc yêu cầu đăng nhập nếu phiên hết hạn. Nghiệm thu: rút dây mạng 10 giây rồi cắm lại, Client tự nối lại.
- [ ] **6.4 🔴 Heartbeat `PING`** mỗi `HEARTBEAT_SEC`; không phản hồi 3 lần → coi là mất kết nối. Nghiệm thu: thanh trạng thái hiện 🟢 Kết nối / 🔴 Mất kết nối.
- [ ] **6.5 🔴 Không chặn giao diện** — mọi thao tác mạng chạy ở thread nền, cập nhật UI bằng `root.after()`/`queue`. Nghiệm thu: Server chậm 5 giây vẫn kéo cửa sổ Client mượt.
- [ ] **6.6 🟡 Thanh trạng thái chung** — "Server: IP:port · Ping ms · Tài khoản · Giờ Server". Nghiệm thu: hiển thị ở mọi màn hình.

---

### PHASE 7 — Quản trị người dùng & học phần (SUB-01, SUB-02)

- [ ] **7.1 🔴 Giao diện đăng nhập + điều hướng theo vai trò** (`auth_ui`). Nghiệm thu: 6 vai trò vào 6 màn hình khác nhau.
- [ ] **7.2 🔴 `USER_LIST/CREATE/UPDATE/DELETE` + giao diện** (`admin_manager_ui`) — phân trang, tìm kiếm, khóa/mở tài khoản, đặt lại mật khẩu. Nghiệm thu: thêm sinh viên mới thì đăng nhập được ngay.
- [ ] **7.3 🔴 `ROLE_ASSIGN`** — gán vai trò; kiểm tra Admin cuối cùng không bị xóa. Nghiệm thu: đổi vai trò có hiệu lực ở lần đăng nhập sau.
- [ ] **7.4 🔴 Hồ sơ sinh viên/giảng viên** (mã, họ tên, lớp, khoa, email). Nghiệm thu: sửa/tra cứu đúng.
- [ ] **7.5 🔴 `SUBJECT_*`** (thêm/sửa/xóa/tra cứu học phần; không xóa học phần đã có câu hỏi). Nghiệm thu: ràng buộc báo lỗi dễ hiểu.
- [ ] **7.6 🟡 Nhập danh sách sinh viên từ file CSV/XLSX qua socket** (dùng cơ chế file mục 5.3). Nghiệm thu: nhập 500 sinh viên, báo số dòng lỗi.

---

### PHASE 8 — Ngân hàng câu hỏi & đề thi, nhập file qua socket (SUB-03)

- [ ] **8.1 🔴 `QUESTION_CRUD`** — chủ đề, mức độ (dễ/TB/khó), 4 lựa chọn, đáp án đúng, học phần. Nghiệm thu: thêm/sửa/xóa/lọc theo học phần & mức độ.
- [ ] **8.2 🔴 Định dạng file nhập** — `.xlsx`/`.csv`: `STT | Câu hỏi | A | B | C | D | Đáp án đúng | Mức độ`; `.docx`: dạng bảng cùng cột, hoặc dạng văn bản "Câu n. / A. B. C. D. / Đáp án: / Mức độ:". Nghiệm thu: có file mẫu 15 câu mỗi loại.
- [ ] **8.3 🔴 `QUESTION_IMPORT_FILE`** — Client **gửi file lên Server qua socket** (mục 5.3); Server đọc bằng `openpyxl`/`python-docx`, chuẩn hóa mức độ, kiểm tra từng câu, ghi DB trong 1 transaction. Nghiệm thu: nhập 1000 câu < 5 giây; **Server log hiện toàn bộ quá trình nhận file – xử lý – trả kết quả**.
- [ ] **8.4 🔴 Báo cáo kết quả nhập (trả về Client)** — "Đã nhập 987/1000 câu; 13 lỗi: Dòng 37 đáp án 'E'…", có thể tải danh sách lỗi về dạng `.csv`. Nghiệm thu: lỗi nêu đúng vị trí.
- [ ] **8.5 🟡 Phát hiện câu trùng** (so nội dung đã chuẩn hóa) — cảnh báo, cho chọn bỏ qua/ghi đè. Nghiệm thu: nhập lại cùng file → báo 100% trùng.
- [ ] **8.6 🔴 Tạo đề từ ngân hàng theo tỉ lệ** — số câu tùy chọn (mặc định 50), **50% dễ – 30% TB – 20% khó** (50 → 25/15/10; 30 → 15/9/6; số khác dùng phần dư lớn nhất), lấy ngẫu nhiên phân tầng bằng Fisher–Yates, không trùng; thiếu câu → báo cụ thể "Nhóm Khó chỉ có 8 câu, cần 10". Nghiệm thu: chạy 1000 lần đều đúng tỉ lệ, không trùng.
- [ ] **8.7 🔴 Thang điểm & đáp án** — điểm mỗi câu (mặc định 10/số câu), tổng 10 điểm. Nghiệm thu: tổng điểm đề luôn = 10.
- [ ] **8.8 🔴 Vòng đời đề** — `Nháp → Chờ phản biện → (Yêu cầu sửa) → Đã duyệt → Đã khóa`; chuyển trạng thái có kiểm quyền và ghi nhật ký; đề đã khóa **không sửa được**. Nghiệm thu: thử sửa đề đã khóa → lỗi.
- [ ] **8.9 🟡 Phiên bản đề** (`exam_versions`) — mỗi lần sửa tạo bản mới, xem lại bản cũ. Nghiệm thu: xem được lịch sử.
- [ ] **8.10 🔴 Giao diện `question_exam_ui`** — bảng câu hỏi, nút "Nhập từ file" (chọn file → thanh tiến độ → kết quả), form tạo đề, danh sách đề chờ duyệt. Nghiệm thu: Giảng viên thao tác trọn luồng không cần gõ lệnh.

---

### PHASE 9 — Kế hoạch, mã đề, phòng thi, bàn giao đề (SUB-04, SUB-05)

- [ ] **9.1 🔴 Kế hoạch & lịch thi** — `PLAN_CREATE/LIST`: học phần, ngày giờ, thời lượng, số thí sinh. Nghiệm thu: ca thi có `start_at` và `duration`.
- [ ] **9.2 🔴 Phòng thi & danh sách dự thi** — `ROOM_ASSIGN`, `CANDIDATE_IMPORT`: gán sinh viên vào phòng/ca; một sinh viên không trùng ca. Nghiệm thu: trùng lịch → báo lỗi.
- [ ] **9.3 🔴 Bàn giao đề Giảng viên → Khảo thí** — `HANDOVER_CONFIRM`: chỉ đề "đã duyệt"; lưu người giao, người nhận, giờ; sau bàn giao, đề bị khóa. Nghiệm thu: bảng `handover_logs` có bản ghi.
- [ ] **9.4 🔴 Sinh mã đề** — `GENERATE_CODES(n)`: mỗi mã đề trộn thứ tự câu và thứ tự đáp án (Fisher–Yates), lưu **ánh xạ đáp án đúng theo từng mã đề**; không đảo câu kiểu "Cả A và B đúng". Nghiệm thu: n mã đề khác nhau, chấm bằng ánh xạ vẫn ra cùng đáp án gốc.
- [ ] **9.5 🔴 Gán mã đề cho sinh viên** — ngẫu nhiên hoặc theo số thứ tự, lưu `exam_registrations`. Nghiệm thu: hai sinh viên cạnh nhau (theo số báo danh) khác mã đề.
- [ ] **9.6 🔴 Khóa cấu hình trước giờ thi** — sau khi khóa không đổi được mã đề, danh sách, thời lượng. Nghiệm thu: sửa sau khóa → lỗi.
- [ ] **9.7 🟡 Lịch sử truy cập đề** — ghi ai xem đề/mã đề, giờ nào (SUB-05). Nghiệm thu: `AUDIT_LIST` hiện đủ.
- [ ] **9.8 🔴 Giao diện `admin_manager_ui`** cho Đào tạo/Khảo thí: lập kế hoạch, xếp phòng, sinh mã đề, phân công giám thị. Nghiệm thu: một người hoàn tất chuẩn bị 1 ca thi trong < 5 phút.

---

### PHASE 10 — Coi thi & làm bài: LÀM ĐẾN ĐÂU LƯU ĐẾN ĐẤY (SUB-06) ⭐ trọng tâm

**Nguyên tắc thiết kế:** Server là nguồn chuẩn (thời gian, đáp án đúng, bài làm đã lưu). Client chỉ giữ bản tạm.

- [ ] **10.1 🔴 Phân công giám thị & `SESSION_OPEN`** — Giám thị xem danh sách thí sinh, bấm "Bắt đầu ca thi": Server đặt `started_at = now()`, `end_at = started_at + duration` (lưu DB, **tuyệt đối theo đồng hồ Server**). Nghiệm thu: sau khi mở ca, sinh viên mới vào được.
- [ ] **10.2 🔴 `JOIN_EXAM`** — kiểm tra: đúng phòng/ca, đang trong giờ thi, chưa nộp; tạo (hoặc lấy lại) `submissions` trạng thái `IN_PROGRESS`. Nghiệm thu: vào sai phòng → lỗi 2004; vào sau khi nộp → lỗi 2003.
- [ ] **10.3 🔴 `GET_EXAM_PAPER`** — trả mã đề của sinh viên: nội dung câu, 4 lựa chọn, thứ tự đã trộn, **loại bỏ hoàn toàn `is_correct`**, kèm `remaining_sec` và các câu đã làm (nếu vào lại). Nghiệm thu: bắt gói bằng Wireshark **không thấy đáp án đúng**.
- [ ] **10.4 🔴 `SAVE_ANSWER` — lưu ngay mỗi lần chọn** — Client gửi `{question_id, option_id, seq}` **ngay khi sinh viên bấm chọn**; Server: kiểm giờ (còn hạn), kiểm bài chưa nộp, `UPSERT submission_answers` nếu `seq` mới hơn `last_seq`, commit, trả `{saved_seq, remaining_sec}`. Nghiệm thu: sau mỗi lần chọn, bảng `submission_answers` trên Server cập nhật ngay (xem bằng DB browser).
- [ ] **10.5 🔴 Hàng đợi lưu bài ở Client** (`local_queue.py`) — mỗi câu trả lời vào hàng đợi `pending` kèm `seq` tăng dần; thread gửi lấy ra, gửi, **chỉ xóa khỏi hàng đợi khi nhận ack**; quá 3 giây không ack → gửi lại. Ghi hàng đợi ra file tạm cục bộ (`~/.dau_exam/pending.json`) để không mất khi tắt đột ngột. Nghiệm thu: ngắt mạng, chọn 5 câu, nối lại → Server nhận đủ 5 câu.
- [ ] **10.6 🔴 Chỉ báo lưu trên giao diện** — "✔ Đã lưu lúc 08:41:12" / "⏳ Đang lưu…" / "⚠ Mất kết nối — đang thử lại (còn 3 câu chưa lưu)". Mỗi nút câu hỏi có dấu đã lưu. Nghiệm thu: thể hiện rõ cho giảng viên thấy cơ chế lưu từng câu.
- [ ] **10.7 🔴 `SYNC_ANSWERS` — đồng bộ toàn bộ định kỳ** — mỗi 30 giây và ngay sau khi kết nối lại, Client gửi toàn bộ đáp án hiện có + `last_seq`; Server đối chiếu, bù phần thiếu, trả lại bản chuẩn; Client cập nhật theo Server. Nghiệm thu: sửa tay DB làm lệch → lần đồng bộ sau thống nhất lại.
- [ ] **10.8 🔴 Khôi phục khi Client sập/đăng nhập lại** — `JOIN_EXAM` trả toàn bộ câu đã làm + `flags` + thời gian còn lại; giao diện dựng lại đúng vị trí câu đang làm. Nghiệm thu: **kill Client giữa chừng → mở lại → vào đúng bài, đúng đáp án đã chọn, đồng hồ không đặt lại**.
- [ ] **10.9 🔴 Đồng hồ đếm ngược theo Server** — Client đếm cục bộ bằng `time.monotonic()` từ `remaining_sec`; mỗi phản hồi (`SAVE_ANSWER`, `PING`, `SYNC`) chỉnh lại. Đổi giờ máy Client không ảnh hưởng. Nghiệm thu: chỉnh giờ Windows lùi 1 giờ → đồng hồ thi vẫn đúng.
- [ ] **10.10 🔴 `FLAG_QUESTION` đánh dấu câu phân vân** — lưu lên Server như đáp án (cũng "lưu đến đâu"). Nghiệm thu: vào lại vẫn còn dấu.
- [ ] **10.11 🔴 `SUBMIT_EXAM` — idempotent** — Client gửi kèm `last_seq`; Server **trong 1 transaction**: bù các đáp án còn thiếu, chuyển `IN_PROGRESS → SUBMITTED` (UPDATE có điều kiện `WHERE status='IN_PROGRESS'`), chấm điểm (Phase 11). Gửi nộp 2 lần → lần 2 trả lại kết quả cũ, không chấm lại. Nghiệm thu: bấm nộp 10 lần liên tiếp chỉ có 1 bản ghi `results`.
- [ ] **10.12 🔴 Tự thu bài khi hết giờ (Server)** — `scheduler.py` quét mỗi giây: ca nào `now ≥ end_at` thì thu mọi bài `IN_PROGRESS` từ **dữ liệu đã lưu**, chấm, ghi `AUTO_SUBMITTED`, đẩy `FORCE_SUBMIT` tới Client còn kết nối. Nghiệm thu: **tắt hẳn Client đến hết giờ → Server vẫn tự thu và chấm bằng các câu đã lưu**.
- [ ] **10.13 🔴 Giám sát cho Giám thị** — `SESSION_STATUS` trả bảng: sinh viên · đang thi/mất kết nối/đã nộp · số câu đã làm · lần lưu cuối; `INCIDENT_LOG` ghi sự cố; `SESSION_CLOSE` kết thúc ca. Nghiệm thu: Giám thị thấy số câu đã làm tăng theo thời gian thực (cập nhật mỗi 2–3 giây).

---

### PHASE 11 — Chấm điểm, kết quả, phúc khảo (SUB-07)

- [ ] **11.1 🔴 Chấm điểm tự động** — đối chiếu `submission_answers` với ánh xạ đáp án đúng **của mã đề đó**; tính điểm theo thang; lưu `results` + chi tiết đúng/sai trong cùng transaction nộp bài. Nghiệm thu: bài mẫu có đáp án biết trước ra đúng điểm.
- [ ] **11.2 🔴 `GET_RESULT`** — sinh viên xem điểm (khi được phép công bố); chỉ xem điểm của mình. Nghiệm thu: xem điểm người khác → lỗi 1003.
- [ ] **11.3 🔴 Công bố kết quả** — cờ `publish_now` / công bố sau; Khảo thí bật công bố. Nghiệm thu: chưa công bố thì sinh viên không thấy.
- [ ] **11.4 🔴 `STATS_SCORE`** — số dự thi, vắng, điểm TB, cao/thấp nhất, phổ điểm theo khoảng. Nghiệm thu: số liệu khớp truy vấn tay.
- [ ] **11.5 🔴 `REVIEW_REQUEST`** (sinh viên gửi phúc khảo kèm lý do, trong thời hạn) và `REVIEW_PROCESS` (Giảng viên/Khảo thí xem bài làm, sửa điểm). Nghiệm thu: yêu cầu có trạng thái chờ → đã xử lý.
- [ ] **11.6 🔴 Lưu vết điều chỉnh điểm** — `review_history`: điểm cũ, điểm mới, người sửa, giờ, lý do. Nghiệm thu: không có cách sửa điểm mà không để lại vết.
- [ ] **11.7 🟡 Giao diện `result_report_ui`** — sinh viên: điểm + chi tiết; Giảng viên/Khảo thí: thống kê + xử lý phúc khảo. Nghiệm thu: đủ thao tác cho 3 vai trò.

---

### PHASE 12 — Hồ sơ, báo cáo, nhật ký, tải file về Client (SUB-08)

- [ ] **12.1 🔴 `AUDIT_LIST`** — lọc theo người/hành động/khoảng thời gian. Nghiệm thu: các sự kiện đăng nhập, mở ca, nộp bài, sửa điểm đều có.
- [ ] **12.2 🔴 `REPORT_EXPORT` trả file** — bảng điểm `.csv`/`.xlsx`, thống kê ca thi; Server tạo file trong `data/exports/` rồi **gửi về Client qua socket** (mục 5.3). Nghiệm thu: Client lưu và mở được bằng Excel.
- [ ] **12.3 🔴 `ARCHIVE_BUILD`** — đóng gói hồ sơ ca thi: đề, mã đề, bài làm, kết quả, nhật ký thành thư mục/`.zip` kèm `manifest` + SHA-256. Nghiệm thu: giải nén kiểm được toàn vẹn.
- [ ] **12.4 🟡 Xuất biên bản coi thi** (danh sách dự thi, vắng, sự cố). Nghiệm thu: có file `.csv`/`.txt`.
- [ ] **12.5 🟡 Tra cứu lịch sử kỳ thi** — danh sách các kỳ đã đóng, xem lại. Nghiệm thu: không sửa được dữ liệu đã lưu trữ.
- [ ] **12.6 🟡 Giao diện báo cáo** cho Khảo thí/Đào tạo/Admin. Nghiệm thu: bấm nút → chọn nơi lưu → có file.

---

### PHASE 13 — Kiểm thử mạng, tải, sự cố, bảo mật

- [ ] **13.1 🔴 Kiểm thử đơn vị & dịch vụ** — pytest cho giao thức, `calc_quota`, trộn mã đề, chấm điểm, idempotent nộp bài. Nghiệm thu: PASS toàn bộ.
- [ ] **13.2 🔴 Kịch bản "làm đến đâu lưu đến đấy"** — (a) chọn 10 câu rồi tắt Client → mở lại còn đủ; (b) rút mạng 20 giây, vẫn làm, nối lại → đồng bộ đủ; (c) tắt Server 10 giây → bật lại → Client nối lại, không mất bài đã ack. Nghiệm thu: ba kịch bản đều đạt.
- [ ] **13.3 🔴 Kiểm thử tải** — `tests/load_test.py` mô phỏng 100 Client (thread) đăng nhập, làm 50 câu, nộp. Nghiệm thu: không mất/trùng bài, mỗi `SAVE_ANSWER` trung bình < 100 ms.
- [ ] **13.4 🔴 Kiểm thử nộp trùng & hết giờ** — nộp 2 lần đồng thời; nộp sau `end_at` (cho phép trong khoảng ân hạn nhỏ, ví dụ 5 giây). Nghiệm thu: đúng 1 bài chấm.
- [ ] **13.5 🔴 Kiểm thử bảo mật** — (1) gói tin không có đáp án đúng; (2) sinh viên giả lệnh `GET_RESULT` người khác → bị chặn; (3) token giả → 1002; (4) SQL injection; (5) gói rác/khung lớn bất thường; (6) tên file `../../x`. Nghiệm thu: bảng 6 ca đều PASS.
- [ ] **13.6 🔴 Chứng minh "không dùng giao thức web"** — chạy `check_no_web.py`; **bắt gói bằng Wireshark** (`tcp.port == 5000`): chỉ thấy luồng TCP với nội dung khung nhị phân/JSON, **không có HTTP/TLS**; chụp ảnh màn hình đưa vào báo cáo. Nghiệm thu: có ảnh Wireshark + kết quả script.
- [ ] **13.7 🟡 Kiểm thử trên mạng thật** — Server 1 laptop, ≥ 3 Client laptop khác trong cùng Wi-Fi/hotspot; **mở cổng 5000 trên Windows Firewall** cho Server. Nghiệm thu: Client máy khác kết nối bằng IP LAN.
- [ ] **13.8 🟡 Kiểm thử Tkinter** — đổi kích cỡ cửa sổ, DPI cao, tiếng Việt có dấu, câu hỏi dài. Nghiệm thu: không vỡ giao diện.
- [ ] **13.9 🟡 Sửa lỗi & đóng băng mã** — danh sách lỗi đã biết, quyết định sửa/không sửa trước ngày báo cáo. Nghiệm thu: không còn lỗi chặn demo.

---

### PHASE 14 — Chuẩn bị báo cáo & demo

- [ ] **14.1 🔴 Cập nhật báo cáo v4** — sửa các mục theo bảng mục 3: thêm mục "Server Dashboard hiển thị IP/Port", "Truyền file", "Cơ chế lưu từng câu (ack/seq/queue)", "Cam kết không HTTP/API/microservice", sơ đồ tuần tự. Nghiệm thu: mỗi yêu cầu của giảng viên có 1 mục tương ứng.
- [ ] **14.2 🔴 Bảng đối chiếu yêu cầu ↔ bằng chứng** (mục 10.2) đưa vào slide cuối. Nghiệm thu: mỗi dòng có "chỉ vào đâu trên màn hình".
- [ ] **14.3 🔴 Chuẩn bị môi trường demo** — 1 máy Server + 2–3 máy Client; cùng mạng; đã mở cổng; cài sẵn; DB có dữ liệu seed; **bản sao dự phòng** (video quay sẵn + DB sạch). Nghiệm thu: chạy thử toàn bộ 2 lần trước ngày báo cáo.
- [ ] **14.4 🔴 Kịch bản demo** theo mục 10.1, có người điều khiển từng máy, bấm giờ ≤ 15 phút. Nghiệm thu: diễn tập đúng thời gian.
- [ ] **14.5 🔴 Slide** (khoảng 12–15 trang): đề tài & yêu cầu → kiến trúc → giao thức → bảo mật → lưu từng câu → demo → kiểm thử → kết luận. Nghiệm thu: không quá nhiều chữ, có sơ đồ.
- [ ] **14.6 🟡 Danh sách câu hỏi dự kiến của giảng viên & đáp án** (mục 10.3). Nghiệm thu: mỗi thành viên trả lời được phần mình làm.
- [ ] **14.7 🔴 Nộp kèm** — mã nguồn (zip), báo cáo v4, slide, `README` hướng dẫn chạy, file mẫu import, file DB seed. Nghiệm thu: máy sạch làm theo README chạy được trong 10 phút.

---

## 9. Rủi ro & cách xử lý

| Rủi ro | Mức | Cách xử lý |
|---|---|---|
| Firewall chặn cổng 5000 khi demo | Cao | Mở rule sẵn; thử bằng `telnet IP 5000`; chuẩn bị hotspot điện thoại |
| Wi-Fi lớp học chặn giao tiếp giữa các máy (client isolation) | Cao | Dùng hotspot riêng hoặc dây LAN + switch; có video dự phòng |
| Mất kết nối giữa chừng làm mất bài | Cao | Cơ chế ack/seq/queue + `SYNC_ANSWERS` + Server tự thu bài (Phase 10) |
| "database is locked" khi nhiều luồng ghi | Trung bình | WAL, `busy_timeout`, 1 kết nối/thread, giao dịch ngắn |
| Đảo đáp án làm sai ánh xạ chấm điểm | Trung bình | Lưu ánh xạ theo mã đề; test tự động (9.4) |
| Giảng viên coi JSON là "API" | Thấp–TB | Giải thích: JSON chỉ là chuỗi trong gói TCP; hoặc dùng phương án D |
| Tkinter đơ khi gọi mạng | Trung bình | Mọi lệnh mạng ở thread nền (6.5) |
| Đồng hồ máy Client sai | Trung bình | Dùng giờ Server (10.9) |

---

## 10. Phụ lục

### 10.1 Kịch bản demo đề xuất (≈ 15 phút)

| Phút | Thao tác | Màn hình chỉ ra |
|---|---|---|
| 0–1 | Mở **Server Dashboard**: chỉ vào **IP 192.168.x.x · Port 5000 · TCP** | Yêu cầu "Server thể hiện IP và socket" |
| 1–3 | 3 Client nhập IP Server, kết nối; đăng nhập (sinh viên, giám thị, giảng viên) | Bảng Client đang kết nối + log "← LOGIN / → OK" |
| 3–5 | Giảng viên **gửi file** `.xlsx` ngân hàng câu hỏi lên Server; Server báo "đã nhập 100 câu" | Yêu cầu "gói tin là file" |
| 5–6 | Khảo thí tạo đề 50 câu (25/15/10), sinh mã đề, gán sinh viên | Tỉ lệ đúng cấu trúc |
| 6–7 | Giám thị bấm **Bắt đầu ca thi** | Đồng hồ Server |
| 7–10 | Sinh viên làm bài: chọn câu → **log Server hiện `SAVE_ANSWER` ngay**, mở DB thấy dữ liệu; bấm "phân vân" | Yêu cầu "làm đến đâu lưu đến đấy" |
| 10–11 | **Tắt đột ngột Client** → mở lại → vào đúng chỗ cũ, đáp án còn nguyên | Khôi phục bài làm |
| 11–12 | Rút mạng Client vài giây → chỉ báo "đang thử lại" → nối lại, tự đồng bộ | Chịu lỗi mạng |
| 12–13 | Nộp bài → điểm trả về; nộp lần 2 không chấm lại | Xử lý & trả kết quả, idempotent |
| 13–14 | Giám thị xem thống kê; xuất bảng điểm **tải file về Client** | File chiều Server → Client |
| 14–15 | Mở **Wireshark** (`tcp.port==5000`): chỉ có TCP, không HTTP; chạy `check_no_web.py` | Yêu cầu "không HTTP/API/microservice" |

### 10.2 Bảng đối chiếu yêu cầu ↔ bằng chứng (đưa vào slide)

| Yêu cầu của giảng viên | Hiện thực trong đồ án | Bằng chứng |
|---|---|---|
| Thi trên máy, làm đến đâu lưu đến đấy | `SAVE_ANSWER` mỗi lần chọn + ack/seq/queue + `SYNC_ANSWERS` + tự thu bài | Task 10.4–10.12; demo phút 7–12 |
| Chuẩn Client–Server standalone | 2 chương trình riêng, TCP socket tự lập trình | Sơ đồ triển khai; mã `socket_*.py` |
| Server thể hiện IP & socket | Server Dashboard | Task 3.5 |
| Tiếp nhận kết nối, gói tin (chuỗi/file) | Đa luồng; JSON chuỗi + truyền file theo khối | Task 3.2, 2.5–2.6, 8.3 |
| Xử lý & trả kết quả | Router → service → phản hồi `status/code/data` | Log Server 3.7 |
| Không HTTP/HTTPS/API/microservice | Chỉ `socket`, một tiến trình Server | Task 1.5, 13.6 (Wireshark) |

### 10.3 Câu hỏi giảng viên có thể hỏi

1. Dòng nào trong code tạo socket lắng nghe? Vì sao `0.0.0.0`?
2. Điều gì xảy ra nếu hai gói tin dính nhau trên TCP? (→ framing 4 byte độ dài)
3. Nếu rớt mạng khi đang chọn câu 25, bài làm ra sao? (→ queue, ack, sync, tự thu)
4. Làm sao biết Client không gian lận đáp án/thời gian? (→ Server lọc `is_correct`, giờ Server)
5. Hai luồng cùng ghi DB thì sao? (→ WAL, kết nối theo thread, transaction)
6. Nộp bài hai lần thì sao? (→ UPDATE có điều kiện, UNIQUE `results`)
7. Vì sao không dùng REST/Flask? (→ yêu cầu đề; tự thiết kế giao thức TCP)
8. Gửi file lớn thế nào để không tràn bộ nhớ? (→ khối 64 KB + SHA-256)

### 10.4 Phương án dự phòng D: bản tin văn bản thuần (nếu bị coi JSON là API)

```
ACTION|req_id|token|key1=value1;key2=value2\n
vd: SAVE_ANSWER|c-000123|TOKEN|exam_code_id=7;question_id=412;option_id=1650;seq=58
```
Giá trị chứa ký tự đặc biệt thì mã hóa Base64. Chỉ thay lớp `encode_msg/decode_msg` — phần còn lại giữ nguyên.

---

## Phụ lục A — Prompt từng phase (dán lần lượt vào Claude)

> **Mở đầu mỗi phiên:** *"Mình đang làm đồ án Lập trình mạng: hệ thống thi trắc nghiệm trực tuyến DAU theo mô hình Client–Server, Python + Tkinter + SQLite, TCP socket tự định nghĩa với JSON + framing 4 byte độ dài, cổng 5000, đa luồng. Tuyệt đối không dùng HTTP/HTTPS/API/microservice hay thư viện web. Đây là phần đặc tả: [dán mục 2, 4, 5, 6]. Hôm nay làm Phase X."*

- **Phase 1–2:** "Tạo cấu trúc thư mục dự án và `common/protocol.py`: `recv_exact`, `send_frame`, `recv_frame` (4 byte độ dài + 1 byte loại), mã hóa JSON, bảng mã lệnh/mã lỗi, truyền file theo khối 64 KB có SHA-256 hai chiều. Kèm `tests/test_protocol.py` và `tests/check_no_web.py`."
- **Phase 3:** "Viết `socket_server.py` (bind 0.0.0.0:5000, mỗi client một thread, timeout, keepalive) và `server_gui.py` (Tkinter) hiển thị **IP máy, cổng, số Client, bảng Client đang kết nối, khung log mỗi gói nhận/trả**, nút Start/Stop. Có chế độ `--nogui`."
- **Phase 4–5:** "Viết `schema.sql`, `db_manager.py` (WAL, kết nối theo thread, transaction context manager), seed dữ liệu, `user_service.py` (PBKDF2, token, khóa khi sai nhiều lần) và `session_middleware.py` kiểm quyền theo ma trận RBAC."
- **Phase 6:** "Viết `socket_client.py` đồng bộ theo `req_id` bằng thread nhận nền, tự kết nối lại, heartbeat, và màn hình nhập IP/Port Server bằng Tkinter không treo UI."
- **Phase 7–9:** "Viết các service và giao diện cho quản lý tài khoản, học phần, câu hỏi, nhập file `.xlsx/.docx/.csv` qua socket, tạo đề 50 câu theo 50/30/20 (phần dư lớn nhất, Fisher–Yates), vòng đời đề, sinh mã đề có ánh xạ đáp án, bàn giao đề."
- **Phase 10 (quan trọng):** "Viết `exam_execution_service.py` và `exam_room_ui.py`: `JOIN_EXAM`, `GET_EXAM_PAPER` (không gửi `is_correct`), `SAVE_ANSWER` lưu ngay mỗi lần chọn với `seq`, hàng đợi gửi lại ở Client (`local_queue.py`), `SYNC_ANSWERS`, khôi phục khi vào lại, đồng hồ theo Server, `SUBMIT_EXAM` idempotent, scheduler tự thu bài khi hết giờ, màn hình giám sát cho giám thị, chỉ báo 'Đã lưu lúc …'."
- **Phase 11–12:** "Viết chấm điểm theo ánh xạ mã đề, công bố, thống kê, phúc khảo có lưu vết, audit log, xuất báo cáo và gửi file về Client qua socket, đóng gói hồ sơ kèm SHA-256."
- **Phase 13–14:** "Viết bộ test tải 100 client giả lập, test mất mạng/tắt Server/nộp trùng, hướng dẫn bắt gói Wireshark chứng minh không có HTTP, README chạy trên máy sạch và kịch bản demo 15 phút."

---

## Phụ lục B — Prompt tổng (dán một lần)

```
Hãy xây dựng ĐỒ ÁN LẬP TRÌNH MẠNG: "Hệ thống thi trắc nghiệm trực tuyến cho sinh viên DAU" theo mô hình CLIENT–SERVER STANDALONE bằng Python 3.10+, Tkinter (giao diện Client và Server Dashboard), SQLite (WAL), thư viện socket chuẩn. 

RÀNG BUỘC TUYỆT ĐỐI: không dùng HTTP/HTTPS, không REST/GraphQL/gRPC/WebSocket, không Flask/Django/FastAPI/requests/urllib/aiohttp, không microservice. Chỉ TCP socket thô với giao thức do nhóm tự định nghĩa. Client không được truy cập trực tiếp DB.

GIAO THỨC: khung [4 byte độ dài BE][1 byte loại][nội dung]; loại 0x01 = JSON UTF-8 {v, req_id, action, token, data} / phản hồi {v, req_id, status, code, message, data}; loại 0x02 = khối file nhị phân. Mọi yêu cầu đều có phản hồi. Truyền file: FILE_BEGIN(name,size,sha256) → khối 64KB → FILE_END → FILE_RESULT, kiểm tra SHA-256, đuôi file, dung lượng tối đa. Chặn gói lớn/rác, timeout đọc.

SERVER: bind 0.0.0.0:5000, mỗi client một thread; Server Dashboard hiển thị NỔI BẬT địa chỉ IP của máy, cổng/socket đang phục vụ, giao thức TCP, số Client, bảng Client đang kết nối (IP:port, tài khoản, vai trò, giờ kết nối), khung log thời gian thực mỗi gói NHẬN/TRẢ; nút Start/Stop; chế độ --nogui. Có session_middleware kiểm token + RBAC 6 vai trò (Admin, Đào tạo, Khảo thí, Giảng viên, Giám thị, Sinh viên). Mật khẩu PBKDF2, khóa tạm khi sai nhiều lần, truy vấn tham số hóa.

NGHIỆP VỤ (8 phân hệ): người dùng; học phần; ngân hàng câu hỏi & đề (nhập .xlsx/.csv/.docx qua socket, tạo đề theo 50% dễ/30% TB/20% khó, vòng đời nháp→duyệt→khóa); kế hoạch, phòng, mã đề (trộn câu + đáp án, lưu ánh xạ đáp án theo mã đề), bàn giao đề; coi thi & làm bài; chấm điểm & phúc khảo (lưu vết); hồ sơ, audit log, xuất báo cáo (Server gửi file về Client qua socket).

TRỌNG TÂM — LÀM ĐẾN ĐÂU LƯU ĐẾN ĐẤY: mỗi lần sinh viên chọn đáp án, Client gửi SAVE_ANSWER {question_id, option_id, seq} ngay; Server UPSERT theo seq, commit, trả ack kèm remaining_sec. Client có hàng đợi lưu cục bộ, chỉ xóa khi có ack, gửi lại khi quá hạn, tự kết nối lại, SYNC_ANSWERS định kỳ 30 giây và sau khi nối lại. Vào lại bài khôi phục đúng đáp án + cờ phân vân + thời gian còn lại. Đồng hồ theo Server (end_at lưu DB). SUBMIT_EXAM idempotent. Scheduler của Server tự thu và chấm bài khi hết giờ dù Client đã mất kết nối. GET_EXAM_PAPER tuyệt đối không gửi is_correct. Giao diện có chỉ báo "Đã lưu lúc hh:mm:ss / Đang lưu / Mất kết nối – đang thử lại".

KIỂM THỬ: pytest cho giao thức, tỉ lệ đề (50→25/15/10, 30→15/9/6), chấm điểm, nộp trùng; kịch bản tắt Client/rút mạng/tắt Server; test tải 100 client; script check_no_web.py; hướng dẫn bắt gói Wireshark chứng minh chỉ có TCP.

SẢN PHẨM: mã nguồn theo cấu trúc common/ server/ client/ tests/ data/; schema.sql + seed; README chạy trên máy sạch; kịch bản demo 15 phút.
```

---

## Định nghĩa "Hoàn thành"

- [ ] Server hiển thị **IP + cổng** và log gói tin thời gian thực.
- [ ] Nhiều Client kết nối đồng thời từ các máy khác nhau trong LAN.
- [ ] Gửi được **chuỗi (JSON)** và **file** lên Server; Server xử lý và **trả kết quả**.
- [ ] **Mỗi lần chọn đáp án đều được lưu trên Server**; tắt Client/mất mạng không mất bài.
- [ ] Hết giờ Server tự thu bài; nộp trùng chỉ chấm một lần.
- [ ] Gói tin không chứa đáp án đúng; RBAC chặn đúng.
- [ ] Không có HTTP/HTTPS/API/microservice (script + Wireshark chứng minh).
- [ ] Báo cáo v4, slide, README, demo đã diễn tập.
