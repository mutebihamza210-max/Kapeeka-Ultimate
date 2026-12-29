from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory, abort, send_file
)
from werkzeug.security import check_password_hash
import os
import sys
import hashlib
import hmac
from datetime import date
from pathlib import Path
from io import BytesIO
from zipfile import BadZipFile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import primary_school as ps
import notifications as notification_service
from db_sqlite import get_db
from web_security import init_csrf, init_login_rate_limit

app = Flask(__name__)
init_csrf(app)
init_login_rate_limit(app)
master_secret = os.environ.get("SECRET_KEY")
if not master_secret and os.environ.get("APP_ENV", "").lower() == "production":
    raise RuntimeError("SECRET_KEY must be set in production.")
if master_secret:
    app.secret_key = hmac.new(
        master_secret.encode("utf-8"), b"kapeeka-staff-portal",
        hashlib.sha256,
    ).digest()
else:
    app.secret_key = os.urandom(32)
    app.logger.warning("SECRET_KEY is unset; Staff Portal sessions reset on restart.")

PHOTO_DIR = os.path.join(ROOT_DIR, "shared_photos")
SCHOOL_NAME = ps.SCHOOL_NAME
SCHOOL_MOTTO = ps.SCHOOL_MOTTO

# Security hardening
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=1800,
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,
)


@app.after_request
def add_security_headers(response):
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.context_processor
def inject_school():
    return dict(
        school_name=SCHOOL_NAME,
        school_motto=SCHOOL_MOTTO,
        academic_app_url=os.environ.get("ACADEMIC_APP_URL", "http://127.0.0.1:5004"),
    )


@app.context_processor
def inject_notification_count():
    user_id = session.get("user_id")
    if not user_id:
        return {"unread_notification_count": 0}
    conn = get_db()
    try:
        return {"unread_notification_count": notification_service.unread_count(conn, "user", user_id)}
    finally:
        conn.close()


@app.route("/notifications")
def notifications_page():
    recipient_id = session.get("user_id")
    if not recipient_id:
        return redirect(url_for("login"))
    conn = get_db()
    try:
        items = notification_service.list_notifications(conn, "user", recipient_id)
        unread = notification_service.unread_count(conn, "user", recipient_id)
    finally:
        conn.close()
    return render_template("notifications.html", notifications=items,
                           unread_notification_count=unread)


@app.route("/notifications/read", methods=["POST"])
def mark_notifications_read():
    recipient_id = session.get("user_id")
    if not recipient_id:
        return redirect(url_for("login"))
    conn = get_db()
    notification_service.mark_all_read(conn, "user", recipient_id)
    conn.commit()
    conn.close()
    flash("Notifications marked as read.", "success")
    return redirect(url_for("notifications_page"))


def _ensure_schema():
    conn = get_db()
    try:
        ps.ensure_primary_schema(conn)
        conn.commit()
    finally:
        conn.close()


_ensure_schema()


def log_audit(conn, action, entity, entity_id, details=""):
    conn.execute(
        "INSERT INTO audit_log (action, entity, entity_id, details) VALUES (?, ?, ?, ?)",
        (action, entity, entity_id, details),
    )


def _notify_marks_event(conn, title, body, student_ids):
    user_ids = {
        row[0] for row in conn.execute(
            "SELECT id FROM users WHERE role IN ('admin', 'head_teacher', 'academic')"
        ).fetchall()
    }
    if session.get("user_id"):
        user_ids.add(session["user_id"])
    notification_service.create_notification(
        conn, title, body, category="marks", created_by=session.get("full_name", ""),
        user_ids=user_ids, student_ids=set(student_ids or ()),
    )


# ---------------- Auth ----------------

@app.before_request
def require_login():
    allowed = {"login", "static"}
    if request.endpoint in allowed or request.endpoint is None:
        return
    if not session.get("user_id"):
        return redirect(url_for("login"))
    if session.get("role") not in {"admin", "head_teacher", "academic", "teacher", "staff"}:
        abort(403)
    if request.endpoint in {"add_result", "save_results_grid", "import_marks_excel", "staff_attendance", "lesson_plans", "update_lesson_plan_status"} and session.get("role") not in {
        "admin", "head_teacher", "academic", "teacher"
    }:
        abort(403)
    if request.endpoint == "download_marks_template" and session.get("role") not in {
        "admin", "head_teacher", "academic", "teacher"
    }:
        abort(403)
    if request.endpoint == "add_timetable" and session.get("role") not in {
        "admin", "head_teacher", "academic"
    }:
        abort(403)
    if request.endpoint in {"delete_result", "delete_timetable", "delete_lesson_plan"} and session.get("role") not in {
        "admin", "head_teacher", "academic"
    }:
        abort(403)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["full_name"] = user["full_name"]
            session["role"] = user["role"]
            flash(f"Welcome to the Staff / Teacher Portal, {user['full_name']}.", "success")
            return redirect(url_for("dashboard"))
        flash("Invalid username or password.", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("login"))


@app.route("/photos/<path:filename>")
def serve_photo(filename):
    return send_from_directory(PHOTO_DIR, filename)


# ---------------- Dashboard / Marks Entry ----------------

def _class_streams_for_marks(conn, academic_year, term):
    """Return class/stream pairs the current teacher is assigned to for this period."""
    if session.get("role") in {"admin", "head_teacher", "academic"}:
        rows = conn.execute(
            "SELECT DISTINCT class_name, stream FROM students WHERE status = 'Active'"
        ).fetchall()
        return {(row["class_name"], row["stream"] or "Main") for row in rows}

    teacher_names = {
        value.strip().casefold()
        for value in (session.get("full_name", ""), session.get("username", ""))
        if value and value.strip()
    }
    if not teacher_names:
        return set()
    assigned = conn.execute(
        """SELECT class_name, COALESCE(stream, 'All') AS stream
           FROM lesson_timetables
           WHERE academic_year = ? AND term = ?""",
        (academic_year, term),
    ).fetchall()
    pairs = set()
    for row in assigned:
        if (row["teacher_name"] or "").strip().casefold() not in teacher_names:
            continue
        if (row["stream"] or "All").strip().casefold() in {"", "all"}:
            students = conn.execute(
                "SELECT DISTINCT stream FROM students WHERE status = 'Active' AND class_name = ?",
                (row["class_name"],),
            ).fetchall()
            pairs.update((row["class_name"], student["stream"] or "Main") for student in students)
        else:
            pairs.add((row["class_name"], row["stream"]))
    return pairs


@app.route("/", methods=["GET"])
def dashboard():
    conn = get_db()
    ps.ensure_primary_schema(conn)

    section = request.args.get("section", "upper").strip().lower()
    if section not in ("nursery", "lower", "upper"):
        section = "upper"

    selected_class = request.args.get("class", "").strip()
    selected_stream = request.args.get("stream", "").strip()
    selected_term = request.args.get("term", "Term 1").strip() or "Term 1"
    try:
        selected_year = int(request.args.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        selected_year = date.today().year
    if not 2000 <= selected_year <= 2100:
        selected_year = date.today().year
    selected_exam = ps.normalize_exam_session(request.args.get("exam_type", "End of Term (E.O.T)"))

    section_classes = ps.classes_for_section(section)
    if selected_class and selected_class not in section_classes:
        section = ps.section_for_class(selected_class)
        section_classes = ps.classes_for_section(section)

    assigned_pairs = _class_streams_for_marks(conn, selected_year, selected_term)
    section_pairs = sorted(
        (pair for pair in assigned_pairs if pair[0] in section_classes),
        key=lambda pair: (ps.sort_key_class(pair[0]), pair[1]),
    )
    classes = sorted({class_name for class_name, _stream in section_pairs}, key=ps.sort_key_class)
    if selected_class not in classes:
        selected_class = ""
        selected_stream = ""
    streams = sorted({
        stream for class_name, stream in section_pairs
        if not selected_class or class_name == selected_class
    })
    if selected_stream not in streams:
        selected_stream = ""

    # Students filtered by section + optional class/stream, sorted by class (P.1 -> P.7)
    students = []
    if selected_class and selected_stream:
        students = conn.execute(
            """SELECT * FROM students
               WHERE status = 'Active' AND class_name = ? AND stream = ?""",
            (selected_class, selected_stream),
        ).fetchall()
    students = sorted(
        students,
        key=lambda s: (ps.sort_key_class(s["class_name"]), s["stream"] or "", s["full_name"] or ""),
    )

    # Canonical subjects matching Academic System for this section
    default_class = "Baby Class" if section == "nursery" else ("P.1" if section == "lower" else "P.4")
    subjects = ps.subjects_for_class(selected_class or default_class)

    # Recent marks entered (last 30) with computed grade
    raw_recent = conn.execute("""
        SELECT r.*, s.full_name, s.reg_no, s.photo_filename, COALESCE(s.lin, '') AS lin
        FROM results r
        JOIN students s ON s.id = r.student_id
        ORDER BY r.id DESC LIMIT 30
    """).fetchall()
    recent_results = []
    for r in raw_recent:
        d = dict(r)
        g, _pts, _rem = ps.grade_for_class(d["marks"], d["class_name"])
        d["grade"] = g
        recent_results.append(d)

    timetables = conn.execute("""
        SELECT * FROM timetables
        ORDER BY exam_date DESC, start_time DESC LIMIT 25
    """).fetchall()
    announcements = conn.execute(
        """
        SELECT title, body, created_by, created_at, expires_at
        FROM announcements
        WHERE published = TRUE AND audience IN ('all','staff')
          AND (expires_at IS NULL OR expires_at >= CURRENT_DATE)
        ORDER BY created_at DESC LIMIT 10
        """
    ).fetchall()

    # Existing marks map: {(student_id, subject): marks}
    existing_marks = {}
    if selected_class and selected_stream:
        rows = conn.execute("""
            SELECT r.student_id, r.subject, r.marks, r.exam_type
            FROM results r
            JOIN students s ON s.id = r.student_id
            WHERE s.class_name=? AND s.stream=? AND r.term=? AND r.academic_year=?
        """, (selected_class, selected_stream, selected_term, selected_year)).fetchall()
        for r in rows:
            if ps.normalize_exam_session(r["exam_type"]) == selected_exam:
                existing_marks[(r["student_id"], r["subject"])] = r["marks"]

    academic_years = sorted({selected_year, *(r["academic_year"] for r in conn.execute(
        "SELECT DISTINCT academic_year FROM results WHERE academic_year IS NOT NULL"
    ).fetchall())}, reverse=True)

    conn.close()

    return render_template(
        "dashboard.html",
        section=section,
        students=students,
        subjects=subjects,
        recent_results=recent_results,
        timetables=timetables,
        announcements=announcements,
        classes=classes,
        streams=streams,
        selected_class=selected_class,
        selected_stream=selected_stream,
        selected_term=selected_term,
        selected_year=selected_year,
        academic_years=academic_years,
        selected_exam=selected_exam,
        existing_marks=existing_marks,
        has_assigned_classes=bool(section_pairs),
        exam_sessions=ps.EXAM_SESSIONS,
        terms=ps.TERMS,
        today=date.today().isoformat(),
    )


# ---------------- Save Result ----------------

def _require_mark_class_access(conn, class_name, stream, academic_year, term):
    if (session.get("role") == "teacher" and
            (class_name, stream) not in _class_streams_for_marks(conn, academic_year, term)):
        abort(403)


def _marks_context_from_request(source):
    class_name = (source.get("class_name") or "").strip()
    stream = (source.get("stream") or "").strip()
    term = (source.get("term") or "Term 1").strip() or "Term 1"
    try:
        academic_year = int(source.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        academic_year = date.today().year
    if not 2000 <= academic_year <= 2100:
        academic_year = date.today().year
    exam_type = ps.normalize_exam_session(source.get("exam_type", "End of Term (E.O.T)"))
    if class_name not in ps.ALL_PRIMARY_CLASSES or not stream or term not in ps.TERMS:
        raise ValueError("Choose a valid class, stream, and term first.")
    if exam_type not in ps.EXAM_SESSIONS:
        raise ValueError("Choose a valid exam session.")
    return class_name, stream, term, academic_year, exam_type


@app.route("/marks/import/template.xlsx")
def download_marks_template():
    try:
        class_name, stream, term, academic_year, exam_type = _marks_context_from_request(request.args)
    except ValueError as error:
        flash(str(error), "error")
        return redirect(url_for("dashboard"))

    conn = get_db()
    try:
        ps.ensure_primary_schema(conn)
        _require_mark_class_access(conn, class_name, stream, academic_year, term)
        students = conn.execute(
            """SELECT id, reg_no, full_name FROM students
               WHERE status = 'Active' AND class_name = ? AND stream = ?
               ORDER BY full_name COLLATE NOCASE, reg_no""",
            (class_name, stream),
        ).fetchall()
        if not students:
            flash("There are no active students in that class and stream.", "error")
            return redirect(url_for("dashboard", section=ps.section_for_class(class_name)))
        subjects = ps.subject_names_for_class(class_name)
    finally:
        conn.close()

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
    except ImportError:
        flash("Excel marks upload needs openpyxl. Install the updated Staff Portal requirements and restart the app.", "error")
        return redirect(url_for("dashboard", section=ps.section_for_class(class_name)))

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Marks"
    headers = ["Reg No", "Student Name", *subjects]
    sheet.append(headers)
    for student in students:
        sheet.append([student["reg_no"], student["full_name"], *(None for _ in subjects)])
    sheet.freeze_panes = "C2"
    sheet.auto_filter.ref = sheet.dimensions
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1B365D")
    sheet.column_dimensions["A"].width = 20
    sheet.column_dimensions["B"].width = 30
    for col in range(3, len(headers) + 1):
        sheet.column_dimensions[chr(64 + col)].width = 20

    instructions = workbook.create_sheet("Instructions")
    instructions.append(["Bulk marks entry"])
    instructions.append([f"Class: {class_name} | Stream: {stream} | Term: {term} | Year: {academic_year} | Exam: {exam_type}"])
    instructions.append(["Enter whole marks from 0 to 100 in the subject columns on the Marks sheet."])
    instructions.append(["Do not change Reg No values. Student names are included for reference; marks are matched by Reg No."])
    instructions.append(["Leave a mark blank if the student did not sit that subject. Blank cells are not changed in the system."])
    instructions.column_dimensions["A"].width = 115
    for cell in instructions[1]:
        cell.font = Font(bold=True, size=14)

    output = BytesIO()
    workbook.save(output)
    workbook.close()
    output.seek(0)
    return send_file(
        output,
        as_attachment=True,
        download_name=f"marks_{class_name.replace(' ', '_')}_{stream.replace(' ', '_')}_{academic_year}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/marks/import", methods=["POST"])
def import_marks_excel():
    try:
        class_name, stream, term, academic_year, exam_type = _marks_context_from_request(request.form)
    except ValueError as error:
        flash(str(error), "error")
        return redirect(url_for("dashboard"))

    uploaded = request.files.get("marks_file")
    if not uploaded or not uploaded.filename:
        flash("Choose the completed Excel marks workbook first.", "error")
        return redirect(url_for("dashboard", section=ps.section_for_class(class_name), **{"class": class_name, "stream": stream, "term": term, "academic_year": academic_year, "exam_type": exam_type}))
    if not uploaded.filename.lower().endswith(".xlsx"):
        flash("Upload the .xlsx workbook downloaded from this marks page.", "error")
        return redirect(url_for("dashboard", section=ps.section_for_class(class_name), **{"class": class_name, "stream": stream, "term": term, "academic_year": academic_year, "exam_type": exam_type}))

    workbook_bytes = uploaded.read()
    try:
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException
    except ImportError:
        flash("Excel marks upload needs openpyxl. Install the updated Staff Portal requirements and restart the app.", "error")
        return redirect(url_for("dashboard", section=ps.section_for_class(class_name)))

    conn = get_db()
    try:
        ps.ensure_primary_schema(conn)
        _require_mark_class_access(conn, class_name, stream, academic_year, term)
        roster_rows = conn.execute(
            """SELECT id, reg_no, full_name FROM students
               WHERE status = 'Active' AND class_name = ? AND stream = ?""",
            (class_name, stream),
        ).fetchall()
        roster = {str(row["reg_no"]).strip().casefold(): row for row in roster_rows}
        allowed_subjects = {subject.casefold(): subject for subject in ps.subject_names_for_class(class_name)}

        try:
            workbook = load_workbook(BytesIO(workbook_bytes), read_only=True, data_only=True)
            sheet = workbook["Marks"] if "Marks" in workbook.sheetnames else workbook.active
            rows = sheet.iter_rows(values_only=True)
            header = next(rows, None)
            if not header:
                raise ValueError("The workbook is empty.")
            normalized = [str(value or "").strip().casefold() for value in header]
            if len(normalized) != len(set(value for value in normalized if value)):
                raise ValueError("The header row contains duplicate columns.")
            try:
                reg_index = normalized.index("reg no")
            except ValueError as error:
                raise ValueError("The Marks sheet needs a Reg No column.") from error
            subject_columns = []
            for index, value in enumerate(normalized):
                if index == reg_index or value in {"student name", ""}:
                    continue
                if value not in allowed_subjects:
                    raise ValueError(f"Unknown subject column: {header[index]}")
                subject_columns.append((index, allowed_subjects[value]))
            if not subject_columns:
                raise ValueError("Add at least one subject column from the downloaded template.")

            pending = []
            seen_reg_nos = set()
            errors = []
            for excel_row, values in enumerate(rows, start=2):
                if not any(value not in (None, "") for value in values):
                    continue
                reg_no = str(values[reg_index] or "").strip()
                key = reg_no.casefold()
                if not key:
                    errors.append(f"Row {excel_row}: Reg No is required.")
                    continue
                if key in seen_reg_nos:
                    errors.append(f"Row {excel_row}: Reg No {reg_no} appears more than once.")
                    continue
                seen_reg_nos.add(key)
                student = roster.get(key)
                if not student:
                    errors.append(f"Row {excel_row}: Reg No {reg_no} is not active in {class_name} ({stream}).")
                    continue
                for index, subject in subject_columns:
                    value = values[index] if index < len(values) else None
                    if value in (None, ""):
                        continue
                    if isinstance(value, bool):
                        errors.append(f"Row {excel_row}: {subject} must be a number from 0 to 100.")
                        continue
                    try:
                        score = float(value)
                        if not score.is_integer() or not 0 <= score <= 100:
                            raise ValueError
                    except (TypeError, ValueError):
                        errors.append(f"Row {excel_row}: {subject} must be a whole number from 0 to 100.")
                        continue
                    pending.append((student["id"], student["class_name"], student["stream"], subject, int(score)))
                if len(pending) > 5000:
                    errors.append("The workbook contains too many marks; maximum is 5,000 marks per upload.")
                    break
            workbook.close()
            if errors:
                raise ValueError(" | ".join(errors[:10]) + (f" | plus {len(errors) - 10} more issue(s)" if len(errors) > 10 else ""))
            if not pending:
                raise ValueError("No marks were entered. Fill in one or more subject cells and upload again.")
        except (BadZipFile, InvalidFileException, OSError, ValueError) as error:
            flash(f"No marks were saved. {error}", "error")
            return redirect(url_for("dashboard", section=ps.section_for_class(class_name), **{"class": class_name, "stream": stream, "term": term, "academic_year": academic_year, "exam_type": exam_type}))

        full_name = (session.get("full_name") or "Teacher").strip()
        initials = "".join(part[0].upper() + "." for part in full_name.split()[:2])
        conn.execute("BEGIN IMMEDIATE")
        for student_id, student_class, student_stream, subject, marks in pending:
            grade, _points, remark = ps.grade_for_class(marks, student_class)
            existing = conn.execute(
                """SELECT id FROM results
                   WHERE student_id = ? AND subject = ? AND term = ?
                     AND academic_year = ? AND exam_type = ?""",
                (student_id, subject, term, academic_year, exam_type),
            ).fetchone()
            if existing:
                conn.execute(
                    """UPDATE results SET marks = ?, entered_by = ?, teacher_remark = ?, teacher_initials = ?
                       WHERE id = ?""",
                    (marks, full_name, remark, initials, existing["id"]),
                )
            else:
                conn.execute(
                    """INSERT INTO results
                       (student_id, subject, class_name, stream, term, academic_year, exam_type,
                        marks, entered_by, teacher_remark, teacher_initials)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (student_id, subject, student_class, student_stream, term, academic_year,
                     exam_type, marks, full_name, remark, initials),
                )
        log_audit(conn, "BULK_RESULTS_EXCEL", "results", 0,
                  f"{class_name} {stream} {term} {academic_year} {exam_type} saved={len(pending)}")
        _notify_marks_event(
            conn,
            "Marks uploaded",
            f"Marks for {term} {academic_year} ({exam_type}) were entered for {class_name} ({stream}).",
            {item[0] for item in pending},
        )
        conn.commit()
        flash(f"Uploaded marks for {len(pending)} student-subject entry/entries in {class_name} ({stream}).", "success")
    except Exception:
        conn.rollback()
        app.logger.exception("Excel marks import failed")
        flash("The marks could not be saved. Please check the workbook and try again.", "error")
    finally:
        conn.close()
    return redirect(url_for("dashboard", section=ps.section_for_class(class_name), **{"class": class_name, "stream": stream, "term": term, "academic_year": academic_year, "exam_type": exam_type}))

@app.route("/results/add", methods=["POST"])
def add_result():
    student_id = request.form.get("student_id", "").strip()
    subject = request.form.get("subject", "").strip()
    term = request.form.get("term", "Term 1").strip() or "Term 1"
    try:
        academic_year = int(request.form.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        academic_year = date.today().year
    if not 2000 <= academic_year <= 2100:
        academic_year = date.today().year
    exam_type = ps.normalize_exam_session(request.form.get("exam_type", "End of Term (E.O.T)"))
    marks_raw = request.form.get("marks", "").strip()
    teacher_remark = request.form.get("teacher_remark", "").strip()
    teacher_initials = request.form.get("teacher_initials", "").strip()
    redirect_to = request.form.get("redirect_to", "").strip()

    if not student_id or not subject:
        flash("Student and Subject are required.", "error")
        return redirect(url_for("search_students" if redirect_to == "search" else "dashboard"))

    try:
        marks = int(marks_raw)
        if not (0 <= marks <= 100):
            raise ValueError
    except ValueError:
        flash("Marks must be a whole number between 0 and 100.", "error")
        return redirect(url_for("search_students" if redirect_to == "search" else "dashboard"))

    conn = get_db()
    ps.ensure_primary_schema(conn)
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))
    if (session.get("role") == "teacher" and
            (student["class_name"], student["stream"] or "Main") not in
            _class_streams_for_marks(conn, academic_year, term)):
        conn.close()
        abort(403)

    if not teacher_initials:
        full_name = (session.get("full_name") or "").strip()
        if full_name:
            teacher_initials = "".join(p[0].upper() + "." for p in full_name.split()[:2])

    grade, _pts, auto_rem = ps.grade_for_class(marks, student["class_name"])
    if not teacher_remark:
        teacher_remark = auto_rem

    dup = conn.execute("""
        SELECT id FROM results
        WHERE student_id = ? AND subject = ? AND term = ? AND academic_year = ? AND exam_type = ?
    """, (student_id, subject, term, academic_year, exam_type)).fetchone()
    if dup:
        conn.execute(
            """UPDATE results
               SET marks = ?, entered_by = ?, teacher_remark = ?, teacher_initials = ?
               WHERE id = ?""",
            (marks, session.get("full_name", "Teacher"), teacher_remark, teacher_initials, dup["id"]),
        )
        flash(f"Updated {subject} ({exam_type}) to {marks}% ({grade}) for {student['full_name']}.", "success")
    else:
        conn.execute("""
            INSERT INTO results
            (student_id, subject, class_name, stream, term, academic_year, exam_type, marks, entered_by, teacher_remark, teacher_initials)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            student_id, subject, student["class_name"], student["stream"],
            term, academic_year, exam_type, marks, session.get("full_name", "Teacher"),
            teacher_remark, teacher_initials,
        ))
        flash(f"Saved {subject} ({exam_type}): {marks}% ({grade}) for {student['full_name']}.", "success")

    log_audit(conn, "ENTER_RESULT", "student", int(student_id), f"{subject} {term} {exam_type} {marks}%")
    _notify_marks_event(
        conn,
        "New mark entered",
        f"A {subject} mark was entered for {student['class_name']} ({student['stream']}) in {term} {academic_year} ({exam_type}).",
        [student["id"]],
    )
    conn.commit()
    conn.close()

    section = ps.section_for_class(student["class_name"])
    if redirect_to == "search":
        return redirect(url_for("search_students", section=section, q=request.form.get("back_q", ""), academic_year=academic_year))
    return redirect(url_for(
        "dashboard",
        section=section,
        **{
            "class": request.form.get("back_class", ""),
            "stream": request.form.get("back_stream", ""),
            "term": term,
            "academic_year": academic_year,
            "exam_type": exam_type,
        },
    ))


@app.route("/results/<int:result_id>/delete", methods=["POST"])
def delete_result(result_id):
    conn = get_db()
    conn.execute("DELETE FROM results WHERE id = ?", (result_id,))
    conn.commit()
    conn.close()
    flash("Result deleted.", "success")
    return redirect(url_for("dashboard"))


# ---------------- Add Timetable (Exam / Test) ----------------

@app.route("/timetable/add", methods=["POST"])
def add_timetable():
    class_name = request.form.get("class_name", "").strip()
    stream = request.form.get("stream", "").strip() or "All"
    item_type = request.form.get("item_type", "exam").strip()
    subject = request.form.get("subject", "").strip()
    title = request.form.get("title", "").strip()
    exam_date = request.form.get("exam_date", "").strip()
    start_time = request.form.get("start_time", "").strip()
    end_time = request.form.get("end_time", "").strip()
    venue = request.form.get("venue", "Main Hall").strip() or "Main Hall"
    term = request.form.get("term", "Term 1").strip() or "Term 1"

    if not (class_name and subject and title and exam_date and start_time and end_time):
        flash("Class, Subject, Title, Date, Start Time, and End Time are required.", "error")
        return redirect(url_for("dashboard"))

    if item_type not in ("exam", "test"):
        item_type = "exam"

    conn = get_db()
    conn.execute("""
        INSERT INTO timetables
        (class_name, stream, item_type, subject, title, exam_date, start_time, end_time, venue, term)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (class_name, stream, item_type, subject, title, exam_date, start_time, end_time, venue, term))
    log_audit(conn, "ADD_TIMETABLE", "timetable", 0, f"{class_name} {item_type} {subject} {exam_date}")
    conn.commit()
    conn.close()
    flash("Timetable entry saved. Students will see it in the portal.", "success")
    return redirect(url_for("dashboard", section=ps.section_for_class(class_name)))


@app.route("/timetable/<int:tt_id>/delete", methods=["POST"])
def delete_timetable(tt_id):
    conn = get_db()
    conn.execute("DELETE FROM timetables WHERE id = ?", (tt_id,))
    conn.commit()
    conn.close()
    flash("Timetable entry deleted.", "success")
    return redirect(url_for("dashboard"))


@app.route("/results/save-grid", methods=["POST"])
def save_results_grid():
    class_name = request.form.get("class_name", "").strip()
    stream = request.form.get("stream", "").strip()
    term = request.form.get("term", "Term 1").strip() or "Term 1"
    try:
        academic_year = int(request.form.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        academic_year = date.today().year
    if not 2000 <= academic_year <= 2100:
        academic_year = date.today().year
    exam_type = ps.normalize_exam_session(request.form.get("exam_type", "End of Term (E.O.T)"))
    section = ps.section_for_class(class_name) if class_name else "upper"

    conn = get_db()
    ps.ensure_primary_schema(conn)
    if (session.get("role") == "teacher" and
            (class_name, stream) not in _class_streams_for_marks(conn, academic_year, term)):
        conn.close()
        abort(403)
    students = conn.execute(
        "SELECT id, class_name, stream FROM students WHERE class_name=? AND stream=? AND status='Active'",
        (class_name, stream),
    ).fetchall()

    full_name = (session.get("full_name") or "").strip()
    initials = "".join(p[0].upper() + "." for p in full_name.split()[:2]) if full_name else ""

    saved = 0
    changed_student_ids = set()
    for s in students:
        for key, val in request.form.items():
            if not key.startswith(f"mark_{s['id']}_"):
                continue
            val = val.strip()
            if val == "":
                continue
            subject = key.split("_", 2)[2]
            try:
                marks = int(val)
                if not (0 <= marks <= 100):
                    continue
            except ValueError:
                continue

            _g, _pts, auto_rem = ps.grade_for_class(marks, s["class_name"])
            dup = conn.execute("""
                SELECT id FROM results
                WHERE student_id=? AND subject=? AND term=? AND academic_year=? AND exam_type=?
            """, (s["id"], subject, term, academic_year, exam_type)).fetchone()

            if dup:
                conn.execute(
                    "UPDATE results SET marks=?, entered_by=?, teacher_remark=?, teacher_initials=? WHERE id=?",
                    (marks, full_name or "Teacher", auto_rem, initials, dup["id"]),
                )
            else:
                conn.execute("""
                    INSERT INTO results
                    (student_id, subject, class_name, stream, term, academic_year, exam_type, marks, entered_by, teacher_remark, teacher_initials)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (s["id"], subject, s["class_name"], s["stream"], term, academic_year, exam_type, marks,
                      full_name or "Teacher", auto_rem, initials))
            saved += 1
            changed_student_ids.add(s["id"])

    log_audit(conn, "BULK_RESULTS", "results", 0, f"{class_name} {stream} {term} {exam_type} saved={saved}")
    if changed_student_ids:
        _notify_marks_event(
            conn,
            "Marks uploaded",
            f"Marks for {term} {academic_year} ({exam_type}) were entered for {class_name} ({stream}).",
            changed_student_ids,
        )
    conn.commit()
    conn.close()
    flash(f"Saved {saved} subject mark(s) for {class_name} ({stream}) — {term} [{exam_type}].", "success")
    return redirect(url_for("dashboard", section=section, **{"class": class_name, "stream": stream, "term": term, "academic_year": academic_year, "exam_type": exam_type}))


# ---------------- Direct Student Name Search (Add Marks) ----------------

@app.route("/students/search")
def search_students():
    q = request.args.get("q", "").strip()
    section = request.args.get("section", "all").strip().lower()
    try:
        current_year = int(request.args.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        current_year = date.today().year
    if not 2000 <= current_year <= 2100:
        current_year = date.today().year
    if section not in ("all", "nursery", "lower", "upper"):
        section = "all"

    conn = get_db()
    ps.ensure_primary_schema(conn)

    sql = """SELECT id, reg_no, pay_code, COALESCE(lin, '') AS lin, full_name, level,
                    class_name, stream, residence, status, created_at
             FROM students
             WHERE status = 'Active'"""
    params = []

    if section in ("nursery", "lower", "upper"):
        sec_classes = ps.classes_for_section(section)
        placeholders = ",".join("?" for _ in sec_classes)
        sql += f" AND class_name IN ({placeholders})"
        params.extend(sec_classes)

    if q:
        like = f"%{q}%"
        sql += " AND (full_name LIKE ? OR reg_no LIKE ? OR COALESCE(pay_code, '') LIKE ? OR COALESCE(lin, '') LIKE ?)"
        params.extend([like, like, like, like])

    students = conn.execute(sql, params).fetchall()
    students = sorted(
        students,
        key=lambda s: (ps.sort_key_class(s["class_name"]), s["stream"] or "", s["full_name"] or ""),
    )

    # Attach the exact subjects matching each student's class (P.1-P.3 vs P.4-P.7)
    enriched = []
    for s in students:
        d = dict(s)
        d["subjects"] = ps.subject_names_for_class(s["class_name"])
        d["is_lower"] = ps.is_lower_primary(s["class_name"]) or ps.is_nursery(s["class_name"])
        d["is_nursery"] = ps.is_nursery(s["class_name"])
        enriched.append(d)

    conn.close()
    return render_template(
        "student_search.html",
        q=q,
        section=section,
        students=enriched,
        exam_sessions=ps.EXAM_SESSIONS,
        terms=ps.TERMS,
        current_year=current_year,
        today=date.today().isoformat(),
    )


@app.route("/attendance", methods=["GET", "POST"])
def staff_attendance():
    conn = get_db()
    if request.method == "POST":
        class_name = request.form.get("class_name", "").strip()
        stream = request.form.get("stream", "").strip() or "Main"
        att_date = request.form.get("attendance_date", date.today().isoformat()).strip()
        marked_by = session.get("username", "staff")
        students = conn.execute(
            "SELECT id, full_name FROM students WHERE status='Active' AND class_name=? AND stream=?",
            (class_name, stream),
        ).fetchall()
        saved = 0
        for st in students:
            status = request.form.get(f"status_{st['id']}", "Present")
            notes = request.form.get(f"notes_{st['id']}", "").strip()
            if status not in ("Present", "Absent", "Late", "Excused"):
                status = "Present"
            conn.execute(
                """INSERT INTO attendance_records
                   (student_id, class_name, stream, attendance_date, status, notes, marked_by)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(student_id, attendance_date) DO UPDATE SET
                     status=excluded.status, notes=excluded.notes, marked_by=excluded.marked_by""",
                (st["id"], class_name, stream, att_date, status, notes, marked_by),
            )
            if status == "Absent":
                conn.execute(
                    """INSERT OR IGNORE INTO absence_alerts
                       (student_id, attendance_date, status, alert_text)
                       VALUES (?, ?, 'Unread', ?)""",
                    (st["id"], att_date, f"{st['full_name']} was marked Absent on {att_date} by {marked_by}."),
                )
            saved += 1
        conn.commit()
        conn.close()
        flash(f"Attendance saved for {saved} student(s) on {att_date}.", "success")
        return redirect(url_for("staff_attendance", **{"class": class_name, "stream": stream, "date": att_date}))

    classes = sorted(
        {r["class_name"] for r in conn.execute("SELECT DISTINCT class_name FROM students WHERE status='Active'").fetchall()},
        key=ps.sort_key_class,
    )
    streams = [r["stream"] for r in conn.execute("SELECT DISTINCT stream FROM students WHERE status='Active' ORDER BY stream").fetchall()]
    sel_class = request.args.get("class") or (classes[0] if classes else "")
    sel_stream = request.args.get("stream") or (streams[0] if streams else "")
    att_date = request.args.get("date") or date.today().isoformat()

    students = conn.execute(
        """SELECT s.id, s.reg_no, s.full_name, s.class_name, s.stream,
                  COALESCE(a.status, 'Present') AS att_status,
                  COALESCE(a.notes, '') AS att_notes
           FROM students s
           LEFT JOIN attendance_records a
             ON a.student_id = s.id AND a.attendance_date = ?
           WHERE s.status = 'Active' AND s.class_name = ? AND s.stream = ?
           ORDER BY s.full_name""",
        (att_date, sel_class, sel_stream),
    ).fetchall()
    conn.close()
    return render_template(
        "attendance.html",
        classes=classes, streams=streams,
        sel_class=sel_class, sel_stream=sel_stream,
        att_date=att_date, students=students,
    )


@app.route("/lesson-plans", methods=["GET", "POST"])
def lesson_plans():
    conn = get_db()
    if request.method == "POST":
        class_name = request.form.get("class_name", "P.4").strip()
        stream = request.form.get("stream", "All").strip() or "All"
        subject = request.form.get("subject", "").strip()
        term = request.form.get("term", "Term 1").strip()
        week_no = int(request.form.get("week_no") or 1)
        lesson_date = request.form.get("lesson_date", date.today().isoformat()).strip()
        topic = request.form.get("topic", "").strip()
        objectives = request.form.get("objectives", "").strip()
        activities = request.form.get("activities", "").strip()
        resources = request.form.get("resources", "").strip()
        status = request.form.get("status", "Planned").strip()
        if not subject or not topic:
            flash("Subject and topic are required.", "error")
        else:
            conn.execute(
                """INSERT INTO lesson_plans
                   (class_name, stream, subject, term, week_no, lesson_date, topic, objectives, activities, resources, status, created_by)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (class_name, stream, subject, term, week_no, lesson_date, topic, objectives, activities, resources, status, session.get("username", "staff")),
            )
            conn.commit()
            flash(f"Lesson plan saved: {subject} — {topic}", "success")
        conn.close()
        return redirect(url_for("lesson_plans"))

    plans = conn.execute("SELECT * FROM lesson_plans ORDER BY lesson_date DESC, id DESC").fetchall()
    subjects = [s["name"] for s in ps.LOWER_PRIMARY_SUBJECTS + [u for u in ps.UPPER_PRIMARY_SUBJECTS if u["name"] not in {l["name"] for l in ps.LOWER_PRIMARY_SUBJECTS}]]
    conn.close()
    return render_template("lesson_plans.html", plans=plans, subjects=subjects, today=date.today().isoformat())


@app.route("/lesson-plans/<int:plan_id>/status", methods=["POST"])
def update_lesson_plan_status(plan_id):
    new_status = request.form.get("status", "Taught")
    if new_status in ("Planned", "Taught", "Postponed"):
        conn = get_db()
        conn.execute("UPDATE lesson_plans SET status = ? WHERE id = ?", (new_status, plan_id))
        conn.commit()
        conn.close()
    return redirect(url_for("lesson_plans"))


@app.route("/lesson-plans/<int:plan_id>/delete", methods=["POST"])
def delete_lesson_plan(plan_id):
    conn = get_db()
    conn.execute("DELETE FROM lesson_plans WHERE id = ?", (plan_id,))
    conn.commit()
    conn.close()
    flash("Lesson plan deleted.", "success")
    return redirect(url_for("lesson_plans"))


@app.route("/announcements")
def staff_announcements():
    conn = get_db()
    rows = conn.execute(
        """SELECT * FROM announcements
           WHERE published = 1 AND audience IN ('all','staff')
           ORDER BY created_at DESC, id DESC"""
    ).fetchall()
    conn.close()
    return render_template("announcements.html", announcements=rows)


@app.route("/syllabi")
def staff_syllabi():
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM syllabi WHERE published = 1 ORDER BY class_name, subject, term"
    ).fetchall()
    conn.close()
    return render_template("syllabi.html", syllabi=rows)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5002, debug=False)
