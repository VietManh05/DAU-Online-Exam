from pathlib import Path

from server.db_manager import DatabaseManager
from server.seed import seed_database
from server.services.exam_workflow_service import ExamWorkflowService
from server.services.user_service import UserService
from server.session_middleware import SessionInfo, SessionManager


def _session(db: DatabaseManager, username: str) -> SessionInfo:
    row = db.query_one(
        "SELECT u.id,u.username,u.full_name,r.code role_code,u.is_head_of_dept FROM users u JOIN roles r ON r.id=u.role_id WHERE u.username=?",
        (username,),
    )
    return SessionInfo("token", row["id"], row["username"], row["full_name"], row["role_code"], bool(row["is_head_of_dept"]), "test", "127.0.0.1", 999999)


def test_exam_request_workflow_generates_five_papers(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "workflow.db")
    seed_database(db)
    users = UserService(db, SessionManager())
    svc = ExamWorkflowService(db, users)

    gv = _session(db, "gv01")
    dao = _session(db, "daotao01")
    khoa = _session(db, "khoa01")
    subject = db.query_one("SELECT id FROM subjects WHERE code='LTM'")

    created = svc.create_request(gv, {"title": "Thi LTM cuối kỳ", "subject_id": subject["id"]}, "127.0.0.1")
    assert created["status"] == "CHO_PDT_DUYET"

    pdt_result = svc.approve(dao, {"request_id": created["id"]}, "127.0.0.1")
    assert pdt_result["status"] == "DA_DUYET"

    generated = svc.generate_papers(khoa, {"request_id": created["id"], "so_cau": 30, "so_de": 5}, "127.0.0.1")
    assert generated["status"] == "DA_TAO_DE"
    assert len(generated["papers"]) == 5
    db.close_all()
