from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory, jsonify, abort
)
from werkzeug.security import generate_password_hash, check_password_hash
import os
import hashlib
import hmac
from datetime import date
from db_pg import get_db
from academic_features import academic_features

app = Flask(__name__)
master_secret = os.environ.get("SECRET_KEY")
if master_secret:
    app.secret_key = hmac.new(
        master_secret.encode("utf-8"), b"kapeeka-academic-system",
        hashlib.sha256,
    ).digest()
else:
    app.secret_key = os.urandom(32)
    app.logger.warning("SECRET_KEY is unset; Academic System sessions reset on restart.")
app.config.update(
    MAX_CONTENT_LENGTH=12 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
)
app.register_blueprint(academic_features)


@app.after_request
def add_security_headers(response):
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
PHOTO_DIR = os.path.join(ROOT_DIR, "shared_photos")

SCHOOL_NAME = "Kapeeka High School"
SCHOOL_MOTTO = "We Embrace Victory"
SCHOOL_CONTACT = "P.O. Box 123, Kapeeka, Uganda · Tel: +256 700 000 000"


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


def log_audit(conn, action, entity, entity_id, details=""):
    conn.execute(
        "INSERT INTO audit_log (action, entity, entity_id, details) VALUES (?, ?, ?, ?)",
        (action, entity, entity_id, details),
    )


def ensure_academic_account():
    conn = get_db()
    row = conn.execute("SELECT id FROM users WHERE username = ?", ("academic",)).fetchone()
    if not row:
        conn.execute(
            "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, ?)",
            ("academic", generate_password_hash("academic123"), "Director of Studies / Academic", "academic"),
        )
        conn.commit()
    conn.close()


def grade_and_points(marks):
    """Return (grade_letter, grade_points, remark)."""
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


def get_fee_status(conn, student, term):
    total_fees = get_class_fee(conn, student["class_name"], student["stream"], term)
    paid = conn.execute(
        "SELECT COALESCE(SUM(amount),0) AS paid FROM fee_payments WHERE student_id=? AND term=?",
        (student["id"], term),
    ).fetchone()["paid"]
    balance = total_fees - paid
    cleared = (total_fees > 0 and balance <= 0)
    return {
        "total_fees": total_fees,
        "paid": paid,
        "balance": balance,
        "cleared": cleared,
    }


# ---------------- Auth ----------------

@app.before_request
def require_login():
    allowed = {
        "login", "static", "serve_photo", "api_report",
        "academic_features.apply_admission", "academic_features.admission_status",
    }
    if request.endpoint in allowed or request.endpoint is None:
        return
    if not session.get("user_id"):
        return redirect(url_for("login"))
    if session.get("role") not in {"admin", "head_teacher", "academic", "teacher"}:
        abort(403)
    manager_endpoints = {
        "compute_rankings", "update_report", "promote_class",
        "academic_features.add_subject", "academic_features.add_syllabus",
        "academic_features.add_lesson_timetable",
        "academic_features.delete_lesson_timetable",
        "academic_features.announcements", "academic_features.scholarships",
        "academic_features.analytics", "academic_features.grade_assignment_submission",
    }
    if request.endpoint in manager_endpoints and session.get("role") not in {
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
            flash(f"Welcome to the Academic Management System, {user['full_name']}.", "success")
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


# ---------------- Dashboard & Ranking ----------------

@app.route("/")
def dashboard():
    conn = get_db()
    selected_class = request.args.get("class", "").strip()
    selected_stream = request.args.get("stream", "").strip()
    selected_term = request.args.get("term", "Term 1").strip() or "Term 1"

    class_rows = conn.execute("""
        SELECT DISTINCT class_name, stream FROM students
        WHERE status = 'Active'
        ORDER BY class_name, stream
    """).fetchall()

    student_stats = conn.execute("""
        SELECT COUNT(*) AS total,
               COUNT(*) FILTER (WHERE status = 'Active') AS active,
               COUNT(*) FILTER (WHERE gender = 'Male' AND status = 'Active') AS male,
               COUNT(*) FILTER (WHERE gender = 'Female' AND status = 'Active') AS female
        FROM students
    """).fetchone()

    classes = sorted({r["class_name"] for r in class_rows})
    streams = sorted({
        r["stream"] for r in class_rows
        if not selected_class or r["class_name"] == selected_class
    })

    reports = []
    if selected_class and selected_stream:
        reports = conn.execute("""
            SELECT ar.*, s.full_name, s.reg_no, s.class_name, s.stream, s.photo_filename
            FROM academic_reports ar
            JOIN students s ON s.id = ar.student_id
            WHERE s.class_name = ? AND s.stream = ? AND ar.term = ?
            ORDER BY ar.position ASC, ar.total_marks DESC, s.full_name ASC
        """, (selected_class, selected_stream, selected_term)).fetchall()

        # Attach live fee clearance status
        enriched = []
        for r in reports:
            student_row = conn.execute("SELECT * FROM students WHERE id = ?", (r["student_id"],)).fetchone()
            fee = get_fee_status(conn, student_row, selected_term)
            d = dict(r)
            d["fee"] = fee
            enriched.append(d)
        reports = enriched

    conn.close()
    return render_template(
        "dashboard.html",
        classes=classes,
        streams=streams,
        selected_class=selected_class,
        selected_stream=selected_stream,
        selected_term=selected_term,
        reports=reports,
        student_stats=student_stats,
    )


@app.route("/compute", methods=["POST"])
def compute_rankings():
    class_name = request.form.get("class_name", "").strip()
    stream = request.form.get("stream", "").strip()
    term = request.form.get("term", "Term 1").strip() or "Term 1"

    if not class_name or not stream:
        flash("Please select both Class and Stream first.", "error")
        return redirect(url_for("dashboard"))

    conn = get_db()
    students = conn.execute("""
        SELECT * FROM students
        WHERE class_name = ? AND stream = ? AND status = 'Active'
        ORDER BY full_name
    """, (class_name, stream)).fetchall()

    if not students:
        conn.close()
        flash("No active students found in that Class & Stream.", "error")
        return redirect(url_for("dashboard", **{"class": class_name, "stream": stream, "term": term}))

    computed = []
    for s in students:
        rows = conn.execute("""
            SELECT subject, marks FROM results
            WHERE student_id = ? AND term = ? AND exam_type = 'End of Term'
            ORDER BY id ASC
        """, (s["id"], term)).fetchall()

        # If no 'End of Term' marks, fallback to any exam_type for this term
        if not rows:
            rows = conn.execute("""
                SELECT subject, marks FROM results
                WHERE student_id = ? AND term = ?
                ORDER BY id ASC
            """, (s["id"], term)).fetchall()

        if not rows:
            continue

        # Deduplicate by subject (keep latest)
        latest_by_subject = {}
        for r in rows:
            latest_by_subject[r["subject"]] = r["marks"]

        total_marks = sum(latest_by_subject.values())
        count = len(latest_by_subject)
        avg = round(total_marks / count, 2) if count else 0
        agg = sum(grade_and_points(m)[1] for m in latest_by_subject.values())
        grade, _, _ = grade_and_points(avg)

        computed.append({
            "student_id": s["id"],
            "full_name": s["full_name"],
            "total_marks": total_marks,
            "average_marks": avg,
            "grade": grade,
            "aggregate": agg,
            "subject_count": count,
        })

    # Rank by total_marks descending
    computed.sort(key=lambda x: x["total_marks"], reverse=True)
    out_of = len(computed)

    for idx, item in enumerate(computed, start=1):
        position = idx
        conn.execute("""
            INSERT INTO academic_reports
                (student_id, term, total_marks, average_marks, grade, aggregate, position, out_of, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(student_id, term) DO UPDATE SET
                total_marks = excluded.total_marks,
                average_marks = excluded.average_marks,
                grade = excluded.grade,
                aggregate = excluded.aggregate,
                position = excluded.position,
                out_of = excluded.out_of,
                updated_at = CURRENT_TIMESTAMP
        """, (
            item["student_id"], term, item["total_marks"], item["average_marks"],
            item["grade"], item["aggregate"], position, out_of
        ))

    log_audit(conn, "COMPUTE_RANKINGS", "academic", 0, f"{class_name} {stream} {term}")
    conn.commit()
    conn.close()

    flash(f"Computed and ranked {len(computed)} students for {class_name} ({stream}) — {term}.", "success")
    return redirect(url_for("dashboard", **{"class": class_name, "stream": stream, "term": term}))


@app.route("/report/<int:report_id>/update", methods=["POST"])
def update_report(report_id):
    teacher_comment = request.form.get("teacher_comment", "").strip()
    head_comment = request.form.get("head_comment", "").strip()
    promotion_status = request.form.get("promotion_status", "").strip()
    publish_requested = 1 if request.form.get("published") == "1" else 0

    class_name = request.form.get("back_class", "").strip()
    stream = request.form.get("back_stream", "").strip()
    term = request.form.get("back_term", "Term 1").strip()

    conn = get_db()
    report = conn.execute("SELECT * FROM academic_reports WHERE id = ?", (report_id,)).fetchone()
    if not report:
        conn.close()
        flash("Report not found.", "error")
        return redirect(url_for("dashboard"))

    student = conn.execute("SELECT * FROM students WHERE id = ?", (report["student_id"],)).fetchone()
    fee = get_fee_status(conn, student, report["term"])

    if publish_requested and not fee["cleared"]:
        conn.close()
        flash(
            f"Cannot publish results for {student['full_name']}: fees not cleared (Outstanding {fee['balance']:,} UGX).",
            "error",
        )
        return redirect(url_for("dashboard", **{"class": class_name, "stream": stream, "term": term}))

    conn.execute("""
        UPDATE academic_reports
        SET teacher_comment = ?, head_comment = ?, promotion_status = ?, published = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (teacher_comment, head_comment, promotion_status, publish_requested, report_id))
    log_audit(conn, "UPDATE_REPORT", "academic_report", report_id, f"published={publish_requested}")
    conn.commit()
    conn.close()

    flash(f"Report updated for {student['full_name']}.", "success")
    return redirect(url_for("dashboard", **{"class": class_name, "stream": stream, "term": term}))


# ---------------- Printable Report Card ----------------

@app.route("/report-card/<int:student_id>")
def report_card(student_id):
    term = request.args.get("term", "Term 1").strip() or "Term 1"

    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    report = conn.execute(
        "SELECT * FROM academic_reports WHERE student_id = ? AND term = ?",
        (student_id, term),
    ).fetchone()
    if not report:
        conn.close()
        flash("No computed report found for this student and term. Run Compute first.", "error")
        return redirect(url_for("dashboard", **{"class": student["class_name"], "stream": student["stream"], "term": term}))

    rows = conn.execute("""
        SELECT subject, marks, exam_type
        FROM results
        WHERE student_id = ? AND term = ? AND exam_type = 'End of Term'
        ORDER BY subject ASC
    """, (student_id, term)).fetchall()
    if not rows:
        rows = conn.execute("""
            SELECT subject, marks, exam_type
            FROM results
            WHERE student_id = ? AND term = ?
            ORDER BY subject ASC
        """, (student_id, term)).fetchall()

    subject_marks = {}
    for r in rows:
        subject_marks[r["subject"]] = r["marks"]

    subject_rows = []
    for subj, m in sorted(subject_marks.items()):
        g, pts, rem = grade_and_points(m)
        subject_rows.append({
            "subject": subj, "marks": m, "grade": g, "points": pts, "remark": rem
        })

    fee = get_fee_status(conn, student, term)
    conn.close()

    return render_template(
        "report_card.html",
        student=student,
        report=report,
        subject_rows=subject_rows,
        fee=fee,
        printed_on=date.today().isoformat(),
    )


# ---------------- API for Student Portal (with Fee Gate) ----------------

@app.route("/api/report/<path:reg_no>")
def api_report(reg_no):
    term = request.args.get("term", "Term 1").strip() or "Term 1"
    conn = get_db()
    student = conn.execute(
        "SELECT * FROM students WHERE UPPER(reg_no) = ?", (reg_no.upper(),)
    ).fetchone()
    if not student:
        conn.close()
        return jsonify({"error": "Student not found"}), 404

    fee = get_fee_status(conn, student, term)
    if not fee["cleared"]:
        conn.close()
        return jsonify({
            "reg_no": student["reg_no"],
            "full_name": student["full_name"],
            "term": term,
            "cleared": False,
            "balance": fee["balance"],
            "message": f"Results withheld. Outstanding school fees balance is UGX {fee['balance']:,}.",
        }), 403

    report = conn.execute(
        "SELECT * FROM academic_reports WHERE student_id = ? AND term = ?",
        (student["id"], term),
    ).fetchone()

    if not report or not report["published"]:
        conn.close()
        return jsonify({
            "reg_no": student["reg_no"],
            "full_name": student["full_name"],
            "term": term,
            "cleared": True,
            "published": False,
            "message": "Fees cleared, but results have not been published by the Academic Office yet.",
        }), 200

    rows = conn.execute("""
        SELECT subject, marks, exam_type FROM results
        WHERE student_id = ? AND term = ? AND exam_type = 'End of Term'
        ORDER BY subject ASC
    """, (student["id"], term)).fetchall()
    if not rows:
        rows = conn.execute("""
            SELECT subject, marks, exam_type FROM results
            WHERE student_id = ? AND term = ?
            ORDER BY subject ASC
        """, (student["id"], term)).fetchall()

    subjects_data = []
    for r in rows:
        g, pts, rem = grade_and_points(r["marks"])
        subjects_data.append({
            "subject": r["subject"],
            "marks": r["marks"],
            "grade": g,
            "points": pts,
            "remark": rem,
        })

    conn.close()
    return jsonify({
        "reg_no": student["reg_no"],
        "full_name": student["full_name"],
        "class_name": student["class_name"],
        "stream": student["stream"],
        "term": term,
        "cleared": True,
        "published": True,
        "total_marks": report["total_marks"],
        "average_marks": report["average_marks"],
        "grade": report["grade"],
        "aggregate": report["aggregate"],
        "position": report["position"],
        "out_of": report["out_of"],
        "teacher_comment": report["teacher_comment"],
        "head_comment": report["head_comment"],
        "promotion_status": report["promotion_status"],
        "subjects": subjects_data,
    })

def next_class_and_level(class_name):
    """Return (new_class_name, new_level)."""
    c = (class_name or "").strip().upper().replace(" ", "")
    mapping = {
        "S.1": ("S.2", "O-Level"),
        "S.2": ("S.3", "O-Level"),
        "S.3": ("S.4", "O-Level"),
        "S.4": ("S.5", "A-Level"),   # automatic O-Level -> A-Level
        "S.5": ("S.6", "A-Level"),
    }
    for k, (nxt, lvl) in mapping.items():
        if c.startswith(k):
            return nxt, lvl
    return class_name, "A-Level" if ("S.5" in c or "S.6" in c) else "O-Level"


@app.route("/promote", methods=["POST"])
def promote_class():
    class_name = request.form.get("class_name", "").strip()
    stream = request.form.get("stream", "").strip()
    new_stream = request.form.get("new_stream", "").strip() or stream
    term = request.form.get("term", "Term 1").strip() or "Term 1"

    if not class_name or not stream:
        flash("Select Class and Stream to promote.", "error")
        return redirect(url_for("dashboard"))

    new_class, new_level = next_class_and_level(class_name)

    conn = get_db()
    students = conn.execute(
        "SELECT * FROM students WHERE class_name=? AND stream=? AND status='Active'",
        (class_name, stream),
    ).fetchall()

    if not students:
        conn.close()
        flash("No active students found in that Class & Stream.", "error")
        return redirect(url_for("dashboard", **{"class": class_name, "stream": stream, "term": term}))

    # Require academic report computed & published for promotion (optional check)
    promoted = 0
    for s in students:
        conn.execute(
            "UPDATE students SET class_name=?, stream=?, level=? WHERE id=?",
            (new_class, new_stream, new_level, s["id"]),
        )
        promoted += 1

    log_audit(
        conn, "PROMOTE_CLASS", "academic", 0,
        f"{class_name} ({stream}) -> {new_class} ({new_stream}) [{new_level}] count={promoted}",
    )
    conn.commit()
    conn.close()

    flash(
        f"Promoted {promoted} students from {class_name} ({stream}) to {new_class} ({new_stream}) — Level: {new_level}.",
        "success",
    )
    return redirect(url_for("dashboard", **{"class": new_class, "stream": new_stream, "term": term}))


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="127.0.0.1", port=5001, debug=debug_mode)