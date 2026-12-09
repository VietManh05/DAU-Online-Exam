# Test Execution Report

## Commands and outcomes

| ID | Command / setup | Result | Evidence / limits |
|---|---|---|---|
| QA-BASE-01 | Baseline run recorded before implementation follow-up. | **PASS: 24 passed in 21.53s** | Historical baseline; not the current suite result. |
| QA-NOWEB-01 | `python tests\check_no_web.py` | **PASS** | Output: `PASS: không có thư viện/giao thức web` |
| QA-LOAD-01 | `python -c "from tests.load_test import run_load_test; print(run_load_test(100))"` | **PASS** | 100 clients; 5,000 saves; average 87.65 ms; P95 162.03 ms; 16.19 s; 100 results. The test threshold is average <100 ms; P95 is reported, not gated. Setup now follows the official request-to-schedule flow. |
| QA-E2E-01 | `python -m pytest tests\test_exam_flow.py::test_full_exam_request_to_published_result_over_tcp -q` | **PASS** | Full request/bank/PDT/Khoa/paper/Trưởng Khoa/receipt/schedule/proctor-open/student-submit/result-approval/publication path, isolated SQLite DB and loopback TCP. |
| QA-LEGACY-01 | Negative TCP tests in `test_exam_flow.py` | **PASS** | Legacy direct exam actions return FORBIDDEN; requestless PLAN_CREATE returns INVALID_PARAM; neither creates a row. |
| QA-GUI-01 | Orca `status --json` and `computer capabilities --json` | **BLOCKED** | App/window is available, but `supports.input.background=false`; foreground interaction was not performed or authorized. |
| QA-LAN-01 | Physical multi-device LAN | **NOT RUN** | Only loopback/local sockets exercised; no separate machines/network were available for this audit |
| QA-RESTART-01 | Restart Server during acknowledged attempt | **NOT RUN** | Existing recovery test disconnects/reopens Client while the same Server process remains up |
| QA-E2E-GUI-01 | Entire workflow click-through from request through published result in GUI | **BLOCKED** | Loopback TCP E2E passes, but the GUI click-through is unavailable without foreground interaction |

## Checked-in test inventory

The actual collected suite is 35 tests:

| Test module | Cases | Outcome | Coverage summary |
|---|---:|---|---|
| `tests\test_protocol.py` | 6 | PASS | 10,000 frames, malformed JSON, split/joined frames, oversized frame, 20 MB file/checksum error, report download over TCP |
| `tests\test_bank_papers.py` | 5 | PASS | quota, paper generation, duplicate parser row, malformed DOCX result |
| `tests\test_exam_flow.py` | 10 | PASS | waiting room/paper gate, faculty-scoped Head and handover TCP paths, legacy/requestless negative tests, full request-to-published-result E2E, recovery and offline queue |
| `tests\test_exam_workflow.py` | 9 | PASS | request/bank/papers/head approval/handover, return/resubmit, migration/scope, request validation, notifications and selected-subject import |
| `tests\test_services.py` | 4 | PASS | 20-thread DB writes/backup, PBKDF2/lockout/SQLi/RBAC, 1000 question import, concurrent room/proctor conflicts and publish gate |
| `tests\load_test.py` | 1 | PASS | 100 simulated local TCP clients, 5,000 saves, 100 submissions/results through the official request-linked setup |

## Requested scenario coverage

| Scenario family | Status | Evidence / reason |
|---|---|---|
| Protocol framing, malformed JSON, oversized frames, file checksum | PASS (covered subset) | `test_protocol.py` |
| Unit/service workflow | PASS (covered subset) | `test_exam_workflow.py`, `test_services.py` |
| Waiting room and pre-open paper denial | PASS (covered subset) | `test_waiting_room_blocks_paper_before_proctor_open` |
| Student attempt persistence on Client reconnect | PASS (covered subset) | `test_save_answer_crash_recovery_idempotent_submit_and_no_answer_leak` |
| Offline answer queue sync | PASS (covered subset) | `test_offline_queue_sync_and_scheduler_auto_submit` |
| Server process restart | NOT RUN | no process restart test |
| Two simultaneous devices on same attempt | NOT RUN | no two-device conflict test |
| Session opening time boundaries / late-entry boundary | PASS (partial) | delayed proctor-open test exercises actual `opened_at`; all early/late boundary edges remain untested |
| Concurrent schedule reservation race | PASS (service-level subset) | `test_exam_lifecycle_codes_handover_conflict_and_archive` barrier-tests room/proctor reservations on a temporary DB; multi-process/LAN not tested |
| Unauthorized session/result scope | PASS (covered subset) | TCP tests deny forged/unassigned proctor reads and cross-student result access; broader policy matrix remains incomplete |
| Positive approve-results then publish | PASS (covered E2E) | `test_full_exam_request_to_published_result_over_tcp` verifies approval, publication and student visibility |
| All controls clicked / UI error handling | BLOCKED | see `04_UI_SCREEN_BUTTON_INVENTORY.md` |
| Full 42-case acceptance suite | NOT RUN | 35 checked-in tests run; several requested GUI/network/restart cases remain blocked or absent |

## Test result interpretation

Tests were added/updated during the implementation follow-up. PASS above means the named command executed and returned success; untested workflows remain explicitly NOT RUN/BLOCKED.

## Current implementation follow-up

| Follow-up check | Actual result | Limits |
|---|---|---|
| `python -m pytest tests\test_exam_workflow.py tests\test_exam_flow.py -q` | **8 passed** | Ran after adding request-linked paper checks and lecturer result/statistics denial; before the later opening-time and concurrency additions |
| Delayed proctor-open test | **1 passed**, then assigned-proctor plus delayed-open pair **2 passed** | Loopback/temp DB only; verifies a student can join within grace measured from actual `opened_at` even when the scheduled time is already beyond that grace |
| Current full suite, `pytest.main(['-q'])` with archive/export dirs redirected to a temporary directory | **35 passed in 25.99s** | Includes the full TCP E2E and negative legacy/requestless-plan tests |
| Current changed-source compilation and `git diff --check` | **PASS** | `python -m compileall -q client server tests`; diff check clean (Git only reports configured LF/CRLF normalization warnings) |
| Current TCP-only check | **PASS** | `python tests\check_no_web.py` |
| GUI click-through of workflow, waiting-room and request edit dialogs | **BLOCKED** | Capability reports background input unavailable; no foreground action was taken |

**Test-output note:** An earlier unredirected `pytest -q` run refreshed `data\archives\archive_session_1.zip`, `data\exports\bang_diem_ca_1_LTM.csv`, and `data\exports\import_errors_1_1650f214.csv`. They were left untouched; subsequent full-suite validation redirected archive/export outputs to a temporary directory. The live `data\exam.db` was not used by tests.

The implementation follow-up has a full-suite PASS for the current checked-in tests, but GUI, LAN, Server restart, two-device recovery and several policy-sensitive flows remain NOT RUN/BLOCKED. Production changes were made only after the user requested continuation beyond the original audit-only stage.
