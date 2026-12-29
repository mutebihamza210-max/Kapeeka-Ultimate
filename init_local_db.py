"""Kapeeka Ultimate — Local SQLite Database Initializer (creates/upgrades kapeeka.db)."""
import sqlite3
import os
import secrets
from werkzeug.security import generate_password_hash

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(ROOT_DIR, "kapeeka.db")

conn = sqlite3.connect(DB_PATH)
conn.execute("PRAGMA foreign_keys = ON")

conn.executescript("""
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name     TEXT DEFAULT '',
    role          TEXT NOT NULL DEFAULT 'staff',
    created_at    TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS students (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    reg_no          TEXT UNIQUE NOT NULL,
    pay_code        TEXT UNIQUE,
    full_name       TEXT NOT NULL,
    age             INTEGER DEFAULT 0,
    gender          TEXT DEFAULT '',
    class_name      TEXT NOT NULL,
    stream          TEXT NOT NULL DEFAULT 'Main',
    level           TEXT DEFAULT 'O-Level',
    residence       TEXT DEFAULT 'Day',
    previous_school TEXT DEFAULT '',
    student_type    TEXT NOT NULL DEFAULT 'Newcomer',
    pays_uniform    INTEGER DEFAULT 0,
    photo_filename  TEXT DEFAULT '',
    password_hash   TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'Active',
    leave_reason    TEXT DEFAULT '',
    leave_date      TEXT DEFAULT '',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS subjects (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    code TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS fee_structures (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    level         TEXT NOT NULL,
    residence     TEXT NOT NULL,
    tuition_fees  INTEGER NOT NULL,
    requirements  INTEGER NOT NULL DEFAULT 0,
    medical       INTEGER NOT NULL DEFAULT 0,
    practical     INTEGER NOT NULL DEFAULT 0,
    total_fees    INTEGER NOT NULL,
    UNIQUE(level, residence)
);

CREATE TABLE IF NOT EXISTS class_fees (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    class_name   TEXT NOT NULL,
    stream       TEXT DEFAULT 'All',
    term         TEXT DEFAULT 'Term 1',
    total_fees   INTEGER NOT NULL DEFAULT 0,
    UNIQUE(class_name, stream, term)
);

CREATE TABLE IF NOT EXISTS school_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fee_payments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id   INTEGER NOT NULL,
    amount       INTEGER NOT NULL CHECK(amount > 0),
    date         TEXT NOT NULL,
    term         TEXT DEFAULT 'Term 1',
    method       TEXT DEFAULT 'Cash',
    receipt_no   TEXT UNIQUE,
    recorded_by  TEXT DEFAULT 'Bursar',
    fee_category TEXT DEFAULT 'School Fees',
    voided       INTEGER DEFAULT 0,
    void_reason  TEXT DEFAULT '',
    voided_by    TEXT DEFAULT '',
    voided_at    TEXT DEFAULT '',
    approved_by  TEXT DEFAULT '',
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS results (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id  INTEGER NOT NULL,
    subject     TEXT NOT NULL,
    class_name  TEXT NOT NULL,
    stream      TEXT NOT NULL,
    term        TEXT NOT NULL,
    exam_type   TEXT DEFAULT 'End of Term',
    marks       INTEGER NOT NULL CHECK(marks BETWEEN 0 AND 100),
    entered_by  TEXT DEFAULT 'Teacher',
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS academic_reports (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id       INTEGER NOT NULL,
    term             TEXT NOT NULL,
    total_marks      INTEGER DEFAULT 0,
    average_marks    REAL DEFAULT 0,
    grade            TEXT DEFAULT '',
    aggregate        INTEGER DEFAULT 0,
    position         INTEGER DEFAULT 0,
    out_of           INTEGER DEFAULT 0,
    teacher_comment  TEXT DEFAULT '',
    head_comment     TEXT DEFAULT '',
    promotion_status TEXT DEFAULT '',
    published        INTEGER DEFAULT 0,
    updated_at       TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(student_id, term),
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS timetables (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    class_name  TEXT NOT NULL,
    stream      TEXT NOT NULL,
    item_type   TEXT NOT NULL CHECK(item_type IN ('exam','test')),
    subject     TEXT NOT NULL,
    title       TEXT NOT NULL,
    exam_date   TEXT NOT NULL,
    start_time  TEXT NOT NULL,
    end_time    TEXT NOT NULL,
    venue       TEXT DEFAULT 'Main Hall',
    term        TEXT DEFAULT 'Term 1'
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    action     TEXT NOT NULL,
    entity     TEXT NOT NULL,
    entity_id  INTEGER,
    details    TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS invoices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_no      TEXT UNIQUE NOT NULL,
    student_id      INTEGER NOT NULL,
    term            TEXT NOT NULL,
    tuition         INTEGER NOT NULL DEFAULT 0,
    boarding_meals  INTEGER NOT NULL DEFAULT 0,
    transport       INTEGER NOT NULL DEFAULT 0,
    requirements    INTEGER NOT NULL DEFAULT 0,
    medical         INTEGER NOT NULL DEFAULT 0,
    practical       INTEGER NOT NULL DEFAULT 0,
    uniform         INTEGER NOT NULL DEFAULT 0,
    total_amount    INTEGER NOT NULL DEFAULT 0,
    due_date        TEXT DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'Unpaid',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS payment_plans (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id         INTEGER NOT NULL,
    invoice_id         INTEGER NOT NULL,
    total_installments INTEGER NOT NULL DEFAULT 3,
    paid_installments  INTEGER NOT NULL DEFAULT 0,
    next_due_date      TEXT DEFAULT '',
    notes              TEXT DEFAULT '',
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE,
    FOREIGN KEY(invoice_id) REFERENCES invoices(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS gateway_transactions (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    provider              TEXT NOT NULL,
    tx_ref                TEXT UNIQUE NOT NULL,
    student_reg_no        TEXT DEFAULT '',
    invoice_no            TEXT DEFAULT '',
    amount                INTEGER NOT NULL,
    status                TEXT NOT NULL DEFAULT 'Pending',
    reconciled_payment_id INTEGER,
    raw_payload           TEXT DEFAULT '',
    created_at            TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS hr_staff (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    staff_no      TEXT UNIQUE NOT NULL,
    full_name     TEXT NOT NULL,
    role          TEXT DEFAULT 'Teacher',
    department    TEXT DEFAULT 'Academics',
    basic_salary  INTEGER NOT NULL DEFAULT 0,
    allowances    INTEGER NOT NULL DEFAULT 0,
    overtime_rate INTEGER NOT NULL DEFAULT 5000,
    bank_momo     TEXT DEFAULT '',
    nssf_number   TEXT DEFAULT '',
    tin_number    TEXT DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'Active'
);

CREATE TABLE IF NOT EXISTS payroll_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    month_year      TEXT UNIQUE NOT NULL,
    status          TEXT DEFAULT 'Processed',
    approval_status TEXT DEFAULT 'Pending',
    processed_by    TEXT DEFAULT 'Bursar',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS payslips (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    payroll_run_id   INTEGER NOT NULL,
    staff_id         INTEGER NOT NULL,
    basic_pay        INTEGER NOT NULL,
    allowances       INTEGER NOT NULL DEFAULT 0,
    overtime_hours   INTEGER NOT NULL DEFAULT 0,
    overtime_pay     INTEGER NOT NULL DEFAULT 0,
    gross_pay        INTEGER NOT NULL,
    nssf_employee    INTEGER NOT NULL DEFAULT 0,
    nssf_employer    INTEGER NOT NULL DEFAULT 0,
    paye_tax         INTEGER NOT NULL DEFAULT 0,
    other_deductions INTEGER NOT NULL DEFAULT 0,
    net_pay          INTEGER NOT NULL,
    generated_at     TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(payroll_run_id) REFERENCES payroll_runs(id) ON DELETE CASCADE,
    FOREIGN KEY(staff_id) REFERENCES hr_staff(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS vendors (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    category     TEXT DEFAULT 'Supplier',
    phone        TEXT DEFAULT '',
    email        TEXT DEFAULT '',
    tin          TEXT DEFAULT '',
    contract_ref TEXT DEFAULT '',
    bank_details TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    po_number       TEXT UNIQUE NOT NULL,
    vendor_id       INTEGER NOT NULL,
    description     TEXT NOT NULL,
    amount          INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'Approved',
    approval_status TEXT DEFAULT 'Pending',
    requested_by    TEXT DEFAULT '',
    approved_by     TEXT DEFAULT '',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(vendor_id) REFERENCES vendors(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS supplier_invoices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_no      TEXT NOT NULL,
    vendor_id       INTEGER NOT NULL,
    po_id           INTEGER,
    category        TEXT DEFAULT 'Supplier Bill',
    amount          INTEGER NOT NULL,
    due_date        TEXT DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'Unpaid',
    approval_status TEXT DEFAULT 'Pending',
    paid_date       TEXT DEFAULT '',
    payment_ref     TEXT DEFAULT '',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(vendor_id, invoice_no),
    FOREIGN KEY(vendor_id) REFERENCES vendors(id) ON DELETE CASCADE,
    FOREIGN KEY(po_id) REFERENCES purchase_orders(id)
);

CREATE TABLE IF NOT EXISTS inventory_items (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    item_code     TEXT UNIQUE NOT NULL,
    name          TEXT NOT NULL,
    category      TEXT DEFAULT 'Consumable',
    unit          TEXT DEFAULT 'Pcs',
    quantity      INTEGER NOT NULL DEFAULT 0,
    reorder_level INTEGER NOT NULL DEFAULT 10,
    unit_cost     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS stock_movements (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id       INTEGER NOT NULL,
    movement_type TEXT NOT NULL CHECK(movement_type IN ('IN','OUT')),
    quantity      INTEGER NOT NULL,
    reference     TEXT DEFAULT '',
    recorded_by   TEXT DEFAULT 'Storekeeper',
    created_at    TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(item_id) REFERENCES inventory_items(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS fixed_assets (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_tag         TEXT UNIQUE NOT NULL,
    name              TEXT NOT NULL,
    category          TEXT DEFAULT 'Equipment',
    purchase_date     TEXT NOT NULL,
    purchase_cost     INTEGER NOT NULL,
    salvage_value     INTEGER NOT NULL DEFAULT 0,
    useful_life_years INTEGER NOT NULL DEFAULT 5,
    status            TEXT DEFAULT 'Active'
);

CREATE TABLE IF NOT EXISTS approval_requests (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    request_type     TEXT NOT NULL,
    reference_id     INTEGER,
    reference_no     TEXT DEFAULT '',
    description      TEXT DEFAULT '',
    amount           INTEGER NOT NULL DEFAULT 0,
    requested_by     TEXT NOT NULL,
    requested_role   TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'Pending',
    requires_level2  INTEGER NOT NULL DEFAULT 0,
    level1_by        TEXT DEFAULT '',
    level1_at        TEXT DEFAULT '',
    level2_by        TEXT DEFAULT '',
    level2_at        TEXT DEFAULT '',
    rejection_reason TEXT DEFAULT '',
    created_at       TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS receipt_snapshots (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    payment_id    INTEGER NOT NULL,
    action        TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    performed_by  TEXT NOT NULL,
    created_at    TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS backup_logs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    backup_file  TEXT NOT NULL,
    size_bytes   INTEGER NOT NULL DEFAULT 0,
    sha256       TEXT NOT NULL,
    integrity    TEXT NOT NULL DEFAULT 'ok',
    destination  TEXT NOT NULL DEFAULT 'Local',
    created_by   TEXT NOT NULL DEFAULT 'System',
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS cloud_backup_logs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    backup_file  TEXT NOT NULL,
    size_bytes   INTEGER NOT NULL DEFAULT 0,
    sha256_enc   TEXT NOT NULL,
    storage      TEXT NOT NULL DEFAULT 'S3',
    remote_key   TEXT DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'Uploaded',
    note         TEXT DEFAULT '',
    created_by   TEXT DEFAULT 'System',
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS lesson_timetables (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    class_name    TEXT NOT NULL,
    stream        TEXT DEFAULT 'All',
    weekday       INTEGER NOT NULL,
    term          TEXT DEFAULT 'Term 1',
    academic_year INTEGER NOT NULL,
    subject       TEXT DEFAULT '',
    title         TEXT DEFAULT '',
    starts_at     TEXT NOT NULL,
    ends_at       TEXT DEFAULT '',
    room          TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS announcements (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL,
    body       TEXT NOT NULL,
    created_by TEXT DEFAULT '',
    audience   TEXT DEFAULT 'all',
    published  INTEGER DEFAULT 1,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    expires_at TEXT
);

CREATE TABLE IF NOT EXISTS syllabi (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    class_name TEXT NOT NULL,
    stream     TEXT DEFAULT 'All',
    subject    TEXT NOT NULL,
    term       TEXT DEFAULT 'Term 1',
    title      TEXT NOT NULL,
    content    TEXT DEFAULT '',
    published  INTEGER DEFAULT 1,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS assignments (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    class_name      TEXT NOT NULL,
    stream          TEXT DEFAULT 'All',
    subject         TEXT DEFAULT '',
    title           TEXT NOT NULL,
    description     TEXT DEFAULT '',
    submission_type TEXT DEFAULT 'text_or_file',
    due_at          TEXT,
    published       INTEGER DEFAULT 1,
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS assignment_submissions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL,
    student_id    INTEGER NOT NULL,
    answer_text   TEXT DEFAULT '',
    stored_name   TEXT DEFAULT '',
    original_name TEXT DEFAULT '',
    submitted_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    score         REAL,
    feedback      TEXT DEFAULT '',
    UNIQUE(assignment_id, student_id),
    FOREIGN KEY(assignment_id) REFERENCES assignments(id) ON DELETE CASCADE,
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS subject_enrollments (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id    INTEGER NOT NULL,
    subject_name  TEXT NOT NULL,
    term          TEXT NOT NULL,
    academic_year INTEGER NOT NULL,
    status        TEXT DEFAULT 'Pending',
    UNIQUE(student_id, subject_name, term, academic_year),
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS quizzes (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    class_name   TEXT NOT NULL,
    stream       TEXT DEFAULT 'All',
    subject      TEXT DEFAULT '',
    title        TEXT NOT NULL,
    instructions TEXT DEFAULT '',
    opens_at     TEXT,
    closes_at    TEXT,
    published    INTEGER DEFAULT 1,
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS quiz_questions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    quiz_id        INTEGER NOT NULL,
    question_text  TEXT NOT NULL,
    option_a       TEXT NOT NULL,
    option_b       TEXT NOT NULL,
    option_c       TEXT NOT NULL,
    option_d       TEXT NOT NULL,
    correct_option TEXT NOT NULL CHECK (correct_option IN ('A','B','C','D')),
    points         INTEGER DEFAULT 1,
    display_order  INTEGER DEFAULT 0,
    FOREIGN KEY(quiz_id) REFERENCES quizzes(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS quiz_attempts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    quiz_id      INTEGER NOT NULL,
    student_id   INTEGER NOT NULL,
    score        INTEGER DEFAULT 0,
    max_score    INTEGER DEFAULT 0,
    submitted_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(quiz_id, student_id),
    FOREIGN KEY(quiz_id) REFERENCES quizzes(id) ON DELETE CASCADE,
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS quiz_answers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id  INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    selected    TEXT NOT NULL,
    is_correct  INTEGER DEFAULT 0,
    FOREIGN KEY(attempt_id) REFERENCES quiz_attempts(id) ON DELETE CASCADE,
    FOREIGN KEY(question_id) REFERENCES quiz_questions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS scholarship_awards (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id    INTEGER NOT NULL,
    name          TEXT NOT NULL,
    sponsor       TEXT DEFAULT '',
    award_amount  INTEGER NOT NULL DEFAULT 0,
    currency      TEXT DEFAULT 'UGX',
    academic_year INTEGER NOT NULL,
    term          TEXT DEFAULT 'Term 1',
    status        TEXT DEFAULT 'Approved',
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS attendance_records (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id      INTEGER NOT NULL,
    attendance_date TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'Present',
    notes           TEXT DEFAULT '',
    UNIQUE(student_id, attendance_date),
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS absence_alerts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id      INTEGER NOT NULL,
    attendance_date TEXT NOT NULL,
    status          TEXT DEFAULT 'Open',
    alert_text      TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE
);
""")

def add_col(table, col, definition):
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {definition}")

add_col("students", "level", "TEXT DEFAULT 'O-Level'")
add_col("students", "residence", "TEXT DEFAULT 'Day'")
add_col("students", "pays_uniform", "INTEGER DEFAULT 0")
add_col("students", "leave_reason", "TEXT DEFAULT ''")
add_col("students", "leave_date", "TEXT DEFAULT ''")
add_col("fee_payments", "fee_category", "TEXT DEFAULT 'School Fees'")
add_col("fee_payments", "voided", "INTEGER DEFAULT 0")
add_col("fee_payments", "void_reason", "TEXT DEFAULT ''")
add_col("fee_payments", "voided_by", "TEXT DEFAULT ''")
add_col("fee_payments", "voided_at", "TEXT DEFAULT ''")
add_col("fee_payments", "approved_by", "TEXT DEFAULT ''")
add_col("purchase_orders", "approval_status", "TEXT DEFAULT 'Pending'")
add_col("supplier_invoices", "approval_status", "TEXT DEFAULT 'Pending'")
add_col("payroll_runs", "approval_status", "TEXT DEFAULT 'Pending'")

conn.executemany(
    "INSERT OR IGNORE INTO subjects (name, code) VALUES (?, ?)",
    [
        ("Mathematics","MATH"),("English","ENG"),("Physics","PHY"),("Chemistry","CHEM"),
        ("Biology","BIO"),("History","HIST"),("Geography","GEO"),("Computer Studies","ICT"),
        ("Kiswahili","KISW"),("Entrepreneurship","ENT"),("Christian Religious Education","CRE"),
        ("Physical Education","PE")
    ]
)

fees = [
    ("O-Level","Day",300000,50000,0,60000,410000),
    ("O-Level","Boarding",600000,60000,20000,60000,740000),
    ("A-Level","Day",350000,50000,0,0,400000),
    ("A-Level","Boarding",650000,60000,20000,0,730000),
]
conn.executemany("""
    INSERT INTO fee_structures (level,residence,tuition_fees,requirements,medical,practical,total_fees)
    VALUES (?,?,?,?,?,?,?)
    ON CONFLICT(level,residence) DO NOTHING
""", fees)

conn.execute("""
    INSERT INTO school_settings (key, value) VALUES ('uniform_fee','220000')
    ON CONFLICT(key) DO NOTHING
""")

bootstrap_username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "").strip()
bootstrap_password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
if bootstrap_username and bootstrap_password:
    conn.execute(
        "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, 'admin') ON CONFLICT(username) DO NOTHING",
        (bootstrap_username, generate_password_hash(bootstrap_password), "System Administrator"),
    )
elif conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
    if os.environ.get("APP_ENV", "").lower() == "production":
        raise RuntimeError("Production initialization requires BOOTSTRAP_ADMIN_USERNAME and BOOTSTRAP_ADMIN_PASSWORD.")
    temp_password = secrets.token_urlsafe(24)
    conn.execute(
        "INSERT INTO users (username, password_hash, full_name, role) VALUES ('admin', ?, 'System Administrator', 'admin')",
        (generate_password_hash(temp_password),),
    )
    print(f"Initial administrator created. Username: admin | Temporary password: {temp_password}")

if os.environ.get("ALLOW_DEMO_DATA") == "1" and conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 0:
    demo = [
        ("KHS/2026/001","Jane Doe",15,"Female","S.2","Blue","O-Level","Boarding","Newcomer",1),
        ("KHS/2026/002","Nakato Shifrah",17,"Female","S.5","Science","A-Level","Day","Newcomer",1),
    ]
    for reg, name, age, gender, cls, stream, level, res, stype, uniform in demo:
        conn.execute("""
            INSERT INTO students
            (reg_no, full_name, age, gender, class_name, stream, level, residence,
             student_type, pays_uniform, password_hash, status)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,'Active')
        """, (reg, name, age, gender, cls, stream, level, res, stype, uniform,
              generate_password_hash(secrets.token_urlsafe(18))))

conn.commit()
# Ensure admission tables and extended student columns exist for SQLite parity
for _col, _col_def in (
    ("guardian_name", "TEXT NOT NULL DEFAULT ''"),
    ("guardian_phone", "TEXT NOT NULL DEFAULT ''"),
    ("guardian_email", "TEXT NOT NULL DEFAULT ''"),
    ("religion", "TEXT NOT NULL DEFAULT ''"),
    ("admission_term", "TEXT NOT NULL DEFAULT ''"),
    ("admission_year", "INTEGER"),
):
    _existing = {r[1] for r in conn.execute("PRAGMA table_info(students)").fetchall()}
    if _col not in _existing:
        conn.execute(f"ALTER TABLE students ADD COLUMN {_col} {_col_def}")

conn.executescript("""
CREATE TABLE IF NOT EXISTS admission_applications (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    application_no      TEXT UNIQUE NOT NULL,
    access_code_hash    TEXT NOT NULL,
    applicant_name      TEXT NOT NULL,
    age                 INTEGER NOT NULL CHECK(age BETWEEN 3 AND 30),
    gender              TEXT DEFAULT '',
    religion            TEXT DEFAULT '',
    requested_class     TEXT NOT NULL,
    requested_stream    TEXT NOT NULL DEFAULT 'Main',
    requested_residence TEXT NOT NULL DEFAULT 'Day',
    admission_term      TEXT NOT NULL CHECK(admission_term IN ('Term 1','Term 2','Term 3')),
    admission_year      INTEGER NOT NULL,
    previous_school     TEXT DEFAULT '',
    guardian_name       TEXT NOT NULL,
    guardian_phone      TEXT NOT NULL,
    guardian_email      TEXT DEFAULT '',
    application_status  TEXT NOT NULL DEFAULT 'Submitted'
                        CHECK(application_status IN ('Submitted','Under Review','Accepted','Rejected')),
    reviewer_notes      TEXT DEFAULT '',
    created_by          INTEGER REFERENCES users(id),
    reviewed_by         TEXT DEFAULT '',
    reviewed_at         TEXT,
    student_id          INTEGER REFERENCES students(id),
    submitted_at        TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS admission_documents (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id  INTEGER NOT NULL REFERENCES admission_applications(id) ON DELETE CASCADE,
    original_name   TEXT NOT NULL,
    stored_name     TEXT UNIQUE NOT NULL,
    content_type    TEXT NOT NULL DEFAULT 'application/octet-stream',
    size_bytes      INTEGER NOT NULL CHECK(size_bytes > 0),
    uploaded_at     TEXT DEFAULT CURRENT_TIMESTAMP
);
""")
conn.commit()


conn.executescript("""

CREATE TABLE IF NOT EXISTS budget_items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    fiscal_year     INTEGER NOT NULL,
    term            TEXT NOT NULL DEFAULT 'All',
    category        TEXT NOT NULL,
    item_type       TEXT NOT NULL CHECK(item_type IN ('Income','Expense')),
    planned_amount  REAL NOT NULL DEFAULT 0 CHECK(planned_amount >= 0),
    notes           TEXT DEFAULT '',
    created_by      TEXT DEFAULT 'bursar',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(fiscal_year, term, category, item_type)
);

CREATE TABLE IF NOT EXISTS lesson_plans (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    class_name      TEXT NOT NULL,
    stream          TEXT NOT NULL DEFAULT 'All',
    subject         TEXT NOT NULL,
    term            TEXT NOT NULL CHECK(term IN ('Term 1','Term 2','Term 3')),
    week_no         INTEGER NOT NULL DEFAULT 1 CHECK(week_no BETWEEN 1 AND 20),
    lesson_date     TEXT NOT NULL,
    topic           TEXT NOT NULL,
    objectives      TEXT DEFAULT '',
    activities      TEXT DEFAULT '',
    resources       TEXT DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'Planned' CHECK(status IN ('Planned','Taught','Postponed')),
    created_by      TEXT NOT NULL DEFAULT 'staff',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);
""")
conn.commit()

conn.close()
print("Local SQLite database ready at:", DB_PATH)
