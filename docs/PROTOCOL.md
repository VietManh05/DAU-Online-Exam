# Giao thức TCP DAU Online Exam

## Framing

Mỗi bản tin là một frame:

```text
[4 byte độ dài big-endian][1 byte loại frame][payload]
```

- Loại `0x01`: JSON UTF-8.
- Loại `0x02`: truyền file chunk.
- Độ dài tối đa 1 MB.
- Độ dài file chunk tối đa 64 KB.

## Bản tin JSON

Request:

```json
{"v":1,"req_id":"c-...","action":"LOGIN","token":null,"data":{"username":"sv001","password":"123456"}}
```

Response:

```json
{"v":1,"req_id":"c-...","status":"OK","code":0,"message":"OK","data":{}}
```

## Nhóm lệnh chính

| Nhóm | Action |
|---|---|
| Xác thực | `LOGIN`, `LOGOUT`, `CHANGE_PASSWORD` |
| Ngân hàng | `UPLOAD_BANK_BEGIN/CHUNK/END`, `QUESTION_*` |
| Duyệt kỳ thi | `CREATE_EXAM_REQUEST`, `LIST_PENDING_EXAMS`, `APPROVE_EXAM`, `REJECT_EXAM` |
| Tạo đề | `GENERATE_PAPERS`, `LIST_PAPERS`, `PREVIEW_PAPER`, `SEND_TO_KHAOTHI` |
| Lịch thi | `SCHEDULE_EXAM`, `ASSIGN_STUDENTS`, `MONITOR_ROOM` |
| Thi | `JOIN_WAITING_ROOM`, `START_EXAM`, `GET_EXAM_STATE`, `SAVE_ANSWER`, `HEARTBEAT`, `SUBMIT_EXAM` |
| Giám thị | `OPEN_EXAM`, `CLOSE_EXAM` |
| Kết quả | `GET_RESULT`, `PUBLISH_RESULTS`, `EXPORT_RESULTS`, `REPORT_EXPORT` |

## Lưu đáp án

`SAVE_ANSWER` nhận `exam_session_id`, `question_id`, `option_id`, `seq`. Server UPSERT theo `(submission_id, question_id)` và chỉ ACK khi lưu thành công. Payload đề cho sinh viên không chứa `is_correct` hoặc đáp án đúng.
