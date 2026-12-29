import sqlite3
import os
import secrets
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "kapeeka.db")

conn = sqlite3.connect(DB_PATH)
conn.execute("PRAGMA foreign_keys = ON")

conn.executescript("""
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    full_name     TEXT DEFAULT '',
    role          TEXT NOT NULL DEFAULT 'staff',
    created_at    TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS students (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    reg_no          TEXT NOT NULL UNIQUE,
    pay_code        TEXT UNIQUE,
    full_name       TEXT NOT NULL,
    age             INTEGER DEFAULT 0,
    gender          TEXT DEFAULT '',
    class_name      TEXT NOT NULL,
    stream          TEXT NOT NULL DEFAULT 'Main',
    previous_school TEXT DEFAULT '',
    student_type    TEXT NOT NULL DEFAULT 'Newcomer',
    photo_filename  TEXT DEFAULT '',
    password_hash   TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'Active',
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS class_fees (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    class_name   TEXT NOT NULL,
    stream       TEXT DEFAULT 'All',
    term         TEXT DEFAULT 'Term 1',
    total_fees   INTEGER NOT NULL DEFAULT 0,
    UNIQUE(class_name, stream, term)
);

CREATE TABLE IF NOT EXISTS fee_payments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id  INTEGER NOT NULL,
    amount      INTEGER NOT NULL CHECK(amount > 0),
    date        TEXT NOT NULL,
    term        TEXT DEFAULT 'Term 1',
    method      TEXT DEFAULT 'Cash',
    receipt_no  TEXT UNIQUE,
    recorded_by TEXT DEFAULT 'Bursar',
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS subjects (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    code TEXT DEFAULT ''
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
""")

# Seed subjects
if conn.execute("SELECT COUNT(*) FROM subjects").fetchone()[0] == 0:
    subjects = [
        ("Mathematics", "MATH"),
        ("English", "ENG"),
        ("Physics", "PHY"),
        ("Chemistry", "CHEM"),
        ("Biology", "BIO"),
        ("History", "HIST"),
        ("Geography", "GEO"),
        ("Computer Studies", "ICT"),
        ("Kiswahili", "KISW"),
        ("Entrepreneurship", "ENT"),
        ("Christian Religious Education", "CRE"),
        ("Physical Education", "PE"),
    ]
    conn.executemany("INSERT INTO subjects (name, code) VALUES (?, ?)", subjects)

# Bootstrap the first admin only from local environment values. Never reset an
# existing admin password when the initializer is run again.
bootstrap_username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "").strip()
bootstrap_password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
    if bootstrap_username and bootstrap_password:
        conn.execute(
            "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, ?)",
            (bootstrap_username, generate_password_hash(bootstrap_password), "Head Teacher / Admin", "admin")
        )
    elif os.environ.get("APP_ENV", "").lower() != "production":
        temp_password = secrets.token_urlsafe(24)
        conn.execute(
            "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, ?)",
            ("admin", generate_password_hash(temp_password), "Head Teacher / Admin", "admin")
        )
        print(f"Initial administrator created. Username: admin | Temporary password: {temp_password}")

conn.commit()
conn.close()
print("Master database created at:", DB_PATH)
