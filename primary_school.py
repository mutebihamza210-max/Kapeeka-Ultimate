"""Shared Primary School configuration & grading helpers for English Medium Nursery & Primary School."""

SCHOOL_NAME = "English Medium Nursery & Primary School"
SCHOOL_MOTTO = "We Embrace Victory"
SCHOOL_CONTACT = "P.O. Box 123, Kapeeka, Uganda · Tel: +256 700 000 000"

NURSERY_CLASSES = ["Baby Class", "Middle Class", "Top Class"]
LOWER_PRIMARY_CLASSES = ["P.1", "P.2", "P.3"]
UPPER_PRIMARY_CLASSES = ["P.4", "P.5", "P.6", "P.7"]
ALL_PRIMARY_CLASSES = NURSERY_CLASSES + LOWER_PRIMARY_CLASSES + UPPER_PRIMARY_CLASSES

CLASS_ORDER = {c: i for i, c in enumerate(ALL_PRIMARY_CLASSES)}

TERMS = ["Term 1", "Term 2", "Term 3"]

EXAM_SESSIONS = [
    "Beginning of Term (B.O.T)",
    "Mid-Term",
    "End of Term (E.O.T)",
]

EXAM_SESSION_SHORT = {
    "Beginning of Term (B.O.T)": "B.O.T",
    "Mid-Term": "MID",
    "End of Term (E.O.T)": "E.O.T",
}

LOWER_PRIMARY_SUBJECTS = [
    {"name": "English", "code": "ENG"},
    {"name": "Mathematics", "code": "MATH"},
    {"name": "Literacy 1 A", "code": "LIT1A"},
    {"name": "Literacy 1 B/ RE", "code": "LIT1B"},
    {"name": "Local Language (Luganda)", "code": "LUG"},
    {"name": "Reading", "code": "READ"},
]

UPPER_PRIMARY_SUBJECTS = [
    {"name": "English", "code": "ENG"},
    {"name": "Mathematics", "code": "MATH"},
    {"name": "Science", "code": "SCI"},
    {"name": "Social Studies", "code": "SST"},
]

NURSERY_SUBJECTS = [
    {"name": "Language Development", "code": "N-LANG"},
    {"name": "Early Numeracy", "code": "N-NUM"},
    {"name": "Creative Activities", "code": "N-CREAT"},
    {"name": "Physical Development", "code": "N-PHYS"},
]

SOCIAL_EMOTIONAL_ITEMS = [
    ("sed_responsibility", "Sense of Responsibility"),
    ("sed_teamwork", "Teamwork / Social Skills"),
    ("sed_property", "Care for School Property"),
    ("sed_leadership", "Leadership Skills"),
    ("sed_attitude", "Attitude to Class Work"),
]


def _normalized_class(class_name):
    return "".join(ch for ch in (class_name or "").strip().upper() if ch.isalnum() or ch == ".")


def is_nursery(class_name):
    return _normalized_class(class_name) in {"BABYCLASS", "MIDDLECLASS", "TOPCLASS"}


def is_lower_primary(class_name):
    c = _normalized_class(class_name)
    return c in {"P.1", "P.2", "P.3", "P1", "P2", "P3"}


def is_upper_primary(class_name):
    return _normalized_class(class_name) in {"P.4", "P.5", "P.6", "P.7", "P4", "P5", "P6", "P7"}


def section_for_class(class_name):
    if is_nursery(class_name):
        return "nursery"
    return "lower" if is_lower_primary(class_name) else "upper"


def level_for_class(class_name):
    if is_nursery(class_name):
        return "Nursery"
    return "Lower Primary" if is_lower_primary(class_name) else "Upper Primary"


def classes_for_section(section):
    if section == "nursery":
        return list(NURSERY_CLASSES)
    if section == "lower":
        return list(LOWER_PRIMARY_CLASSES)
    if section == "upper":
        return list(UPPER_PRIMARY_CLASSES)
    return list(ALL_PRIMARY_CLASSES)


def subjects_for_class(class_name):
    if is_nursery(class_name):
        return list(NURSERY_SUBJECTS)
    return list(LOWER_PRIMARY_SUBJECTS if is_lower_primary(class_name) else UPPER_PRIMARY_SUBJECTS)


def subject_names_for_class(class_name):
    return [s["name"] for s in subjects_for_class(class_name)]


def sort_key_class(class_name):
    c = (class_name or "").strip()
    return (CLASS_ORDER.get(c, 99), c)


def grade_upper_primary(marks):
    """P.4 to P.7 grading: returns (grade, points, remark)."""
    try:
        m = float(marks)
    except (TypeError, ValueError):
        return "—", 0, ""
    if m >= 90:
        return "D1", 1, "Distinction 1"
    if m >= 80:
        return "D2", 2, "Distinction 2"
    if m >= 70:
        return "C3", 3, "Credit 3"
    if m >= 60:
        return "C4", 4, "Credit 4"
    if m >= 55:
        return "C5", 5, "Credit 5"
    if m >= 50:
        return "C6", 6, "Credit 6"
    if m >= 40:
        return "P7", 7, "Pass 7"
    if m >= 35:
        return "P8", 8, "Pass 8"
    return "F9", 9, "Fail"


def grade_lower_primary(marks):
    """P.1 to P.3 grading: returns (grade, points, remark)."""
    try:
        m = float(marks)
    except (TypeError, ValueError):
        return "—", 0, ""
    if m >= 90:
        return "A+", 1, "Excellent"
    if m >= 80:
        return "A", 2, "Very Good"
    if m >= 75:
        return "B+", 3, "Good"
    if m >= 70:
        return "B", 4, "Good"
    if m >= 60:
        return "C+", 5, "Credit"
    if m >= 50:
        return "C", 6, "Fair"
    if m >= 45:
        return "D", 7, "Pass"
    if m >= 40:
        return "E", 8, "Needs Improvement"
    return "F", 9, "Fail"


def grade_for_class(marks, class_name):
    """Return (grade, points, remark) using the class's grading scale."""
    if is_nursery(class_name):
        return grade_lower_primary(marks)
    if is_lower_primary(class_name):
        return grade_lower_primary(marks)
    return grade_upper_primary(marks)


def division_from_aggregate(aggregate, class_name, subject_count=4):
    """Compute Division for Upper Primary (P.4–P.7) from 4-subject aggregate."""
    if is_nursery(class_name):
        return "N/A"
    if is_lower_primary(class_name):
        return "N/A"
    if subject_count < 4 or aggregate <= 0:
        return "Ungraded"
    if aggregate <= 12:
        return "Division 1"
    if aggregate <= 24:
        return "Division 2"
    if aggregate <= 29:
        return "Division 3"
    if aggregate <= 34:
        return "Division 4"
    return "Ungraded"


def normalize_exam_session(exam_type):
    raw = (exam_type or "").strip()
    low = raw.lower()
    if any(k in low for k in ("b.o.t", "bot", "beginning")):
        return "Beginning of Term (B.O.T)"
    if any(k in low for k in ("mid", "mot", "m-d")):
        return "Mid-Term"
    if any(k in low for k in ("e.o.t", "eot", "end of term")):
        return "End of Term (E.O.T)"
    return raw or "End of Term (E.O.T)"


def next_primary_class_and_level(class_name):
    c = _normalized_class(class_name)
    mapping = {
        "BABYCLASS": ("Middle Class", "Nursery"),
        "MIDDLECLASS": ("Top Class", "Nursery"),
        "TOPCLASS": ("P.1", "Lower Primary"),
        "P.1": ("P.2", "Lower Primary"),
        "P1": ("P.2", "Lower Primary"),
        "P.2": ("P.3", "Lower Primary"),
        "P2": ("P.3", "Lower Primary"),
        "P.3": ("P.4", "Upper Primary"),
        "P3": ("P.4", "Upper Primary"),
        "P.4": ("P.5", "Upper Primary"),
        "P4": ("P.5", "Upper Primary"),
        "P.5": ("P.6", "Upper Primary"),
        "P5": ("P.6", "Upper Primary"),
        "P.6": ("P.7", "Upper Primary"),
        "P6": ("P.7", "Upper Primary"),
        "P.7": ("Completed", "Upper Primary"),
        "P7": ("Completed", "Upper Primary"),
    }
    return mapping.get(c, (class_name, level_for_class(class_name)))


def ensure_primary_schema(conn):
    """Idempotently add primary report card columns and seed primary subjects."""
    student_cols = {r[1] for r in conn.execute("PRAGMA table_info(students)").fetchall()}
    if "lin" not in student_cols:
        conn.execute("ALTER TABLE students ADD COLUMN lin TEXT DEFAULT ''")
    conn.execute("""
        UPDATE students
        SET class_name = CASE UPPER(REPLACE(REPLACE(class_name, ' ', ''), '-', ''))
                WHEN 'BABYCLASS' THEN 'Baby Class'
                WHEN 'MIDDLECLASS' THEN 'Middle Class'
                WHEN 'TOPCLASS' THEN 'Top Class'
            END,
            level = 'Nursery'
        WHERE UPPER(REPLACE(REPLACE(class_name, ' ', ''), '-', ''))
              IN ('BABYCLASS', 'MIDDLECLASS', 'TOPCLASS')
    """)

    result_cols = {r[1] for r in conn.execute("PRAGMA table_info(results)").fetchall()}
    if "academic_year" not in result_cols:
        conn.execute("ALTER TABLE results ADD COLUMN academic_year INTEGER")
    conn.execute(
        "UPDATE results SET academic_year = COALESCE(CAST(strftime('%Y', created_at) AS INTEGER), "
        "CAST(strftime('%Y', 'now') AS INTEGER)) "
        "WHERE academic_year IS NULL"
    )
    if "teacher_remark" not in result_cols:
        conn.execute("ALTER TABLE results ADD COLUMN teacher_remark TEXT DEFAULT ''")
    if "teacher_initials" not in result_cols:
        conn.execute("ALTER TABLE results ADD COLUMN teacher_initials TEXT DEFAULT ''")

    report_cols = {r[1] for r in conn.execute("PRAGMA table_info(academic_reports)").fetchall()}
    extra_report_cols = {
        "academic_year": "INTEGER",
        "division": "TEXT DEFAULT ''",
        "teacher_name": "TEXT DEFAULT ''",
        "teacher_initials": "TEXT DEFAULT ''",
        "next_term_begins": "TEXT DEFAULT ''",
        "parent_name": "TEXT DEFAULT ''",
        "sed_responsibility": "TEXT DEFAULT ''",
        "sed_responsibility_remark": "TEXT DEFAULT ''",
        "sed_teamwork": "TEXT DEFAULT ''",
        "sed_teamwork_remark": "TEXT DEFAULT ''",
        "sed_property": "TEXT DEFAULT ''",
        "sed_property_remark": "TEXT DEFAULT ''",
        "sed_leadership": "TEXT DEFAULT ''",
        "sed_leadership_remark": "TEXT DEFAULT ''",
        "sed_attitude": "TEXT DEFAULT ''",
        "sed_attitude_remark": "TEXT DEFAULT ''",
    }
    for col, definition in extra_report_cols.items():
        if col not in report_cols:
            conn.execute(f"ALTER TABLE academic_reports ADD COLUMN {col} {definition}")
    conn.execute(
        "UPDATE academic_reports SET academic_year = COALESCE(CAST(strftime('%Y', updated_at) AS INTEGER), "
        "CAST(strftime('%Y', 'now') AS INTEGER)) "
        "WHERE academic_year IS NULL"
    )

    timetable_cols = {r[1] for r in conn.execute("PRAGMA table_info(lesson_timetables)").fetchall()}
    for col, definition in {
        "teacher_name": "TEXT DEFAULT ''",
        "venue": "TEXT DEFAULT ''",
        "created_by": "TEXT DEFAULT ''",
    }.items():
        if col not in timetable_cols:
            conn.execute(f"ALTER TABLE lesson_timetables ADD COLUMN {col} {definition}")
    if "room" in timetable_cols:
        conn.execute("UPDATE lesson_timetables SET venue = room WHERE COALESCE(venue, '') = ''")

    syllabus_cols = {r[1] for r in conn.execute("PRAGMA table_info(syllabi)").fetchall()}
    for col, definition in {
        "created_by": "TEXT DEFAULT ''",
        "academic_year": "INTEGER",
        "planned_units": "INTEGER NOT NULL DEFAULT 0",
        "covered_units": "INTEGER NOT NULL DEFAULT 0",
    }.items():
        if col not in syllabus_cols:
            conn.execute(f"ALTER TABLE syllabi ADD COLUMN {col} {definition}")
    conn.execute(
        "UPDATE syllabi SET academic_year = COALESCE(CAST(strftime('%Y', updated_at) AS INTEGER), "
        "CAST(strftime('%Y', 'now') AS INTEGER)) WHERE academic_year IS NULL"
    )

    assignment_cols = {r[1] for r in conn.execute("PRAGMA table_info(assignments)").fetchall()}
    for col, definition in {
        "term": "TEXT NOT NULL DEFAULT 'Term 1'",
        "instructions": "TEXT DEFAULT ''",
        "max_score": "INTEGER NOT NULL DEFAULT 100",
        "created_by": "TEXT DEFAULT ''",
        "academic_year": "INTEGER",
    }.items():
        if col not in assignment_cols:
            conn.execute(f"ALTER TABLE assignments ADD COLUMN {col} {definition}")
    conn.execute(
        "UPDATE assignments SET academic_year = COALESCE(CAST(strftime('%Y', created_at) AS INTEGER), "
        "CAST(strftime('%Y', 'now') AS INTEGER)) WHERE academic_year IS NULL"
    )
    submission_cols = {r[1] for r in conn.execute("PRAGMA table_info(assignment_submissions)").fetchall()}
    for col, definition in {"graded_by": "TEXT DEFAULT ''", "graded_at": "TEXT"}.items():
        if col not in submission_cols:
            conn.execute(f"ALTER TABLE assignment_submissions ADD COLUMN {col} {definition}")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS student_term_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            academic_year INTEGER NOT NULL,
            term TEXT NOT NULL,
            class_name TEXT NOT NULL DEFAULT '',
            stream TEXT NOT NULL DEFAULT '',
            total_marks INTEGER NOT NULL DEFAULT 0,
            average_marks REAL NOT NULL DEFAULT 0,
            grade TEXT DEFAULT '',
            aggregate INTEGER NOT NULL DEFAULT 0,
            division TEXT DEFAULT '',
            position INTEGER NOT NULL DEFAULT 0,
            out_of INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(student_id, academic_year, term)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS student_portfolio_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            category TEXT NOT NULL CHECK(category IN (
                'Project','Certificate','Award','Sports achievement',
                'Creative work','Leadership activity','Academic milestone'
            )),
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            event_date TEXT DEFAULT '',
            academic_year INTEGER NOT NULL,
            file_original_name TEXT DEFAULT '',
            file_stored_name TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending','Published','Rejected')),
            created_by TEXT DEFAULT '',
            reviewed_by TEXT DEFAULT '',
            reviewed_at TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_portfolio_student_year ON student_portfolio_items(student_id, academic_year DESC, event_date DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_portfolio_review_status ON student_portfolio_items(status, created_at DESC)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS topic_assessments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
            class_name TEXT NOT NULL,
            stream TEXT NOT NULL DEFAULT 'All',
            subject TEXT NOT NULL,
            topic TEXT NOT NULL,
            term TEXT NOT NULL CHECK(term IN ('Term 1','Term 2','Term 3')),
            academic_year INTEGER NOT NULL,
            marks REAL NOT NULL CHECK(marks BETWEEN 0 AND 100),
            assessment_date TEXT NOT NULL DEFAULT CURRENT_DATE,
            recorded_by TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_topic_assessments_period ON topic_assessments(academic_year, term, class_name, subject, topic)")
    conn.execute("""
        INSERT OR IGNORE INTO student_term_history
            (student_id, academic_year, term, class_name, stream, total_marks,
             average_marks, grade, aggregate, division, position, out_of, updated_at)
        SELECT ar.student_id, ar.academic_year, ar.term,
               COALESCE((SELECT r.class_name FROM results r
                         WHERE r.student_id = ar.student_id AND r.term = ar.term
                           AND r.academic_year = ar.academic_year ORDER BY r.id DESC LIMIT 1), s.class_name),
               COALESCE((SELECT r.stream FROM results r
                         WHERE r.student_id = ar.student_id AND r.term = ar.term
                           AND r.academic_year = ar.academic_year ORDER BY r.id DESC LIMIT 1), s.stream),
               ar.total_marks, ar.average_marks, ar.grade, ar.aggregate,
               COALESCE(ar.division, ''), ar.position, ar.out_of, ar.updated_at
        FROM academic_reports ar JOIN students s ON s.id = ar.student_id
        WHERE ar.academic_year IS NOT NULL
    """)

    # Ensure primary subjects exist
    existing_sub_names = {r[0] for r in conn.execute("SELECT name FROM subjects").fetchall()}
    all_primary_subs = []
    seen = set()
    for s in NURSERY_SUBJECTS + LOWER_PRIMARY_SUBJECTS + UPPER_PRIMARY_SUBJECTS:
        if s["name"] not in seen:
            seen.add(s["name"])
            all_primary_subs.append(s)
    for s in all_primary_subs:
        if s["name"] not in existing_sub_names:
            conn.execute("INSERT INTO subjects (name, code) VALUES (?, ?)", (s["name"], s["code"]))
