"""Hằng số cấu hình dùng chung cho toàn bộ hệ thống DAU Online Exam."""

from pathlib import Path
import json

# Thư mục gốc dự án
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "exam.db"
UPLOADS_DIR = DATA_DIR / "uploads"
EXPORTS_DIR = DATA_DIR / "exports"
BACKUPS_DIR = DATA_DIR / "backups"
LOGS_DIR = DATA_DIR / "logs"
SAMPLES_DIR = DATA_DIR / "samples"
ARCHIVES_DIR = DATA_DIR / "archives"
CONFIG_PATH = BASE_DIR / "config.json"


def _load_exam_config() -> dict:
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Không thể đọc cấu hình hệ thống tại {CONFIG_PATH}: {exc}") from exc

    ratios = config.get("ratios", {})
    if (
        not isinstance(ratios, dict)
        or set(ratios) != {"de", "tb", "kho"}
        or any(not isinstance(value, int) or value < 0 for value in ratios.values())
        or sum(ratios.values()) != 100
    ):
        raise RuntimeError("config.json: ratios phải gồm de/tb/kho và tổng bằng 100")
    for key in ("so_cau", "so_de", "duration_minutes", "late_entry_minutes"):
        if not isinstance(config.get(key), int) or config[key] <= 0:
            raise RuntimeError(f"config.json: {key} phải là số nguyên dương")
    if config["allowed_exam_counts"] != [2, 4, 6] or config["so_de"] not in config["allowed_exam_counts"]:
        raise RuntimeError("config.json: allowed_exam_counts phải là [2, 4, 6] và chứa so_de")
    if config["allowed_questions_per_exam"] != [25, 45, 50] or config["so_cau"] not in config["allowed_questions_per_exam"]:
        raise RuntimeError("config.json: allowed_questions_per_exam phải là [25, 45, 50] và chứa so_cau")
    if not isinstance(config.get("max_overlap"), (int, float)) or not 0 <= config["max_overlap"] <= 1:
        raise RuntimeError("config.json: max_overlap phải nằm trong khoảng 0..1")
    return config


EXAM_CONFIG = _load_exam_config()

# Mạng & giao thức TCP
DEFAULT_HOST = "0.0.0.0"
DEFAULT_CLIENT_HOST = "127.0.0.1"
PORT = 5000
PROTOCOL_VERSION = 1
MAX_FRAME = 1 * 1024 * 1024        # 1 MB mỗi khung TCP
CHUNK_SIZE = 64 * 1024             # 64 KB mỗi khối truyền file
MAX_UPLOAD_SIZE = 20 * 1024 * 1024 # 20 MB mỗi file
SOCKET_TIMEOUT_SEC = 30.0
CONNECT_TIMEOUT_SEC = 5.0
CLIENT_REQUEST_TIMEOUT_SEC = 15.0
HEARTBEAT_SEC = 10
CLIENT_DEAD_MULTIPLIER = 3         # 3 * HEARTBEAT_SEC không phản hồi -> ngắt
RECONNECT_BACKOFF_STEPS = (1, 2, 4, 8, 16, 30)

# Truyền file
ALLOWED_UPLOAD_EXT = {".xlsx", ".csv", ".docx"}
ALLOWED_EXPORT_EXT = {".csv", ".xlsx", ".txt", ".zip"}

# Phiên & bảo mật
SESSION_TTL_SEC = 4 * 3600         # 4 giờ, tự gia hạn khi hoạt động
PBKDF2_ITERATIONS = 200_000
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SEC = 10 * 60         # 10 phút
LOGIN_LOCKOUT_SEC = 5 * 60         # Khóa 5 phút
MAX_LOGIN_ATTEMPTS_PER_IP = 30

# Thi cử & chấm điểm
DEFAULT_EXAM_QUESTIONS = EXAM_CONFIG["so_cau"]
DEFAULT_PAPER_COUNT = EXAM_CONFIG["so_de"]
DEFAULT_EXAM_DURATION_MINUTES = EXAM_CONFIG["duration_minutes"]
MAX_PAPER_OVERLAP = float(EXAM_CONFIG["max_overlap"])
LATE_ENTRY_MINUTES = EXAM_CONFIG["late_entry_minutes"]
EARLY_OPEN_MINUTES = EXAM_CONFIG.get("early_open_minutes", 15)
LATE_OPEN_MINUTES = EXAM_CONFIG.get("late_open_minutes", 120)
DIFFICULTY_RATIOS = {
    key: value / 100 for key, value in EXAM_CONFIG["ratios"].items()
}
PAPER_DIFFICULTY_RATIOS = tuple(EXAM_CONFIG["ratios"][k] for k in ("de", "tb", "kho"))
ALLOWED_EXAM_COUNTS = tuple(EXAM_CONFIG["allowed_exam_counts"])
ALLOWED_QUESTIONS_PER_EXAM = tuple(EXAM_CONFIG["allowed_questions_per_exam"])
ANSWER_RETRY_SEC = 3.0
SYNC_INTERVAL_SEC = 30
SUBMIT_GRACE_SEC = 5
SCHEDULER_POLL_SEC = 1.0
BACKUP_INTERVAL_SEC = 15 * 60
MAX_BACKUP_KEEP = 10

# Vai trò chuẩn
ROLE_ADMIN = "ADMIN"
ROLE_DAO_TAO = "DAO_TAO"
ROLE_KHOA = "KHOA"
ROLE_TRUONG_KHOA = "TRUONG_KHOA"
ROLE_KHAO_THI = "KHAO_THI"
ROLE_GIANG_VIEN = "GIANG_VIEN"
ROLE_GIAM_THI = "GIAM_THI"
ROLE_SINH_VIEN = "SINH_VIEN"

ALL_ROLES = (
    ROLE_ADMIN,
    ROLE_DAO_TAO,
    ROLE_KHOA,
    ROLE_TRUONG_KHOA,
    ROLE_KHAO_THI,
    ROLE_GIANG_VIEN,
    ROLE_GIAM_THI,
    ROLE_SINH_VIEN,
)
