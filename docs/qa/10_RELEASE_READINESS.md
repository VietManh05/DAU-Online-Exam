# Release Readiness Checklist

**Current status: NOT READY.** A checked box means there is runtime evidence in this audit; static code alone does not count.

- [ ] Lecturer creates a complete request; required-field validation verified.
- [ ] PDT approves/returns/rejects with history and reason.
- [ ] Lecturer edits returned request and resubmits modified values.
- [ ] Lecturer bank is linked to correct request/course and source/version.
- [ ] Khoa builds papers only from linked bank.
- [ ] Trưởng Khoa can load queue, inspect version and approve/return.
- [ ] No active Trưởng Bộ môn role or legacy flag-based approval.
- [x] No active client legacy direct-create/edit/review path; legacy protocol commands are denied at middleware/service.
- [x] Requestless plans are rejected; only the exact approved and received request paper can be scheduled.
- [x] Handover receipt preserves assigned recipient and exact approved paper linkage.
- [x] Requested duration is propagated to schedule and checked against approved request.
- [ ] Khảo thí alone can schedule/assign; DAO UI matches Server permissions.
- [ ] Room/proctor/candidate conflicts are safe under concurrent requests.
- [x] Student waiting-room/paper gate for tested pending/open localhost path.
- [x] Assigned proctor opens the seeded session in covered integration path.
- [ ] Opening-window early/late edges and simultaneous open tested.
- [x] Server-ACKed answers persist and client reconnect resumes same attempt in covered test.
- [x] Offline answer queue sync and scheduler auto-submit pass in covered test.
- [x] Automated server stop/recreate with a fresh DatabaseManager preserves acknowledged answer, same attempt_id, sequence and session deadline over TCP.
- [ ] Two-device takeover and stale-write policy tested.
- [x] Repeated submit is idempotent in covered integration test.
- [x] Positive result-approval-then-publication E2E and student visibility verified over loopback TCP.
- [ ] Lecturer and proctor resource scoping verified at Server.
- [x] TCP framing, malformed payload and oversized frame suite passes.
- [x] No-web/TCP-only script passes.
- [x] Current 100-client load test: 100 clients, 5,000 saves, 100 results; average 66.25 ms, P95 105.32 ms, total 15.15 s. SAVE_ANSWER average threshold <100 ms passed after raising SQLite WAL autocheckpoint interval while retaining `synchronous=FULL`.
- [ ] TLS/trusted-LAN security decision implemented and documented.
- [ ] Every UI control has been clicked and traced to Server/DB/UI outcome.
- [x] Automated Tk widget smoke: login/logout buttons invoke successfully and all eight demo roles render their workspace over TCP with zero Tk callback errors. This does not verify visual layout or every screen control.
- [ ] Physical LAN/multiple-machine test completed.
- [ ] All high-impact bugs in `08_BUG_BACKLOG.md` closed with regression evidence.
- [ ] README/demo/progress match actual verified behavior.

## Blockers and residual risk

1. GUI click-through is blocked because Orca reports `supports.input.background=false`; no foreground action was taken.
2. LAN smoke client was exercised against an isolated server bound to Wi-Fi IPv4 `192.168.1.221` and passed. A discovered neighbor `192.168.1.118` timed out and did not accept TCP port 5000, so no second-device LAN path or packet capture was available. Two-device takeover/stale-write policy remains unverified.
3. Per-role Tk login/logout callback and workspace-render smoke passed for ADMIN, DAO_TAO, GIANG_VIEN, KHOA, TRUONG_KHOA, KHAO_THI, GIAM_THI and SINH_VIEN with zero callback errors. Visual review and every individual control remain unverified because the app window could not be brought to foreground.
4. Existing `data\exam.db` and associated WAL files were deliberately left untouched; no migration/seed validation against a copy of that actual database was run.
5. Current automated suite: 36 passed, including the new server restart recovery regression. It does not cover all requested TC01–TC42 scenarios.

## Pending on-site acceptance steps

1. Start the Server on the target machine and permit inbound TCP 5000 on the trusted/private LAN.
2. From a second machine on the same LAN, run `python -m tools.lan_smoke_client <server-lan-ip> --port 5000`; record output and Server Dashboard connection log.
3. Launch `python -m client.main_client` on that second machine, sign in with the assigned test account, complete a disposable exam flow, and capture screenshots plus Server/DB evidence.
4. Repeat a live attempt across two physical devices to validate takeover/stale-write behavior. Do not reuse production accounts or exam records.
5. Review each role workspace visually and exercise every listed control; attach screenshots and request/DB evidence to the control inventory.

## Exit criteria

Do not change status to READY until P0/P1 tasks have regression tests, direct unauthorized TCP requests are denied, GUI/Server/DB integration is demonstrated on an isolated environment, and the full release checklist has evidence for every check.
