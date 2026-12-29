import os
import uuid
from datetime import date, datetime
from pathlib import Path

from flask import Blueprint, abort, flash, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.utils import secure_filename

from db_sqlite import get_db


portal_features = Blueprint("portal_features", __name__)
ROOT_DIR = Path(__file__).resolve().parent.parent
PRIVATE_UPLOAD_DIR = Path(
    os.environ.get("PRIVATE_UPLOAD_DIR", ROOT_DIR / "private_uploads")
)
SUBMISSION_EXTENSIONS = {".pdf", ".doc", ".docx", ".jpg", ".jpeg", ".png"}
MAX_SUBMISSION_BYTES = 10 * 1024 * 1024
PORTFOLIO_CATEGORIES = (
    "Project", "Certificate", "Award", "Sports achievement",
    "Creative work", "Leadership activity", "Academic milestone",
)
PORTFOLIO_EXTENSIONS = {".pdf", ".doc", ".docx", ".jpg", ".jpeg", ".png", ".webp"}


def _parse_dt(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip().replace("T", " ").rstrip("Z")
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def current_student(conn):
    student = conn.execute(
        "SELECT * FROM students WHERE id = ? AND status = 'Active'",
        (session.get("student_id"),),
    ).fetchone()
    if not student:
        abort(403)
    return student


@portal_features.route("/portfolio")
def student_portfolio():
    conn = get_db()
    student = current_student(conn)
    items = conn.execute(
        """SELECT * FROM student_portfolio_items WHERE student_id = ?
           ORDER BY CASE status WHEN 'Pending' THEN 0 WHEN 'Published' THEN 1 ELSE 2 END,
                    COALESCE(event_date, '') DESC, id DESC""",
        (student["id"],),
    ).fetchall()
    conn.close()
    return render_template(
        "portfolio.html", student=student, items=items,
        categories=PORTFOLIO_CATEGORIES, current_year=date.today().year,
    )


@portal_features.route("/portfolio/add", methods=["POST"])
def add_portfolio_item():
    conn = get_db()
    student = current_student(conn)
    category = request.form.get("category", "").strip()
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    event_date = request.form.get("event_date", "").strip()
    try:
        academic_year = int(request.form.get("academic_year", date.today().year))
        if event_date:
            date.fromisoformat(event_date)
    except (TypeError, ValueError):
        conn.close()
        flash("Enter a valid date and academic year.", "error")
        return redirect(url_for("portal_features.student_portfolio"))
    if category not in PORTFOLIO_CATEGORIES or not title or not 2000 <= academic_year <= 2100:
        conn.close()
        flash("Choose a category, enter a title, and use a valid academic year.", "error")
        return redirect(url_for("portal_features.student_portfolio"))

    uploaded = request.files.get("document")
    original_name = ""
    stored_name = ""
    saved_path = None
    if uploaded and uploaded.filename:
        original_name = secure_filename(uploaded.filename)
        extension = Path(original_name).suffix.lower()
        content = uploaded.read(MAX_SUBMISSION_BYTES + 1)
        uploaded.stream.seek(0)
        if not original_name or extension not in PORTFOLIO_EXTENSIONS or not content or len(content) > MAX_SUBMISSION_BYTES:
            conn.close()
            flash("Use a non-empty PDF, Word document, or image under 10 MB.", "error")
            return redirect(url_for("portal_features.student_portfolio"))
        directory = PRIVATE_UPLOAD_DIR / "student_portfolio"
        directory.mkdir(parents=True, exist_ok=True)
        stored_name = f"{uuid.uuid4().hex}{extension}"
        saved_path = directory / stored_name
        uploaded.save(saved_path)

    try:
        conn.execute(
            """INSERT INTO student_portfolio_items
               (student_id, category, title, description, event_date, academic_year,
                file_original_name, file_stored_name, status, created_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?)""",
            (student["id"], category, title, description, event_date, academic_year,
             original_name, stored_name, student["reg_no"]),
        )
        conn.commit()
    except Exception:
        conn.close()
        if saved_path and saved_path.exists():
            saved_path.unlink()
        raise
    conn.close()
    flash("Portfolio item submitted for school review.", "success")
    return redirect(url_for("portal_features.student_portfolio"))


@portal_features.route("/portfolio/<int:item_id>/file")
def download_portfolio_file(item_id):
    conn = get_db()
    student = current_student(conn)
    item = conn.execute(
        "SELECT file_stored_name, file_original_name FROM student_portfolio_items WHERE id = ? AND student_id = ?",
        (item_id, student["id"]),
    ).fetchone()
    conn.close()
    if not item or not item["file_stored_name"]:
        abort(404)
    return send_from_directory(
        PRIVATE_UPLOAD_DIR / "student_portfolio", item["file_stored_name"],
        as_attachment=True, download_name=item["file_original_name"],
    )


def matching_class(class_name, stream, student):
    return (
        class_name == student["class_name"]
        and stream in {"", "All", student["stream"]}
    )


def get_assignment(conn, assignment_id, student):
    assignment = conn.execute(
        """
        SELECT * FROM assignments
        WHERE id = ? AND published = TRUE
          AND class_name = ? AND (stream = ? OR stream = 'All' OR stream = '')
        """,
        (assignment_id, student["class_name"], student["stream"]),
    ).fetchone()
    if not assignment:
        abort(404)
    return assignment


@portal_features.route("/announcements")
def announcements():
    conn = get_db()
    student = current_student(conn)
    rows = conn.execute(
        """
        SELECT title, body, created_by, created_at, expires_at
        FROM announcements
        WHERE published = TRUE AND audience IN ('all','students')
          AND (expires_at IS NULL OR expires_at >= CURRENT_DATE)
        ORDER BY created_at DESC
        LIMIT 100
        """
    ).fetchall()
    conn.close()
    return render_template("announcements.html", student=student, announcements=rows)


@portal_features.route("/syllabi")
def syllabi():
    conn = get_db()
    student = current_student(conn)
    rows = conn.execute(
        """
        SELECT class_name, stream, subject, term, title, content, updated_at
        FROM syllabi
        WHERE published = TRUE AND class_name = ?
          AND (stream = ? OR stream = 'All' OR stream = '')
        ORDER BY term, subject, title
        """,
        (student["class_name"], student["stream"]),
    ).fetchall()
    conn.close()
    return render_template("syllabi.html", student=student, syllabi=rows)


@portal_features.route("/assignments")
def assignments():
    conn = get_db()
    student = current_student(conn)
    rows = conn.execute(
        """
        SELECT a.*, s.id AS submission_id, s.submitted_at, s.score, s.feedback
        FROM assignments a
        LEFT JOIN assignment_submissions s
          ON s.assignment_id = a.id AND s.student_id = ?
        WHERE a.published = TRUE AND a.class_name = ?
          AND (a.stream = ? OR a.stream = 'All' OR a.stream = '')
        ORDER BY a.due_at NULLS LAST, a.created_at DESC
        """,
        (student["id"], student["class_name"], student["stream"]),
    ).fetchall()
    conn.close()
    return render_template("student_assignments.html", student=student, assignments=rows)


@portal_features.route("/assignments/<int:assignment_id>/submit", methods=["GET", "POST"])
def submit_assignment(assignment_id):
    conn = get_db()
    student = current_student(conn)
    assignment = get_assignment(conn, assignment_id, student)
    existing = conn.execute(
        "SELECT * FROM assignment_submissions WHERE assignment_id = ? AND student_id = ?",
        (assignment_id, student["id"]),
    ).fetchone()

    due_at = _parse_dt(assignment["due_at"])
    if due_at and datetime.now() > due_at:
        conn.close()
        flash("The assignment deadline has passed.", "error")
        return redirect(url_for("portal_features.assignments"))
    if request.method == "GET":
        conn.close()
        return render_template(
            "assignment_submit.html",
            student=student,
            assignment=assignment,
            existing=existing,
        )

    answer_text = request.form.get("answer_text", "").strip()
    uploaded = request.files.get("document")
    stored_name = ""
    original_name = ""
    saved_path = None
    if uploaded and uploaded.filename:
        original_name = secure_filename(uploaded.filename)
        extension = Path(original_name).suffix.lower()
        if not original_name or extension not in SUBMISSION_EXTENSIONS:
            conn.close()
            flash("Use a PDF, Word document, JPG, or PNG file.", "error")
            return redirect(url_for(
                "portal_features.submit_assignment", assignment_id=assignment_id
            ))
        content = uploaded.read(MAX_SUBMISSION_BYTES + 1)
        uploaded.stream.seek(0)
        if not content or len(content) > MAX_SUBMISSION_BYTES:
            conn.close()
            flash("The submitted file must be non-empty and no larger than 10 MB.", "error")
            return redirect(url_for(
                "portal_features.submit_assignment", assignment_id=assignment_id
            ))
        directory = PRIVATE_UPLOAD_DIR / "student_work"
        directory.mkdir(parents=True, exist_ok=True)
        stored_name = f"{uuid.uuid4().hex}{extension}"
        saved_path = directory / stored_name
        uploaded.save(saved_path)

    if assignment["submission_type"] == "text" and not answer_text:
        conn.close()
        if saved_path and saved_path.exists():
            saved_path.unlink()
        flash("Enter your written answer before submitting.", "error")
        return redirect(url_for(
            "portal_features.submit_assignment", assignment_id=assignment_id
        ))
    if assignment["submission_type"] == "file" and not stored_name and not (
        existing and existing["stored_name"]
    ):
        conn.close()
        flash("Upload a document before submitting.", "error")
        return redirect(url_for(
            "portal_features.submit_assignment", assignment_id=assignment_id
        ))
    if (
        assignment["submission_type"] == "text_or_file"
        and not answer_text and not stored_name
        and not (existing and existing["stored_name"])
    ):
        conn.close()
        flash("Enter an answer or upload a document.", "error")
        return redirect(url_for(
            "portal_features.submit_assignment", assignment_id=assignment_id
        ))

    try:
        if existing:
            if stored_name:
                conn.execute(
                    """
                    UPDATE assignment_submissions
                    SET answer_text = ?, stored_name = ?, original_name = ?,
                        submitted_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (answer_text, stored_name, original_name, existing["id"]),
                )
            else:
                conn.execute(
                    """
                    UPDATE assignment_submissions
                    SET answer_text = ?, submitted_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (answer_text, existing["id"]),
                )
        else:
            conn.execute(
                """
                INSERT INTO assignment_submissions
                    (assignment_id, student_id, answer_text, stored_name, original_name)
                VALUES (?, ?, ?, ?, ?)
                """,
                (assignment_id, student["id"], answer_text, stored_name, original_name),
            )
        conn.commit()
    except Exception:
        conn.close()
        if saved_path and saved_path.exists():
            saved_path.unlink()
        raise
    conn.close()
    flash("Assignment submitted.", "success")
    return redirect(url_for("portal_features.assignments"))


@portal_features.route("/course-registration", methods=["GET", "POST"])
def course_registration():
    conn = get_db()
    student = current_student(conn)
    term = request.values.get("term", "Term 1").strip()
    year_raw = request.values.get("academic_year", str(datetime.now().year)).strip()
    try:
        academic_year = int(year_raw)
    except ValueError:
        conn.close()
        flash("Choose a valid academic year.", "error")
        return redirect(url_for("portal_features.course_registration"))
    if term not in {"Term 1", "Term 2", "Term 3"} or not 2000 <= academic_year <= 2100:
        conn.close()
        flash("Choose a valid term and academic year.", "error")
        return redirect(url_for("portal_features.course_registration"))

    if request.method == "POST":
        subjects = conn.execute("SELECT name FROM subjects").fetchall()
        catalog = {subject["name"] for subject in subjects}
        selected = set(request.form.getlist("subject_names"))
        if not selected or not selected.issubset(catalog):
            conn.close()
            flash("Select at least one subject from the school catalog.", "error")
            return redirect(url_for(
                "portal_features.course_registration",
                term=term,
                academic_year=academic_year,
            ))
        for subject_name in selected:
            conn.execute(
                """
                INSERT INTO subject_enrollments
                    (student_id, subject_name, term, academic_year)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(student_id, subject_name, term, academic_year)
                DO UPDATE SET status = CASE
                    WHEN subject_enrollments.status = 'Rejected' THEN 'Pending'
                    ELSE subject_enrollments.status
                END
                """,
                (student["id"], subject_name, term, academic_year),
            )
        conn.commit()
        flash("Course selections saved for staff approval.", "success")

    subjects = conn.execute("SELECT name, code FROM subjects ORDER BY name").fetchall()
    enrolled = conn.execute(
        """
        SELECT subject_name, status FROM subject_enrollments
        WHERE student_id = ? AND term = ? AND academic_year = ?
        """,
        (student["id"], term, academic_year),
    ).fetchall()
    conn.close()
    return render_template(
        "course_registration.html",
        student=student,
        subjects=subjects,
        enrolled={row["subject_name"]: row["status"] for row in enrolled},
        term=term,
        academic_year=academic_year,
    )


@portal_features.route("/quizzes")
def quizzes():
    conn = get_db()
    student = current_student(conn)
    rows = conn.execute(
        """
        SELECT q.*, a.score, a.max_score, a.submitted_at
        FROM quizzes q
        LEFT JOIN quiz_attempts a ON a.quiz_id = q.id AND a.student_id = ?
        WHERE q.published = TRUE AND q.class_name = ?
          AND (q.stream = ? OR q.stream = 'All' OR q.stream = '')
        ORDER BY q.opens_at NULLS FIRST, q.created_at DESC
        """,
        (student["id"], student["class_name"], student["stream"]),
    ).fetchall()
    conn.close()
    return render_template("student_quizzes.html", student=student, quizzes=rows)


@portal_features.route("/quizzes/<int:quiz_id>", methods=["GET", "POST"])
def take_quiz(quiz_id):
    conn = get_db()
    student = current_student(conn)
    quiz = conn.execute(
        """
        SELECT * FROM quizzes
        WHERE id = ? AND published = TRUE AND class_name = ?
          AND (stream = ? OR stream = 'All' OR stream = '')
        """,
        (quiz_id, student["class_name"], student["stream"]),
    ).fetchone()
    if not quiz:
        conn.close()
        abort(404)
    now = datetime.now()
    opens_at = _parse_dt(quiz["opens_at"])
    if opens_at and now < opens_at:
        conn.close()
        flash("This quiz is not open yet.", "error")
        return redirect(url_for("portal_features.quizzes"))
    closes_at = _parse_dt(quiz["closes_at"])
    if closes_at and now > closes_at:
        conn.close()
        flash("The quiz closing time has passed.", "error")
        return redirect(url_for("portal_features.quizzes"))

    existing = conn.execute(
        "SELECT id FROM quiz_attempts WHERE quiz_id = ? AND student_id = ?",
        (quiz_id, student["id"]),
    ).fetchone()
    if existing:
        conn.close()
        flash("You have already submitted this quiz. Only one attempt is allowed.", "error")
        return redirect(url_for("portal_features.quizzes"))

    questions = conn.execute(
        """
        SELECT id, question_text, option_a, option_b, option_c, option_d, points
        FROM quiz_questions WHERE quiz_id = ? ORDER BY display_order, id
        """,
        (quiz_id,),
    ).fetchall()
    if not questions:
        conn.close()
        abort(404)
    if request.method == "GET":
        conn.close()
        return render_template(
            "take_quiz.html",
            student=student,
            quiz=quiz,
            questions=questions,
        )

    answers = []
    score = 0
    max_score = sum(question["points"] for question in questions)
    correct_answers = conn.execute(
        "SELECT id, correct_option, points FROM quiz_questions WHERE quiz_id = ?",
        (quiz_id,),
    ).fetchall()
    correct_by_id = {question["id"]: question for question in correct_answers}
    for question in questions:
        selected = request.form.get(f"question_{question['id']}", "").strip().upper()
        if not selected:
            continue
        if selected not in {"A", "B", "C", "D"}:
            conn.close()
            flash("Each selected answer must be one of the listed choices.", "error")
            return redirect(url_for("portal_features.take_quiz", quiz_id=quiz_id))
        correct_question = correct_by_id[question["id"]]
        is_correct = selected == correct_question["correct_option"]
        if is_correct:
            score += correct_question["points"]
        answers.append((question["id"], selected, is_correct))

    cursor = conn.execute(
        """
        INSERT INTO quiz_attempts (quiz_id, student_id, score, max_score)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(quiz_id, student_id) DO NOTHING
        RETURNING id
        """,
        (quiz_id, student["id"], score, max_score),
    )
    attempt_id = cursor.lastrowid
    if not attempt_id:
        conn.close()
        flash("Your quiz attempt has already been recorded.", "error")
        return redirect(url_for("portal_features.quizzes"))
    for question_id, selected, is_correct in answers:
        conn.execute(
            """
            INSERT INTO quiz_answers (attempt_id, question_id, selected, is_correct)
            VALUES (?, ?, ?, ?)
            """,
            (attempt_id, question_id, selected, is_correct),
        )
    conn.commit()
    conn.close()
    flash(f"Quiz submitted. Your score is {score} out of {max_score}.", "success")
    return redirect(url_for("portal_features.quizzes"))


@portal_features.route("/scholarships")
def scholarships():
    conn = get_db()
    student = current_student(conn)
    rows = conn.execute(
        """
        SELECT name, sponsor, award_amount, currency, academic_year, term, status
        FROM scholarship_awards
        WHERE student_id = ? AND status IN ('Approved','Active','Completed')
        ORDER BY academic_year DESC, term
        """,
        (student["id"],),
    ).fetchall()
    conn.close()
    return render_template("student_scholarships.html", student=student, awards=rows)


@portal_features.route("/attendance")
def attendance():
    conn = get_db()
    student = current_student(conn)
    records = conn.execute(
        """
        SELECT attendance_date, status, notes
        FROM attendance_records WHERE student_id = ?
        ORDER BY attendance_date DESC LIMIT 60
        """,
        (student["id"],),
    ).fetchall()
    alerts = conn.execute(
        """
        SELECT id, attendance_date, status, alert_text
        FROM absence_alerts WHERE student_id = ? AND status <> 'Resolved'
        ORDER BY attendance_date DESC LIMIT 30
        """,
        (student["id"],),
    ).fetchall()
    conn.close()
    return render_template(
        "student_attendance.html",
        student=student,
        records=records,
        alerts=alerts,
    )
