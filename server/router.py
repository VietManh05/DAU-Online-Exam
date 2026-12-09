"""Bộ định tuyến lệnh JSON từ Socket tới các Service nghiệp vụ."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from common.constants import EXPORTS_DIR, PROTOCOL_VERSION, ROLE_ADMIN, ROLE_DAO_TAO, ROLE_GIANG_VIEN, ROLE_KHOA, SAMPLES_DIR
from common.protocol import ACTIONS, ERR, ProtocolError
from common.utils import get_primary_lan_ip, now_iso
from server.db_manager import DatabaseManager
from server.file_transfer import FileTransferManager, UploadSession
from server.services.exam_execution_service import ExamExecutionService
from server.services.grading_archive_service import GradingArchiveService
from server.services.scheduling_security_service import SchedulingSecurityService
from server.services.subject_exam_service import SubjectExamService
from server.services.exam_workflow_service import ExamWorkflowService
from server.services.question_classification_service import QuestionClassificationService
from server.services.user_service import UserService
from server.session_middleware import SessionInfo, SessionManager

logger = logging.getLogger("dau.server.router")


class RequestContext:
    """Ngữ cảnh cho một yêu cầu đến từ SocketServer."""

    def __init__(
        self,
        conn_id: str,
        ip_addr: str,
        port: int,
        online_user_ids_fn: Callable[[], set[int]],
        kick_conn_fn: Callable[[str, str], None],
        notify_user_fn: Callable[[int, str, dict[str, Any]], None],
        server_port: int,
        server_snapshot_fn: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self.conn_id = conn_id
        self.ip_addr = ip_addr
        self.port = port
        self.online_user_ids_fn = online_user_ids_fn
        self.kick_conn_fn = kick_conn_fn
        self.notify_user_fn = notify_user_fn
        self.server_port = server_port
        self.server_snapshot_fn = server_snapshot_fn
        self.post_send_file: tuple[Path, int, str] | None = None
        self.bound_session: SessionInfo | None = None


class Router:
    """Ánh xạ action -> service handler kèm middleware xác thực và RBAC."""

    def __init__(
        self,
        db: DatabaseManager,
        sessions: SessionManager,
        file_manager: FileTransferManager,
    ) -> None:
        self.db = db
        self.sessions = sessions
        self.file_manager = file_manager

        self.user_service = UserService(db, sessions)
        self.subject_exam_service = SubjectExamService(db, self.user_service)
        self.scheduling_service = SchedulingSecurityService(db, self.user_service)
        self.grading_service = GradingArchiveService(db, self.user_service)
        self.exam_exec_service = ExamExecutionService(db, self.user_service)
        self.exam_workflow_service = ExamWorkflowService(db, self.user_service)
        self.classification_service = QuestionClassificationService(db)
        self.classification_service.recover_interrupted_jobs()

    def dispatch(self, req: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
        """Kiểm tra quyền qua session_middleware và gọi handler tương ứng."""
        action = req["action"]
        token = req.get("token")
        data = req.get("data") or {}

        sess = self.sessions.authenticate_and_authorize(action, token, ctx.ip_addr)
        if (
            sess
            and sess.must_change_password
            and action
            not in (ACTIONS.CHANGE_PASSWORD, ACTIONS.LOGOUT, ACTIONS.HEARTBEAT)
        ):
            raise ProtocolError(ERR.FORBIDDEN, "Hãy đổi mật khẩu mặc định trước khi tiếp tục")
        ctx.bound_session = sess

        # ---------- Hệ thống ----------
        if action == ACTIONS.PING:
            return {"pong": True, "server_time": now_iso()}

        if action == ACTIONS.GET_SERVER_INFO:
            return {
                "server_ip": get_primary_lan_ip(),
                "port": ctx.server_port,
                "protocol": "TCP",
                "protocol_version": PROTOCOL_VERSION,
                "server_time": now_iso(),
            }
        if action == ACTIONS.CLIENT_SERVER_STATUS:
            snap = ctx.server_snapshot_fn() if ctx.server_snapshot_fn else {"client_count": 0, "packets_in": 0, "packets_out": 0, "clients": []}
            return {
                "server_ip": get_primary_lan_ip(),
                "port": ctx.server_port,
                "server_time": now_iso(),
                **snap,
            }
        if action == ACTIONS.DOWNLOAD_SAMPLE_FILE:
            assert sess is not None
            sample_name = Path(str(data.get("file_name", ""))).name
            if not sample_name:
                raise ProtocolError(ERR.INVALID_PARAM, "Thiếu tên file mẫu")
            from server.seed import generate_sample_files
            generate_sample_files(SAMPLES_DIR)
            file_path = SAMPLES_DIR / sample_name
            if not file_path.exists():
                raise ProtocolError(ERR.FILE_NOT_FOUND, f"Không tìm thấy file mẫu: {sample_name}")
            tid = self.file_manager._allocate_id()
            ctx.post_send_file = (file_path, tid, "SAMPLE_FILE")
            return {
                "transfer_id": tid,
                "file_name": file_path.name,
                "size": file_path.stat().st_size,
            }

        # ---------- Truyền file ----------
        if action == ACTIONS.FILE_BEGIN:
            assert sess is not None
            purpose = str(data.get("purpose", "")).strip()
            self._authorize_file_purpose(sess, purpose)
            return self.file_manager.begin_upload(
                conn_id=ctx.conn_id,
                user_id=sess.user_id,
                name=str(data.get("name", "")),
                size=int(data.get("size", -1)),
                sha256_hex=str(data.get("sha256", "")),
                purpose=purpose,
                params=data.get("params") if isinstance(data.get("params"), dict) else {},
                requested_transfer_id=data.get("transfer_id"),
            )

        if action == ACTIONS.FILE_END:
            assert sess is not None
            tid = int(data.get("transfer_id", 0))
            return self.file_manager.finish_upload(
                conn_id=ctx.conn_id,
                transfer_id=tid,
                processor=lambda up: self._process_uploaded_file(up, sess),
            )

        # ---------- Tài khoản & Xác thực ----------
        if action == ACTIONS.LOGIN:
            res, kicked_conn = self.user_service.login(data, ctx.conn_id, ctx.ip_addr)
            ctx.bound_session = self.sessions.get_by_token(res["token"])
            if kicked_conn and kicked_conn != ctx.conn_id:
                ctx.kick_conn_fn(kicked_conn, "Tài khoản đã đăng nhập từ máy khác")
            return res

        if action == ACTIONS.RESUME_SESSION:
            res = self.user_service.resume_session(data, ctx.conn_id, ctx.ip_addr)
            ctx.bound_session = self.sessions.get_by_token(res["token"])
            return res

        if action == ACTIONS.LOGOUT:
            ctx.bound_session = None
            return self.user_service.logout(token, ctx.ip_addr)

        if action == ACTIONS.CHANGE_PASSWORD:
            assert sess is not None
            return self.user_service.change_password(sess, data, ctx.ip_addr)
        if action == ACTIONS.NOTIFICATION_LIST:
            assert sess is not None
            return self.user_service.list_notifications(sess)
        if action == ACTIONS.NOTIFICATION_READ:
            assert sess is not None
            return self.user_service.mark_notification_read(sess, data)

        if action == ACTIONS.USER_LIST:
            return self.user_service.list_users(data)
        if action == ACTIONS.USER_CREATE:
            assert sess is not None
            return self.user_service.create_user(sess, data, ctx.ip_addr)
        if action == ACTIONS.USER_UPDATE:
            assert sess is not None
            return self.user_service.update_user(sess, data, ctx.ip_addr)
        if action == ACTIONS.USER_DELETE:
            assert sess is not None
            return self.user_service.delete_user(sess, data, ctx.ip_addr)
        if action == ACTIONS.ROLE_ASSIGN:
            assert sess is not None
            return self.user_service.assign_role(sess, data, ctx.ip_addr)

        # ---------- Học phần & Ngân hàng câu hỏi / Đề ----------
        if action == ACTIONS.SUBJECT_LIST:
            return self.subject_exam_service.list_subjects(data)
        if action == ACTIONS.SUBJECT_CREATE:
            assert sess is not None
            return self.subject_exam_service.create_subject(sess, data, ctx.ip_addr)
        if action == ACTIONS.SUBJECT_UPDATE:
            assert sess is not None
            return self.subject_exam_service.update_subject(sess, data, ctx.ip_addr)
        if action == ACTIONS.SUBJECT_DELETE:
            assert sess is not None
            return self.subject_exam_service.delete_subject(sess, data, ctx.ip_addr)

        if action == ACTIONS.QUESTION_LIST:
            assert sess is not None
            return self.subject_exam_service.list_questions(sess, data)
        if action == ACTIONS.QUESTION_CREATE:
            assert sess is not None
            return self.subject_exam_service.create_question(sess, data, ctx.ip_addr)
        if action == ACTIONS.QUESTION_UPDATE:
            assert sess is not None
            return self.subject_exam_service.update_question(sess, data, ctx.ip_addr)
        if action == ACTIONS.QUESTION_DELETE:
            assert sess is not None
            return self.subject_exam_service.delete_question(sess, data, ctx.ip_addr)
        if action == ACTIONS.QUESTION_CLASSIFICATION_CREATE:
            assert sess is not None
            return self.classification_service.create_job(
                sess,
                data.get("question_ids"),
                data.get("batch_size", 10),
                data.get("subject_id"),
            )
        if action == ACTIONS.QUESTION_CLASSIFICATION_START:
            assert sess is not None
            return self.classification_service.start_job(sess, int(data.get("job_id", 0)))
        if action == ACTIONS.QUESTION_CLASSIFICATION_STATUS:
            assert sess is not None
            return self.classification_service.get_job(sess, int(data.get("job_id", 0)))
        if action == ACTIONS.QUESTION_CLASSIFICATION_PAUSE:
            assert sess is not None
            return self.classification_service.pause_job(sess, int(data.get("job_id", 0)))
        if action == ACTIONS.QUESTION_CLASSIFICATION_CANCEL:
            assert sess is not None
            return self.classification_service.cancel_job(sess, int(data.get("job_id", 0)))
        if action == ACTIONS.QUESTION_CLASSIFICATION_RESUME:
            assert sess is not None
            return self.classification_service.start_job(
                sess, int(data.get("job_id", 0))
            )
        if action == ACTIONS.QUESTION_CLASSIFICATION_RETRY:
            assert sess is not None
            return self.classification_service.retry_failed(sess, int(data.get("job_id", 0)))
        if action == ACTIONS.QUESTION_CLASSIFICATION_LIST:
            assert sess is not None
            question_id = data.get("question_id")
            return self.classification_service.list_suggestions(
                sess, int(question_id) if question_id is not None else None
            )
        if action == ACTIONS.QUESTION_CLASSIFICATION_REVIEW:
            assert sess is not None
            suggestion_id = int(data.get("suggestion_id", 0))
            confirmed = data.get("confirmed_difficulty")
            return self.classification_service.review_suggestion(
                sess, suggestion_id, str(confirmed) if confirmed is not None else None
            )
        if action == ACTIONS.QUESTION_CLASSIFICATION_BULK_CONFIRM:
            assert sess is not None
            return self.classification_service.bulk_confirm(sess, data.get("suggestion_ids"))
        if action == ACTIONS.QUESTION_CLASSIFICATION_MANUAL_SET:
            assert sess is not None
            return self.classification_service.set_manual_classification(
                sess,
                int(data.get("question_id", 0)),
                str(data.get("confirmed_difficulty", "")),
            )
        if action == ACTIONS.QUESTION_CLASSIFICATION_HISTORY:
            assert sess is not None
            return self.classification_service.history(
                sess, int(data.get("question_id", 0))
            )

        if action == ACTIONS.EXAM_LIST:
            return self.subject_exam_service.list_exams(data)
        if action == ACTIONS.EXAM_DETAIL:
            return self.subject_exam_service.get_exam_detail(data)
        if action == ACTIONS.EXAM_CREATE:
            assert sess is not None
            return self.subject_exam_service.create_exam(sess, data, ctx.ip_addr)
        if action == ACTIONS.EXAM_UPDATE:
            assert sess is not None
            return self.subject_exam_service.update_exam(sess, data, ctx.ip_addr)
        if action == ACTIONS.EXAM_SUBMIT_REVIEW:
            assert sess is not None
            return self.subject_exam_service.submit_review(sess, data, ctx.ip_addr)
        if action == ACTIONS.EXAM_APPROVE:
            assert sess is not None
            return self.subject_exam_service.approve_exam(sess, data, ctx.ip_addr)
        if action == ACTIONS.EXAM_REJECT:
            assert sess is not None
            return self.subject_exam_service.reject_exam(sess, data, ctx.ip_addr)
        if action == ACTIONS.EXAM_VERSIONS:
            return self.subject_exam_service.list_exam_versions(data)
        if action == ACTIONS.GENERATE_SUBJECT_EXAMS:
            assert sess is not None
            return self.subject_exam_service.generate_subject_exams(sess, data, ctx.ip_addr)
        if action == ACTIONS.SUBMIT_EXAM_TO_PDT:
            assert sess is not None
            return self.subject_exam_service.submit_exam_to_pdt(sess, data, ctx.ip_addr)
        if action == ACTIONS.APPROVE_SUBJECT_EXAM:
            assert sess is not None
            return self.subject_exam_service.approve_subject_exam(sess, data, ctx.ip_addr)
        if action == ACTIONS.RETURN_SUBJECT_EXAM:
            assert sess is not None
            return self.subject_exam_service.return_subject_exam(sess, data, ctx.ip_addr)

        # ---------- Luồng yêu cầu kỳ thi theo state machine mới ----------
        if action == ACTIONS.CREATE_EXAM_REQUEST:
            assert sess is not None
            return self.exam_workflow_service.create_request(sess, data, ctx.ip_addr)
        if action == ACTIONS.LIST_MY_REQUESTS:
            assert sess is not None
            return self.exam_workflow_service.list_my_requests(sess)
        if action == ACTIONS.RETURN_EXAM_REQUEST:
            assert sess is not None
            return self.exam_workflow_service.return_request(sess, data, ctx.ip_addr)
        if action == ACTIONS.UPDATE_EXAM_REQUEST:
            assert sess is not None
            return self.exam_workflow_service.update_request(sess, data, ctx.ip_addr)
        if action == ACTIONS.RESUBMIT_EXAM_REQUEST:
            assert sess is not None
            return self.exam_workflow_service.resubmit_request(sess, data, ctx.ip_addr)
        if action == ACTIONS.LIST_PENDING_EXAMS:
            assert sess is not None
            return self.exam_workflow_service.list_pending(sess, data)
        if action == ACTIONS.APPROVE_EXAM:
            assert sess is not None
            return self.exam_workflow_service.approve(sess, data, ctx.ip_addr)
        if action == ACTIONS.REJECT_EXAM:
            assert sess is not None
            return self.exam_workflow_service.reject(sess, data, ctx.ip_addr)
        if action == ACTIONS.GENERATE_PAPERS:
            assert sess is not None
            return self.exam_workflow_service.generate_papers(sess, data, ctx.ip_addr)
        if action == ACTIONS.LIST_PAPERS:
            assert sess is not None
            return self.exam_workflow_service.list_papers(sess, data)
        if action == ACTIONS.PREVIEW_PAPER:
            assert sess is not None
            return self.exam_workflow_service.preview_paper(sess, data)
        if action == ACTIONS.SUBMIT_PAPERS_FOR_APPROVAL:
            assert sess is not None
            return self.exam_workflow_service.submit_papers_for_approval(sess, data, ctx.ip_addr)
        if action == ACTIONS.APPROVE_PAPERS:
            assert sess is not None
            return self.exam_workflow_service.approve_papers(sess, data, ctx.ip_addr)
        if action == ACTIONS.RETURN_PAPERS:
            assert sess is not None
            return self.exam_workflow_service.return_papers(sess, data, ctx.ip_addr)
        if action == ACTIONS.HANDOVER_LIST:
            assert sess is not None
            return self.scheduling_service.list_pending_handovers(sess)
        if action == ACTIONS.HANDOVER_ACCEPT:
            assert sess is not None
            return self.scheduling_service.accept_handover(sess, data, ctx.ip_addr)
        if action == ACTIONS.SCHEDULABLE_PAPERS_LIST:
            assert sess is not None
            return self.scheduling_service.list_schedulable_papers(sess)
        if action == ACTIONS.SEND_TO_KHAOTHI:
            assert sess is not None
            return self.exam_workflow_service.send_to_khaothi(sess, data, ctx.ip_addr)

        # ---------- Lệnh tương thích cho lịch, phòng chờ và thi trực tuyến ----------
        if action == ACTIONS.SCHEDULE_EXAM:
            assert sess is not None
            return self.scheduling_service.create_plan(sess, data, ctx.ip_addr)
        if action == ACTIONS.ASSIGN_STUDENTS:
            assert sess is not None
            return self.scheduling_service.import_candidates(sess, data, ctx.ip_addr)
        if action == ACTIONS.OPEN_EXAM:
            assert sess is not None
            return self.exam_exec_service.open_session(sess, data, ctx.ip_addr)
        if action == ACTIONS.CLOSE_EXAM:
            assert sess is not None
            return self.exam_exec_service.close_session(
                sess,
                data,
                ctx.ip_addr,
                notify_cb=lambda uid, sid, res: ctx.notify_user_fn(
                    uid,
                    ACTIONS.FORCE_SUBMIT,
                    {"exam_session_id": sid, "status": "AUTO_SUBMITTED", "published": bool(res.get("published"))},
                ),
            )
        if action == ACTIONS.MONITOR_ROOM:
            assert sess is not None
            return self.exam_exec_service.get_session_status(sess, data, ctx.online_user_ids_fn())
        if action == ACTIONS.JOIN_WAITING_ROOM:
            assert sess is not None
            return self.exam_exec_service.join_waiting_room(sess, data)
        if action == ACTIONS.START_EXAM:
            assert sess is not None
            return self.exam_exec_service.join_exam(sess, data, ctx.ip_addr)
        if action == ACTIONS.GET_EXAM_STATE:
            assert sess is not None
            return self.exam_exec_service.get_exam_state(sess, data)
        if action == ACTIONS.HEARTBEAT:
            assert sess is not None
            return self.exam_exec_service.heartbeat(sess, data)

        # ---------- Kế hoạch, phòng, mã đề, bàn giao ----------
        if action == ACTIONS.PLAN_CREATE:
            assert sess is not None
            return self.scheduling_service.create_plan(sess, data, ctx.ip_addr)
        if action == ACTIONS.PLAN_LIST:
            return self.scheduling_service.list_plans(data)
        if action == ACTIONS.ROOM_ASSIGN:
            assert sess is not None
            return self.scheduling_service.assign_room(sess, data, ctx.ip_addr)
        if action == ACTIONS.SESSION_LIST:
            assert sess is not None
            return self.scheduling_service.list_sessions(sess, data)
        if action == ACTIONS.PROCTOR_ASSIGN:
            assert sess is not None
            return self.scheduling_service.assign_proctor(sess, data, ctx.ip_addr)
        if action == ACTIONS.CANDIDATE_IMPORT:
            assert sess is not None
            return self.scheduling_service.import_candidates(sess, data, ctx.ip_addr)
        if action == ACTIONS.ADD_CLASS_CANDIDATES:
            assert sess is not None
            return self.scheduling_service.add_class_candidates(sess, data, ctx.ip_addr)
        if action == ACTIONS.HANDOVER_CONFIRM:
            assert sess is not None
            return self.scheduling_service.handover_confirm(sess, data, ctx.ip_addr)
        if action == ACTIONS.GENERATE_CODES:
            assert sess is not None
            return self.scheduling_service.generate_codes(sess, data, ctx.ip_addr)
        if action == ACTIONS.ASSIGN_EXAM_CODES:
            assert sess is not None
            return self.scheduling_service.assign_exam_codes(sess, data, ctx.ip_addr)
        if action == ACTIONS.LOCK_SESSION_CONFIG:
            assert sess is not None
            return self.scheduling_service.lock_session_config(sess, data, ctx.ip_addr)

        # ---------- Coi thi & Làm bài ----------
        if action == ACTIONS.SESSION_OPEN:
            assert sess is not None
            return self.exam_exec_service.open_session(sess, data, ctx.ip_addr)
        if action == ACTIONS.SESSION_STATUS:
            assert sess is not None
            return self.exam_exec_service.get_session_status(sess, data, ctx.online_user_ids_fn())
        if action == ACTIONS.SESSION_CLOSE:
            assert sess is not None
            return self.exam_exec_service.close_session(
                sess,
                data,
                ctx.ip_addr,
                notify_cb=lambda uid, sid, res: ctx.notify_user_fn(
                    uid,
                    ACTIONS.FORCE_SUBMIT,
                    {"exam_session_id": sid, "status": "AUTO_SUBMITTED", "published": bool(res.get("published"))},
                ),
            )
        if action == ACTIONS.INCIDENT_LOG:
            assert sess is not None
            return self.exam_exec_service.log_incident(sess, data, ctx.ip_addr)

        if action == ACTIONS.LIST_MY_EXAMS:
            assert sess is not None
            return self.exam_exec_service.list_my_exams(sess)
        if action == ACTIONS.JOIN_EXAM:
            assert sess is not None
            return self.exam_exec_service.join_exam(sess, data, ctx.ip_addr)
        if action == ACTIONS.GET_EXAM_PAPER:
            assert sess is not None
            return self.exam_exec_service.get_exam_paper(sess, data)
        if action == ACTIONS.SAVE_ANSWER:
            assert sess is not None
            return self.exam_exec_service.save_answer(sess, data)
        if action == ACTIONS.FLAG_QUESTION:
            assert sess is not None
            return self.exam_exec_service.flag_question(sess, data)
        if action == ACTIONS.SYNC_ANSWERS:
            assert sess is not None
            return self.exam_exec_service.sync_answers(sess, data)
        if action == ACTIONS.GET_PROGRESS:
            assert sess is not None
            return self.exam_exec_service.get_progress(sess, data)
        if action == ACTIONS.SUBMIT_EXAM:
            assert sess is not None
            return self.exam_exec_service.submit_exam(sess, data, ctx.ip_addr)

        # ---------- Chấm điểm, kết quả, phúc khảo ----------
        if action == ACTIONS.GET_RESULT:
            assert sess is not None
            return self.grading_service.get_result(sess, data)
        if action == ACTIONS.PUBLISH_RESULTS:
            assert sess is not None
            return self.grading_service.publish_results(sess, data, ctx.ip_addr)
        if action == ACTIONS.APPROVE_RESULTS:
            assert sess is not None
            return self.grading_service.approve_results(sess, data, ctx.ip_addr)
        if action == ACTIONS.STATS_SCORE:
            assert sess is not None
            return self.grading_service.stats_score(sess, data)
        if action == ACTIONS.REVIEW_REQUEST:
            assert sess is not None
            return self.grading_service.create_review_request(sess, data, ctx.ip_addr)
        if action == ACTIONS.REVIEW_LIST:
            assert sess is not None
            return self.grading_service.list_reviews(sess, data)
        if action == ACTIONS.REVIEW_PROCESS:
            assert sess is not None
            return self.grading_service.process_review(sess, data, ctx.ip_addr)

        # ---------- Báo cáo, lưu trữ, nhật ký ----------
        if action == ACTIONS.AUDIT_LIST:
            return self.grading_service.list_audits(data)
        if action == ACTIONS.ARCHIVE_BUILD:
            assert sess is not None
            return self.grading_service.build_archive(sess, data, ctx.ip_addr)
        if action == ACTIONS.EXAM_HISTORY_LIST:
            return self.grading_service.list_exam_history(data)
        if action == ACTIONS.REPORT_EXPORT:
            assert sess is not None
            # Cho phép tải file lỗi nhập câu hỏi nếu truyền error_csv_file
            err_csv = data.get("error_csv_file")
            if err_csv:
                safe_name = Path(str(err_csv)).name
                file_path = EXPORTS_DIR / safe_name
                if not file_path.exists():
                    raise ProtocolError(ERR.FILE_NOT_FOUND, "Không tìm thấy file lỗi")
            else:
                file_path = self.grading_service.generate_score_report_file(sess, data, ctx.ip_addr)
            tid = self.file_manager._allocate_id()
            ctx.post_send_file = (file_path, tid, "REPORT_EXPORT")
            return {
                "transfer_id": tid,
                "file_name": file_path.name,
                "size": file_path.stat().st_size,
            }
        if action == ACTIONS.PROCTOR_REPORT_EXPORT:
            assert sess is not None
            file_path = self.grading_service.generate_proctor_report_file(sess, data, ctx.ip_addr)
            tid = self.file_manager._allocate_id()
            ctx.post_send_file = (file_path, tid, "PROCTOR_REPORT_EXPORT")
            return {
                "transfer_id": tid,
                "file_name": file_path.name,
                "size": file_path.stat().st_size,
            }

        raise ProtocolError(ERR.INVALID_PARAM, f"Chưa hỗ trợ lệnh: {action}")

    @staticmethod
    def _authorize_file_purpose(sess: SessionInfo, purpose: str) -> None:
        if purpose in ("QUESTION_IMPORT", "UPLOAD_BANK", "UPLOAD_BANK_BEGIN"):
            if sess.role not in (ROLE_GIANG_VIEN, ROLE_KHOA):
                raise ProtocolError(ERR.FORBIDDEN, "Chỉ Giảng viên hoặc Khoa được phép nhập ngân hàng câu hỏi")
        if purpose in ("STUDENT_IMPORT", "LECTURER_IMPORT") and sess.role not in (ROLE_ADMIN, ROLE_DAO_TAO):
            raise ProtocolError(ERR.FORBIDDEN, "Chỉ Admin hoặc Đào tạo được nhập danh sách tài khoản")
        if purpose not in ("QUESTION_IMPORT", "UPLOAD_BANK", "UPLOAD_BANK_BEGIN", "STUDENT_IMPORT", "LECTURER_IMPORT"):
            raise ProtocolError(ERR.INVALID_PARAM, "Mục đích truyền file không được phép")

    def _process_uploaded_file(self, up: UploadSession, sess: SessionInfo) -> dict[str, Any]:
        if up.purpose in ("UPLOAD_BANK", "UPLOAD_BANK_BEGIN"):
            subject_id = int(up.params.get("subject_id", 0))
            request_id = int(up.params.get("request_id", 0))
            return self.exam_workflow_service.import_bank(
                sess,
                up.final_path,
                sess.ip_addr,
                subject_id,
                request_id,
            )
        if up.purpose == "QUESTION_IMPORT":
            subject_id = int(up.params.get("subject_id", 0))
            dup_mode = str(up.params.get("duplicate_mode", "skip"))
            forced_diff = up.params.get("forced_difficulty")
            return self.subject_exam_service.import_questions_from_file(
                up.final_path,
                subject_id,
                sess.user_id,
                duplicate_mode=dup_mode,
                forced_difficulty=str(forced_diff) if forced_diff else None,
            )
        if up.purpose == "STUDENT_IMPORT":
            default_pw = str(up.params.get("default_password", "123456"))
            return self.user_service.import_students_from_file(
                up.final_path, sess.user_id, default_password=default_pw
            )
        if up.purpose == "LECTURER_IMPORT":
            default_pw = str(up.params.get("default_password", "123456"))
            return self.user_service.import_lecturers_from_file(
                up.final_path, sess.user_id, default_password=default_pw
            )
        raise ProtocolError(ERR.INVALID_PARAM, f"Mục đích truyền file không hợp lệ: {up.purpose}")
