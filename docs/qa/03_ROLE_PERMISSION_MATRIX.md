# Role and Permission Matrix

Legend: `ALLOW` = present in `ACTION_PERMISSIONS`; `DENY` = not allowed by the middleware; `PARTIAL` = allowed but no actor/resource scope is enforced in the service path; `NOT VERIFIED` = no runtime role test. UI availability is separate from Server authorization.

| Action | GIANG_VIEN | DAO_TAO | KHOA | TRUONG_KHOA | KHAO_THI | GIAM_THI | SINH_VIEN | ADMIN | Evidence / note |
|---|---|---|---|---|---|---|---|---|---|
| Create exam request | ALLOW | DENY | DENY | DENY | DENY | DENY | DENY | DENY | middleware 62; service 104 |
| List own requests | ALLOW | DENY | DENY | DENY | DENY | DENY | DENY | DENY | middleware 63 |
| Return request | DENY | ALLOW | DENY | DENY | DENY | DENY | DENY | DENY | middleware 64; service role guard |
| Resubmit request | ALLOW | DENY | DENY | DENY | DENY | DENY | DENY | DENY | ownership checked; no edit action |
| List pending requests | DENY | ALLOW | PARTIAL | DENY | DENY | DENY | DENY | DENY | middleware 66; arbitrary `status` accepted by service |
| Approve request | DENY | ALLOW | ALLOW (second stage) | DENY | DENY | DENY | DENY | DENY | middleware 67; KHOA sets `khoa_by` without a distinct state |
| Generate papers | DENY | DENY | ALLOW | DENY | DENY | DENY | DENY | DENY | middleware 69 |
| List/preview papers | DENY | DENY | PARTIAL | DENY | PARTIAL | DENY | DENY | DENY | middleware 70–71; no organization scope; excludes TRUONG_KHOA |
| Approve/return papers | DENY | DENY | DENY | ALLOW | DENY | DENY | DENY | DENY | middleware 74–75; UI queue load is denied |
| Send papers to Khảo thí | DENY | DENY | ALLOW | DENY | DENY | DENY | DENY | DENY | middleware 72; service requires APPROVED papers |
| Create plan/assign room/proctor | DENY | DENY | DENY | DENY | ALLOW | DENY | DENY | DENY | middleware 102,104,113; DAO UI still displays schedule buttons |
| List sessions | ALLOW | ALLOW | DENY | DENY | ALLOW | ALLOW | DENY | ALLOW | middleware 110; `proctor_id` filter is client supplied |
| Monitor session status | DENY | ALLOW | DENY | DENY | ALLOW | ALLOW | DENY | DENY | middleware 115; router/service receive no actor scope |
| Open session | DENY | DENY | DENY | DENY | DENY | ALLOW | DENY | DENY | middleware 114; service checks assignment and time |
| Join, fetch paper, save, submit | DENY | DENY | DENY | DENY | DENY | DENY | ALLOW | DENY | middleware 119–125; ownership/state checks present |
| Get result | PARTIAL | DENY | DENY | DENY | ALLOW | DENY | ALLOW | DENY | middleware 128; lecturer can read arbitrary result details |
| Score statistics | PARTIAL | DENY | DENY | DENY | ALLOW | DENY | DENY | DENY | middleware 131; service takes no actor |
| Approve/publish results | DENY | DENY | DENY | DENY | ALLOW | DENY | DENY | DENY | middleware 129–130; only negative publication gate tested |
| Notification list/read | ALLOW | ALLOW | ALLOW | ALLOW | ALLOW | ALLOW | ALLOW | ALLOW | all roles; persistent service test passes |

## Confirmed authorization/scope defects

1. `GET_RESULT` grants `GIANG_VIEN`; `GradingArchiveService.get_result` accepts arbitrary `student_id` and `exam_session_id` for any non-student role and returns `correct_option_id`. There is no course/ownership check. **P0**, see BUG-P0-01.
2. `SESSION_LIST` takes `proctor_id` from request data and the service has no actor parameter. A Giám thị can request another proctor's rows. `SESSION_STATUS` similarly receives only the requested session ID. **P1**, BUG-P1-02.
3. KHOA can use `LIST_PENDING_EXAMS` with `status="CHO_PDT_DUYET"` and the explicit status branch returns that queue. This is inconsistent with the default KHOA filter. **P2**, BUG-P2-02.
4. TRUONG_KHOA is excluded from `LIST_PENDING_EXAMS`, `LIST_PAPERS` and `PREVIEW_PAPER`; `_process_papers_for_approval` starts by calling the first action. **P1**, BUG-P1-01.
5. No `TRUONG_BO_MON` role constant/seed/permission was found. `is_head_of_dept` remains a legacy schema/session/user field but is not used by current approval authorization. Static search only; live DB role rows were not inspected.

## Test evidence and gaps

The suite tests unauthenticated access and denies student/ordinary lecturer legacy paper approval. It does not test the result/session scope defects, forged owner IDs across all actions, disabled-session tokens, Khoa reading the PĐT queue, or the Trưởng Khoa UI queue path. Tests for these cases are mandatory before closing the related tasks.
