import os

import psycopg


POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    username      TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name     TEXT DEFAULT '',
    role          TEXT NOT NULL DEFAULT 'staff',
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS students (
    id              SERIAL PRIMARY KEY,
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
    guardian_name   TEXT NOT NULL DEFAULT '',
    guardian_phone  TEXT NOT NULL DEFAULT '',
    guardian_email  TEXT NOT NULL DEFAULT '',
    religion        TEXT NOT NULL DEFAULT '',
    admission_term  TEXT NOT NULL DEFAULT '',
    admission_year  INTEGER,
    leave_reason    TEXT DEFAULT '',
    leave_date      TEXT DEFAULT '',
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS subjects (
    id   SERIAL PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    code TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS fee_structures (
    id            SERIAL PRIMARY KEY,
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
    id         SERIAL PRIMARY KEY,
    class_name TEXT NOT NULL,
    stream     TEXT DEFAULT 'All',
    term       TEXT DEFAULT 'Term 1',
    total_fees INTEGER NOT NULL DEFAULT 0,
    UNIQUE(class_name, stream, term)
);

CREATE TABLE IF NOT EXISTS school_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fee_payments (
    id           SERIAL PRIMARY KEY,
    student_id   INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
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
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS results (
    id          SERIAL PRIMARY KEY,
    student_id  INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    subject     TEXT NOT NULL,
    class_name  TEXT NOT NULL,
    stream      TEXT NOT NULL,
    term        TEXT NOT NULL,
    exam_type   TEXT DEFAULT 'End of Term',
    marks       INTEGER NOT NULL CHECK(marks BETWEEN 0 AND 100),
    entered_by  TEXT DEFAULT 'Teacher',
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS academic_reports (
    id               SERIAL PRIMARY KEY,
    student_id       INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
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
    updated_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(student_id, term)
);

CREATE TABLE IF NOT EXISTS timetables (
    id          SERIAL PRIMARY KEY,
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

CREATE TABLE IF NOT EXISTS lesson_timetables (
    id            SERIAL PRIMARY KEY,
    class_name    TEXT NOT NULL,
    stream        TEXT NOT NULL DEFAULT 'All',
    weekday       INTEGER NOT NULL CHECK(weekday BETWEEN 0 AND 6),
    starts_at     TIME NOT NULL,
    ends_at       TIME NOT NULL,
    subject       TEXT NOT NULL,
    teacher_name  TEXT NOT NULL DEFAULT '',
    venue         TEXT NOT NULL DEFAULT '',
    term          TEXT NOT NULL,
    academic_year INTEGER NOT NULL,
    created_by    TEXT NOT NULL,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CHECK(starts_at < ends_at)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         SERIAL PRIMARY KEY,
    action     TEXT NOT NULL,
    entity     TEXT NOT NULL,
    entity_id  INTEGER,
    details    TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS admission_applications (
    id                 SERIAL PRIMARY KEY,
    application_no     TEXT UNIQUE NOT NULL,
    access_code_hash   TEXT NOT NULL,
    applicant_name     TEXT NOT NULL,
    age                INTEGER NOT NULL CHECK(age BETWEEN 3 AND 30),
    gender             TEXT DEFAULT '',
    religion           TEXT DEFAULT '',
    requested_class    TEXT NOT NULL,
    requested_stream   TEXT NOT NULL DEFAULT 'Main',
    requested_residence TEXT NOT NULL DEFAULT 'Day',
    admission_term     TEXT NOT NULL CHECK(admission_term IN ('Term 1','Term 2','Term 3')),
    admission_year     INTEGER NOT NULL,
    previous_school    TEXT DEFAULT '',
    guardian_name      TEXT NOT NULL,
    guardian_phone     TEXT NOT NULL,
    guardian_email     TEXT DEFAULT '',
    application_status TEXT NOT NULL DEFAULT 'Submitted'
        CHECK(application_status IN ('Submitted','Under Review','Accepted','Rejected')),
    reviewer_notes     TEXT DEFAULT '',
    created_by         INTEGER REFERENCES users(id),
    reviewed_by        TEXT DEFAULT '',
    reviewed_at        TIMESTAMP,
    student_id         INTEGER REFERENCES students(id),
    submitted_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS admission_documents (
    id              SERIAL PRIMARY KEY,
    application_id  INTEGER NOT NULL REFERENCES admission_applications(id) ON DELETE CASCADE,
    original_name   TEXT NOT NULL,
    stored_name     TEXT UNIQUE NOT NULL,
    content_type    TEXT NOT NULL DEFAULT 'application/octet-stream',
    size_bytes      INTEGER NOT NULL CHECK(size_bytes > 0),
    uploaded_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS attendance_records (
    id              SERIAL PRIMARY KEY,
    student_id      INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    attendance_date DATE NOT NULL,
    class_name      TEXT NOT NULL,
    stream          TEXT NOT NULL,
    status          TEXT NOT NULL CHECK(status IN ('Present','Absent','Late','Excused')),
    notes           TEXT DEFAULT '',
    marked_by       TEXT NOT NULL,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(student_id, attendance_date)
);

CREATE TABLE IF NOT EXISTS absence_alerts (
    id              SERIAL PRIMARY KEY,
    student_id      INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    attendance_date DATE NOT NULL,
    status          TEXT NOT NULL DEFAULT 'Unread' CHECK(status IN ('Unread','Read','Resolved')),
    alert_text      TEXT NOT NULL,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(student_id, attendance_date)
);

CREATE TABLE IF NOT EXISTS announcements (
    id          SERIAL PRIMARY KEY,
    title       TEXT NOT NULL,
    body        TEXT NOT NULL,
    audience    TEXT NOT NULL DEFAULT 'all' CHECK(audience IN ('all','students','staff')),
    published   BOOLEAN NOT NULL DEFAULT TRUE,
    expires_at  DATE,
    created_by  TEXT NOT NULL,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS syllabi (
    id          SERIAL PRIMARY KEY,
    class_name  TEXT NOT NULL,
    stream      TEXT NOT NULL DEFAULT 'All',
    subject     TEXT NOT NULL,
    term        TEXT NOT NULL,
    title       TEXT NOT NULL,
    content     TEXT NOT NULL,
    published   BOOLEAN NOT NULL DEFAULT TRUE,
    created_by  TEXT NOT NULL,
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS subject_enrollments (
    id              SERIAL PRIMARY KEY,
    student_id      INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    subject_name    TEXT NOT NULL,
    term            TEXT NOT NULL CHECK(term IN ('Term 1','Term 2','Term 3')),
    academic_year   INTEGER NOT NULL,
    status          TEXT NOT NULL DEFAULT 'Pending'
        CHECK(status IN ('Pending','Approved','Rejected')),
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    reviewed_by     TEXT DEFAULT '',
    reviewed_at     TIMESTAMP,
    UNIQUE(student_id, subject_name, term, academic_year)
);

CREATE TABLE IF NOT EXISTS assignments (
    id               SERIAL PRIMARY KEY,
    class_name       TEXT NOT NULL,
    stream           TEXT NOT NULL DEFAULT 'All',
    subject          TEXT NOT NULL,
    term             TEXT NOT NULL,
    title            TEXT NOT NULL,
    instructions     TEXT NOT NULL,
    submission_type  TEXT NOT NULL DEFAULT 'text'
        CHECK(submission_type IN ('text','file','text_or_file')),
    due_at           TIMESTAMP,
    max_score        INTEGER NOT NULL DEFAULT 100 CHECK(max_score > 0),
    created_by       TEXT NOT NULL,
    published        BOOLEAN NOT NULL DEFAULT TRUE,
    created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS assignment_submissions (
    id              SERIAL PRIMARY KEY,
    assignment_id   INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    student_id      INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    answer_text     TEXT DEFAULT '',
    stored_name     TEXT DEFAULT '',
    original_name   TEXT DEFAULT '',
    submitted_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    score           NUMERIC(8,2),
    feedback        TEXT DEFAULT '',
    graded_by       TEXT DEFAULT '',
    graded_at       TIMESTAMP,
    UNIQUE(assignment_id, student_id)
);

CREATE TABLE IF NOT EXISTS quizzes (
    id           SERIAL PRIMARY KEY,
    class_name   TEXT NOT NULL,
    stream       TEXT NOT NULL DEFAULT 'All',
    subject      TEXT NOT NULL,
    term         TEXT NOT NULL,
    title        TEXT NOT NULL,
    instructions TEXT DEFAULT '',
    opens_at     TIMESTAMP,
    closes_at    TIMESTAMP,
    created_by   TEXT NOT NULL,
    published    BOOLEAN NOT NULL DEFAULT FALSE,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS quiz_questions (
    id              SERIAL PRIMARY KEY,
    quiz_id         INTEGER NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
    question_text   TEXT NOT NULL,
    option_a        TEXT NOT NULL,
    option_b        TEXT NOT NULL,
    option_c        TEXT NOT NULL,
    option_d        TEXT NOT NULL,
    correct_option  TEXT NOT NULL CHECK(correct_option IN ('A','B','C','D')),
    points          INTEGER NOT NULL DEFAULT 1 CHECK(points > 0),
    display_order   INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS quiz_attempts (
    id           SERIAL PRIMARY KEY,
    quiz_id      INTEGER NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
    student_id   INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    score        INTEGER NOT NULL DEFAULT 0,
    max_score    INTEGER NOT NULL DEFAULT 0,
    started_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(quiz_id, student_id)
);

CREATE TABLE IF NOT EXISTS quiz_answers (
    id           SERIAL PRIMARY KEY,
    attempt_id   INTEGER NOT NULL REFERENCES quiz_attempts(id) ON DELETE CASCADE,
    question_id  INTEGER NOT NULL REFERENCES quiz_questions(id) ON DELETE CASCADE,
    selected     TEXT NOT NULL CHECK(selected IN ('A','B','C','D')),
    is_correct   BOOLEAN NOT NULL,
    UNIQUE(attempt_id, question_id)
);

CREATE TABLE IF NOT EXISTS scholarship_awards (
    id              SERIAL PRIMARY KEY,
    student_id      INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    sponsor         TEXT NOT NULL DEFAULT '',
    award_amount    NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK(award_amount >= 0),
    currency        TEXT NOT NULL DEFAULT 'UGX',
    academic_year   INTEGER NOT NULL,
    term            TEXT NOT NULL CHECK(term IN ('Term 1','Term 2','Term 3')),
    status          TEXT NOT NULL DEFAULT 'Active'
        CHECK(status IN ('Applied','Approved','Active','Declined','Completed')),
    notes           TEXT DEFAULT '',
    created_by      TEXT NOT NULL,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS invoices (
    id              SERIAL PRIMARY KEY,
    invoice_no      TEXT UNIQUE NOT NULL,
    student_id      INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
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
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS payment_plans (
    id                 SERIAL PRIMARY KEY,
    student_id         INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    invoice_id         INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    total_installments INTEGER NOT NULL DEFAULT 3,
    paid_installments  INTEGER NOT NULL DEFAULT 0,
    next_due_date      TEXT DEFAULT '',
    notes              TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS gateway_transactions (
    id                    SERIAL PRIMARY KEY,
    provider              TEXT NOT NULL,
    tx_ref                TEXT UNIQUE NOT NULL,
    student_reg_no        TEXT DEFAULT '',
    invoice_no            TEXT DEFAULT '',
    amount                INTEGER NOT NULL,
    status                TEXT NOT NULL DEFAULT 'Pending',
    reconciled_payment_id INTEGER,
    raw_payload           TEXT DEFAULT '',
    created_at            TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS hr_staff (
    id            SERIAL PRIMARY KEY,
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
    id              SERIAL PRIMARY KEY,
    month_year      TEXT UNIQUE NOT NULL,
    status          TEXT DEFAULT 'Processed',
    approval_status TEXT DEFAULT 'Pending',
    processed_by    TEXT DEFAULT 'Bursar',
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS payslips (
    id               SERIAL PRIMARY KEY,
    payroll_run_id   INTEGER NOT NULL REFERENCES payroll_runs(id) ON DELETE CASCADE,
    staff_id         INTEGER NOT NULL REFERENCES hr_staff(id) ON DELETE CASCADE,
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
    generated_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS vendors (
    id           SERIAL PRIMARY KEY,
    name         TEXT NOT NULL,
    category     TEXT DEFAULT 'Supplier',
    phone        TEXT DEFAULT '',
    email        TEXT DEFAULT '',
    tin          TEXT DEFAULT '',
    contract_ref TEXT DEFAULT '',
    bank_details TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    id              SERIAL PRIMARY KEY,
    po_number       TEXT UNIQUE NOT NULL,
    vendor_id       INTEGER NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    description     TEXT NOT NULL,
    amount          INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'Approved',
    approval_status TEXT DEFAULT 'Pending',
    requested_by    TEXT DEFAULT '',
    approved_by     TEXT DEFAULT '',
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS supplier_invoices (
    id              SERIAL PRIMARY KEY,
    invoice_no      TEXT NOT NULL,
    vendor_id       INTEGER NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
    po_id           INTEGER REFERENCES purchase_orders(id),
    category        TEXT DEFAULT 'Supplier Bill',
    amount          INTEGER NOT NULL,
    due_date        TEXT DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'Unpaid',
    approval_status TEXT DEFAULT 'Pending',
    paid_date       TEXT DEFAULT '',
    payment_ref     TEXT DEFAULT '',
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(vendor_id, invoice_no)
);

CREATE TABLE IF NOT EXISTS inventory_items (
    id            SERIAL PRIMARY KEY,
    item_code     TEXT UNIQUE NOT NULL,
    name          TEXT NOT NULL,
    category      TEXT DEFAULT 'Consumable',
    unit          TEXT DEFAULT 'Pcs',
    quantity      INTEGER NOT NULL DEFAULT 0,
    reorder_level INTEGER NOT NULL DEFAULT 10,
    unit_cost     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS stock_movements (
    id            SERIAL PRIMARY KEY,
    item_id       INTEGER NOT NULL REFERENCES inventory_items(id) ON DELETE CASCADE,
    movement_type TEXT NOT NULL CHECK(movement_type IN ('IN','OUT')),
    quantity      INTEGER NOT NULL,
    reference     TEXT DEFAULT '',
    recorded_by   TEXT DEFAULT 'Storekeeper',
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS fixed_assets (
    id                SERIAL PRIMARY KEY,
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
    id               SERIAL PRIMARY KEY,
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
    created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS receipt_snapshots (
    id            SERIAL PRIMARY KEY,
    payment_id    INTEGER NOT NULL,
    action        TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    performed_by  TEXT NOT NULL,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS backup_logs (
    id           SERIAL PRIMARY KEY,
    backup_file  TEXT NOT NULL,
    size_bytes   INTEGER NOT NULL DEFAULT 0,
    sha256       TEXT NOT NULL,
    integrity    TEXT NOT NULL DEFAULT 'ok',
    destination  TEXT NOT NULL DEFAULT 'Local',
    created_by   TEXT NOT NULL DEFAULT 'System',
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS cloud_backup_logs (
    id           SERIAL PRIMARY KEY,
    backup_file  TEXT NOT NULL,
    size_bytes   INTEGER NOT NULL DEFAULT 0,
    sha256_enc   TEXT NOT NULL,
    storage      TEXT NOT NULL DEFAULT 'S3',
    remote_key   TEXT DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'Uploaded',
    note         TEXT DEFAULT '',
    created_by   TEXT DEFAULT 'System',
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


AUDIT_TRIGGER_DDL = """
CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Audit log is immutable: % not allowed', TG_OP;
END;
$$ LANGUAGE plpgsql
"""


def initialize_schema(conn):
    for statement in POSTGRES_SCHEMA.split(";"):
        if statement.strip():
            conn.execute(statement)

    conn.execute(
        "ALTER TABLE students ADD COLUMN IF NOT EXISTS religion TEXT NOT NULL DEFAULT ''"
    )
    conn.execute(
        "ALTER TABLE students ADD COLUMN IF NOT EXISTS admission_term TEXT NOT NULL DEFAULT ''"
    )
    conn.execute(
        "ALTER TABLE students ADD COLUMN IF NOT EXISTS admission_year INTEGER"
    )
    conn.execute(
        "ALTER TABLE students ADD COLUMN IF NOT EXISTS guardian_name TEXT NOT NULL DEFAULT ''"
    )
    conn.execute(
        "ALTER TABLE students ADD COLUMN IF NOT EXISTS guardian_phone TEXT NOT NULL DEFAULT ''"
    )
    conn.execute(
        "ALTER TABLE students ADD COLUMN IF NOT EXISTS guardian_email TEXT NOT NULL DEFAULT ''"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS students_admission_period_idx "
        "ON students (admission_year, admission_term, student_type)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS attendance_records_date_status_idx "
        "ON attendance_records (attendance_date, status)"
    )

    conn.execute(AUDIT_TRIGGER_DDL)
    conn.execute("DROP TRIGGER IF EXISTS prevent_audit_update ON audit_log")
    conn.execute(
        "CREATE TRIGGER prevent_audit_update BEFORE UPDATE ON audit_log "
        "FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation()"
    )
    conn.execute("DROP TRIGGER IF EXISTS prevent_audit_delete ON audit_log")
    conn.execute(
        "CREATE TRIGGER prevent_audit_delete BEFORE DELETE ON audit_log "
        "FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation()"
    )


def main():
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("Set DATABASE_URL to your PostgreSQL connection URL.")

    with psycopg.connect(database_url) as conn:
        initialize_schema(conn)

    print("PostgreSQL schema is ready.")


if __name__ == "__main__":
    main()