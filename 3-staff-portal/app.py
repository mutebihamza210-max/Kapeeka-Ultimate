from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory, abort
)
from werkzeug.security import generate_password_hash, check_password_hash
import os
import hashlib
import hmac
from datetime import date
from db_pg import get_db

app = Flask(__name__)
master_secret = os.environ.get("SECRET_KEY")
if master_secret:
    app.secret_key = hmac.new(
        master_secret.encode("utf-8"), b"kapeeka-staff-portal",
        hashlib.sha256,
    ).digest()
else:
    app.secret_key = os.urandom(32)
    app.logger.warning("SECRET_KEY is unset; Staff Portal sessions reset on restart.")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
PHOTO_DIR = os.path.join(ROOT_DIR, "shared_photos")

SCHOOL_NAME = "Kapeeka High School"
SCHOOL_MOTTO = "We Embrace Victory"

# Security hardening
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=1800,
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
        academic_app_url=os.environ.get("ACADEMIC_APP_URL", "http://127.0.0.1:5001"),
    )


def log_audit(conn, action, entity, entity_id, details=""):
    conn.execute(
        "INSERT INTO audit_log (action, entity, entity_id, details) VALUES (?, ?, ?, ?)",
        (action, entity, entity_id, details),
    )


def ensure_teacher_account():
    conn = get_db()
    row = conn.execute("SELECT id FROM users WHERE username = ?", ("teacher",)).fetchone()
    if not row:
        conn.execute(
            "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, ?)",
            ("teacher", generate_password_hash("teacher123"), "Class Teacher", "teacher"),
        )
        conn.commit()
    conn.close()


# ---------------- Auth ----------------

@app.before_request
def require_login():
    allowed = {"login", "static", "serve_photo"}
    if request.endpoint in allowed or request.endpoint is None:
        return
    if not session.get("user_id"):
        return redirect(url_for("login"))
    if session.get("role") not in {"admin", "head_teacher", "academic", "teacher", "staff"}:
        abort(403)
    if request.endpoint in {"delete_result", "delete_timetable"} and session.get("role") not in {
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

@app.route("/", methods=["GET"])
def dashboard():
    conn = get_db()

    selected_class = request.args.get("class", "").strip()
    selected_stream = request.args.get("stream", "").strip()
    selected_term = request.args.get("term", "Term 1").strip() or "Term 1"

    # Build class/stream lists from registered students
    class_rows = conn.execute("""
        SELECT DISTINCT class_name, stream FROM students
        WHERE status = 'Active'
        ORDER BY class_name, stream
    """).fetchall()

    classes = sorted({r["class_name"] for r in class_rows})
    streams = sorted({
        r["stream"] for r in class_rows
        if not selected_class or r["class_name"] == selected_class
    })

    # Students filtered by class/stream
    sql = "SELECT * FROM students WHERE status = 'Active'"
    params = []
    if selected_class:
        sql += " AND class_name = ?"
        params.append(selected_class)
    if selected_stream:
        sql += " AND stream = ?"
        params.append(selected_stream)
    sql += " ORDER BY class_name, stream, full_name"
    students = conn.execute(sql, params).fetchall()

    # Subjects list from shared DB
    subjects = conn.execute("SELECT * FROM subjects ORDER BY id").fetchall()

    # Recent marks entered (last 30)
    recent_results = conn.execute("""
        SELECT r.*, s.full_name, s.reg_no, s.photo_filename
        FROM results r
        JOIN students s ON s.id = r.student_id
        ORDER BY r.id DESC LIMIT 30
    """).fetchall()

    # Timetable entries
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
            SELECT r.student_id, r.subject, r.marks
            FROM results r
            JOIN students s ON s.id = r.student_id
            WHERE s.class_name=? AND s.stream=? AND r.term=? AND r.exam_type='End of Term'
        """, (selected_class, selected_stream, selected_term)).fetchall()
        for r in rows:
            existing_marks[(r["student_id"], r["subject"])] = r["marks"]

    conn.close()

    return render_template(
        "dashboard.html",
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
        today=date.today().isoformat(),
    )


# ---------------- Save Result ----------------

@app.route("/results/add", methods=["POST"])
def add_result():
    student_id = request.form.get("student_id", "").strip()
    subject = request.form.get("subject", "").strip()
    term = request.form.get("term", "Term 1").strip() or "Term 1"
    exam_type = request.form.get("exam_type", "End of Term").strip() or "End of Term"
    marks_raw = request.form.get("marks", "").strip()

    if not student_id or not subject:
        flash("Student and Subject are required.", "error")
        return redirect(url_for("dashboard"))

    try:
        marks = int(marks_raw)
        if not (0 <= marks <= 100):
            raise ValueError
    except ValueError:
        flash("Marks must be a whole number between 0 and 100.", "error")
        return redirect(url_for("dashboard"))

    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    # Check duplicate subject result for same student/term/exam_type
    dup = conn.execute("""
        SELECT id FROM results
        WHERE student_id = ? AND subject = ? AND term = ? AND exam_type = ?
    """, (student_id, subject, term, exam_type)).fetchone()
    if dup:
        conn.execute(
            "UPDATE results SET marks = ?, entered_by = ? WHERE id = ?",
            (marks, session.get("full_name", "Teacher"), dup["id"]),
        )
        flash(f"Updated existing {subject} ({exam_type}) mark to {marks}% for {student['full_name']}.", "success")
    else:
        conn.execute("""
            INSERT INTO results
            (student_id, subject, class_name, stream, term, exam_type, marks, entered_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            student_id, subject, student["class_name"], student["stream"],
            term, exam_type, marks, session.get("full_name", "Teacher"),
        ))
        flash(f"Saved {subject} ({exam_type}) mark {marks}% for {student['full_name']}.", "success")

    log_audit(conn, "ENTER_RESULT", "student", int(student_id), f"{subject} {term} {marks}%")
    conn.commit()
    conn.close()

    return redirect(url_for(
        "dashboard",
        **{"class": request.form.get("back_class", ""), "stream": request.form.get("back_stream", ""), "term": term}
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
    return redirect(url_for("dashboard"))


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
    exam_type = request.form.get("exam_type", "End of Term").strip() or "End of Term"

    conn = get_db()
    students = conn.execute(
        "SELECT id, class_name, stream FROM students WHERE class_name=? AND stream=? AND status='Active'",
        (class_name, stream),
    ).fetchall()

    saved = 0
    for s in students:
        for key, val in request.form.items():
            # input names look like: mark_<student_id>_<subject>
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

            dup = conn.execute("""
                SELECT id FROM results
                WHERE student_id=? AND subject=? AND term=? AND exam_type=?
            """, (s["id"], subject, term, exam_type)).fetchone()

            if dup:
                conn.execute("UPDATE results SET marks=? WHERE id=?", (marks, dup["id"]))
            else:
                conn.execute("""
                    INSERT INTO results (student_id, subject, class_name, stream, term, exam_type, marks, entered_by)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (s["id"], subject, s["class_name"], s["stream"], term, exam_type, marks,
                      session.get("full_name", "Teacher")))
            saved += 1

    log_audit(conn, "BULK_RESULTS", "results", 0, f"{class_name} {stream} {term} saved={saved}")
    conn.commit()
    conn.close()
    flash(f"Saved {saved} subject mark(s) for {class_name} ({stream}) — {term}.", "success")
    return redirect(url_for("dashboard", **{"class": class_name, "stream": stream, "term": term}))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001, debug=False)