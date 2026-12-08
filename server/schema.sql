-- Schema CSDL SQLite cho Hệ thống Thi Trắc Nghiệm Trực Tuyến DAU
-- Phiên bản schema: 1

CREATE TABLE IF NOT EXISTS roles (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    description TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT NOT NULL UNIQUE,
    password_hash   TEXT NOT NULL,
    full_name       TEXT NOT NULL,
    email           TEXT DEFAULT '',
    role_id         INTEGER NOT NULL REFERENCES roles(id),
    is_head_of_dept INTEGER NOT NULL DEFAULT 0 CHECK (is_head_of_dept IN (0, 1)),
    is_active       INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS students (
    user_id      INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    student_code TEXT NOT NULL UNIQUE,
    class_name   TEXT DEFAULT '',
    faculty      TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS lecturers (
    user_id       INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    lecturer_code TEXT NOT NULL UNIQUE,
    department    TEXT DEFAULT '',
    faculty       TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS subjects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    credits     INTEGER NOT NULL DEFAULT 3 CHECK (credits > 0),
    description TEXT DEFAULT '',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS question_bank (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id         INTEGER NOT NULL REFERENCES subjects(id),
    topic              TEXT DEFAULT 'Chung',
    difficulty         TEXT NOT NULL CHECK (difficulty IN ('de', 'tb', 'kho')),
    content            TEXT NOT NULL,
    normalized_content TEXT NOT NULL,
    created_by         INTEGER REFERENCES users(id),
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_qbank_subject_diff ON question_bank(subject_id, difficulty);
CREATE INDEX IF NOT EXISTS idx_qbank_norm ON question_bank(subject_id, normalized_content);
CREATE TABLE IF NOT EXISTS login_failures (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username_norm TEXT NOT NULL,
    ip_addr       TEXT NOT NULL,
    failed_at     REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_failures_user_time ON login_failures(username_norm, failed_at);
CREATE INDEX IF NOT EXISTS idx_login_failures_ip_time ON login_failures(ip_addr, failed_at);
CREATE TABLE IF NOT EXISTS login_lockouts (
    scope       TEXT NOT NULL CHECK (scope IN ('user', 'ip')),
    scope_key   TEXT NOT NULL,
    locked_until REAL NOT NULL,
    PRIMARY KEY (scope, scope_key)
);

CREATE TABLE IF NOT EXISTS question_options (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id  INTEGER NOT NULL REFERENCES question_bank(id) ON DELETE CASCADE,
    option_order INTEGER NOT NULL CHECK (option_order BETWEEN 1 AND 4),
    content      TEXT NOT NULL,
    is_correct   INTEGER NOT NULL DEFAULT 0 CHECK (is_correct IN (0, 1)),
    UNIQUE (question_id, option_order)
);

CREATE TABLE IF NOT EXISTS exams (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id       INTEGER NOT NULL REFERENCES subjects(id),
    title            TEXT NOT NULL,
    total_questions  INTEGER NOT NULL CHECK (total_questions > 0),
    duration_minutes INTEGER NOT NULL CHECK (duration_minutes > 0),
    easy_count       INTEGER NOT NULL DEFAULT 0,
    medium_count     INTEGER NOT NULL DEFAULT 0,
    hard_count       INTEGER NOT NULL DEFAULT 0,
    status           TEXT NOT NULL DEFAULT 'DRAFT'
                     CHECK (status IN ('DRAFT', 'PENDING_REVIEW', 'REVISION_REQUIRED', 'APPROVED', 'LOCKED')),
    version_no       INTEGER NOT NULL DEFAULT 1,
    created_by       INTEGER REFERENCES users(id),
    approved_by      INTEGER REFERENCES users(id),
    review_note      TEXT DEFAULT '',
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exam_versions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id       INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    version_no    INTEGER NOT NULL,
    snapshot_json TEXT NOT NULL,
    changed_by    INTEGER REFERENCES users(id),
    change_note   TEXT DEFAULT '',
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exam_questions (
    exam_id     INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES question_bank(id),
    position    INTEGER NOT NULL,
    points      REAL NOT NULL,
    PRIMARY KEY (exam_id, question_id)
);

CREATE TABLE IF NOT EXISTS exam_codes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id    INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    code       TEXT NOT NULL,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    UNIQUE (exam_id, code)
);

CREATE TABLE IF NOT EXISTS exam_code_questions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_code_id      INTEGER NOT NULL REFERENCES exam_codes(id) ON DELETE CASCADE,
    question_id       INTEGER NOT NULL REFERENCES question_bank(id),
    display_order     INTEGER NOT NULL,
    option_order_json TEXT NOT NULL,
    correct_option_id INTEGER NOT NULL,
    points            REAL NOT NULL,
    UNIQUE (exam_code_id, question_id)
);

CREATE TABLE IF NOT EXISTS exam_plans (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    name                TEXT NOT NULL,
    subject_id          INTEGER NOT NULL REFERENCES subjects(id),
    request_id          INTEGER REFERENCES exam_requests(id),
    exam_id             INTEGER REFERENCES exams(id),
    scheduled_at        TEXT NOT NULL,
    duration_minutes    INTEGER NOT NULL CHECK (duration_minutes > 0),
    expected_candidates INTEGER NOT NULL DEFAULT 0,
    status              TEXT NOT NULL DEFAULT 'PLANNED' CHECK (status IN ('PLANNED', 'READY', 'COMPLETED')),
    created_by          INTEGER REFERENCES users(id),
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exam_rooms (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id   INTEGER NOT NULL REFERENCES exam_plans(id) ON DELETE CASCADE,
    room_name TEXT NOT NULL,
    capacity  INTEGER NOT NULL DEFAULT 40 CHECK (capacity > 0),
    UNIQUE (plan_id, room_name)
);

CREATE TABLE IF NOT EXISTS exam_sessions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id           INTEGER NOT NULL REFERENCES exam_plans(id) ON DELETE CASCADE,
    room_id           INTEGER NOT NULL REFERENCES exam_rooms(id) ON DELETE CASCADE,
    session_name      TEXT NOT NULL,
    proctor_id        INTEGER REFERENCES users(id),
    status            TEXT NOT NULL DEFAULT 'PENDING'
                      CHECK (status IN ('PENDING', 'OPEN', 'CLOSED', 'ARCHIVED')),
    config_locked     INTEGER NOT NULL DEFAULT 0 CHECK (config_locked IN (0, 1)),
    results_published INTEGER NOT NULL DEFAULT 0 CHECK (results_published IN (0, 1)),
    started_at        TEXT,
    opened_at         TEXT,
    end_at            TEXT,
    closed_at         TEXT,
    created_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exam_registrations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_session_id INTEGER NOT NULL REFERENCES exam_sessions(id) ON DELETE CASCADE,
    student_id      INTEGER NOT NULL REFERENCES users(id),
    seat_no         INTEGER NOT NULL DEFAULT 1,
    exam_code_id    INTEGER REFERENCES exam_codes(id),
    created_at      TEXT NOT NULL,
    UNIQUE (exam_session_id, student_id)
);

CREATE TABLE IF NOT EXISTS handover_logs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id        INTEGER NOT NULL REFERENCES exams(id),
    from_user_id   INTEGER NOT NULL REFERENCES users(id),
    to_user_id     INTEGER NOT NULL REFERENCES users(id),
    note           TEXT DEFAULT '',
    handed_over_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS submissions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_session_id INTEGER NOT NULL REFERENCES exam_sessions(id) ON DELETE CASCADE,
    student_id      INTEGER NOT NULL REFERENCES users(id),
    exam_code_id    INTEGER NOT NULL REFERENCES exam_codes(id),
    status          TEXT NOT NULL DEFAULT 'IN_PROGRESS'
                    CHECK (status IN ('IN_PROGRESS', 'SUBMITTED', 'AUTO_SUBMITTED')),
    last_seq        INTEGER NOT NULL DEFAULT 0,
    started_at      TEXT NOT NULL,
    submitted_at    TEXT,
    saved_at        TEXT NOT NULL,
    UNIQUE (exam_session_id, student_id)
);

CREATE TABLE IF NOT EXISTS submission_answers (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id      INTEGER NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    question_id        INTEGER NOT NULL REFERENCES question_bank(id),
    selected_option_id INTEGER,
    is_flagged         INTEGER NOT NULL DEFAULT 0 CHECK (is_flagged IN (0, 1)),
    seq                INTEGER NOT NULL DEFAULT 0,
    saved_at           TEXT NOT NULL,
    UNIQUE (submission_id, question_id)
);

CREATE TABLE IF NOT EXISTS results (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id   INTEGER NOT NULL UNIQUE REFERENCES submissions(id) ON DELETE CASCADE,
    exam_session_id INTEGER NOT NULL REFERENCES exam_sessions(id),
    student_id      INTEGER NOT NULL REFERENCES users(id),
    correct_count   INTEGER NOT NULL DEFAULT 0,
    total_questions INTEGER NOT NULL DEFAULT 0,
    score           REAL NOT NULL DEFAULT 0.0,
    graded_at       TEXT NOT NULL,
    published       INTEGER NOT NULL DEFAULT 0 CHECK (published IN (0, 1)),
    approval_status TEXT NOT NULL DEFAULT 'PENDING'
                     CHECK (approval_status IN ('PENDING','APPROVED','RETURNED')),
    approved_by     INTEGER REFERENCES users(id),
    approved_at     TEXT
);

CREATE INDEX IF NOT EXISTS idx_submissions_student ON submissions(student_id);
CREATE INDEX IF NOT EXISTS idx_exam_reg_student ON exam_registrations(student_id);
CREATE INDEX IF NOT EXISTS idx_results_session ON results(exam_session_id);

CREATE TABLE IF NOT EXISTS review_requests (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    result_id       INTEGER NOT NULL REFERENCES results(id) ON DELETE CASCADE,
    student_id      INTEGER NOT NULL REFERENCES users(id),
    reason          TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
    processed_by    INTEGER REFERENCES users(id),
    resolution_note TEXT DEFAULT '',
    created_at      TEXT NOT NULL,
    processed_at    TEXT
);

CREATE TABLE IF NOT EXISTS review_history (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    review_request_id INTEGER NOT NULL REFERENCES review_requests(id) ON DELETE CASCADE,
    result_id         INTEGER NOT NULL REFERENCES results(id) ON DELETE CASCADE,
    old_score         REAL NOT NULL,
    new_score         REAL NOT NULL,
    changed_by        INTEGER NOT NULL REFERENCES users(id),
    reason            TEXT NOT NULL,
    changed_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_session_id INTEGER NOT NULL REFERENCES exam_sessions(id) ON DELETE CASCADE,
    student_id      INTEGER REFERENCES users(id),
    reported_by     INTEGER NOT NULL REFERENCES users(id),
    severity        TEXT NOT NULL DEFAULT 'MEDIUM' CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH')),
    description     TEXT NOT NULL,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER REFERENCES users(id),
    username    TEXT DEFAULT '',
    ip_addr     TEXT DEFAULT '',
    action      TEXT NOT NULL,
    target_type TEXT DEFAULT '',
    target_id   TEXT DEFAULT '',
    detail      TEXT DEFAULT '',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    action TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT DEFAULT '',
    entity_type TEXT DEFAULT '',
    entity_id TEXT DEFAULT '',
    is_read INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0,1)),
    created_at TEXT NOT NULL,
    read_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_logs(action);

-- Bổ sung luồng kỳ thi theo state machine của đồ án
CREATE TABLE IF NOT EXISTS exam_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    subject_id INTEGER NOT NULL REFERENCES subjects(id),
    bank_file TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'NHAP'
        CHECK (status IN ('NHAP','CHO_PDT_DUYET','DA_DUYET','DA_TAO_DE','DA_XEP_LICH','DANG_THI','KET_THUC','BI_TU_CHOI')),
    reject_reason TEXT DEFAULT '',
    created_by INTEGER NOT NULL REFERENCES users(id),
    pdt_by INTEGER REFERENCES users(id),
    khoa_by INTEGER REFERENCES users(id),
    semester TEXT DEFAULT '',
    academic_year TEXT DEFAULT '',
    expected_student_count INTEGER NOT NULL DEFAULT 0,
    expected_question_count INTEGER NOT NULL DEFAULT 30,
    expected_paper_count INTEGER NOT NULL DEFAULT 5,
    duration_minutes INTEGER NOT NULL DEFAULT 45,
    exam_type TEXT DEFAULT 'TRAC_NGHIEM',
    suggested_exam_date TEXT DEFAULT '',
    suggested_start_time TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exam_request_bank_questions (
    request_id  INTEGER NOT NULL REFERENCES exam_requests(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES question_bank(id),
    PRIMARY KEY (request_id, question_id)
);

CREATE TABLE IF NOT EXISTS exam_papers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id INTEGER NOT NULL REFERENCES exam_requests(id) ON DELETE CASCADE,
    paper_no INTEGER NOT NULL,
    seed INTEGER NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DA_TAO',
    approved_by INTEGER REFERENCES users(id),
    approved_at TEXT,
    return_reason TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(request_id, paper_no)
);

CREATE TABLE IF NOT EXISTS exam_request_papers (
    paper_id INTEGER PRIMARY KEY REFERENCES exam_papers(id) ON DELETE CASCADE,
    exam_id  INTEGER NOT NULL UNIQUE REFERENCES exams(id)
);

CREATE TABLE IF NOT EXISTS exam_paper_questions (
    paper_id INTEGER NOT NULL REFERENCES exam_papers(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES question_bank(id),
    position INTEGER NOT NULL,
    option_order TEXT NOT NULL,
    points REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (paper_id, question_id)
);
