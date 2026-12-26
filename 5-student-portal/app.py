import json
from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory
)
from werkzeug.security import generate_password_hash, check_password_hash
import os
import hashlib
import hmac
from datetime import date
from db_pg import get_db
from portal_features import portal_features

app = Flask(__name__)
master_secret = os.environ.get("SECRET_KEY")
if master_secret:
    app.secret_key = hmac.new(
        master_secret.encode("utf-8"), b"kapeeka-student-portal",
        hashlib.sha256,
    ).digest()
else:
    app.secret_key = os.urandom(32)
    app.logger.warning("SECRET_KEY is unset; Student Portal sessions reset on restart.")
app.register_blueprint(portal_features)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
PHOTO_DIR = os.path.join(ROOT_DIR, "shared_photos")

SCHOOL_NAME = "Kapeeka High School"
SCHOOL_MOTTO = "We Embrace Victory"
SCHOOL_CONTACT = "P.O. Box 123, Kapeeka, Uganda · Tel: +256 700 000 000"

# Security hardening
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
    MAX_CONTENT_LENGTH=12 * 1024 * 1024,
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
        school_contact=SCHOOL_CONTACT,
    )


@app.template_filter("ugx")
def ugx_filter(value):
    return f"UGX {int(value or 0):,}"


def grade_and_points(marks):
    if marks >= 80:
        return "A", 1, "Distinction"
    if marks >= 70:
        return "B", 2, "Very Good"
    if marks >= 60:
        return "C", 3, "Good"
    if marks >= 50:
        return "D", 4, "Fair"
    if marks >= 40:
        return "E", 5, "Pass"
    return "F", 9, "Fail"


def get_class_fee(conn, class_name, stream, term):
    row = conn.execute(
        "SELECT total_fees FROM class_fees WHERE class_name=? AND stream=? AND term=?",
        (class_name, stream, term),
    ).fetchone()
    if row:
        return row["total_fees"]
    row = conn.execute(
        "SELECT total_fees FROM class_fees WHERE class_name=? AND stream='All' AND term=?",
        (class_name, term),
    ).fetchone()
    if row:
        return row["total_fees"]
    return 0


def get_fee_structure(conn, level, residence):
    row = conn.execute(
        "SELECT * FROM fee_structures WHERE level=? AND residence=?",
        (level or "O-Level", residence or "Day"),
    ).fetchone()
    if row:
        return dict(row)
    return {"tuition_fees": 0, "requirements": 0, "medical": 0, "practical": 0, "total_fees": 0}


def get_fee_status(conn, student, term):
    struct = get_fee_structure(conn, student["level"], student["residence"])
    total_fees = struct["total_fees"]
    paid = conn.execute(
        """SELECT COALESCE(SUM(amount),0) AS paid FROM fee_payments
           WHERE student_id=? AND term=? AND COALESCE(fee_category,'School Fees')='School Fees'""",
        (student["id"], term),
    ).fetchone()["paid"]
    balance = total_fees - paid
    cleared = (total_fees > 0 and balance <= 0)

    u_row = conn.execute("SELECT value FROM school_settings WHERE key='uniform_fee'").fetchone()
    uniform_fee = int(u_row["value"]) if u_row else 220000
    uniform_paid = conn.execute(
        """SELECT COALESCE(SUM(amount),0) AS up FROM fee_payments
           WHERE student_id=? AND fee_category='Uniform'""",
        (student["id"],),
    ).fetchone()["up"]

    return {
        "term": term,
        "structure": struct,
        "total_fees": total_fees,
        "paid": paid,
        "balance": balance,
        "cleared": cleared,
        "fee_set": total_fees > 0,
        "uniform_fee": uniform_fee,
        "needs_uniform": bool(student["pays_uniform"]),
        "uniform_paid": uniform_paid,
        "uniform_balance": max(0, uniform_fee - uniform_paid) if student["pays_uniform"] else 0,
        "uniform_cleared": (not student["pays_uniform"]) or (uniform_paid >= uniform_fee),
    }


def current_student():
    sid = session.get("student_id")
    if not sid:
        return None
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (sid,)).fetchone()
    conn.close()
    return student


# ---------------- Auth ----------------

@app.before_request
def require_login():
    allowed = {"login", "static", "serve_photo"}
    if request.endpoint in allowed or request.endpoint is None:
        return
    if not session.get("student_id"):
        return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        # Always show login page first when opened normally
        session.clear()

    if request.method == "POST":
        reg_no = request.form.get("reg_no", "").strip().upper()
        password = request.form.get("password", "")

        conn = get_db()
        student = conn.execute(
            "SELECT * FROM students WHERE UPPER(reg_no) = ?", (reg_no,)
        ).fetchone()
        conn.close()

        if student and student["status"] == "Active" and check_password_hash(student["password_hash"], password):
            session["student_id"] = student["id"]
            session["reg_no"] = student["reg_no"]
            session["full_name"] = student["full_name"]
            flash(f"Welcome, {student['full_name']}!", "success")
            return redirect(url_for("dashboard"))

        flash("Invalid Registration Number or Password.", "error")

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Logged out successfully.", "success")
    return redirect(url_for("login"))


@app.route("/photos/<path:filename>")
def serve_photo(filename):
    return send_from_directory(PHOTO_DIR, filename)


@app.route("/change-password", methods=["GET", "POST"])
def change_password():
    student = current_student()
    if not student:
        return redirect(url_for("login"))

    if request.method == "POST":
        current = request.form.get("current", "")
        new_pw = request.form.get("new", "")
        confirm = request.form.get("confirm", "")

        if len(new_pw) < 6:
            flash("New password must be at least 6 characters.", "error")
            return redirect(url_for("change_password"))
        if new_pw != confirm:
            flash("New passwords do not match.", "error")
            return redirect(url_for("change_password"))
        if not check_password_hash(student["password_hash"], current):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("change_password"))

        conn = get_db()
        conn.execute(
            "UPDATE students SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_pw), student["id"]),
        )
        conn.commit()
        conn.close()
        flash("Password changed successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("change_password.html")


# ---------------- Dashboard ----------------

@app.route("/")
def dashboard():
    student = current_student()
    if not student:
        return redirect(url_for("login"))

    conn = get_db()
    current_term = "Term 1"
    fee = get_fee_status(conn, student, current_term)

    today_str = date.today().isoformat()
    upcoming = conn.execute("""
        SELECT * FROM timetables
        WHERE class_name = ? AND (stream = ? OR stream = 'All' OR stream = '')
          AND exam_date >= ?
        ORDER BY exam_date ASC, start_time ASC
        LIMIT 6
    """, (student["class_name"], student["stream"], today_str)).fetchall()
    lesson_schedule = conn.execute(
        """
        SELECT * FROM lesson_timetables
        WHERE class_name = ? AND (stream = ? OR stream = 'All' OR stream = '')
          AND weekday = ? AND term = ? AND academic_year = ?
        ORDER BY starts_at
        """,
        (
            student["class_name"], student["stream"], date.today().weekday(),
            current_term, date.today().year,
        ),
    ).fetchall()

    # Find latest published report for this student
    latest_report = conn.execute("""
        SELECT ar.* FROM academic_reports ar
        WHERE ar.student_id = ? AND ar.published = 1
        ORDER BY ar.term DESC, ar.updated_at DESC LIMIT 1
    """, (student["id"],)).fetchone()

    latest_fee = None
    if latest_report:
        latest_fee = get_fee_status(conn, student, latest_report["term"])

    conn.close()

    return render_template(
        "dashboard.html",
        student=student,
        fee=fee,
        upcoming=upcoming,
        lesson_schedule=lesson_schedule,
        latest_report=latest_report,
        latest_fee=latest_fee,
        current_term=current_term,
    )


# ---------------- Results (with live Fee Gate + Publish Gate) ----------------

@app.route("/results")
def results():
    student = current_student()
    if not student:
        return redirect(url_for("login"))

    conn = get_db()

    # Build list of terms available from results / academic_reports
    term_rows = conn.execute("""
        SELECT term FROM results WHERE student_id = ?
        UNION
        SELECT term FROM academic_reports WHERE student_id = ?
        ORDER BY term
    """, (student["id"], student["id"])).fetchall()
    terms = [r["term"] for r in term_rows]

    term = request.args.get("term", "").strip()
    if not term and terms:
        term = terms[-1]  # latest term
    if not term:
        term = "Term 1"

    fee = get_fee_status(conn, student, term)

    report = conn.execute(
        "SELECT * FROM academic_reports WHERE student_id = ? AND term = ?",
        (student["id"], term),
    ).fetchone()

    subject_rows = []
    if fee["cleared"] and report and report["published"]:
        rows = conn.execute("""
            SELECT subject, marks, exam_type FROM results
            WHERE student_id = ? AND term = ? AND exam_type = 'End of Term'
            ORDER BY id ASC
        """, (student["id"], term)).fetchall()
        if not rows:
            rows = conn.execute("""
                SELECT subject, marks, exam_type FROM results
                WHERE student_id = ? AND term = ?
                ORDER BY id ASC
            """, (student["id"], term)).fetchall()

        latest_by_subject = {}
        for r in rows:
            latest_by_subject[r["subject"]] = r["marks"]

        for subj, m in sorted(latest_by_subject.items()):
            g, pts, rem = grade_and_points(m)
            subject_rows.append({
                "subject": subj, "marks": m, "grade": g, "points": pts, "remark": rem
            })

    conn.close()

    gate = "ok"
    if not fee["fee_set"]:
        gate = "no_fee_structure"
    elif not fee["cleared"]:
        gate = "blocked_fees"
    elif not report or not report["published"]:
        gate = "pending_publish"

    return render_template(
        "results.html",
        student=student,
        terms=terms,
        selected_term=term,
        fee=fee,
        report=report,
        subject_rows=subject_rows,
        gate=gate,
        printed_on=date.today().isoformat(),
    )


# ---------------- Fees Balance & History ----------------

@app.route("/fees")
def fees():
    student = current_student()
    if not student:
        return redirect(url_for("login"))

    conn = get_db()

    terms_summary = []
    for t in ["Term 1", "Term 2", "Term 3"]:
        st = get_fee_status(conn, student, t)
        terms_summary.append(st)

    payments = conn.execute("""
        SELECT * FROM fee_payments
        WHERE student_id = ?
        ORDER BY date DESC, id DESC
    """, (student["id"],)).fetchall()

    conn.close()
    return render_template(
        "fees.html",
        student=student,
        terms_summary=terms_summary,
        payments=payments,
    )


# ---------------- Timetable ----------------

@app.route("/timetable")
def timetable():
    student = current_student()
    if not student:
        return redirect(url_for("login"))

    conn = get_db()
    rows = conn.execute("""
        SELECT * FROM timetables
        WHERE class_name = ? AND (stream = ? OR stream = 'All' OR stream = '')
        ORDER BY exam_date ASC, start_time ASC
    """, (student["class_name"], student["stream"])).fetchall()
    lesson_rows = conn.execute(
        """
        SELECT * FROM lesson_timetables
        WHERE class_name = ? AND (stream = ? OR stream = 'All' OR stream = '')
          AND term = ? AND academic_year = ?
        ORDER BY weekday, starts_at
        """,
        (
            student["class_name"], student["stream"], "Term 1", date.today().year,
        ),
    ).fetchall()
    conn.close()

    today_str = date.today().isoformat()
    upcoming = [r for r in rows if r["exam_date"] >= today_str]
    past = [r for r in rows if r["exam_date"] < today_str]

    return render_template(
        "timetable.html",
        student=student,
        upcoming=upcoming,
        past=past,
        lesson_rows=lesson_rows,
        today=today_str,
    )

@app.before_request
def require_login():
    allowed = {"login", "static", "serve_photo", "privacy", "assetlinks"}
    if request.endpoint in allowed or request.endpoint is None:
        return
    if not session.get("student_id"):
        return redirect(url_for("login"))


@app.before_request
def _allow_public_pwa_routes():
    # helper marker; actual allowlist is in require_login below
    pass

@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


@app.route("/.well-known/assetlinks.json")
def assetlinks():
    data = [{
        "relation": ["delegate_permission/common.handle_all_urls"],
        "target": {
            "namespace": "android_app",
            "package_name": "com.kapeekahighschool.portal",
            "sha256_cert_fingerprints": [
                "REPLACE_WITH_YOUR_PWABUILDER_SHA256_FINGERPRINT"
            ],
        },
    }]
    return app.response_class(
        response=json.dumps(data),
        status=200,
        mimetype="application/json",
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001, debug=False)