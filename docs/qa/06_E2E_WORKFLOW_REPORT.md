# E2E Workflow Report

## Observed coverage

The repository has two useful but separate kinds of integration evidence:

1. `tests\test_exam_workflow.py::test_exam_request_workflow_generates_five_papers` directly calls Service methods and reaches request creation, bank import, PDT approval, KHOA approval marker, five paper generation, Head approval and handover into legacy exams/codes. It does **not** click the UI, pass through `Router`/TCP for these transitions, create an exam plan/session, assign students/proctor, open the exam, submit results, or publish them.
2. `tests\test_exam_flow.py` runs actual `SocketServer` and `SocketClient` on localhost for waiting-room, paper access, save/resume, offline sync and auto-submit. It starts from seeded session 1 and does not consume a newly handed-over request.

The full official path has **not** been run as one continuous E2E test.

## Workflow step matrix

| Step | Expected path | Current evidence | Status |
|---|---|---|---|
| 1. Lecturer submits a complete request | UI -> `CREATE_EXAM_REQUEST` -> request row | service test creates full request; code also accepts missing metadata | PARTIAL |
| 2. PDT approves/returns/rejects | UI -> Router/RBAC -> workflow service | service approve and return case; no UI/router sequence | PARTIAL |
| 3. Lecturer edits and resubmits returned request | update fields then `RESUBMIT_EXAM_REQUEST` | resubmit changes status only; no update operation | FAIL |
| 4. Lecturer sends request-linked bank | upload/import -> request bank join | selected-subject/request-bank service test | PARTIAL |
| 5. Khoa builds papers | approved request + scoped bank -> 4–6 papers | service test generated five papers | PASS at service layer |
| 6. Trưởng Khoa sees full paper and approves | authorized queue/detail -> approval | service method called directly in test; UI queue request denied by RBAC | FAIL |
| 7. Khoa hands over approved version | validate approval/version -> receipt | service bridge and legacy handover log tested; versioned receipt absent | PARTIAL |
| 8. Khảo thí creates plan for accepted paper | plan must be linked to approved paper/request | service can create plan for pre-approval `DA_TAO_DE` request; no full path | FAIL |
| 9. Assign rooms/candidates/proctors | conflict/capacity/state validation | sequential conflict tests | PARTIAL |
| 10. Publish schedule | official schedule and notification | no E2E publication test observed | NOT RUN |
| 11. Student enters waiting room | candidate membership -> PENDING | local TCP integration pass | PASS for covered case |
| 12. Proctor opens assigned session | assignment/time/state -> `opened_at` | local TCP test opens seeded assignment; no boundary/race tests | PARTIAL |
| 13. Student starts only after Server opens | waiting, then join and fetch paper | waiting test and exam test | PASS for covered case |
| 14. Save/reconnect/offline | ACK, queue, sequence, same attempt | local TCP tests | PASS for covered cases |
| 15. Server process restart | DB recovery and resume | no restart test | NOT RUN |
| 16. Two devices / stale write | conflict/version policy | no concurrent-client same-attempt test | NOT RUN |
| 17. Submit/auto-submit/grade | idempotent submission and server grading | repeat-submit and scheduler tests | PASS for covered cases |
| 18. Approve then publish and student result | result review/publish/read scope | publish negative only; answer result scope defect found | NOT RUN / BUG |
| 19. Audit/notifications | per-action durable logs and notices | notification service test; audit writes exist, no complete assertion | PARTIAL |

## High-impact deviations on the E2E path

- `ExamWorkflowService.send_to_khaothi` sets request status `DA_XEP_LICH` at handover, before plan creation or schedule publication.
- `SchedulingSecurityService.create_plan` accepts a request in `DA_TAO_DE`, even though that state is also used while papers await Head approval. It also does not require the selected `exam_id` to correspond to a paper in `exam_request_papers`.
- The request's `duration_minutes` is not used when `send_to_khaothi` creates legacy `exams`; it writes `DEFAULT_EXAM_DURATION_MINUTES`.
- The Head UI cannot load its queue through the action currently used by its primary button.

## Required acceptance run after fixes

Run one isolated, TCP-backed, GUI-assisted scenario from lecturer request through student result publication. Record request/paper/plan/session/attempt IDs, role token context, server logs, DB before/after queries, and UI screenshots. Do not mutate the existing `data\exam.db`.
