# Notification coverage

**Reviewed:** 2026-12-09. Source locations are current; automated suite is 61/61 green. GUI recipient rendering is not manually confirmed.

| Event | Recipient | Source | Payload/link | Automated evidence | UI evidence |
|---|---|---|---|---|---|
| Exam request created | Active `DAO_TAO` users | `ExamWorkflowService.create_request` | Request title and request ID | Workflow TCP suite; persistent/read-state test | NOT RUN |
| Request approved | Active `KHOA` users | `approve_request` → `_notify_roles` | Request title and ID | Workflow TCP suite | NOT RUN |
| Request rejected or returned | Request creator | `reject_request`, `return_request` | Rejection/return reason and request ID | Workflow TCP suite | NOT RUN |
| Request resubmitted | Active `DAO_TAO` users | `resubmit_request` | Request title and ID | Workflow TCP suite | NOT RUN |
| Paper set approved or returned | Active `KHOA` users | `approve_papers`, `return_papers` → `_notify_roles` | Request title or return reason and request ID | Paper workflow suite | NOT RUN |
| Handover waiting | Active `KHAO_THI` users | `send_to_khaothi` → `_notify_roles` | Request title, paper count, request ID | Full role TCP workflow | NOT RUN |
| Handover accepted | Request creator | `accept_handover` | Request title and ID | Full role TCP workflow | NOT RUN |
| Plan created | Request creator | `create_plan` | Plan name, start time, duration, plan ID | Full role TCP workflow | NOT RUN |
| Proctor assigned | Assigned proctor account | `assign_proctor` | Session ID and scheduled time | Scheduling workflow suite | NOT RUN |
| Candidate registered | Each newly assigned student | `import_candidates` / `add_class_candidates` | Session ID and newly added count | Scheduling workflow suite | NOT RUN |
| Session opened or closed | Registered students | `open_session`, `close_session` | Session name and end/auto-submit details | Exam flow suite | NOT RUN |
| Incident logged | Active `KHAO_THI` users | `log_incident` → `notify_role` | Session ID, severity, description | Exam flow suite | NOT RUN |
| Results published/unpublished | Registered students | `publish_results` | Session ID and visibility state | Result workflow suite | NOT RUN |
| Review requested | Active `KHAO_THI` users | `create_review_request` → `notify_role` | Result ID, reason, review ID | Review workflow suite | NOT RUN |
| Review resolved | Requesting student | `process_review` | Decision, old/new score, note, review ID | Review workflow suite | NOT RUN |

Notification rows are user-scoped in `UserService.list_notifications`; marking read also checks the owning user. The desktop header shows the unread count after workspace load and when the notification dialog refreshes. Automated coverage confirms persistence and read state; it does not prove that a human sees every role-specific message, so final recipient/UI confirmation remains a manual GUI gate.
