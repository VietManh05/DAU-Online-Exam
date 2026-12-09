# Phase 3 — Role & Permission Matrix (Server RBAC vs UI)

## 1. Runtime Verified TCP RBAC Probe (`ACTION_PERMISSIONS` + Service Layer)

Legend: `ALLOW` (server permitted), `ALLOW_RBAC(err)` (passed RBAC middleware; failed later param/state validation), `DENY(1003)` (`ERR.FORBIDDEN` from middleware/service), `NOT_VERIFIED` (not probed via TCP in this run; inspected from `session_middleware.py`).

| TCP Action | Target Role(s) | `ADMIN` | `DAO_TAO` | `KHOA` | `TRUONG_KHOA` | `KHAO_THI` | `GIANG_VIEN` | `GIAM_THI` | `SINH_VIEN` | Discrepancy / Risk |
|---|---|---|---|---|---|---|---|---|---|---|
| `USER_CREATE` | `ADMIN` | ALLOW_RBAC(1001) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | OK |
| `USER_LIST` | `ADMIN`, `DAO_TAO`, `KHAO_THI` | ALLOW | ALLOW | DENY | DENY | ALLOW | DENY | DENY | DENY | OK (from `ACTION_PERMISSIONS`) |
| `STUDENT_IMPORT_FILE` (`STUDENT_IMPORT`) | `ADMIN`, `DAO_TAO` | ALLOW | ALLOW | DENY | DENY | DENY | DENY | DENY | DENY | UI only exposes button to `ADMIN` (`AdminUsersFrame`) |
| `SUBJECT_CREATE` | `DAO_TAO` | DENY(1003) | ALLOW_RBAC(1001) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | OK |
| `SUBJECT_LIST` | `ADMIN`, `DAO_TAO`, `KHAO_THI`, `GIANG_VIEN` | ALLOW | ALLOW | **DENY(1003)** | **DENY(1003)** | ALLOW | ALLOW | DENY | DENY | **BUG:** `ExamBuilderFrame` calls `SUBJECT_LIST` for `KHOA` and `TRUONG_KHOA` -> popup 1003 |
| `CREATE_EXAM_REQUEST` | `GIANG_VIEN` | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | ALLOW_RBAC(1001) | DENY(1003) | DENY(1003) | **BUG (UI):** `ExamBuilderFrame` renders `"Tạo yêu cầu"` button for `DAO_TAO` |
| `UPDATE_EXAM_REQUEST` / `RESUBMIT_EXAM_REQUEST` | `GIANG_VIEN` (owner) | DENY | DENY | DENY | DENY | DENY | ALLOW (owner) | DENY | DENY | Verified in `test_returned_request_can_be_edited_and_resubmitted_over_tcp` |
| `LIST_PENDING_EXAMS` | `DAO_TAO`, `KHOA`, `TRUONG_KHOA` | DENY | ALLOW | ALLOW | ALLOW (`DA_TAO_DE` + faculty scope) | DENY | DENY | DENY | DENY | `KHOA` sees `CHO_PDT_DUYET` too |
| `APPROVE_EXAM` | `DAO_TAO`, `KHOA`? | DENY(1003) | ALLOW_RBAC(1001) | **ALLOW_RBAC(1001)** | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | `KHOA` sets `khoa_by` on `DA_DUYET` |
| `REJECT_EXAM` | `DAO_TAO` | DENY | ALLOW | **ALLOW (BUG!)** | DENY | DENY | DENY | DENY | DENY | **BUG:** Verified `khoa01` can reject request in `CHO_PDT_DUYET` before PDT! |
| `GENERATE_PAPERS` | `KHOA` | DENY(1003) | DENY(1003) | ALLOW_RBAC(1001) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | OK |
| `SUBMIT_PAPERS_FOR_APPROVAL` | `KHOA` | DENY | DENY | ALLOW | DENY | DENY | DENY | DENY | DENY | OK |
| `APPROVE_PAPERS` / `RETURN_PAPERS` | `TRUONG_KHOA` (scoped) | DENY(1003) | DENY(1003) | DENY(1003) | ALLOW (scoped) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | Verified faculty scope in `test_head_approval_queue_is_available_over_tcp_and_scoped` |
| `SEND_TO_KHAOTHI` | `KHOA` | DENY(1003) | DENY(1003) | ALLOW_RBAC(1001) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | Blocks unapproved papers (`ERR 2007`) |
| `HANDOVER_ACCEPT` | `KHAO_THI` | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | ALLOW_RBAC(1001) | DENY(1003) | DENY(1003) | DENY(1003) | OK |
| `PLAN_CREATE` | `KHAO_THI` | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | ALLOW_RBAC(2007) | DENY(1003) | DENY(1003) | DENY(1003) | OK |
| `ROOM_ASSIGN` | `KHAO_THI` | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | ALLOW_RBAC(1001) | DENY(1003) | DENY(1003) | DENY(1003) | **BUG (UI):** Button is in `DAO_TAO` UI, missing from `KHAO_THI` UI |
| `CANDIDATE_IMPORT` | `KHAO_THI` | DENY | DENY | DENY | DENY | ALLOW | DENY | DENY | DENY | **BUG (UI):** Button is in `DAO_TAO` UI, missing from `KHAO_THI` UI |
| `PROCTOR_ASSIGN` | `KHAO_THI` | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | ALLOW_RBAC(1001) | DENY(1003) | DENY(1003) | DENY(1003) | **BUG (UI):** Button is in `DAO_TAO` UI, missing from `KHAO_THI` UI |
| `SESSION_LIST` | `ADMIN`, `DAO_TAO`, `KHAO_THI`, `GIAM_THI` | ALLOW | ALLOW | **DENY** | **DENY** | ALLOW | **DENY** | ALLOW (scoped) | DENY | **BUG (UI):** Called on init by `KHOA`, `TRUONG_KHOA`, `GIANG_VIEN` |
| `SESSION_OPEN` | `GIAM_THI` (assigned) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | ALLOW_RBAC(1001) | DENY(1003) | Verified unassigned proctor denied `1003` |
| `CLOSE_EXAM` | `GIAM_THI`, `KHAO_THI` | DENY | DENY | DENY | DENY | **PARTIAL/DENY(1003)** | DENY | ALLOW (assigned) | DENY | **BUG:** Middleware grants `KHAO_THI`, `close_session` denies `KHAO_THI` when `proctor_id != user_id` |
| `INCIDENT_LOG` | `GIAM_THI` (assigned) | DENY | DENY | DENY | DENY | DENY | DENY | **ALLOW (any session!)** | DENY | **BUG:** Unassigned proctor `gt02` allowed to log incident on session 1 |
| `JOIN_EXAM` | `SINH_VIEN` | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | ALLOW_RBAC(2004) | Blocks unstarted / non-registered student |
| `GET_RESULT` | `SINH_VIEN`, `KHAO_THI` | DENY | DENY | DENY | DENY | ALLOW | DENY(1003) | DENY | ALLOW (own published) | Verified `gv01` denied `1003` |
| `APPROVE_RESULTS` / `PUBLISH_RESULTS` | `KHAO_THI` | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | ALLOW_RBAC(1001) | DENY(1003) | DENY(1003) | DENY(1003) | `seed.py` pre-publishes session 1 (`results_published=1`) |
| `STATS_SCORE` | `KHAO_THI` | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | ALLOW_RBAC(1001) | DENY(1003) | DENY(1003) | DENY(1003) | **BUG (UI):** `StaffResultFrame` calls it for `GIANG_VIEN` |
| `REVIEW_PROCESS` | `KHAO_THI`, `GIANG_VIEN` (scoped) | DENY | DENY | DENY | DENY | ALLOW | **ALLOW (unscoped!)** | DENY | DENY | **BUG (P0):** Verified `gv02` can alter any student's score |
| `ARCHIVE_BUILD` | `ADMIN`, `DAO_TAO`, `KHAO_THI` | ALLOW | ALLOW | **DENY** | **DENY** | ALLOW | DENY | DENY | DENY | **BUG:** Can archive `PENDING`/`OPEN` sessions; UI exposes tab to `KHOA` & `TRUONG_KHOA` |
| `AUDIT_LIST` | `ADMIN`, `DAO_TAO`, `KHAO_THI` | ALLOW | ALLOW | **DENY(1003)** | **DENY(1003)** | ALLOW | DENY(1003) | DENY(1003) | DENY(1003) | **BUG (UI):** `ReportAuditFrame` calls it on init for `KHOA` & `TRUONG_KHOA` |
| `EXAM_CREATE` / `UPDATE` / `SUBMIT_REVIEW` / `APPROVE` / `REJECT` / `HANDOVER_CONFIRM` | Retired (`set()`) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | DENY(1003) | Retired cleanly |

## 2. Role Verification Summary (Against Target University Model)

- **`TRUONG_BO_MON` removal:** No role `TRUONG_BO_MON` in `common/constants.py`, `server/seed.py`, or `server/session_middleware.py`. However, legacy column `is_head_of_dept` still exists in `schema.sql`, `user_service.py`, `session_middleware.py`, and **is still `1` on `gv01` inside `data/exam.db`**.
- **`DAO_TAO` vs `KHAO_THI` separation:** Enforced on Server (`ACTION_PERMISSIONS`), **broken in UI** (`TrainingOrganizationFrame` still carries `KHAO_THI` scheduling controls for `DAO_TAO`; `ExamOfficeFrame` lacks them).
- **`KHOA` vs `TRUONG_KHOA` separation:** Enforced for paper approval (`APPROVE_PAPERS`, `RETURN_PAPERS` = `TRUONG_KHOA` only, faculty-scoped), **broken in UI** (login popups + no paper preview + `GENERATE_PAPERS` wipes history + `AdminUsersFrame` clears `lecturers.faculty`).
