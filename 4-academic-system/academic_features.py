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
import primary_school as ps

from db_sqlite import get_db
import notifications as notification_service


academic_features = Blueprint("academic_features", __name__)
ROOT_DIR = Path(__file__).resolve().parent.parent
PRIVATE_UPLOAD_DIR = Path(
    os.environ.get("PRIVATE_UPLOAD_DIR", ROOT_DIR / "private_uploads")
)
ADMISSION_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
ACADEMIC_ROLES = {"admin", "head_teacher", "academic", "teacher"}
MANAGER_ROLES = {"admin", "head_teacher", "academic"}
TERMS = {"Term 1", "Term 2", "Term 3"}
PORTFOLIO_CATEGORIES = (
    "Project", "Certificate", "Award", "Sports achievement",
    "Creative work", "Leadership activity", "Academic milestone",
)
PORTFOLIO_EXTENSIONS = {".pdf", ".doc", ".docx", ".jpg", ".jpeg", ".png", ".webp"}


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


@academic_features.route("/portfolios")
@require_roles(MANAGER_ROLES)
def portfolios():
    conn = get_db()
    items = conn.execute(
        """SELECT p.*, s.full_name, s.reg_no, s.class_name, s.stream
           FROM student_portfolio_items p JOIN students s ON s.id = p.student_id
           WHERE p.status = 'Pending'
           ORDER BY p.created_at, s.class_name, s.full_name"""
    ).fetchall()
    totals = conn.execute(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN status = 'Published' THEN 1 ELSE 0 END) AS published,
                  SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END) AS pending
           FROM student_portfolio_items"""
    ).fetchone()
    conn.close()
    return render_template("portfolios.html", items=items, totals=totals)


@academic_features.route("/students/<int:student_id>/portfolio", methods=["GET", "POST"])
@require_roles(MANAGER_ROLES)
def manage_student_portfolio(student_id):
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        abort(404)
    if request.method == "POST":
        action = request.form.get("action", "")
        if action == "review":
            item_id = request.form.get("item_id", type=int)
            status = request.form.get("status", "")
            if status not in {"Published", "Rejected"}:
                conn.close()
                abort(400)
            updated = conn.execute(
                """UPDATE student_portfolio_items
                   SET status = ?, reviewed_by = ?, reviewed_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND student_id = ? AND status = 'Pending'""",
                (status, session.get("username", "staff"), item_id, student_id),
            ).rowcount
            if updated:
                log_audit(conn, "portfolio_review", "student_portfolio_item", item_id,
                          f"{status} for student {student['reg_no']}")
                conn.commit()
                flash(f"Portfolio item {status.lower()}.", "success")
            else:
                flash("That pending portfolio item could not be found.", "error")
            conn.close()
            return redirect(url_for("academic_features.manage_student_portfolio", student_id=student_id))
        if action != "add":
            conn.close()
            abort(400)

        category = request.form.get("category", "").strip()
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        event_date = request.form.get("event_date", "").strip()
        academic_year = request.form.get("academic_year", type=int)
        try:
            if event_date:
                date.fromisoformat(event_date)
        except ValueError:
            conn.close()
            flash("Enter a valid achievement date.", "error")
            return redirect(url_for("academic_features.manage_student_portfolio", student_id=student_id))
        if category not in PORTFOLIO_CATEGORIES or not title or not academic_year or not 2000 <= academic_year <= 2100:
            conn.close()
            flash("Choose a category, enter a title, and use a valid academic year.", "error")
            return redirect(url_for("academic_features.manage_student_portfolio", student_id=student_id))

        uploaded = request.files.get("document")
        original_name = stored_name = ""
        saved_path = None
        if uploaded and uploaded.filename:
            original_name = secure_filename(uploaded.filename)
            extension = Path(original_name).suffix.lower()
            content = uploaded.read(10 * 1024 * 1024 + 1)
            uploaded.stream.seek(0)
            if not original_name or extension not in PORTFOLIO_EXTENSIONS or not content or len(content) > 10 * 1024 * 1024:
                conn.close()
                flash("Use a non-empty PDF, Word document, or image under 10 MB.", "error")
                return redirect(url_for("academic_features.manage_student_portfolio", student_id=student_id))
            directory = PRIVATE_UPLOAD_DIR / "student_portfolio"
            directory.mkdir(parents=True, exist_ok=True)
            stored_name = f"{uuid.uuid4().hex}{extension}"
            saved_path = directory / stored_name
            uploaded.save(saved_path)
        try:
            cursor = conn.execute(
                """INSERT INTO student_portfolio_items
                   (student_id, category, title, description, event_date, academic_year,
                    file_original_name, file_stored_name, status, created_by, reviewed_by, reviewed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Published', ?, ?, CURRENT_TIMESTAMP)""",
                (student_id, category, title, description, event_date, academic_year,
                 original_name, stored_name, session.get("username", "staff"), session.get("username", "staff")),
            )
            log_audit(conn, "portfolio_add", "student_portfolio_item", cursor.lastrowid,
                      f"Official {category} added for student {student['reg_no']}")
            conn.commit()
        except Exception:
            conn.close()
            if saved_path and saved_path.exists():
                saved_path.unlink()
            raise
        conn.close()
        flash("Official portfolio entry published.", "success")
        return redirect(url_for("academic_features.manage_student_portfolio", student_id=student_id))

    items = conn.execute(
        """SELECT * FROM student_portfolio_items WHERE student_id = ?
           ORDER BY COALESCE(event_date, '') DESC, id DESC""", (student_id,)
    ).fetchall()
    conn.close()
    return render_template("student_portfolio_manage.html", student=student, items=items,
                           categories=PORTFOLIO_CATEGORIES, current_year=date.today().year)


@academic_features.route("/portfolios/<int:item_id>/file")
@require_roles(MANAGER_ROLES)
def download_student_portfolio_file(item_id):
    conn = get_db()
    item = conn.execute(
        "SELECT file_stored_name, file_original_name FROM student_portfolio_items WHERE id = ?", (item_id,)
    ).fetchone()
    conn.close()
    if not item or not item["file_stored_name"]:
        abort(404)
    return send_from_directory(PRIVATE_UPLOAD_DIR / "student_portfolio", item["file_stored_name"],
                               as_attachment=True, download_name=item["file_original_name"])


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
    return ps.level_for_class(class_name)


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
            classes=ps.ALL_PRIMARY_CLASSES,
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
    if requested_class not in ps.ALL_PRIMARY_CLASSES:
        flash("Choose a valid Nursery or Primary class.", "error")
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
        "SELECT * FROM syllabi ORDER BY academic_year DESC, class_name, subject, term, title"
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
    try:
        academic_year = int(request.form.get("academic_year", date.today().year))
        planned_units = int(request.form.get("planned_units", "0"))
    except (TypeError, ValueError):
        flash("Enter a valid academic year and syllabus unit count.", "error")
        return redirect(url_for("academic_features.curriculum"))
    if (
        not all((class_name, subject, term, title, content)) or term not in TERMS
        or not 2000 <= academic_year <= 2100 or planned_units < 0
    ):
        flash("Class, subject, term, title, and syllabus content are required.", "error")
        return redirect(url_for("academic_features.curriculum"))
    conn = get_db()
    conn.execute(
        """
        INSERT INTO syllabi
            (class_name, stream, subject, term, title, content, created_by,
             academic_year, planned_units, covered_units)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        """,
        (class_name, stream, subject, term, title, content, session.get("username", ""),
         academic_year, planned_units),
    )
    log_audit(conn, "ADD_SYLLABUS", "syllabus", 0, f"{class_name} {subject} {term} {academic_year}")
    conn.commit()
    conn.close()
    flash("Syllabus saved for the selected class.", "success")
    return redirect(url_for("academic_features.curriculum"))


@academic_features.route("/curriculum/syllabi/<int:syllabus_id>/progress", methods=["POST"])
@require_roles(ACADEMIC_ROLES)
def update_syllabus_progress(syllabus_id):
    conn = get_db()
    syllabus = conn.execute("SELECT * FROM syllabi WHERE id = ?", (syllabus_id,)).fetchone()
    if not syllabus:
        conn.close()
        abort(404)

    if session.get("role") == "teacher":
        identities = [session.get("username", ""), session.get("full_name", "")]
        assigned = conn.execute(
            """SELECT id FROM lesson_timetables
               WHERE class_name = ? AND subject = ? AND term = ? AND academic_year = ?
                 AND (stream = ? OR stream = 'All' OR COALESCE(stream, '') = '')
                 AND (lower(teacher_name) = lower(?) OR lower(teacher_name) = lower(?))
               LIMIT 1""",
            (syllabus["class_name"], syllabus["subject"], syllabus["term"],
             syllabus["academic_year"], syllabus["stream"], identities[0], identities[1]),
        ).fetchone()
        if not assigned:
            conn.close()
            abort(403)

    try:
        planned_units = int(request.form.get("planned_units", syllabus["planned_units"] or 0))
        covered_units = int(request.form.get("covered_units", "0"))
    except (TypeError, ValueError):
        conn.close()
        flash("Enter whole numbers for planned and covered units.", "error")
        return redirect(url_for("academic_features.classroom_insights", academic_year=syllabus["academic_year"], term=syllabus["term"]))
    if planned_units < 0 or covered_units < 0 or covered_units > planned_units:
        conn.close()
        flash("Covered units must be between zero and the planned unit count.", "error")
        return redirect(url_for("academic_features.classroom_insights", academic_year=syllabus["academic_year"], term=syllabus["term"]))

    conn.execute(
        "UPDATE syllabi SET planned_units = ?, covered_units = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (planned_units, covered_units, syllabus_id),
    )
    log_audit(conn, "UPDATE_SYLLABUS_PROGRESS", "syllabus", syllabus_id,
              f"{covered_units}/{planned_units} units covered")
    conn.commit()
    conn.close()
    flash("Syllabus progress saved.", "success")
    return redirect(url_for("academic_features.classroom_insights", academic_year=syllabus["academic_year"], term=syllabus["term"]))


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
        user_ids = []
        student_ids = []
        if audience in {"all", "staff"}:
            user_ids = [row[0] for row in conn.execute("SELECT id FROM users").fetchall()]
        if audience in {"all", "students"}:
            student_ids = [row[0] for row in conn.execute(
                "SELECT id FROM students WHERE status = 'Active'"
            ).fetchall()]
        notification_service.create_notification(
            conn,
            f"Announcement: {title}",
            body,
            category="announcement",
            created_by=session.get("full_name") or session.get("username", ""),
            user_ids=user_ids,
            student_ids=student_ids,
        )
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
    try:
        academic_year = int(request.args.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        academic_year = date.today().year
    if not 2000 <= academic_year <= 2100:
        academic_year = date.today().year
    conn = get_db()
    rows = conn.execute(
        """
        WITH ranked_marks AS (
            SELECT student_id, subject, marks,
                   ROW_NUMBER() OVER (
                     PARTITION BY student_id, subject
                     ORDER BY CASE WHEN exam_type IN ('End of Term', 'End of Term (E.O.T)', 'E.O.T') THEN 1 ELSE 0 END DESC,
                              id DESC
                   ) AS rn
            FROM results
            WHERE term = ? AND academic_year = ?
        ), marks AS (
            SELECT student_id, ROUND(AVG(marks), 2) AS average_marks
            FROM ranked_marks WHERE rn = 1 GROUP BY student_id
        ), attendance AS (
            SELECT student_id, COUNT(*) AS sessions,
                   COUNT(*) FILTER (WHERE status IN ('Present','Late')) AS attended
            FROM attendance_records
            WHERE attendance_date >= date('now', '-30 days')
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
        (term, academic_year),
    ).fetchall()

    period_summary = conn.execute(
        """
        SELECT COUNT(*) AS students_with_marks, ROUND(AVG(average_marks), 1) AS school_average,
               SUM(CASE WHEN average_marks >= 80 THEN 1 ELSE 0 END) AS high_performers,
               SUM(CASE WHEN average_marks < 40 THEN 1 ELSE 0 END) AS below_40
        FROM (
            SELECT student_id, AVG(marks) AS average_marks
            FROM (
                SELECT student_id, subject, marks,
                       ROW_NUMBER() OVER (
                         PARTITION BY student_id, subject
                         ORDER BY CASE WHEN exam_type IN ('End of Term', 'End of Term (E.O.T)', 'E.O.T') THEN 1 ELSE 0 END DESC,
                                  id DESC
                       ) AS rn
                FROM results WHERE term = ? AND academic_year = ?
            ) WHERE rn = 1 GROUP BY student_id
        )
        """, (term, academic_year),
    ).fetchone()
    year_rows = conn.execute(
        "SELECT DISTINCT academic_year FROM results WHERE academic_year IS NOT NULL ORDER BY academic_year DESC"
    ).fetchall()
    admission_summary = conn.execute(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN application_status = 'Submitted' THEN 1 ELSE 0 END) AS submitted,
                  SUM(CASE WHEN application_status = 'Under Review' THEN 1 ELSE 0 END) AS reviewing,
                  SUM(CASE WHEN application_status = 'Accepted' THEN 1 ELSE 0 END) AS accepted,
                  SUM(CASE WHEN student_id IS NOT NULL THEN 1 ELSE 0 END) AS enrolled
           FROM admission_applications"""
    ).fetchone()
    trend = conn.execute(
        """WITH ranked AS (
             SELECT academic_year, term, student_id, subject, marks,
                    ROW_NUMBER() OVER (
                      PARTITION BY academic_year, term, student_id, subject
                      ORDER BY CASE WHEN exam_type IN ('End of Term', 'End of Term (E.O.T)', 'E.O.T') THEN 1 ELSE 0 END DESC,
                               id DESC
                    ) AS rn
             FROM results WHERE academic_year IS NOT NULL
           ), student_period AS (
             SELECT academic_year, term, student_id, AVG(marks) AS average_marks
             FROM ranked WHERE rn = 1 GROUP BY academic_year, term, student_id
           )
           SELECT academic_year, term, ROUND(AVG(average_marks), 1) AS average_marks,
                  COUNT(*) AS students
           FROM student_period GROUP BY academic_year, term
           ORDER BY academic_year, CASE term WHEN 'Term 1' THEN 1 WHEN 'Term 2' THEN 2 WHEN 'Term 3' THEN 3 ELSE 4 END"""
    ).fetchall()
    decline_alerts = _declining_performance_alerts(conn)
    conn.close()

    class_groups = {}
    for row in rows:
        if row["average_marks"] is None:
            continue
        key = (row["class_name"], row["stream"])
        class_groups.setdefault(key, []).append(float(row["average_marks"]))
    class_analytics = [
        {"class_name": key[0], "stream": key[1], "students": len(values),
         "average": round(sum(values) / len(values), 1)}
        for key, values in class_groups.items()
    ]
    class_analytics.sort(key=lambda item: (item["class_name"], item["stream"]))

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
        academic_year=academic_year,
        academic_years=sorted({academic_year, *(r["academic_year"] for r in year_rows)}, reverse=True),
        students=rows,
        at_risk=at_risk,
        period_summary=period_summary,
        admission_summary=admission_summary,
        class_analytics=class_analytics,
        trend=trend,
        decline_alerts=decline_alerts,
        attendance_window_days=30,
        attendance_threshold=80,
        mark_threshold=40,
    )


def _declining_performance_alerts(conn):
    raw = conn.execute(
        """SELECT r.id, r.student_id, r.subject, r.class_name, r.stream, r.term,
                  r.academic_year, r.exam_type, r.marks, r.entered_by,
                  s.full_name, s.reg_no
           FROM results r JOIN students s ON s.id = r.student_id
           WHERE s.status = 'Active' AND r.academic_year IS NOT NULL
           ORDER BY r.academic_year, r.term, r.id"""
    ).fetchall()
    priorities = {
        "Beginning of Term (B.O.T)": 1, "Mid-Term": 2,
        "End of Term": 3, "E.O.T": 3, "End of Term (E.O.T)": 3,
    }
    by_student_subject = {}
    term_order = {"Term 1": 1, "Term 2": 2, "Term 3": 3}
    for row in raw:
        key = (row["student_id"], row["subject"], row["academic_year"], row["term"])
        rank = (priorities.get(row["exam_type"] or "", 2), row["id"])
        current = by_student_subject.get(key)
        if current is None or rank >= current[0]:
            by_student_subject[key] = (rank, row)

    histories = {}
    for (student_id, subject, _year, _term), (_rank, row) in by_student_subject.items():
        histories.setdefault((student_id, subject), []).append(row)

    alerts = []
    for (_student_id, subject), entries in histories.items():
        entries.sort(key=lambda row: (row["academic_year"], term_order.get(row["term"], 4)))
        if len(entries) < 2:
            continue
        previous = entries[-2]
        current = entries[-1]
        decline = float(previous["marks"]) - float(current["marks"])
        prior_decline = 0.0
        if len(entries) >= 3:
            prior_decline = float(entries[-3]["marks"]) - float(previous["marks"])
        if decline < 10 and not (decline >= 5 and prior_decline >= 5):
            continue

        assignment = conn.execute(
            """SELECT teacher_name FROM lesson_timetables
               WHERE academic_year = ? AND term = ? AND class_name = ?
                 AND subject = ? AND COALESCE(teacher_name, '') <> ''
                 AND (stream = ? OR stream = 'All' OR COALESCE(stream, '') = '')
               ORDER BY CASE WHEN stream = ? THEN 0 ELSE 1 END, id DESC LIMIT 1""",
            (current["academic_year"], current["term"], current["class_name"],
             subject, current["stream"], current["stream"]),
        ).fetchone()
        teacher_name = (assignment["teacher_name"] if assignment else "") or current["entered_by"] or ""
        teacher_user = None
        if teacher_name:
            teacher_user = conn.execute(
                """SELECT username, full_name FROM users
                   WHERE lower(username) = lower(?) OR lower(full_name) = lower(?)
                   ORDER BY CASE WHEN lower(full_name) = lower(?) THEN 0 ELSE 1 END LIMIT 1""",
                (teacher_name, teacher_name, teacher_name),
            ).fetchone()
        alerts.append({
            "student_id": current["student_id"], "student_name": current["full_name"],
            "reg_no": current["reg_no"], "subject": subject,
            "class_name": current["class_name"], "stream": current["stream"],
            "academic_year": current["academic_year"], "term": current["term"],
            "previous_mark": float(previous["marks"]), "current_mark": float(current["marks"]),
            "decline": round(decline, 1), "teacher_name": teacher_name,
            "teacher_username": teacher_user["username"] if teacher_user else "",
            "recommendation": "Review the student's recent work and agree on support with the student.",
        })
    alerts.sort(key=lambda item: (-item["decline"], item["class_name"], item["student_name"], item["subject"]))
    return alerts


def visible_decline_alerts(conn, role, username, full_name):
    alerts = _declining_performance_alerts(conn)
    if role == "teacher":
        identities = {(username or "").strip().casefold(), (full_name or "").strip().casefold()}
        identities.discard("")
        alerts = [
            alert for alert in alerts
            if alert["teacher_username"].casefold() in identities
            or alert["teacher_name"].strip().casefold() in identities
        ]
    return alerts


@academic_features.route("/progress-alerts")
@require_roles(ACADEMIC_ROLES)
def progress_alerts():
    conn = get_db()
    alerts = visible_decline_alerts(
        conn, session.get("role"), session.get("username"), session.get("full_name")
    )
    conn.close()
    return render_template("progress_alerts.html", alerts=alerts)


@academic_features.route("/students/<int:student_id>/journey")
@require_roles(ACADEMIC_ROLES)
def student_journey(student_id):
    conn = get_db()
    student = conn.execute(
        "SELECT * FROM students WHERE id = ?", (student_id,)
    ).fetchone()
    if not student:
        conn.close()
        abort(404)

    admission = conn.execute(
        """SELECT application_no, application_status, admission_term, admission_year,
                  previous_school, submitted_at, reviewed_at
           FROM admission_applications WHERE student_id = ?
           ORDER BY reviewed_at DESC, id DESC LIMIT 1""", (student_id,)
    ).fetchone()
    raw_marks = conn.execute(
        """SELECT id, subject, class_name, stream, term, academic_year, exam_type,
                  marks, created_at
           FROM results WHERE student_id = ? AND academic_year IS NOT NULL
           ORDER BY academic_year, CASE term WHEN 'Term 1' THEN 1 WHEN 'Term 2' THEN 2 WHEN 'Term 3' THEN 3 ELSE 4 END,
                    subject, id""", (student_id,)
    ).fetchall()
    term_summaries = conn.execute(
        """SELECT academic_year, term, class_name, stream, total_marks, average_marks,
                  grade, aggregate, division, position, out_of
           FROM student_term_history WHERE student_id = ?
           ORDER BY academic_year, CASE term WHEN 'Term 1' THEN 1 WHEN 'Term 2' THEN 2 WHEN 'Term 3' THEN 3 ELSE 4 END""",
        (student_id,),
    ).fetchall()
    decline_alerts = [
        alert for alert in _declining_performance_alerts(conn)
        if alert["student_id"] == student_id
    ]
    conn.close()

    session_priority = {
        "Beginning of Term (B.O.T)": 1,
        "Mid-Term": 2,
        "End of Term": 3,
        "E.O.T": 3,
        "End of Term (E.O.T)": 3,
    }
    selected_scores = {}
    for row in raw_marks:
        key = (row["academic_year"], row["term"], row["class_name"], row["stream"], row["subject"])
        session_name = row["exam_type"] or ""
        priority = session_priority.get(session_name, 2)
        old = selected_scores.get(key)
        if old is None or (priority, row["id"]) >= old[0]:
            selected_scores[key] = ((priority, row["id"]), row["marks"])

    terms_by_key = {}
    subject_history = {}
    for key, (_priority, mark) in selected_scores.items():
        year, term, class_name, stream, subject = key
        group_key = (year, term, class_name, stream)
        terms_by_key.setdefault(group_key, []).append(float(mark))
        subject_history.setdefault(subject, []).append({
            "year": year, "term": term, "class_name": class_name, "marks": float(mark),
        })

    term_order = {"Term 1": 1, "Term 2": 2, "Term 3": 3}
    history = []
    for (year, term, class_name, stream), marks in sorted(
        terms_by_key.items(), key=lambda item: (item[0][0], term_order.get(item[0][1], 4), item[0][2])
    ):
        history.append({
            "academic_year": year, "term": term, "class_name": class_name,
            "stream": stream, "average": round(sum(marks) / len(marks), 1),
            "subjects": len(marks),
        })
    for entries in subject_history.values():
        entries.sort(key=lambda item: (item["year"], term_order.get(item["term"], 4)))

    changes = []
    for index, item in enumerate(history):
        previous = history[index - 1]["average"] if index else None
        item["change"] = round(item["average"] - previous, 1) if previous is not None else None
        changes.append(item["change"])

    return render_template(
        "student_journey.html", student=student, admission=admission,
        history=history, subject_history=subject_history, term_summaries=term_summaries,
        decline_alerts=decline_alerts,
        overall_average=round(sum(item["average"] for item in history) / len(history), 1) if history else None,
        latest_change=changes[-1] if changes else None,
    )


@academic_features.route("/academic-centre")
@require_roles(ACADEMIC_ROLES)
def academic_centre():
    try:
        academic_year = int(request.args.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        academic_year = date.today().year
    if not 2000 <= academic_year <= 2100:
        academic_year = date.today().year
    term = request.args.get("term", "Term 1").strip()
    if term not in TERMS:
        term = "Term 1"
    conn = get_db()
    result_rows = conn.execute(
        """WITH ranked AS (
             SELECT academic_year, term, student_id, subject, marks,
                    ROW_NUMBER() OVER (PARTITION BY academic_year, term, student_id, subject
                      ORDER BY CASE WHEN exam_type IN ('End of Term','End of Term (E.O.T)','E.O.T') THEN 1 ELSE 0 END DESC, id DESC) AS rn
             FROM results WHERE academic_year IS NOT NULL
           )
           SELECT academic_year, term, student_id, subject, marks FROM ranked WHERE rn = 1
           ORDER BY academic_year DESC, CASE term WHEN 'Term 3' THEN 3 WHEN 'Term 2' THEN 2 ELSE 1 END DESC"""
    ).fetchall()
    periods = sorted({(r["academic_year"], r["term"]) for r in result_rows},
                     key=lambda p: (p[0], {"Term 1": 1, "Term 2": 2, "Term 3": 3}.get(p[1], 0)), reverse=True)
    subject_trends = []
    if len(periods) >= 2:
        period_avgs = {}
        for row in result_rows:
            key = ((row["academic_year"], row["term"]), row["subject"])
            period_avgs.setdefault(key, []).append(float(row["marks"]))
        latest, previous = periods[0], periods[1]
        for subject in sorted({subject for _period, subject in period_avgs}):
            new_values = period_avgs.get((latest, subject), [])
            old_values = period_avgs.get((previous, subject), [])
            if not new_values or not old_values:
                continue
            change = round(sum(new_values) / len(new_values) - sum(old_values) / len(old_values), 1)
            subject_trends.append({"subject": subject, "change": change,
                                   "current": round(sum(new_values) / len(new_values), 1),
                                   "previous": round(sum(old_values) / len(old_values), 1),
                                   "direction": "Improving" if change > 0 else "Declining" if change < 0 else "Stable"})
    subject_trends.sort(key=lambda item: (item["direction"] != "Declining", item["change"]))
    topic_rows = conn.execute(
        """SELECT topic, subject, class_name, stream, COUNT(*) AS learners,
                  ROUND(AVG(marks), 1) AS average,
                  SUM(CASE WHEN marks < 50 THEN 1 ELSE 0 END) AS below_50
           FROM topic_assessments WHERE academic_year = ? AND term = ?
           GROUP BY topic, subject, class_name, stream
           HAVING COUNT(*) >= 2 AND (AVG(marks) < 50 OR 1.0 * SUM(CASE WHEN marks < 50 THEN 1 ELSE 0 END) / COUNT(*) >= 0.5)
           ORDER BY below_50 DESC, average, class_name, subject LIMIT 30""", (academic_year, term)
    ).fetchall()
    class_rows = conn.execute(
        """WITH ranked AS (
             SELECT student_id, class_name, stream, subject, marks,
                    ROW_NUMBER() OVER (PARTITION BY student_id, subject
                      ORDER BY CASE WHEN exam_type IN ('End of Term','End of Term (E.O.T)','E.O.T') THEN 1 ELSE 0 END DESC, id DESC) AS rn
             FROM results WHERE academic_year = ? AND term = ?
           )
           SELECT class_name, stream, COUNT(DISTINCT student_id) AS learners,
                  ROUND(AVG(marks), 1) AS average, COUNT(*) AS subject_marks
           FROM ranked WHERE rn = 1 GROUP BY class_name, stream ORDER BY average, class_name, stream""",
        (academic_year, term),
    ).fetchall()
    support_classes = [row for row in class_rows if row["average"] is not None and float(row["average"]) < 50]
    academic_years = conn.execute("SELECT DISTINCT academic_year FROM results WHERE academic_year IS NOT NULL ORDER BY academic_year DESC").fetchall()
    counts = {
        "classes": conn.execute("SELECT COUNT(*) FROM (SELECT DISTINCT class_name, stream FROM students WHERE status = 'Active')").fetchone()[0],
        "students": conn.execute("SELECT COUNT(*) FROM students WHERE status = 'Active'").fetchone()[0],
        "subjects": conn.execute("SELECT COUNT(*) FROM subjects").fetchone()[0],
        "assignments": conn.execute("SELECT COUNT(*) FROM assignments WHERE academic_year = ? AND term = ?", (academic_year, term)).fetchone()[0],
        "lesson_plans": conn.execute("SELECT COUNT(*) FROM lesson_plans WHERE term = ? AND substr(lesson_date, 1, 4) = ?", (term, str(academic_year))).fetchone()[0],
    }
    conn.close()
    return render_template(
        "academic_centre.html", academic_year=academic_year, term=term,
        academic_years=sorted({academic_year, *(r["academic_year"] for r in academic_years)}, reverse=True),
        subject_trends=subject_trends, topic_rows=topic_rows, class_rows=class_rows,
        support_classes=support_classes, counts=counts,
    )


@academic_features.route("/topic-assessments", methods=["GET", "POST"])
@require_roles(ACADEMIC_ROLES)
def topic_assessments():
    conn = get_db()
    classes = conn.execute("SELECT DISTINCT class_name, stream FROM students WHERE status = 'Active' ORDER BY class_name, stream").fetchall()
    subjects = conn.execute("SELECT name FROM subjects ORDER BY name").fetchall()
    class_name = request.values.get("class_name", "").strip()
    stream = request.values.get("stream", "").strip()
    term = request.values.get("term", "Term 1").strip()
    try:
        academic_year = int(request.values.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        academic_year = date.today().year
    if term not in TERMS or not 2000 <= academic_year <= 2100:
        conn.close()
        abort(400)
    students = []
    if class_name and stream:
        students = conn.execute("SELECT id, full_name, reg_no FROM students WHERE status = 'Active' AND class_name = ? AND stream = ? ORDER BY full_name", (class_name, stream)).fetchall()
    if request.method == "POST":
        subject = request.form.get("subject", "").strip()
        topic = request.form.get("topic", "").strip()
        if not students or not subject or not topic or subject not in {r["name"] for r in subjects}:
            conn.close()
            flash("Choose a class, subject, and topic before saving.", "error")
            return redirect(url_for("academic_features.topic_assessments", class_name=class_name, stream=stream,
                                    term=term, academic_year=academic_year))
        records = []
        try:
            for student in students:
                raw = request.form.get(f"marks_{student['id']}", "").strip()
                if not raw:
                    continue
                marks = float(raw)
                if not 0 <= marks <= 100:
                    raise ValueError
                records.append((student["id"], class_name, stream, subject, topic, term,
                                academic_year, marks, session.get("username", "")))
        except ValueError:
            conn.close()
            flash("Marks must be numbers between 0 and 100.", "error")
            return redirect(url_for("academic_features.topic_assessments", class_name=class_name, stream=stream,
                                    term=term, academic_year=academic_year))
        if not records:
            conn.close()
            flash("Enter marks for at least one student.", "error")
            return redirect(url_for("academic_features.topic_assessments", class_name=class_name, stream=stream,
                                    term=term, academic_year=academic_year))
        conn.executemany(
            """INSERT INTO topic_assessments
               (student_id, class_name, stream, subject, topic, term, academic_year, marks, recorded_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", records,
        )
        log_audit(conn, "TOPIC_ASSESSMENT_RECORDED", "topic_assessment", 0,
                  f"{topic} / {subject} / {class_name} ({stream}) / {len(records)} learner marks")
        conn.commit()
        conn.close()
        flash(f"Saved topic assessment for {len(records)} learner(s).", "success")
        return redirect(url_for("academic_features.academic_centre", term=term, academic_year=academic_year))
    conn.close()
    return render_template("topic_assessments.html", classes=classes, subjects=subjects,
                           students=students, class_name=class_name, stream=stream,
                           term=term, academic_year=academic_year)


@academic_features.route("/data-assistant", methods=["GET", "POST"])
@require_roles(ACADEMIC_ROLES)
def school_data_assistant():
    term = request.values.get("term", "Term 1").strip()
    if term not in TERMS:
        term = "Term 1"
    try:
        academic_year = int(request.values.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        academic_year = date.today().year
    if not 2000 <= academic_year <= 2100:
        academic_year = date.today().year
    answer = None
    question = request.form.get("question", "").strip()[:500] if request.method == "POST" else ""
    conn = get_db()
    subjects = [row["name"] for row in conn.execute("SELECT name FROM subjects ORDER BY name").fetchall()]
    classes = conn.execute("SELECT DISTINCT class_name, stream FROM students WHERE status = 'Active' ORDER BY class_name, stream").fetchall()
    allowed_pairs = None
    if session.get("role") == "teacher":
        teacher_name = (session.get("full_name") or "").strip()
        teacher_username = (session.get("username") or "").strip()
        assignments = conn.execute(
            """SELECT class_name, COALESCE(stream, 'All') AS stream, subject FROM lesson_timetables
               WHERE term = ? AND academic_year = ?
                 AND (lower(teacher_name) = lower(?) OR lower(teacher_name) = lower(?))""",
            (term, academic_year, teacher_name, teacher_username),
        ).fetchall()
        allowed_pairs = {(row["class_name"], row["stream"], row["subject"]) for row in assignments}
    scope_clause = ""
    scope_params = []
    if allowed_pairs is not None:
        if not allowed_pairs:
            scope_clause = " AND 1 = 0"
        else:
            scope_clause = " AND (" + " OR ".join(
                "(class_name = ? AND subject = ? AND (? = 'All' OR stream = ?))"
                for _pair in allowed_pairs
            ) + ")"
            for class_name_scope, stream_scope, subject_scope in sorted(allowed_pairs):
                scope_params.extend((class_name_scope, subject_scope, stream_scope, stream_scope))

    if question:
        normalized = question.casefold()
        subject = next((name for name in sorted(subjects, key=len, reverse=True)
                        if name.casefold() in normalized), None)
        named_class = next((row["class_name"] for row in sorted(classes, key=lambda r: len(r["class_name"]), reverse=True)
                            if row["class_name"].casefold() in normalized), None)
        if not question.strip():
            answer = {"text": "Enter a question to get started.", "figures": []}
        elif any(word in normalized for word in ("topic", "topics")) and any(word in normalized for word in ("struggle", "difficult", "low", "weak", "hard")):
            rows = conn.execute(
                """SELECT topic, subject, class_name, stream, COUNT(*) AS learners,
                          ROUND(AVG(marks), 1) AS average,
                          SUM(CASE WHEN marks < 50 THEN 1 ELSE 0 END) AS below_50
                   FROM topic_assessments WHERE academic_year = ? AND term = ?""" + scope_clause + """
                   GROUP BY topic, subject, class_name, stream
                   HAVING COUNT(*) >= 3 ORDER BY average, below_50 DESC LIMIT 100""", (academic_year, term, *scope_params)
            ).fetchall()
            rows = [r for r in rows if (not subject or r["subject"].casefold() == subject.casefold())
                    and (not named_class or r["class_name"].casefold() == named_class.casefold())
                    and (allowed_pairs is None or any(c == r["class_name"] and s in {r["stream"], "All"} and sub == r["subject"] for c, s, sub in allowed_pairs))]
            figures = [{"label": f"{r['topic']} · {r['subject']} · {r['class_name']} ({r['stream']})",
                        "value": f"{r['average']}% average; {r['below_50']} of {r['learners']} below 50%"} for r in rows[:8]]
            answer = {"text": "These assessed topics have the lowest averages in the selected period." if figures else "I don’t have enough topic assessment data for that scope yet. Record marks for at least three learners on a topic first.", "figures": figures}
        elif any(word in normalized for word in ("improv", "declin", "trend", "increas", "fall", "drop")):
            rows = conn.execute(
                """WITH ranked AS (
                     SELECT academic_year, term, student_id, subject, class_name, stream, marks,
                            ROW_NUMBER() OVER (PARTITION BY academic_year, term, student_id, subject
                              ORDER BY CASE WHEN exam_type IN ('End of Term','End of Term (E.O.T)','E.O.T') THEN 1 ELSE 0 END DESC, id DESC) rn
                     FROM results WHERE academic_year IS NOT NULL""" + scope_clause + """
                   ) SELECT academic_year, term, subject, class_name, stream, ROUND(AVG(marks),1) average, COUNT(*) learners
                     FROM ranked WHERE rn = 1 GROUP BY academic_year, term, subject, class_name, stream""", tuple(scope_params)
            ).fetchall()
            periods = sorted({(r["academic_year"], r["term"]) for r in rows},
                             key=lambda p: (int(p[0] or 0), {"Term 1": 1, "Term 2": 2, "Term 3": 3}.get(p[1], 0)))
            selected_period = (academic_year, term)
            earlier_periods = [period for period in periods
                               if (int(period[0] or 0), {"Term 1": 1, "Term 2": 2, "Term 3": 3}.get(period[1], 0))
                               < (academic_year, {"Term 1": 1, "Term 2": 2, "Term 3": 3}[term])]
            if selected_period in periods and earlier_periods:
                old_period, new_period = earlier_periods[-1], selected_period
                lookup = {(r["academic_year"], r["term"], r["class_name"], r["stream"], r["subject"]): r for r in rows}
                keys = {(r["class_name"], r["stream"], r["subject"]) for r in rows}
                comparisons = []
                for class_name, stream, subj in keys:
                    before = lookup.get((*old_period, class_name, stream, subj))
                    after = lookup.get((*new_period, class_name, stream, subj))
                    if before and after and before["learners"] >= 3 and after["learners"] >= 3 and (not subject or subj.casefold() == subject.casefold()) and (not named_class or class_name.casefold() == named_class.casefold()) and (allowed_pairs is None or any(c == class_name and s in {stream, "All"} and sub == subj for c, s, sub in allowed_pairs)):
                        comparisons.append((after["average"] - before["average"], subj, class_name, stream, before, after))
                comparisons.sort(key=lambda x: x[0])
                if "improv" in normalized or "increas" in normalized:
                    comparisons.reverse()
                figures = [{"label": f"{subj} · {class_name} ({stream})",
                            "value": f"{before['average']}% → {after['average']}% ({change:+.1f} points), {after['learners']} learners"}
                           for change, subj, class_name, stream, before, after in comparisons[:8]]
                answer = {"text": "Here are the matching subject changes for the selected term compared with the previous recorded term." if figures else "No subject has comparable results in this term and the previous recorded term for your authorised scope.", "figures": figures, "period": f"{old_period[1]} {old_period[0]} → {new_period[1]} {new_period[0]}"}
            else:
                answer = {"text": "The selected term and a previous recorded result period are needed to compare subject trends.", "figures": []}
        elif any(word in normalized for word in ("lowest", "weakest", "support", "struggling", "performance", "performing", "highest", "best")):
            rows = conn.execute(
                """WITH ranked AS (
                     SELECT student_id, class_name, stream, subject, marks,
                            ROW_NUMBER() OVER (PARTITION BY student_id, subject
                              ORDER BY CASE WHEN exam_type IN ('End of Term','End of Term (E.O.T)','E.O.T') THEN 1 ELSE 0 END DESC, id DESC) rn
                     FROM results WHERE academic_year = ? AND term = ?""" + scope_clause + """
                   ) SELECT class_name, stream, subject, ROUND(AVG(marks),1) average, COUNT(*) learners
                     FROM ranked WHERE rn = 1 GROUP BY class_name, stream, subject""", (academic_year, term, *scope_params)
            ).fetchall()
            rows = [r for r in rows if r["learners"] >= 3 and (not subject or r["subject"].casefold() == subject.casefold())
                    and (not named_class or r["class_name"].casefold() == named_class.casefold())
                    and (allowed_pairs is None or any(c == r["class_name"] and s in {r["stream"], "All"} and sub == r["subject"] for c, s, sub in allowed_pairs))]
            descending = any(word in normalized for word in ("highest", "best"))
            rows = sorted(rows, key=lambda r: r["average"], reverse=descending)
            figures = [{"label": f"{r['class_name']} ({r['stream']}) · {r['subject']}",
                        "value": f"{r['average']}% average across {r['learners']} learner-subject results"} for r in rows[:8]]
            answer = {"text": ("Highest matching class and subject averages" if descending else "Lowest matching class and subject averages") + f" for {term} {academic_year}.", "figures": figures}
        else:
            answer = {"text": "I can answer questions about lowest or highest class and subject performance, improving or declining subject trends, and topics learners struggle with. Choose the term and year first.", "figures": []}
    conn.close()
    return render_template("school_data_assistant.html", question=question, answer=answer,
                           term=term, academic_year=academic_year)


@academic_features.route("/classroom-insights")
@require_roles(ACADEMIC_ROLES)
def classroom_insights():
    term = request.args.get("term", "Term 1").strip()
    if term not in TERMS:
        term = "Term 1"
    try:
        academic_year = int(request.args.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        academic_year = date.today().year
    if not 2000 <= academic_year <= 2100:
        academic_year = date.today().year
    selected_class = request.args.get("class", "").strip()

    conn = get_db()
    lesson_rows = conn.execute(
        """SELECT class_name, stream, subject, COUNT(*) AS lesson_count,
                  SUM(CASE WHEN status = 'Taught' THEN 1 ELSE 0 END) AS taught_count,
                  SUM(CASE WHEN status = 'Postponed' THEN 1 ELSE 0 END) AS postponed_count
           FROM lesson_plans
           WHERE term = ? AND substr(lesson_date, 1, 4) = ?
           GROUP BY class_name, stream, subject""",
        (term, str(academic_year)),
    ).fetchall()
    syllabi_rows = conn.execute(
        """SELECT id, class_name, stream, subject, title, planned_units, covered_units,
                  academic_year, term
           FROM syllabi WHERE term = ? AND academic_year = ?
           ORDER BY class_name, stream, subject, title""", (term, academic_year)
    ).fetchall()
    performance_rows = conn.execute(
        """WITH ranked AS (
             SELECT student_id, class_name, stream, subject, marks,
                    ROW_NUMBER() OVER (
                      PARTITION BY student_id, subject
                      ORDER BY CASE WHEN exam_type IN ('End of Term', 'End of Term (E.O.T)', 'E.O.T') THEN 1 ELSE 0 END DESC,
                               id DESC
                    ) AS rn
             FROM results WHERE term = ? AND academic_year = ?
           )
           SELECT class_name, stream, subject, COUNT(*) AS students_with_marks,
                  ROUND(AVG(marks), 1) AS average_marks,
                  SUM(CASE WHEN marks < 50 THEN 1 ELSE 0 END) AS below_50
           FROM ranked WHERE rn = 1 GROUP BY class_name, stream, subject""",
        (term, academic_year),
    ).fetchall()
    assignment_rows = conn.execute(
        """SELECT a.id, a.class_name, COALESCE(a.stream, 'All') AS stream,
                  a.subject, a.title, a.created_by,
                  COUNT(DISTINCT sub.student_id) AS submitted
           FROM assignments a
           LEFT JOIN assignment_submissions sub ON sub.assignment_id = a.id
           WHERE a.term = ? AND a.academic_year = ?
           GROUP BY a.id ORDER BY a.class_name, a.subject, a.title""",
        (term, academic_year),
    ).fetchall()
    population_rows = conn.execute(
        """SELECT class_name, stream, COUNT(*) AS students
           FROM students WHERE status = 'Active' GROUP BY class_name, stream"""
    ).fetchall()
    all_years = conn.execute(
        """SELECT academic_year FROM results WHERE academic_year IS NOT NULL
           UNION SELECT academic_year FROM syllabi WHERE academic_year IS NOT NULL
           UNION SELECT academic_year FROM assignments WHERE academic_year IS NOT NULL
           UNION SELECT CAST(substr(lesson_date, 1, 4) AS INTEGER) FROM lesson_plans
           ORDER BY academic_year DESC"""
    ).fetchall()
    conn.close()

    rows_by_key = {}

    def bucket(class_name, stream, subject):
        key = (class_name, stream or "All", subject or "Unspecified")
        return rows_by_key.setdefault(key, {
            "class_name": key[0], "stream": key[1], "subject": key[2],
            "lesson_count": 0, "taught_count": 0, "postponed_count": 0,
            "syllabi": [], "planned_units": 0, "covered_units": 0,
            "students_with_marks": 0, "average_marks": None, "below_50": 0,
            "assignments": 0, "submitted": 0, "expected_submissions": 0,
        })

    for row in lesson_rows:
        item = bucket(row["class_name"], row["stream"], row["subject"])
        item["lesson_count"] = row["lesson_count"] or 0
        item["taught_count"] = row["taught_count"] or 0
        item["postponed_count"] = row["postponed_count"] or 0
    for row in syllabi_rows:
        item = bucket(row["class_name"], row["stream"], row["subject"])
        item["syllabi"].append(dict(row))
        item["planned_units"] += int(row["planned_units"] or 0)
        item["covered_units"] += int(row["covered_units"] or 0)
    for row in performance_rows:
        item = bucket(row["class_name"], row["stream"], row["subject"])
        item["students_with_marks"] = row["students_with_marks"] or 0
        item["average_marks"] = row["average_marks"]
        item["below_50"] = row["below_50"] or 0
    populations = {(row["class_name"], row["stream"]): row["students"] for row in population_rows}
    for assignment in assignment_rows:
        item = bucket(assignment["class_name"], assignment["stream"], assignment["subject"])
        if assignment["stream"] == "All":
            expected = sum(count for (class_name, _stream), count in populations.items()
                           if class_name == assignment["class_name"])
        else:
            expected = populations.get((assignment["class_name"], assignment["stream"]), 0)
        item["assignments"] += 1
        item["submitted"] += int(assignment["submitted"] or 0)
        item["expected_submissions"] += expected

    teacher_keys = None
    if session.get("role") == "teacher":
        conn = get_db()
        teacher_name = (session.get("full_name") or "").strip()
        teacher_username = (session.get("username") or "").strip()
        assignments = conn.execute(
            """SELECT class_name, COALESCE(stream, 'All') AS stream, subject
               FROM lesson_timetables WHERE term = ? AND academic_year = ?
                 AND (lower(teacher_name) = lower(?) OR lower(teacher_name) = lower(?))""",
            (term, academic_year, teacher_name, teacher_username),
        ).fetchall()
        conn.close()
        teacher_keys = {(r["class_name"], r["stream"], r["subject"]) for r in assignments}

    insights = []
    visible_class_names = set()
    for item in rows_by_key.values():
        if teacher_keys is not None and not any(
            assigned_class == item["class_name"]
            and assigned_subject == item["subject"]
            and (assigned_stream == "All" or item["stream"] == "All" or assigned_stream == item["stream"])
            for assigned_class, assigned_stream, assigned_subject in teacher_keys
        ):
            continue
        visible_class_names.add(item["class_name"])
        if selected_class and item["class_name"] != selected_class:
            continue
        item["lesson_percent"] = round(100 * item["taught_count"] / item["lesson_count"], 1) if item["lesson_count"] else None
        item["syllabus_percent"] = round(100 * item["covered_units"] / item["planned_units"], 1) if item["planned_units"] else None
        item["assignment_percent"] = round(100 * item["submitted"] / item["expected_submissions"], 1) if item["expected_submissions"] else None
        item["pass_percent"] = round(100 * (item["students_with_marks"] - item["below_50"]) / item["students_with_marks"], 1) if item["students_with_marks"] else None
        insights.append(item)
    insights.sort(key=lambda item: (item["class_name"], item["stream"], item["subject"]))

    totals = {
        "lessons": sum(item["lesson_count"] for item in insights),
        "taught": sum(item["taught_count"] for item in insights),
        "planned_units": sum(item["planned_units"] for item in insights),
        "covered_units": sum(item["covered_units"] for item in insights),
        "assignments": sum(item["assignments"] for item in insights),
        "submitted": sum(item["submitted"] for item in insights),
        "expected_submissions": sum(item["expected_submissions"] for item in insights),
    }
    totals["lesson_percent"] = round(100 * totals["taught"] / totals["lessons"], 1) if totals["lessons"] else None
    totals["syllabus_percent"] = round(100 * totals["covered_units"] / totals["planned_units"], 1) if totals["planned_units"] else None
    totals["assignment_percent"] = min(100, round(100 * totals["submitted"] / totals["expected_submissions"], 1)) if totals["expected_submissions"] else None
    mark_count = sum(item["students_with_marks"] for item in insights)
    totals["performance_average"] = round(
        sum(float(item["average_marks"]) * item["students_with_marks"]
            for item in insights if item["average_marks"] is not None) / mark_count, 1
    ) if mark_count else None
    class_marks = {}
    for item in insights:
        if item["average_marks"] is None:
            continue
        group = class_marks.setdefault(item["class_name"], {"weighted": 0.0, "students": 0})
        group["weighted"] += float(item["average_marks"]) * item["students_with_marks"]
        group["students"] += item["students_with_marks"]
    class_comparison = [
        {"class_name": class_name, "average": round(group["weighted"] / group["students"], 1),
         "students": group["students"]}
        for class_name, group in class_marks.items() if group["students"]
    ]
    class_comparison.sort(key=lambda item: item["class_name"])
    class_names = sorted(visible_class_names)
    return render_template(
        "classroom_insights.html", insights=insights, totals=totals,
        term=term, academic_year=academic_year,
        academic_years=sorted({academic_year, *(r["academic_year"] for r in all_years)}, reverse=True),
        class_names=class_names, selected_class=selected_class,
        class_comparison=class_comparison,
        teacher_view=session.get("role") == "teacher",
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
        try:
            academic_year = int(request.form.get("academic_year", date.today().year))
        except (TypeError, ValueError):
            academic_year = 0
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
            not class_name or not subject or term not in TERMS or not 2000 <= academic_year <= 2100 or not title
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
                 submission_type, due_at, max_score, created_by, academic_year)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                class_name, stream, subject, term, title, instructions,
                submission_type, due_at, max_score, session.get("username", ""), academic_year,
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
        current_year=date.today().year,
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
