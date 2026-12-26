import hashlib
import hmac
import os
import secrets
import uuid
from decimal import Decimal, InvalidOperation
from datetime import date, datetime, time
from functools import wraps
from pathlib import Path

from flask import (
    Blueprint, abort, flash, redirect, render_template, request,
    send_from_directory, session, url_for,
)
from werkzeug.security import generate_password_hash
from werkzeug.utils import secure_filename

from db_pg import get_db


academic_features = Blueprint("academic_features", __name__)
ROOT_DIR = Path(__file__).resolve().parent.parent
PRIVATE_UPLOAD_DIR = Path(
    os.environ.get("PRIVATE_UPLOAD_DIR", ROOT_DIR / "private_uploads")
)
ADMISSION_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
ACADEMIC_ROLES = {"admin", "head_teacher", "academic", "teacher"}
MANAGER_ROLES = {"admin", "head_teacher", "academic"}
TERMS = {"Term 1", "Term 2", "Term 3"}


def require_roles(roles):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if session.get("role") not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorate


def log_audit(conn, action, entity, entity_id, details=""):
    conn.execute(
        "INSERT INTO audit_log (action, entity, entity_id, details) VALUES (?, ?, ?, ?)",
        (action, entity, entity_id, details),
    )


def validate_uploads(files, allowed_extensions, max_total_bytes):
    accepted = []
    total_size = 0
    for uploaded in files:
        if not uploaded or not uploaded.filename:
            continue
        safe_name = secure_filename(uploaded.filename)
        extension = Path(safe_name).suffix.lower()
        if not safe_name or extension not in allowed_extensions:
            raise ValueError("A document has an unsupported file type.")
        content = uploaded.read(max_total_bytes + 1)
        uploaded.stream.seek(0)
        total_size += len(content)
        if not content:
            raise ValueError("Uploaded documents cannot be empty.")
        if total_size > max_total_bytes:
            raise ValueError("The total size of uploaded documents is too large.")
        accepted.append((uploaded, safe_name, extension, len(content)))
    return accepted


def next_registration_number(conn):
    year = date.today().year
    conn.execute("SELECT pg_advisory_xact_lock(61001, ?)", (year,))
    prefix = f"KHS/{year}/"
    row = conn.execute(
        "SELECT reg_no FROM students WHERE reg_no LIKE ? ORDER BY id DESC LIMIT 1",
        (prefix + "%",),
    ).fetchone()
    sequence = 0
    if row:
        try:
            sequence = int(row["reg_no"].split("/")[-1])
        except ValueError:
            sequence = 0
    return f"{prefix}{sequence + 1:03d}"


def level_for_class(class_name):
    normalized = (class_name or "").upper().replace(" ", "")
    return "A-Level" if "S.5" in normalized or "S.6" in normalized else "O-Level"


def time_ranges_overlap(start_a, end_a, start_b, end_b):
    start_a = time.fromisoformat(str(start_a))
    end_a = time.fromisoformat(str(end_a))
    start_b = time.fromisoformat(str(start_b))
    end_b = time.fromisoformat(str(end_b))
    return start_a < end_b and end_a > start_b


@academic_features.route("/admissions/apply", methods=["GET", "POST"])
def apply_admission():
    if request.method == "GET":
        csrf_token = session.setdefault(
            "admission_csrf_token", secrets.token_urlsafe(32)
        )
        return render_template(
            "admission_apply.html",
            current_year=date.today().year,
            csrf_token=csrf_token,
        )
    supplied_token = request.form.get("csrf_token", "")
    expected_token = session.get("admission_csrf_token", "")
    if not expected_token or not hmac.compare_digest(expected_token, supplied_token):
        abort(400)

    applicant_name = request.form.get("applicant_name", "").strip()
    age_raw = request.form.get("age", "").strip()
    gender = request.form.get("gender", "").strip()
    religion = request.form.get("religion", "").strip()
    requested_class = request.form.get("requested_class", "").strip()
    requested_stream = request.form.get("requested_stream", "").strip() or "Main"
    requested_residence = request.form.get("requested_residence", "").strip()
    admission_term = request.form.get("admission_term", "").strip()
    admission_year_raw = request.form.get("admission_year", "").strip()
    previous_school = request.form.get("previous_school", "").strip()
    guardian_name = request.form.get("guardian_name", "").strip()
    guardian_phone = request.form.get("guardian_phone", "").strip()
    guardian_email = request.form.get("guardian_email", "").strip()

    try:
        age = int(age_raw)
        admission_year = int(admission_year_raw)
    except ValueError:
        flash("Enter a valid age and admission year.", "error")
        return redirect(url_for("academic_features.apply_admission"))

    if not applicant_name or not requested_class or not guardian_name or not guardian_phone:
        flash("Applicant, class, and parent/guardian contact details are required.", "error")
        return redirect(url_for("academic_features.apply_admission"))
    if not 3 <= age <= 30 or not 2000 <= admission_year <= 2100:
        flash("Age or admission year is outside the allowed range.", "error")
        return redirect(url_for("academic_features.apply_admission"))
    if gender not in {"", "Male", "Female"} or religion not in {"", "Christian", "Muslim"}:
        flash("Choose a listed gender and religion, or leave the field unrecorded.", "error")
        return redirect(url_for("academic_features.apply_admission"))
    if requested_residence not in {"Day", "Boarding"} or admission_term not in TERMS:
        flash("Choose a valid residence and admission term.", "error")
        return redirect(url_for("academic_features.apply_admission"))

    try:
        uploads = validate_uploads(
            request.files.getlist("documents"),
            ADMISSION_EXTENSIONS,
            10 * 1024 * 1024,
        )
    except ValueError as error:
        flash(str(error), "error")
        return redirect(url_for("academic_features.apply_admission"))

    application_no = f"APP-{date.today().year}-{uuid.uuid4().hex[:10].upper()}"
    access_code = secrets.token_urlsafe(24)
    access_hash = hashlib.sha256(access_code.encode("utf-8")).hexdigest()
    saved_paths = []
    conn = get_db()
    try:
        cursor = conn.execute(
            """
            INSERT INTO admission_applications
                (application_no, access_code_hash, applicant_name, age, gender,
                 religion, requested_class, requested_stream, requested_residence,
                 admission_term, admission_year, previous_school, guardian_name,
                 guardian_phone, guardian_email, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING id
            """,
            (
                application_no, access_hash, applicant_name, age, gender, religion,
                requested_class, requested_stream, requested_residence,
                admission_term, admission_year, previous_school, guardian_name,
                guardian_phone, guardian_email, session.get("user_id"),
            ),
        )
        application_id = cursor.lastrowid
        document_dir = PRIVATE_UPLOAD_DIR / "admissions"
        document_dir.mkdir(parents=True, exist_ok=True)
        for uploaded, safe_name, extension, size in uploads:
            stored_name = f"{uuid.uuid4().hex}{extension}"
            file_path = document_dir / stored_name
            uploaded.save(file_path)
            saved_paths.append(file_path)
            conn.execute(
                """
                INSERT INTO admission_documents
                    (application_id, original_name, stored_name, content_type, size_bytes)
                VALUES (?, ?, ?, ?, ?)
                """,
                (application_id, safe_name, stored_name, uploaded.mimetype or "", size),
            )
        log_audit(
            conn, "SUBMIT_ADMISSION", "admission_application", application_id,
            application_no,
        )
        conn.commit()
    except Exception:
        conn.close()
        for file_path in saved_paths:
            if file_path.exists():
                file_path.unlink()
        raise
    conn.close()
    session.pop("admission_csrf_token", None)
    return render_template(
        "admission_submitted.html",
        application_no=application_no,
        access_code=access_code,
    )


@academic_features.route("/admissions/status", methods=["GET", "POST"])
def admission_status():
    application = None
    if request.method == "POST":
        application_no = request.form.get("application_no", "").strip().upper()
        access_code = request.form.get("access_code", "")
        conn = get_db()
        candidate = conn.execute(
            "SELECT application_no, access_code_hash, application_status, "
            "reviewer_notes, submitted_at FROM admission_applications "
            "WHERE application_no = ?",
            (application_no,),
        ).fetchone()
        conn.close()
        supplied_hash = hashlib.sha256(access_code.encode("utf-8")).hexdigest()
        if candidate and hmac.compare_digest(candidate["access_code_hash"], supplied_hash):
            application = candidate
        else:
            flash("Application number or access code was not recognized.", "error")
    return render_template("admission_status.html", application=application)


@academic_features.route("/admissions")
@require_roles(MANAGER_ROLES)
def admissions():
    conn = get_db()
    applications = conn.execute(
        """
        SELECT a.id, a.application_no, a.applicant_name, a.requested_class,
               a.requested_stream, a.admission_term, a.admission_year,
               a.application_status, a.submitted_at, COUNT(d.id) AS document_count
        FROM admission_applications a
        LEFT JOIN admission_documents d ON d.application_id = a.id
        GROUP BY a.id
        ORDER BY a.submitted_at DESC
        LIMIT 200
        """
    ).fetchall()
    conn.close()
    return render_template("admissions.html", applications=applications)


@academic_features.route("/admissions/<int:application_id>", methods=["GET", "POST"])
@require_roles(MANAGER_ROLES)
def review_admission(application_id):
    conn = get_db()
    application = conn.execute(
        "SELECT * FROM admission_applications WHERE id = ?",
        (application_id,),
    ).fetchone()
    if not application:
        conn.close()
        abort(404)

    if request.method == "POST":
        decision = request.form.get("application_status", "").strip()
        notes = request.form.get("reviewer_notes", "").strip()
        if decision not in {"Under Review", "Accepted", "Rejected"}:
            conn.close()
            flash("Choose a valid application decision.", "error")
            return redirect(url_for("academic_features.review_admission", application_id=application_id))
        if application["student_id"] and decision != "Accepted":
            conn.close()
            flash("An enrolled application cannot be moved to another decision.", "error")
            return redirect(url_for("academic_features.review_admission", application_id=application_id))

        temporary_password = None
        student_id = application["student_id"]
        if decision == "Accepted" and not student_id:
            reg_no = next_registration_number(conn)
            temporary_password = secrets.token_urlsafe(8)
            cursor = conn.execute(
                """
                INSERT INTO students
                    (reg_no, full_name, age, gender, class_name, stream, level,
                     residence, previous_school, student_type, password_hash,
                     status, guardian_name, guardian_phone, guardian_email,
                     religion, admission_term, admission_year)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Newcomer', ?, 'Active',
                        ?, ?, ?, ?, ?, ?)
                RETURNING id
                """,
                (
                    reg_no, application["applicant_name"], application["age"],
                    application["gender"], application["requested_class"],
                    application["requested_stream"],
                    level_for_class(application["requested_class"]),
                    application["requested_residence"], application["previous_school"],
                    generate_password_hash(temporary_password),
                    application["guardian_name"], application["guardian_phone"],
                    application["guardian_email"], application["religion"],
                    application["admission_term"], application["admission_year"],
                ),
            )
            student_id = cursor.lastrowid

        conn.execute(
            """
            UPDATE admission_applications
            SET application_status = ?, reviewer_notes = ?, reviewed_by = ?,
                reviewed_at = CURRENT_TIMESTAMP, student_id = ?
            WHERE id = ?
            """,
            (
                decision, notes, session.get("username", ""), student_id,
                application_id,
            ),
        )
        log_audit(
            conn, "REVIEW_ADMISSION", "admission_application", application_id,
            f"{application['application_no']} -> {decision}",
        )
        conn.commit()
        conn.close()
        if temporary_password:
            flash(
                f"Applicant enrolled as {reg_no}. Give the student their temporary portal password securely.",
                "success",
            )
            flash(f"Temporary portal password: {temporary_password}", "warning")
        else:
            flash("Application status updated.", "success")
        return redirect(url_for("academic_features.admissions"))

    documents = conn.execute(
        "SELECT id, original_name, size_bytes, uploaded_at "
        "FROM admission_documents WHERE application_id = ? ORDER BY id",
        (application_id,),
    ).fetchall()
    conn.close()
    return render_template(
        "admission_review.html",
        application=application,
        documents=documents,
    )


@academic_features.route("/admissions/documents/<int:document_id>")
@require_roles(MANAGER_ROLES)
def download_admission_document(document_id):
    conn = get_db()
    document = conn.execute(
        "SELECT stored_name, original_name FROM admission_documents WHERE id = ?",
        (document_id,),
    ).fetchone()
    conn.close()
    if not document:
        abort(404)
    document_dir = PRIVATE_UPLOAD_DIR / "admissions"
    if not (document_dir / document["stored_name"]).is_file():
        abort(404)
    return send_from_directory(
        document_dir,
        document["stored_name"],
        as_attachment=True,
        download_name=document["original_name"],
    )


@academic_features.route("/curriculum")
@require_roles(ACADEMIC_ROLES)
def curriculum():
    conn = get_db()
    subjects = conn.execute("SELECT * FROM subjects ORDER BY name").fetchall()
    syllabi = conn.execute(
        "SELECT * FROM syllabi ORDER BY class_name, subject, term, title"
    ).fetchall()
    exam_timetables = conn.execute(
        "SELECT * FROM timetables ORDER BY exam_date, start_time"
    ).fetchall()
    lesson_timetables = conn.execute(
        """
        SELECT * FROM lesson_timetables
        ORDER BY academic_year DESC, term, weekday, starts_at, class_name
        """
    ).fetchall()
    conn.close()
    return render_template(
        "curriculum.html",
        subjects=subjects,
        syllabi=syllabi,
        exam_timetables=exam_timetables,
        lesson_timetables=lesson_timetables,
        current_year=date.today().year,
    )


@academic_features.route("/curriculum/subjects", methods=["POST"])
@require_roles(MANAGER_ROLES)
def add_subject():
    name = request.form.get("name", "").strip()
    code = request.form.get("code", "").strip().upper()
    if not name:
        flash("Subject name is required.", "error")
        return redirect(url_for("academic_features.curriculum"))
    conn = get_db()
    exists = conn.execute(
        "SELECT id FROM subjects WHERE lower(name) = lower(?)", (name,)
    ).fetchone()
    if exists:
        conn.close()
        flash("That subject is already in the catalog.", "error")
        return redirect(url_for("academic_features.curriculum"))
    conn.execute("INSERT INTO subjects (name, code) VALUES (?, ?)", (name, code))
    log_audit(conn, "ADD_SUBJECT", "subject", 0, name)
    conn.commit()
    conn.close()
    flash("Subject added to the catalog.", "success")
    return redirect(url_for("academic_features.curriculum"))


@academic_features.route("/curriculum/syllabi", methods=["POST"])
@require_roles(MANAGER_ROLES)
def add_syllabus():
    class_name = request.form.get("class_name", "").strip()
    stream = request.form.get("stream", "").strip() or "All"
    subject = request.form.get("subject", "").strip()
    term = request.form.get("term", "").strip()
    title = request.form.get("title", "").strip()
    content = request.form.get("content", "").strip()
    if not all((class_name, subject, term, title, content)) or term not in TERMS:
        flash("Class, subject, term, title, and syllabus content are required.", "error")
        return redirect(url_for("academic_features.curriculum"))
    conn = get_db()
    conn.execute(
        """
        INSERT INTO syllabi
            (class_name, stream, subject, term, title, content, created_by)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (class_name, stream, subject, term, title, content, session.get("username", "")),
    )
    log_audit(conn, "ADD_SYLLABUS", "syllabus", 0, f"{class_name} {subject} {term}")
    conn.commit()
    conn.close()
    flash("Syllabus saved for the selected class.", "success")
    return redirect(url_for("academic_features.curriculum"))


@academic_features.route("/course-registration", methods=["GET", "POST"])
@require_roles(MANAGER_ROLES)
def course_registration():
    term = request.values.get("term", "Term 1").strip()
    year_raw = request.values.get("academic_year", str(date.today().year)).strip()
    try:
        academic_year = int(year_raw)
    except ValueError:
        flash("Choose a valid academic year.", "error")
        return redirect(url_for("academic_features.course_registration"))
    if term not in TERMS or not 2000 <= academic_year <= 2100:
        flash("Choose a valid term and academic year.", "error")
        return redirect(url_for("academic_features.course_registration"))

    conn = get_db()
    if request.method == "POST":
        enrollment_id = request.form.get("enrollment_id", "").strip()
        status = request.form.get("status", "").strip()
        if not enrollment_id.isdigit() or status not in {"Approved", "Rejected"}:
            conn.close()
            flash("Choose a valid course registration decision.", "error")
            return redirect(url_for(
                "academic_features.course_registration",
                term=term,
                academic_year=academic_year,
            ))
        conn.execute(
            """
            UPDATE subject_enrollments
            SET status = ?, reviewed_by = ?, reviewed_at = CURRENT_TIMESTAMP
            WHERE id = ? AND term = ? AND academic_year = ?
            """,
            (
                status, session.get("username", ""), enrollment_id,
                term, academic_year,
            ),
        )
        log_audit(
            conn, "REVIEW_SUBJECT_ENROLLMENT", "subject_enrollment",
            int(enrollment_id), status,
        )
        conn.commit()
    enrollments = conn.execute(
        """
        SELECT e.*, s.full_name, s.reg_no, s.class_name, s.stream
        FROM subject_enrollments e JOIN students s ON s.id = e.student_id
        WHERE e.term = ? AND e.academic_year = ?
        ORDER BY CASE e.status WHEN 'Pending' THEN 0 ELSE 1 END,
                 s.class_name, s.stream, s.full_name, e.subject_name
        """,
        (term, academic_year),
    ).fetchall()
    conn.close()
    return render_template(
        "course_registration.html",
        enrollments=enrollments,
        term=term,
        academic_year=academic_year,
        current_year=date.today().year,
    )


@academic_features.route("/curriculum/lessons", methods=["POST"])
@require_roles(MANAGER_ROLES)
def add_lesson_timetable():
    class_name = request.form.get("class_name", "").strip()
    stream = request.form.get("stream", "").strip() or "All"
    subject = request.form.get("subject", "").strip()
    term = request.form.get("term", "").strip()
    weekday_raw = request.form.get("weekday", "").strip()
    start_raw = request.form.get("starts_at", "").strip()
    end_raw = request.form.get("ends_at", "").strip()
    teacher_name = request.form.get("teacher_name", "").strip()
    venue = request.form.get("venue", "").strip()
    year_raw = request.form.get("academic_year", "").strip()

    try:
        weekday = int(weekday_raw)
        academic_year = int(year_raw)
        starts_at = time.fromisoformat(start_raw)
        ends_at = time.fromisoformat(end_raw)
    except ValueError:
        flash("Enter valid weekday, year, start time, and end time.", "error")
        return redirect(url_for("academic_features.curriculum"))
    if (
        not class_name or not subject or term not in TERMS
        or not 0 <= weekday <= 6 or not 2000 <= academic_year <= 2100
        or starts_at >= ends_at
    ):
        flash("Complete all required timetable details and use a valid time range.", "error")
        return redirect(url_for("academic_features.curriculum"))

    conn = get_db()
    lock_key = int.from_bytes(
        hashlib.sha256(f"{academic_year}:{term}:{weekday}".encode("utf-8")).digest()[:4],
        "big",
        signed=True,
    )
    conn.execute("SELECT pg_advisory_xact_lock(61003, ?)", (lock_key,))
    conflicts = conn.execute(
        """
        SELECT class_name, stream, subject, teacher_name, venue, starts_at, ends_at
        FROM lesson_timetables
        WHERE weekday = ? AND term = ? AND academic_year = ?
          AND starts_at < ? AND ends_at > ?
          AND (
              (class_name = ? AND (stream = ? OR stream = 'All' OR ? = 'All' OR stream = ''))
              OR (? <> '' AND lower(venue) = lower(?))
              OR (? <> '' AND lower(teacher_name) = lower(?))
          )
        LIMIT 1
        """,
        (
            weekday, term, academic_year, end_raw, start_raw, class_name, stream,
            stream, venue, venue, teacher_name, teacher_name,
        ),
    ).fetchone()
    if conflicts:
        conn.close()
        flash(
            f"Timetable conflict: {conflicts['class_name']} ({conflicts['stream']}) "
            f"{conflicts['subject']} already overlaps at that time.",
            "error",
        )
        return redirect(url_for("academic_features.curriculum"))

    conn.execute(
        """
        INSERT INTO lesson_timetables
            (class_name, stream, weekday, starts_at, ends_at, subject,
             teacher_name, venue, term, academic_year, created_by)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            class_name, stream, weekday, start_raw, end_raw, subject,
            teacher_name, venue, term, academic_year, session.get("username", ""),
        ),
    )
    log_audit(
        conn, "ADD_LESSON_TIMETABLE", "lesson_timetable", 0,
        f"{class_name} ({stream}) {subject} {weekday} {start_raw}-{end_raw}",
    )
    conn.commit()
    conn.close()
    flash("Class timetable entry saved.", "success")
    return redirect(url_for("academic_features.curriculum"))


@academic_features.route("/curriculum/lessons/<int:lesson_id>/delete", methods=["POST"])
@require_roles(MANAGER_ROLES)
def delete_lesson_timetable(lesson_id):
    conn = get_db()
    conn.execute("DELETE FROM lesson_timetables WHERE id = ?", (lesson_id,))
    log_audit(conn, "DELETE_LESSON_TIMETABLE", "lesson_timetable", lesson_id)
    conn.commit()
    conn.close()
    flash("Class timetable entry removed.", "success")
    return redirect(url_for("academic_features.curriculum"))


@academic_features.route("/attendance", methods=["GET", "POST"])
@require_roles(MANAGER_ROLES)
def attendance():
    attendance_date = request.values.get("attendance_date", date.today().isoformat()).strip()
    class_name = request.values.get("class_name", "").strip()
    stream = request.values.get("stream", "").strip()
    try:
        parsed_date = date.fromisoformat(attendance_date)
    except ValueError:
        flash("Choose a valid attendance date.", "error")
        return redirect(url_for("academic_features.attendance"))
    if parsed_date > date.today():
        flash("Attendance cannot be recorded for a future date.", "error")
        return redirect(url_for("academic_features.attendance"))

    conn = get_db()
    if request.method == "POST":
        if not class_name or not stream:
            conn.close()
            flash("Select both class and stream before recording attendance.", "error")
            return redirect(url_for("academic_features.attendance"))
        students = conn.execute(
            """
            SELECT id, full_name FROM students
            WHERE status = 'Active' AND class_name = ? AND stream = ?
            ORDER BY full_name
            """,
            (class_name, stream),
        ).fetchall()
        marked = 0
        for student in students:
            status = request.form.get(f"status_{student['id']}", "").strip()
            if status not in {"Present", "Absent", "Late", "Excused"}:
                continue
            conn.execute(
                """
                INSERT INTO attendance_records
                    (student_id, attendance_date, class_name, stream, status,
                     notes, marked_by)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(student_id, attendance_date) DO UPDATE SET
                    class_name = EXCLUDED.class_name,
                    stream = EXCLUDED.stream,
                    status = EXCLUDED.status,
                    notes = EXCLUDED.notes,
                    marked_by = EXCLUDED.marked_by
                """,
                (
                    student["id"], parsed_date, class_name, stream, status,
                    request.form.get(f"notes_{student['id']}", "").strip(),
                    session.get("full_name", session.get("username", "")),
                ),
            )
            if status == "Absent":
                conn.execute(
                    """
                    INSERT INTO absence_alerts
                        (student_id, attendance_date, alert_text)
                    VALUES (?, ?, ?)
                    ON CONFLICT(student_id, attendance_date) DO UPDATE SET
                        status = CASE WHEN absence_alerts.status = 'Resolved'
                                      THEN 'Unread' ELSE absence_alerts.status END,
                        alert_text = EXCLUDED.alert_text
                    """,
                    (
                        student["id"], parsed_date,
                        f"{student['full_name']} was marked absent on {parsed_date.isoformat()}.",
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE absence_alerts SET status = 'Resolved'
                    WHERE student_id = ? AND attendance_date = ? AND status <> 'Resolved'
                    """,
                    (student["id"], parsed_date),
                )
            marked += 1
        log_audit(
            conn, "RECORD_ATTENDANCE", "attendance", 0,
            f"{class_name} ({stream}) {parsed_date.isoformat()} marked={marked}",
        )
        conn.commit()
        conn.close()
        flash(f"Attendance saved for {marked} students.", "success")
        return redirect(url_for(
            "academic_features.attendance",
            attendance_date=parsed_date.isoformat(),
            class_name=class_name,
            stream=stream,
        ))

    class_rows = conn.execute(
        "SELECT DISTINCT class_name, stream FROM students "
        "WHERE status = 'Active' ORDER BY class_name, stream"
    ).fetchall()
    students = []
    if class_name and stream:
        students = conn.execute(
            """
            SELECT s.id, s.reg_no, s.full_name, a.status, a.notes
            FROM students s
            LEFT JOIN attendance_records a
              ON a.student_id = s.id AND a.attendance_date = ?
            WHERE s.status = 'Active' AND s.class_name = ? AND s.stream = ?
            ORDER BY s.full_name
            """,
            (parsed_date, class_name, stream),
        ).fetchall()
    alerts = conn.execute(
        """
        SELECT a.*, s.full_name, s.reg_no
        FROM absence_alerts a JOIN students s ON s.id = a.student_id
        WHERE a.status = 'Unread'
        ORDER BY a.attendance_date DESC, s.full_name
        LIMIT 100
        """
    ).fetchall()
    conn.close()
    return render_template(
        "attendance.html",
        class_rows=class_rows,
        students=students,
        alerts=alerts,
        class_name=class_name,
        stream=stream,
        attendance_date=parsed_date.isoformat(),
    )


@academic_features.route("/attendance/alerts/<int:alert_id>/read", methods=["POST"])
@require_roles(MANAGER_ROLES)
def mark_absence_alert_read(alert_id):
    conn = get_db()
    conn.execute(
        "UPDATE absence_alerts SET status = 'Read' WHERE id = ? AND status = 'Unread'",
        (alert_id,),
    )
    conn.commit()
    conn.close()
    flash("Absence alert marked as read.", "success")
    return redirect(url_for("academic_features.attendance"))


@academic_features.route("/announcements", methods=["GET", "POST"])
@require_roles(MANAGER_ROLES)
def announcements():
    conn = get_db()
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        body = request.form.get("body", "").strip()
        audience = request.form.get("audience", "all").strip()
        expires_at = request.form.get("expires_at", "").strip() or None
        if not title or not body or audience not in {"all", "students", "staff"}:
            conn.close()
            flash("Enter a title, message, and valid audience.", "error")
            return redirect(url_for("academic_features.announcements"))
        if expires_at:
            try:
                date.fromisoformat(expires_at)
            except ValueError:
                conn.close()
                flash("Choose a valid announcement expiry date.", "error")
                return redirect(url_for("academic_features.announcements"))
        cursor = conn.execute(
            """
            INSERT INTO announcements (title, body, audience, expires_at, created_by)
            VALUES (?, ?, ?, ?, ?)
            RETURNING id
            """,
            (title, body, audience, expires_at, session.get("username", "")),
        )
        log_audit(conn, "CREATE_ANNOUNCEMENT", "announcement", cursor.lastrowid, title)
        conn.commit()
        conn.close()
        flash("Announcement published to the selected portal audience.", "success")
        return redirect(url_for("academic_features.announcements"))

    rows = conn.execute(
        "SELECT * FROM announcements ORDER BY created_at DESC LIMIT 100"
    ).fetchall()
    conn.close()
    return render_template("announcements.html", announcements=rows)


@academic_features.route("/scholarships", methods=["GET", "POST"])
@require_roles(MANAGER_ROLES)
def scholarships():
    conn = get_db()
    if request.method == "POST":
        student_id = request.form.get("student_id", "").strip()
        name = request.form.get("name", "").strip()
        sponsor = request.form.get("sponsor", "").strip()
        amount_raw = request.form.get("award_amount", "0").strip()
        year_raw = request.form.get("academic_year", "").strip()
        term = request.form.get("term", "").strip()
        status = request.form.get("status", "Active").strip()
        notes = request.form.get("notes", "").strip()
        try:
            amount = Decimal(amount_raw)
            academic_year = int(year_raw)
        except (InvalidOperation, ValueError):
            conn.close()
            flash("Enter a valid award amount and academic year.", "error")
            return redirect(url_for("academic_features.scholarships"))
        if (
            not student_id or not name or amount < 0
            or not 2000 <= academic_year <= 2100 or term not in TERMS
            or status not in {"Applied", "Approved", "Active", "Declined", "Completed"}
        ):
            conn.close()
            flash("Complete the scholarship details with valid values.", "error")
            return redirect(url_for("academic_features.scholarships"))
        student = conn.execute(
            "SELECT id FROM students WHERE id = ?", (student_id,)
        ).fetchone()
        if not student:
            conn.close()
            flash("Selected student was not found.", "error")
            return redirect(url_for("academic_features.scholarships"))
        conn.execute(
            """
            INSERT INTO scholarship_awards
                (student_id, name, sponsor, award_amount, academic_year, term,
                 status, notes, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                student_id, name, sponsor, amount, academic_year, term,
                status, notes, session.get("username", ""),
            ),
        )
        log_audit(
            conn, "RECORD_SCHOLARSHIP", "student", int(student_id),
            f"{name} {academic_year} {term} {status}",
        )
        conn.commit()
        conn.close()
        flash("Scholarship record saved.", "success")
        return redirect(url_for("academic_features.scholarships"))

    students = conn.execute(
        "SELECT id, reg_no, full_name, class_name FROM students "
        "WHERE status = 'Active' ORDER BY full_name"
    ).fetchall()
    awards = conn.execute(
        """
        SELECT a.*, s.reg_no, s.full_name, s.class_name
        FROM scholarship_awards a JOIN students s ON s.id = a.student_id
        ORDER BY a.academic_year DESC, a.term, s.full_name
        LIMIT 300
        """
    ).fetchall()
    conn.close()
    return render_template(
        "scholarships.html",
        students=students,
        awards=awards,
        current_year=date.today().year,
    )


@academic_features.route("/analytics")
@require_roles(MANAGER_ROLES)
def analytics():
    term = request.args.get("term", "Term 1").strip()
    if term not in TERMS:
        term = "Term 1"
    conn = get_db()
    rows = conn.execute(
        """
        WITH marks AS (
            SELECT student_id, AVG(marks)::numeric(6,2) AS average_marks
            FROM results
            WHERE term = ?
            GROUP BY student_id
        ), attendance AS (
            SELECT student_id, COUNT(*) AS sessions,
                   COUNT(*) FILTER (WHERE status IN ('Present','Late')) AS attended
            FROM attendance_records
            WHERE attendance_date >= CURRENT_DATE - INTERVAL '30 days'
            GROUP BY student_id
        )
        SELECT s.id, s.reg_no, s.full_name, s.class_name, s.stream,
               m.average_marks,
               COALESCE(a.sessions, 0) AS attendance_sessions,
               CASE WHEN a.sessions > 0
                    THEN ROUND(100.0 * a.attended / a.sessions, 1)
                    ELSE NULL END AS attendance_rate
        FROM students s
        LEFT JOIN marks m ON m.student_id = s.id
        LEFT JOIN attendance a ON a.student_id = s.id
        WHERE s.status = 'Active'
        ORDER BY s.class_name, s.stream, s.full_name
        """,
        (term,),
    ).fetchall()
    conn.close()

    at_risk = []
    for row in rows:
        reasons = []
        if row["average_marks"] is not None and float(row["average_marks"]) < 40:
            reasons.append("Average below 40%")
        if (
            row["attendance_sessions"] >= 5
            and row["attendance_rate"] is not None
            and float(row["attendance_rate"]) < 80
        ):
            reasons.append("Attendance below 80% over 30 days")
        if reasons:
            student = dict(row)
            student["risk_reasons"] = reasons
            at_risk.append(student)

    return render_template(
        "analytics.html",
        term=term,
        students=rows,
        at_risk=at_risk,
        attendance_window_days=30,
        attendance_threshold=80,
        mark_threshold=40,
    )


@academic_features.route("/assignments", methods=["GET", "POST"])
@require_roles(ACADEMIC_ROLES)
def assignments():
    conn = get_db()
    if request.method == "POST":
        class_name = request.form.get("class_name", "").strip()
        stream = request.form.get("stream", "").strip() or "All"
        subject = request.form.get("subject", "").strip()
        term = request.form.get("term", "").strip()
        title = request.form.get("title", "").strip()
        instructions = request.form.get("instructions", "").strip()
        submission_type = request.form.get("submission_type", "text").strip()
        due_at_raw = request.form.get("due_at", "").strip()
        max_score_raw = request.form.get("max_score", "100").strip()
        due_at = None
        try:
            max_score = int(max_score_raw)
            if due_at_raw:
                due_at = datetime.fromisoformat(due_at_raw)
        except ValueError:
            conn.close()
            flash("Enter a valid due date and maximum score.", "error")
            return redirect(url_for("academic_features.assignments"))
        if (
            not class_name or not subject or term not in TERMS or not title
            or not instructions or submission_type not in {"text", "file", "text_or_file"}
            or not 1 <= max_score <= 10000
        ):
            conn.close()
            flash("Complete the assignment fields with valid values.", "error")
            return redirect(url_for("academic_features.assignments"))
        conn.execute(
            """
            INSERT INTO assignments
                (class_name, stream, subject, term, title, instructions,
                 submission_type, due_at, max_score, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                class_name, stream, subject, term, title, instructions,
                submission_type, due_at, max_score, session.get("username", ""),
            ),
        )
        log_audit(
            conn, "CREATE_ASSIGNMENT", "assignment", 0,
            f"{class_name} {subject} {term} {title}",
        )
        conn.commit()
        conn.close()
        flash("Assignment published to the matching student portal.", "success")
        return redirect(url_for("academic_features.assignments"))

    assignments_sql = """
        SELECT a.*, COUNT(s.id) AS submission_count
        FROM assignments a
        LEFT JOIN assignment_submissions s ON s.assignment_id = a.id
    """
    params = ()
    if session.get("role") == "teacher":
        assignments_sql += " WHERE a.created_by = ?"
        params = (session.get("username", ""),)
    assignments_sql += " GROUP BY a.id ORDER BY a.created_at DESC LIMIT 100"
    assignments_rows = conn.execute(assignments_sql, params).fetchall()
    subjects = conn.execute("SELECT name FROM subjects ORDER BY name").fetchall()
    conn.close()
    return render_template(
        "assignments.html",
        assignments=assignments_rows,
        subjects=subjects,
    )


@academic_features.route("/assignments/<int:assignment_id>/submissions")
@require_roles(ACADEMIC_ROLES)
def assignment_submissions(assignment_id):
    conn = get_db()
    assignment = conn.execute(
        "SELECT * FROM assignments WHERE id = ?", (assignment_id,)
    ).fetchone()
    if not assignment:
        conn.close()
        abort(404)
    if (
        session.get("role") == "teacher"
        and assignment["created_by"] != session.get("username", "")
    ):
        conn.close()
        abort(403)
    submissions = conn.execute(
        """
        SELECT sub.*, s.full_name, s.reg_no, s.class_name, s.stream
        FROM assignment_submissions sub
        JOIN students s ON s.id = sub.student_id
        WHERE sub.assignment_id = ?
        ORDER BY sub.submitted_at DESC
        """,
        (assignment_id,),
    ).fetchall()
    conn.close()
    return render_template(
        "assignment_submissions.html",
        assignment=assignment,
        submissions=submissions,
    )


@academic_features.route("/assignments/submissions/<int:submission_id>/grade", methods=["POST"])
@require_roles(ACADEMIC_ROLES)
def grade_assignment_submission(submission_id):
    score_raw = request.form.get("score", "").strip()
    feedback = request.form.get("feedback", "").strip()
    try:
        score = Decimal(score_raw)
    except InvalidOperation:
        flash("Enter a valid assignment score.", "error")
        return redirect(request.referrer or url_for("academic_features.assignments"))
    conn = get_db()
    submission = conn.execute(
        """
        SELECT sub.id, sub.assignment_id, a.max_score, a.created_by
        FROM assignment_submissions sub
        JOIN assignments a ON a.id = sub.assignment_id
        WHERE sub.id = ?
        """,
        (submission_id,),
    ).fetchone()
    if not submission:
        conn.close()
        abort(404)
    if (
        session.get("role") == "teacher"
        and submission["created_by"] != session.get("username", "")
    ):
        conn.close()
        abort(403)
    if score < 0 or score > submission["max_score"]:
        conn.close()
        flash(f"Score must be between 0 and {submission['max_score']}.", "error")
        return redirect(url_for(
            "academic_features.assignment_submissions",
            assignment_id=submission["assignment_id"],
        ))
    conn.execute(
        """
        UPDATE assignment_submissions
        SET score = ?, feedback = ?, graded_by = ?, graded_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """,
        (score, feedback, session.get("username", ""), submission_id),
    )
    log_audit(conn, "GRADE_ASSIGNMENT", "assignment_submission", submission_id)
    conn.commit()
    conn.close()
    flash("Assignment score saved.", "success")
    return redirect(url_for(
        "academic_features.assignment_submissions",
        assignment_id=submission["assignment_id"],
    ))


@academic_features.route("/assignments/submissions/<int:submission_id>/file")
@require_roles(ACADEMIC_ROLES)
def download_assignment_submission(submission_id):
    conn = get_db()
    submission = conn.execute(
        """
        SELECT sub.stored_name, sub.original_name, a.created_by
        FROM assignment_submissions sub JOIN assignments a ON a.id = sub.assignment_id
        WHERE sub.id = ? AND sub.stored_name <> ''
        """,
        (submission_id,),
    ).fetchone()
    conn.close()
    if not submission:
        abort(404)
    if (
        session.get("role") == "teacher"
        and submission["created_by"] != session.get("username", "")
    ):
        abort(403)
    directory = PRIVATE_UPLOAD_DIR / "student_work"
    if not (directory / submission["stored_name"]).is_file():
        abort(404)
    return send_from_directory(
        directory,
        submission["stored_name"],
        as_attachment=True,
        download_name=submission["original_name"],
    )


@academic_features.route("/quizzes", methods=["GET", "POST"])
@require_roles(ACADEMIC_ROLES)
def quizzes():
    conn = get_db()
    if request.method == "POST":
        class_name = request.form.get("class_name", "").strip()
        stream = request.form.get("stream", "").strip() or "All"
        subject = request.form.get("subject", "").strip()
        term = request.form.get("term", "").strip()
        title = request.form.get("title", "").strip()
        instructions = request.form.get("instructions", "").strip()
        opens_raw = request.form.get("opens_at", "").strip()
        closes_raw = request.form.get("closes_at", "").strip()
        try:
            opens_at = datetime.fromisoformat(opens_raw) if opens_raw else None
            closes_at = datetime.fromisoformat(closes_raw) if closes_raw else None
        except ValueError:
            conn.close()
            flash("Enter valid quiz opening and closing times.", "error")
            return redirect(url_for("academic_features.quizzes"))

        prompts = request.form.getlist("question_text")
        options_a = request.form.getlist("option_a")
        options_b = request.form.getlist("option_b")
        options_c = request.form.getlist("option_c")
        options_d = request.form.getlist("option_d")
        correct = request.form.getlist("correct_option")
        points = request.form.getlist("points")
        lengths = {len(prompts), len(options_a), len(options_b), len(options_c),
                   len(options_d), len(correct), len(points)}
        if (
            not class_name or not subject or term not in TERMS or not title
            or not prompts or len(prompts) > 50 or len(lengths) != 1
            or (opens_at and closes_at and closes_at <= opens_at)
        ):
            conn.close()
            flash("Complete the quiz details and provide 1–50 valid questions.", "error")
            return redirect(url_for("academic_features.quizzes"))

        validated_questions = []
        for index, prompt in enumerate(prompts):
            try:
                question_points = int(points[index])
            except ValueError:
                question_points = 0
            question = prompt.strip()
            question_options = [
                options_a[index].strip(), options_b[index].strip(),
                options_c[index].strip(), options_d[index].strip(),
            ]
            answer = correct[index].strip().upper()
            if (
                not question or any(not option for option in question_options)
                or answer not in {"A", "B", "C", "D"}
                or question_points < 1
            ):
                conn.close()
                flash("Each question needs four options, a correct answer, and positive points.", "error")
                return redirect(url_for("academic_features.quizzes"))
            validated_questions.append((question, question_options, answer, question_points))

        cursor = conn.execute(
            """
            INSERT INTO quizzes
                (class_name, stream, subject, term, title, instructions,
                 opens_at, closes_at, created_by, published)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING id
            """,
            (
                class_name, stream, subject, term, title, instructions,
                opens_at, closes_at, session.get("username", ""),
                request.form.get("published") == "1",
            ),
        )
        quiz_id = cursor.lastrowid
        for order, (prompt, options, answer, question_points) in enumerate(validated_questions, start=1):
            conn.execute(
                """
                INSERT INTO quiz_questions
                    (quiz_id, question_text, option_a, option_b, option_c,
                     option_d, correct_option, points, display_order)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (quiz_id, prompt, *options, answer, question_points, order),
            )
        log_audit(conn, "CREATE_QUIZ", "quiz", quiz_id, title)
        conn.commit()
        conn.close()
        flash("Quiz saved.", "success")
        return redirect(url_for("academic_features.quizzes"))

    quizzes_rows = conn.execute(
        """
        SELECT q.*, COUNT(qa.id) AS question_count
        FROM quizzes q
        LEFT JOIN quiz_questions qa ON qa.quiz_id = q.id
        GROUP BY q.id
        ORDER BY q.created_at DESC
        LIMIT 100
        """
    ).fetchall()
    subjects = conn.execute("SELECT name FROM subjects ORDER BY name").fetchall()
    conn.close()
    return render_template("quizzes.html", quizzes=quizzes_rows, subjects=subjects)
