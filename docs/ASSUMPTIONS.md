# Assumptions and current product scope

**Reviewed:** 2026-12-09 against `README.md`, `docs/DEMO_SCRIPT.md`, protocol, services, schema, and current regression tests.

## Product and workflow assumptions

- The application remains a Windows desktop Client/Server system: Python, Tkinter, framed TCP JSON, and SQLite. The client does not use HTTP/HTTPS or web frameworks. Optional question classification makes a separate server-side HTTPS request to its configured AI provider.
- The seven roles are `ADMIN`, `DAO_TAO`, `GIANG_VIEN`, `KHOA`, `TRUONG_KHOA`, `KHAO_THI`, `GIAM_THI`, and `SINH_VIEN`. `is_head_of_dept` is legacy data and does not grant the Trưởng Khoa role.
- A lecturer creates and submits a request in one action. `NHAP` is used for requests returned for correction; there is no separate draft-submit workflow in the documented product flow.
- A request’s approved question count, paper count, and duration are authoritative for generation and handover. Paper regeneration creates a new version and preserves old versions for audit.
- Khảo thí creates the plan, rooms/sessions, candidate registrations, and proctor assignments. The student sees a session after registration, in the waiting room; the exam becomes startable only after its assigned proctor opens it.
- There is no separate schedule-publish action in the documented workflow. Registration/session creation is the visibility gate. Schedule reschedule and cancellation are outside current scope; there are no commands or controls for them.
- A session uses one server-owned `end_at` shared by candidates. It starts when the assigned proctor opens the session. The configured open window is `early_open_minutes` before and `late_open_minutes` after the planned time; late student entry uses `late_entry_minutes`. There is no proctor override outside that window.
- Pause/resume is outside current scope. While a session is open, the deadline advances continuously; a proctor close ends the session and auto-submits in-progress attempts. Adding pause/resume would change timer/deadline semantics and requires a separate approved policy.
- There is no “save as draft” action for a new exam request. Request creation submits it to `CHO_PDT_DUYET`; a returned request becomes editable in `NHAP` and must be resubmitted.
- Results stay hidden until Khảo thí publishes them. Seed data starts sessions unpublished. Students can only request review of their own published result; only Khảo thí resolves review requests.

## Operational defaults

- Deployment defaults live in `config.json`; request-specific values override defaults where supported.
- Login failures are counted per normalized username. Five failures within the configured window lock that username for the configured duration. Shared-IP activity never blocks other users.
- `synchronous=FULL` remains enabled for SQLite durability. WAL checkpoint tuning may affect latency, but must not weaken acknowledged answer persistence.
- Once papers are approved and handed over, preview, exam delivery, and grading read immutable content/option snapshots stored with the paper and exam code; live question-bank edits cannot change an in-flight or historical exam.
- A persisted `users.must_change_password` flag blocks every business action except password change, logout, and heartbeat until the account changes its password. Legacy accounts still using the seeded default are flagged at login.
- Any configured AI endpoint must use HTTPS; a plain-HTTP or malformed endpoint is rejected before question content or the API key is sent.
- The load acceptance target is average `SAVE_ANSWER` latency below 100 ms with 100 concurrent local TCP clients, 5,000 saves, and 100 results. GUI acceptance and physical multi-machine LAN acceptance are separate gates.

## Policy changes that require a product decision

If the product later requires schedule publication, rescheduling/cancellation, opening outside the allowed window, pausing/resuming a session, or creating a new request as a draft, define authorized roles, state transitions, time/deadline effects, required reason/audit fields, conflict handling, and notifications before adding protocol commands or UI controls.
