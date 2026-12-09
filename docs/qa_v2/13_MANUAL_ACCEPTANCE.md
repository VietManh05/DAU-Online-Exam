# Manual GUI and LAN acceptance

**Status:** `PARTIAL` — localhost GUI login smoke only; role workflow and physical LAN steps remain `NOT RUN`.
**Environment:** disposable seeded database, demo accounts only.  
**Evidence rule:** record date, machine/role, outcome, and screenshot or server/DB trace for each checked item. Do not use production accounts or exam records.

## GUI click-through across all eight roles

- [ ] **Quản trị:** inspect account and role management; change a disposable test account's role/scope and verify the resulting permission and audit record.

- [ ] **Giảng viên:** first-login password change; create request; import/verify bank; submit; inspect status and notifications.
- [ ] **Phòng Đào tạo:** review request; approve and separately return/reject a disposable request; verify reason/history and recipient notifications.
- [ ] **Khoa:** generate papers from the approved request; inspect paper count/version; submit for approval; verify old versions remain visible after regeneration.
- [ ] **Trưởng Khoa:** open every paper preview before approval; return a disposable paper set and verify the Khoa notification.
- [ ] **Khảo thí:** accept handover; create the linked plan/session; assign room, candidates, proctor, and exam codes; lock configuration; inspect notifications.
- [ ] **Giám thị:** open only the assigned session; inspect status/candidate list; log an incident; close the session; confirm student notification and auto-submit behavior.
- [ ] **Sinh viên:** confirm waiting-room state before open; start after proctor open; answer and flag questions; see save ACK; reconnect/resume; submit; verify result remains hidden until publication.
- [ ] **Results/review:** publish from Khảo thí; verify student visibility; submit a review request as that student; resolve it as Khảo thí; verify decision notification and final score.
- [ ] **Role boundaries:** for each workspace, confirm only allowed controls are shown and no unexpected permission popup appears during normal use.
- [ ] **Async lifecycle:** close a window while a background request is pending; confirm no Tcl/thread traceback and no callback to destroyed widgets.

For `python -m server.seed`, accounts start with `123456` and require a first-login password change to at least 8 characters. For `python tools/seed_demo_data.py --reset`, accounts start with `Dau@12345` and do not require a password change. Use only one seed path, and record disposable test passwords outside this report; never record passwords in screenshots or evidence logs.

## Physical two-machine LAN acceptance

- [ ] On the server machine, start the Server Dashboard and record its displayed LAN IP and TCP port.
- [ ] From a second physical machine on the same approved network, run `python -m tools.lan_smoke_client <server-lan-ip> --port 5000`; record the `GET_SERVER_INFO` result and the matching Server Dashboard connection entry.
- [ ] Start the Client GUI on the second machine, connect to the displayed server endpoint, and complete one disposable exam workflow through save/resume/submit.
- [ ] Confirm the second client appears in the server dashboard and verify the resulting attempt and result in the disposable database.
- [ ] Repeat a live attempt across two physical devices to confirm takeover/stale-write behavior; record which client retains the active session and that no acknowledged answer is lost.

## Result log

| Date | Machine(s) | Role or LAN step | Outcome | Evidence path / notes |
|---|---|---|---|---|
| 2026-12-09 | Localhost, disposable DB | Login smoke: ADMIN, GIANG_VIEN, DAO_TAO, KHAO_THI, GIAM_THI, SINH_VIEN | `PARTIAL` — process/window and `LOGIN_SUCCESS` audit entries observed; no password-change completion or business workflow evidence | `C:\Users\ACER\AppData\Local\Temp\dau_exam_gui_acceptance\gui_demo.db`; no screenshot captured |
| — | — | KHOA/TRUONG_KHOA workflow, full role click-through, notifications, two-machine LAN | `NOT RUN` | — |

Release stays `NOT READY` until the GUI and two-machine LAN sections have evidence and all unexpected failures are resolved.
