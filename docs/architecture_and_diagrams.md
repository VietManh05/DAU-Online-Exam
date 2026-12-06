# Sơ đồ Kiến trúc & Tuần tự — Hệ thống Thi Trắc Nghiệm DAU

## 1. Sơ đồ triển khai (Client – Server trong mạng LAN)

```mermaid
flowchart LR
    C1["Máy Sinh viên (Tkinter Client)<br/>local_queue + socket_client"]
    C2["Máy Giám thị (Tkinter Client)<br/>Giám sát ca thi"]
    C3["Máy Giảng viên / Khảo thí<br/>Upload .xlsx/.docx · Tải báo cáo"]

    S["MÁY SERVER (Python Monolith)<br/>IP LAN: 192.168.x.x : 5000<br/>Server Dashboard (IP/Port/Log)<br/>socket_server (1 thread/client)<br/>session_middleware + router + 5 services<br/>scheduler (tự thu bài + backup)"]
    DB[("SQLite WAL<br/>data/exam.db")]

    C1 -- "TCP Raw Socket :5000<br/>Framing [4B len][1B type][payload]" --> S
    C2 -- "TCP Raw Socket :5000" --> S
    C3 -- "TCP Raw Socket :5000" --> S
    S --> DB
```

---

## 2. Sơ đồ tuần tự: Đăng nhập (`LOGIN`)

```mermaid
sequenceDiagram
    participant C as Client (Tkinter)
    participant S as SocketServer
    participant M as UserService / SessionManager
    participant DB as SQLite (WAL)

    C->>S: Frame 0x01: {"action":"LOGIN","data":{"username","password"}}
    S->>M: Kiểm tra brute-force lockout (5 lần / 10 phút)
    M->>DB: SELECT user + role (truy vấn tham số hóa)
    M->>M: verify_password (PBKDF2-HMAC-SHA256 + compare_digest)
    M->>M: Tạo token, đá phiên cũ (nếu có) + ghi audit_logs
    M-->>S: {"token","user","server_time"}
    S-->>C: Frame 0x01: {"status":"OK","code":0,"data":{...}}
```

---

## 3. Sơ đồ tuần tự: Làm đến đâu lưu đến đấy (`SAVE_ANSWER` + `local_queue`)

```mermaid
sequenceDiagram
    participant UI as Sinh viên (ExamRoomUI)
    participant Q as PendingAnswerQueue (Client)
    participant S as SocketServer / ExamExecService
    participant DB as SQLite (WAL, sync=FULL)

    UI->>Q: Chọn đáp án câu k -> enqueue_answer(qid, opt_id, seq)
    Q->>Q: Ghi tạm ~/.dau_exam/pending_*.json
    Q->>S: Frame 0x01: SAVE_ANSWER {question_id, option_id, seq}
    S->>DB: BEGIN IMMEDIATE -> Kiểm tra giờ & IN_PROGRESS -> UPSERT nếu seq mới hơn -> COMMIT
    DB-->>S: OK
    S-->>Q: {"status":"OK","data":{"saved_seq":seq,"remaining_sec":...}}
    Q->>Q: Xóa khỏi hàng đợi khi nhận ack
    Q-->>UI: Cập nhật "✔ Đã lưu lúc hh:mm:ss" + đồng bộ đồng hồ
```

---

## 4. Sơ đồ tuần tự: Nộp bài idempotent (`SUBMIT_EXAM`)

```mermaid
sequenceDiagram
    participant C as Client
    participant S as ExamExecService
    participant G as GradeInTx
    participant DB as SQLite

    C->>S: SUBMIT_EXAM {exam_session_id, pending_answers}
    S->>DB: BEGIN IMMEDIATE
    alt Đã SUBMITTED hoặc AUTO_SUBMITTED
        S->>DB: SELECT results cũ
        S-->>C: {"already_submitted": true, "score": ...}
    else Đang IN_PROGRESS
        S->>DB: Bù đáp án thiếu -> UPDATE status='SUBMITTED' WHERE status='IN_PROGRESS'
        S->>G: Chấm theo ánh xạ mã đề -> INSERT results
        S->>DB: COMMIT
        S-->>C: {"already_submitted": false, "status":"SUBMITTED", ...}
    end
```

---

## 5. Sơ đồ tuần tự: Truyền file theo khối (`FILE_BEGIN` -> `0x02` -> `FILE_END`)

```mermaid
sequenceDiagram
    participant C as Client
    participant S as SocketServer / FileTransferManager

    C->>C: Tính kích thước & SHA-256 file nguồn
    C->>S: Frame 0x01: FILE_BEGIN {name, size, sha256, purpose, params}
    S->>S: Kiểm tra đuôi file, dung lượng <= 20MB, đường dẫn an toàn
    S-->>C: Frame 0x01: OK {transfer_id, chunk_size: 65536}
    loop Từng khối 64 KB
        C->>S: Frame 0x02: [transfer_id 4B][offset 8B][chunk <= 64KB]
        S->>S: Ghi vào data/uploads/*.part
    end
    C->>S: Frame 0x01: FILE_END {transfer_id}
    S->>S: Kiểm tra kích thước & SHA-256 -> xử lý nghiệp vụ (1 transaction)
    S-->>C: Frame 0x01: OK {imported, error_count, errors}
```
