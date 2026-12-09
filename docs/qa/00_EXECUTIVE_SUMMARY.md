# DAU Online Exam — Full System QA Audit

> **Current working-tree update (2026-12-09):** This report's audit findings below describe the earlier audit snapshot. Follow-up code now scopes Head approval and proctor reads, denies legacy direct exam lifecycle commands, requires request-linked accepted handover for planning, supports returned-request edits, and moves waiting-room polling off the Tk thread. The request-to-published-result TCP E2E and legacy/requestless negative TCP tests pass. The current isolated full suite reports **35 passed**. Release status remains **NOT READY**: GUI click-through, physical LAN/TLS deployment, Server restart and two-device recovery are not verified. See `09_IMPLEMENTATION_TASK_BACKLOG.md` and `10_RELEASE_READINESS.md` for current details.

**Audit date:** 2026-12-09 (+07:00)  
**Repository baseline:** `main`, commit `f9eee42` (`Add backlog P0 negative and waiting-room tests`)  
**Working-tree changes:** implementation changes and QA documents remain uncommitted. The current continuation disables legacy direct exam commands and requestless planning, removes their stale UI handlers, and adds a full TCP E2E test.  
**Disposition:** **NOT READY** (GUI, physical LAN and process-restart recovery remain unverified)

## Executive result

The audited baseline was green, but it did not demonstrate a complete university exam workflow or safe release. Four high-impact issues were confirmed at the recorded baseline: lecturers could request results containing answer keys without course scoping; Khảo thí could create a plan for a request whose papers were still pending Trưởng Khoa approval; Trưởng Khoa's primary approval UI requested a queue action denied by Server RBAC; and proctor session-list/status handlers trusted an untrusted client-supplied scope. Follow-up implementation adds scoped authorization, explicit handover receipt and request-linked planning, returned-request editing, async waiting-room polling, and legacy-path retirement. A full workflow E2E now passes over loopback TCP. The system remains **NOT READY** because GUI, physical LAN, transport security, and restart/two-device recovery remain unverified.

| Executed check | Actual result |
|---|---|
| Baseline full pytest suite, isolated database and redirected archive/export outputs | **24 passed**, 0 failed, 21.53 s |
| Current working-tree full pytest suite, with archive/export outputs redirected to a temporary directory | **35 passed**, 0 failed, 25.99 s |
| `python tests\check_no_web.py` | **PASS** |
| `python -m tests.load_test` | **100 clients**, 5,000 answer saves, 100 results; measured average save 87.65 ms, P95 162.03 ms, 16.19 s total; suite threshold checks average <100 ms |
| Full TCP request-to-published-result E2E | **PASS**: `test_full_exam_request_to_published_result_over_tcp` |
| Legacy direct exam and requestless-plan negative tests | **PASS**: actions denied; no new exam/plan is created |
| Full GUI click-through by role | **BLOCKED**: Orca reports `supports.input.background=false`; foreground interaction was not authorized |
| Full multi-device LAN E2E | **NOT RUN** |
| Server-process restart recovery | **NOT RUN** |
| Two-device takeover/stale-write recovery | **NOT RUN** |

`35 passed` covers the checked-in suite only. It does not mean all 42 requested scenarios, all screens, or every button passed.

## Release blockers

- **P0, partially addressed:** lecturer result/statistics access is now denied at middleware and service boundaries; lecturer course-level grade access still needs an approved policy/scope.
- **P0, addressed in current code/tests:** `PLAN_CREATE` requires a request and exact approved, received paper/exam linkage; a TCP negative test proves a requestless plan is rejected without a DB insert.
- **P1, addressed in current code/tests:** Trưởng Khoa queue/detail/actions are faculty-scoped; proctor session reads are assignment-scoped; returned requests can be edited; room/proctor reservation checks are transactional.
- **P1, addressed in current code/tests:** the full request → PDT → Khoa → Trưởng Khoa → Khảo thí receipt/schedule → proctor-open → student submit → result approval/publication flow passes over loopback TCP.
- **P1, still open:** cleartext TCP requires a deployment threat-model decision and either TLS or an enforced trusted-network policy.

Follow-up changes and test evidence are tracked in `05_TEST_CASES_AND_RESULTS.md`; unresolved items are also listed in `08_BUG_BACKLOG.md` and `09_IMPLEMENTATION_TASK_BACKLOG.md`.

See `08_BUG_BACKLOG.md` and `09_IMPLEMENTATION_TASK_BACKLOG.md` for reproduction steps, evidence, dependencies and acceptance criteria.

## Scope and limits

Python 3.15.2, Tk 9.0 and a 1920x1080 display were available. The project database `data\exam.db` and its WAL files existed; the audit did not open, seed, migrate, or modify that database. The automated test suite uses temporary databases; archive/export destinations were redirected to a temporary directory for the baseline run. All observed socket tests used localhost, not a physical LAN or second device.

The GUI's role screens and controls were statically inventoried, but not clicked because Orca background input is unavailable and foreground interaction was not authorized. No screenshot evidence is claimed. Physical LAN, process restart, and two-device recovery were not run. The GUI blocker is recorded in `10_RELEASE_READINESS.md`.
