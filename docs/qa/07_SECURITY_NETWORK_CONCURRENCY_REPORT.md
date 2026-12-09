# Security, Network and Concurrency Report

## Executed evidence

| Area | Actual test | Result |
|---|---|---|
| Password storage | checked-in test verifies PBKDF2 hash and password verification | PASS |
| Login failures | test verifies lockout after 5 wrong attempts for account/IP case | PASS for tested case |
| SQL injection | test attempts username injection and expects invalid credentials | PASS for tested case |
| RBAC | test rejects unauthenticated request and student/ordinary lecturer legacy approval | PASS for tested cases |
| TCP framing | 10,000 randomized socketpair frames; split/joined and oversized frames | PASS |
| File transfer | 20 MB upload, invalid extension, corrupt checksum, report download over local TCP | PASS |
| Multiple writes | 20 threads × 15 audit inserts using temporary SQLite DB | PASS |
| Network load | 100 local TCP clients / 5,000 saves / 100 results | PASS at current test threshold |
| Real LAN/TLS sniffing | no capture or second host used | NOT RUN |
| Cross-role resource scope | no runtime negative probe | NOT RUN; code-path findings below |
| Simultaneous conflicting schedule writes | sequential tests only | NOT RUN |

## Confirmed source-path findings

### Results and answer-key access

`server\session_middleware.py` allows `GET_RESULT` and `STATS_SCORE` for `GIANG_VIEN`. `server\router.py` dispatches both to services without adding an ownership scope. `GradingArchiveService.get_result` accepts `student_id`/`exam_session_id` for all non-student actors and returns detail rows including `correct_option_id`; `stats_score` accepts only arbitrary session data. No course assignment predicate is applied. This is a P0 exam-integrity and student-data exposure finding (BUG-P0-01). Protocol reproduction was not run.

### Proctor session scope

`SESSION_LIST` is permitted to GIAM_THI. `SchedulingSecurityService.list_sessions(data)` has no actor parameter and uses `data.proctor_id` as its filter. The UI sends the logged-in user ID, but the Server cannot distinguish it from a forged ID. `SESSION_STATUS` is also allowed to GIAM_THI and routes only the requested session ID into `get_session_status`. This is a P1 authorization/scope defect (BUG-P1-02).

### Request queue scope

`LIST_PENDING_EXAMS` is allowed to KHOA and DAO_TAO. If a `status` is passed, `ExamWorkflowService.list_pending` directly queries that status; only the no-status branch restricts the status set per role. KHOA can therefore request the PĐT waiting queue. P2 finding BUG-P2-02.

### Cleartext TCP credentials

`SocketClient.login` places username/password in the JSON request; `common.protocol` encodes JSON into the custom TCP frame and no TLS wrapper is present in `client`/`server` source. The project explicitly documents no HTTP/TLS. On an untrusted or shared LAN, credentials and bearer tokens can be observed. This is an environment-dependent P1 risk, not a claim that a packet capture was performed (BUG-P1-08). Preserve TCP framing; evaluate TLS over the existing socket or require a trusted isolated network and strong non-demo credentials.

### Scheduling race windows

Room/proctor conflicts are read before the insert/update transaction. No unique database constraint reserves a room/proctor time interval. The tests verify sequential conflict behavior, not simultaneous requests. Race is a confirmed missing atomicity guard in code, while actual concurrent collision is not reproduced (BUG-P1-05).

## Negative-test items required

- Student requests another student's result and answer details.
- Lecturer requests arbitrary unpublished result and score statistics.
- Proctor supplies another proctor ID to `SESSION_LIST` and an unrelated session ID to `SESSION_STATUS`.
- KHOA supplies `status=CHO_PDT_DUYET` to list pending requests.
- Khảo thí creates plan for `DA_TAO_DE` papers before Head approval and uses unrelated same-subject approved exam ID.
- Simultaneous room/proctor conflict requests with barrier-synchronized clients.
- Session open duplicate/replay and student answer stale-sequence/replay.
- Role revocation/disabled account/session invalidation.

All such tests must use `tmp_path` databases and loopback sockets.
