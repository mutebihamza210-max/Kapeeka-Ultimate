import sqlite3
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SQLITE = ROOT / "kapeeka_sms.db"


class DB:
    def __init__(self, db_path: str = ""):
        self.db_path = str(db_path or DEFAULT_SQLITE)

    def connect(self):
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def execute(self, sql: str, params=()):
        conn = self.connect()
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
            return cur
        finally:
            conn.close()

    def query_all(self, sql: str, params=()):
        conn = self.connect()
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            rows = cur.fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def query_one(self, sql: str, params=()):
        rows = self.query_all(sql, params)
        return rows[0] if rows else None


SCHEMA_SQLITE = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS roles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    permissions TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    email TEXT UNIQUE,
    password_hash TEXT NOT NULL,
    role_id INTEGER NOT NULL REFERENCES roles(id),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS academic_years (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS academic_terms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    academic_year_id INTEGER NOT NULL REFERENCES academic_years(id),
    name TEXT NOT NULL,
    start_date TEXT,
    end_date TEXT
);

CREATE TABLE IF NOT EXISTS classes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    academic_year_id INTEGER NOT NULL REFERENCES academic_years(id),
    class_teacher_id INTEGER REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admission_no TEXT UNIQUE NOT NULL,
    user_id INTEGER UNIQUE REFERENCES users(id),
    full_name TEXT NOT NULL,
    dob TEXT,
    gender TEXT,
    class_id INTEGER REFERENCES classes(id),
    status TEXT NOT NULL DEFAULT 'applicant',
    medical_info TEXT,
    disciplinary_history TEXT DEFAULT '[]',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS guardians (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    phone TEXT,
    email TEXT,
    relationship TEXT
);

CREATE TABLE IF NOT EXISTS student_guardians (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    guardian_id INTEGER NOT NULL REFERENCES guardians(id) ON DELETE CASCADE,
    is_primary INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS enrollments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    class_id INTEGER NOT NULL REFERENCES classes(id),
    term_id INTEGER REFERENCES academic_terms(id),
    enrolled_at TEXT DEFAULT CURRENT_DATE,
    UNIQUE(student_id, class_id, term_id)
);

CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    credit_hours INTEGER NOT NULL DEFAULT 1,
    class_id INTEGER REFERENCES classes(id),
    prerequisites TEXT DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS timetable_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id INTEGER NOT NULL REFERENCES courses(id),
    teacher_id INTEGER NOT NULL REFERENCES users(id),
    room TEXT,
    day_of_week TEXT NOT NULL,
    period_no INTEGER NOT NULL,
    UNIQUE(room, day_of_week, period_no)
);

CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    timetable_slot_id INTEGER NOT NULL REFERENCES timetable_slots(id),
    status TEXT NOT NULL,
    recorded_by INTEGER REFERENCES users(id),
    recorded_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS assessments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id INTEGER NOT NULL REFERENCES courses(id),
    title TEXT NOT NULL,
    type TEXT NOT NULL,
    max_score REAL NOT NULL,
    weight REAL NOT NULL,
    term_id INTEGER REFERENCES academic_terms(id)
);

CREATE TABLE IF NOT EXISTS grades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    assessment_id INTEGER NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    raw_score REAL NOT NULL,
    grade_letter TEXT,
    gpa_points REAL,
    entered_by INTEGER REFERENCES users(id),
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(assessment_id, student_id)
);

CREATE TABLE IF NOT EXISTS fee_structures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    class_id INTEGER NOT NULL REFERENCES classes(id),
    term_id INTEGER NOT NULL REFERENCES academic_terms(id),
    category TEXT NOT NULL,
    amount REAL NOT NULL,
    is_mandatory INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_no TEXT UNIQUE NOT NULL,
    student_id INTEGER NOT NULL REFERENCES students(id),
    term_id INTEGER NOT NULL REFERENCES academic_terms(id),
    total_amount REAL NOT NULL DEFAULT 0,
    amount_paid REAL NOT NULL DEFAULT 0,
    balance REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'unpaid',
    due_date TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS invoice_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    fee_structure_id INTEGER REFERENCES fee_structures(id),
    description TEXT NOT NULL,
    amount REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id),
    student_id INTEGER NOT NULL REFERENCES students(id),
    amount REAL NOT NULL,
    method TEXT NOT NULL,
    reference_no TEXT UNIQUE,
    status TEXT NOT NULL DEFAULT 'confirmed',
    received_by INTEGER REFERENCES users(id),
    paid_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS scholarships (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id),
    term_id INTEGER REFERENCES academic_terms(id),
    type TEXT NOT NULL,
    amount REAL NOT NULL,
    approved_by INTEGER REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS clearance_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    term_id INTEGER REFERENCES academic_terms(id),
    rule_name TEXT NOT NULL,
    min_paid_pct REAL DEFAULT 70,
    blocks_exams INTEGER DEFAULT 1,
    blocks_reports INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS student_clearances (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    term_id INTEGER NOT NULL REFERENCES academic_terms(id),
    paid_pct REAL NOT NULL DEFAULT 0,
    can_take_exam INTEGER NOT NULL DEFAULT 0,
    can_get_report INTEGER NOT NULL DEFAULT 0,
    reason TEXT,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(student_id, term_id)
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id),
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id INTEGER,
    details TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def init_db(db: DB = None):
    db = db or DB()
    conn = db.connect()
    try:
        conn.executescript(SCHEMA_SQLITE)
        conn.commit()
    finally:
        conn.close()

    _seed_defaults(db)


def _seed_defaults(db: DB):
    from .auth import hash_password

    production = os.environ.get("APP_ENV", "").lower() == "production"

    existing = db.query_one("SELECT COUNT(*) AS c FROM roles")
    if existing and existing["c"] == 0:
        roles = [
            ("super_admin", '["*"]'),
            ("accountant", '["fees.read","fees.write","invoices.create","invoices.read","payments.create","payments.reconcile","reports.financial","clearance.recalculate","students.read"]'),
            ("teacher", '["courses.read","timetable.read","attendance.write","assessments.write","grades.write","grades.read","report_card.generate","students.read"]'),
            ("student", '["profile.read_self","grades.read_self","timetable.read_self","invoices.read_self","lms.submit","lms.quiz_take"]'),
            ("parent", '["profile.read_child","grades.read_child","attendance.read_child","invoices.read_child","report_card.download_child"]'),
        ]
        for name, perms in roles:
            db.execute("INSERT INTO roles (name, permissions) VALUES (?, ?)", (name, perms))

    existing_users = db.query_one("SELECT COUNT(*) AS c FROM users")
    if existing_users and existing_users["c"] == 0 and not production and os.environ.get("ALLOW_DEMO_DATA") == "1":
        role_map = {r["name"]: r["id"] for r in db.query_all("SELECT id, name FROM roles")}
        demo_users = [
            ("admin", "admin@kapeeka.local", hash_password("admin123"), role_map["super_admin"]),
            ("accountant", "accounts@kapeeka.local", hash_password("acc123"), role_map["accountant"]),
            ("teacher", "teacher@kapeeka.local", hash_password("teach123"), role_map["teacher"]),
            ("student1", "student1@kapeeka.local", hash_password("stud123"), role_map["student"]),
            ("parent1", "parent1@kapeeka.local", hash_password("parent123"), role_map["parent"]),
        ]
        for username, email, pw, rid in demo_users:
            db.execute(
                "INSERT INTO users (username, email, password_hash, role_id) VALUES (?, ?, ?, ?)",
                (username, email, pw, rid),
            )

    if existing_users and existing_users["c"] == 0 and not production and os.environ.get("ALLOW_DEMO_DATA") != "1":
        username = os.environ.get("SMS_ADMIN_USERNAME", "admin").strip() or "admin"
        password = os.environ.get("SMS_ADMIN_PASSWORD", "") or secrets.token_urlsafe(24)
        role = db.query_one("SELECT id FROM roles WHERE name = 'super_admin'")
        if role:
            db.execute(
                "INSERT INTO users (username, email, password_hash, role_id) VALUES (?, ?, ?, ?)",
                (username, f"{username}@school.local", hash_password(password), role["id"]),
            )
            if not os.environ.get("SMS_ADMIN_PASSWORD"):
                print(f"SMS lab initial administrator: {username} | Temporary password: {password}")

    if production:
        bootstrap_username = os.environ.get("SMS_ADMIN_USERNAME", "").strip()
        bootstrap_password = os.environ.get("SMS_ADMIN_PASSWORD", "")
        role = db.query_one("SELECT id FROM roles WHERE name = 'super_admin'")
        for username in ("admin", "accountant", "teacher", "student1", "parent1"):
            if username != bootstrap_username:
                db.execute("UPDATE users SET is_active = 0 WHERE username = ?", (username,))
        if bootstrap_username and bootstrap_password and role:
            existing_admin = db.query_one(
                "SELECT id FROM users WHERE username = ?", (bootstrap_username,)
            )
            if existing_admin:
                db.execute(
                    "UPDATE users SET password_hash = ?, role_id = ?, is_active = 1 WHERE id = ?",
                    (hash_password(bootstrap_password), role["id"], existing_admin["id"]),
                )
            else:
                db.execute(
                    "INSERT INTO users (username, email, password_hash, role_id, is_active) VALUES (?, ?, ?, ?, 1)",
                    (bootstrap_username, f"{bootstrap_username}@school.local", hash_password(bootstrap_password), role["id"]),
                )

    existing_year = db.query_one("SELECT COUNT(*) AS c FROM academic_years")
    if existing_year and existing_year["c"] == 0:
        db.execute(
            "INSERT INTO academic_years (name, start_date, end_date) VALUES (?, ?, ?)",
            ("2026", "2026-02-01", "2026-12-05"),
        )
        year = db.query_one("SELECT id FROM academic_years ORDER BY id DESC LIMIT 1")
        for idx, term_name in enumerate(["Term 1", "Term 2", "Term 3"], start=1):
            db.execute(
                "INSERT INTO academic_terms (academic_year_id, name, start_date, end_date) VALUES (?, ?, ?, ?)",
                (year["id"], term_name, f"2026-0{idx*3-2}-01", f"2026-0{idx*3}-30"),
            )
        teacher = db.query_one("SELECT id FROM users WHERE username = 'teacher'")
        for cls_name in ["S.1 East", "S.2 West"]:
            db.execute(
                "INSERT INTO classes (name, academic_year_id, class_teacher_id) VALUES (?, ?, ?)",
                (cls_name, year["id"], teacher["id"] if teacher else None),
            )

    existing_rule = db.query_one("SELECT COUNT(*) AS c FROM clearance_rules")
    if existing_rule and existing_rule["c"] == 0:
        term = db.query_one("SELECT id FROM academic_terms ORDER BY id ASC LIMIT 1")
        db.execute(
            "INSERT INTO clearance_rules (term_id, rule_name, min_paid_pct, blocks_exams, blocks_reports) VALUES (?, ?, ?, ?, ?)",
            (term["id"], "Default 70% Exam & Report Clearance", 70.0, 1, 1),
        )

    existing_fees = db.query_one("SELECT COUNT(*) AS c FROM fee_structures")
    if existing_fees and existing_fees["c"] == 0 and not production:
        term = db.query_one("SELECT id FROM academic_terms ORDER BY id ASC LIMIT 1")
        classes = db.query_all("SELECT id FROM classes ORDER BY id ASC")
        for cls in classes:
            for category, amount in [("tuition", 500000.0), ("boarding", 350000.0), ("transport", 150000.0)]:
                db.execute(
                    "INSERT INTO fee_structures (class_id, term_id, category, amount, is_mandatory) VALUES (?, ?, ?, ?, 1)",
                    (cls["id"], term["id"], category, amount),
                )

    # Seed one active student + invoice for immediate testing if empty
    existing_students = db.query_one("SELECT COUNT(*) AS c FROM students")
    if existing_students and existing_students["c"] == 0 and not production:
        cls = db.query_one("SELECT id FROM classes ORDER BY id ASC LIMIT 1")
        stud_user = db.query_one("SELECT id FROM users WHERE username = 'student1'")
        db.execute(
            "INSERT INTO students (admission_no, user_id, full_name, dob, gender, class_id, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("KHS/2026/0001", stud_user["id"] if stud_user else None, "Nakato Sarah", "2010-05-14", "Female", cls["id"], "active"),
        )
