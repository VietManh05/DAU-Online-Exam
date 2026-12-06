"""Hằng số cấu hình dùng chung cho toàn bộ hệ thống DAU Online Exam."""

from pathlib import Path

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

# Thi cử & chấm điểm
DEFAULT_EXAM_QUESTIONS = 50
DIFFICULTY_RATIOS = {
    "de": 0.50,
    "tb": 0.30,
    "kho": 0.20,
}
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
ROLE_KHAO_THI = "KHAO_THI"
ROLE_GIANG_VIEN = "GIANG_VIEN"
ROLE_GIAM_THI = "GIAM_THI"
ROLE_SINH_VIEN = "SINH_VIEN"

ALL_ROLES = (
    ROLE_ADMIN,
    ROLE_DAO_TAO,
    ROLE_KHOA,
    ROLE_KHAO_THI,
    ROLE_GIANG_VIEN,
    ROLE_GIAM_THI,
    ROLE_SINH_VIEN,
)
