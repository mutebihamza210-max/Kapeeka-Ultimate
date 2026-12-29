from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory, abort
)
from werkzeug.security import check_password_hash
import os
import sys
import hashlib
import hmac
from datetime import date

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
        master_secret.encode("utf-8"), b"emps-mobile-app",
        hashlib.sha256,
    ).digest()
else:
    app.secret_key = os.urandom(32)

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=3600,
)

PHOTO_DIR = os.path.join(ROOT_DIR, "shared_photos")


def _ensure_schema():
    conn = get_db()
    try:
        ps.ensure_primary_schema(conn)
        conn.commit()
    finally:
        conn.close()


_ensure_schema()


@app.context_processor
def inject_school():
    recipient_id = session.get("student_id") if session.get("mode") == "student" else session.get("user_id")
    recipient_type = "student" if session.get("mode") == "student" else "user"
    unread = 0
    if recipient_id:
        conn = get_db()
        try:
            unread = notification_service.unread_count(conn, recipient_type, recipient_id)
        finally:
            conn.close()
    return dict(
        school_name=ps.SCHOOL_NAME,
        school_motto=ps.SCHOOL_MOTTO,
        user_mode=session.get("mode", ""),
        unread_notification_count=unread,
    )


@app.after_request
def add_security_headers(response):
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.route("/photos/<path:filename>")
def serve_photo(filename):
    if not _is_logged_in():
        abort(403)
    if session.get("mode") == "student":
        conn = get_db()
        student = conn.execute(
            "SELECT photo_filename, status FROM students WHERE id = ?",
            (session.get("student_id"),),
        ).fetchone()
        conn.close()
        if not student or student["status"] != "Active" or student["photo_filename"] != filename:
            abort(404)
    return send_from_directory(PHOTO_DIR, filename)


@app.route("/sw.js")
def service_worker():
    return send_from_directory(os.path.join(BASE_DIR, "static"), "sw.js", mimetype="application/javascript")


# ---------------- Auth (Unified Student + Staff) ----------------

def _is_logged_in():
    return bool(session.get("mode") == "staff" and session.get("user_id")) or bool(
        session.get("mode") == "student" and session.get("student_id")
    )


def _require_staff():
    if session.get("mode") != "staff" or not session.get("user_id"):
        return redirect(url_for("login", role="staff"))
    if session.get("role") not in {"admin", "head_teacher", "academic", "teacher", "staff"}:
        abort(403)
    return None


def _require_student():
    if session.get("mode") != "student" or not session.get("student_id"):
        return redirect(url_for("login", role="student"))
    conn = get_db()
    student = conn.execute(
        "SELECT status FROM students WHERE id = ?", (session["student_id"],)
    ).fetchone()
    conn.close()
    if not student or student["status"] != "Active":
        session.clear()
        return redirect(url_for("login", role="student"))
    return None


def _require_teacher():
    guard = _require_staff()
    if guard:
        return guard
    if session.get("role") not in {"admin", "head_teacher", "academic", "teacher"}:
        abort(403)
    return None


@app.route("/")
def index():
    if session.get("mode") == "staff" and session.get("user_id"):
        return redirect(url_for("staff_home"))
    if session.get("mode") == "student" and session.get("student_id"):
        return redirect(url_for("student_home"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    role_tab = request.args.get("role", "student").strip().lower()
    if role_tab not in ("student", "staff"):
        role_tab = "student"

    if request.method == "POST":
        login_type = request.form.get("login_type", "student").strip().lower()
        identifier = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")
        conn = get_db()
        ps.ensure_primary_schema(conn)

        if login_type == "staff":
            user = conn.execute("SELECT * FROM users WHERE username = ?", (identifier,)).fetchone()
            conn.close()
            if user and check_password_hash(user["password_hash"], password):
                session.clear()
                session["mode"] = "staff"
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["full_name"] = user["full_name"]
                session["role"] = user["role"]
                flash(f"Welcome, {user['full_name']}.", "success")
                return redirect(url_for("staff_home"))
            flash("Invalid staff username or password.", "error")
            return redirect(url_for("login", role="staff"))
        else:
            student = conn.execute(
                "SELECT * FROM students WHERE UPPER(reg_no) = ? OR UPPER(COALESCE(lin, '')) = ?",
                (identifier.upper(), identifier.upper()),
            ).fetchone()
            conn.close()
            if student and student["status"] == "Active" and student["password_hash"] and check_password_hash(student["password_hash"], password):
                session.clear()
                session["mode"] = "student"
                session["student_id"] = student["id"]
                session["reg_no"] = student["reg_no"]
                session["full_name"] = student["full_name"]
                flash(f"Welcome, {student['full_name']}.", "success")
                return redirect(url_for("student_home"))
            flash("Invalid Reg No / LIN or password.", "error")
            return redirect(url_for("login", role="student"))

    return render_template("login.html", role_tab=role_tab)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("login"))


def _notification_identity():
    if session.get("mode") == "staff" and session.get("user_id"):
        return "user", session["user_id"]
    if session.get("mode") == "student" and session.get("student_id"):
        return "student", session["student_id"]
    return None, None


@app.route("/notifications")
def notifications_page():
    recipient_type, recipient_id = _notification_identity()
    if not recipient_id:
        return redirect(url_for("login"))
    conn = get_db()
    try:
        items = notification_service.list_notifications(conn, recipient_type, recipient_id)
        unread = notification_service.unread_count(conn, recipient_type, recipient_id)
    finally:
        conn.close()
    return render_template("notifications.html", notifications=items,
                           unread_notification_count=unread)


@app.route("/notifications/read", methods=["POST"])
def mark_notifications_read():
    recipient_type, recipient_id = _notification_identity()
    if not recipient_id:
        return redirect(url_for("login"))
    conn = get_db()
    notification_service.mark_all_read(conn, recipient_type, recipient_id)
    conn.commit()
    conn.close()
    flash("Notifications marked as read.", "success")
    return redirect(url_for("notifications_page"))


# ---------------- Staff / Teacher Mobile Routes ----------------

@app.route("/staff")
def staff_home():
    guard = _require_staff()
    if guard:
        return guard

    section = request.args.get("section", "upper").strip().lower()
    if section not in ("nursery", "lower", "upper"):
        section = "upper"

    conn = get_db()
    ps.ensure_primary_schema(conn)
    sec_classes = ps.classes_for_section(section)
    placeholders = ",".join("?" for _ in sec_classes)

    total_active = conn.execute("SELECT COUNT(*) FROM students WHERE status = 'Active'").fetchone()[0]
    section_count = conn.execute(
        f"SELECT COUNT(*) FROM students WHERE status = 'Active' AND class_name IN ({placeholders})",
        sec_classes,
    ).fetchone()[0]

    recent = conn.execute("""
        SELECT r.*, s.full_name, s.reg_no
        FROM results r
        JOIN students s ON s.id = r.student_id
        ORDER BY r.id DESC LIMIT 10
    """).fetchall()
    recent_list = []
    for r in recent:
        d = dict(r)
        g, _, _ = ps.grade_for_class(d["marks"], d["class_name"])
        d["grade"] = g
        recent_list.append(d)

    conn.close()
    return render_template(
        "staff_home.html",
        active_nav="home",
        section=section,
        section_classes=sec_classes,
        total_active=total_active,
        section_count=section_count,
        subjects=ps.subjects_for_class("Baby Class" if section == "nursery" else ("P.1" if section == "lower" else "P.4")),
        recent_results=recent_list,
    )


@app.route("/staff/marks", methods=["GET", "POST"])
def staff_marks():
    guard = _require_teacher()
    if guard:
        return guard

    conn = get_db()
    ps.ensure_primary_schema(conn)

    if request.method == "POST":
        student_id = request.form.get("student_id", "").strip()
        subject = request.form.get("subject", "").strip()
        term = request.form.get("term", "Term 1").strip() or "Term 1"
        exam_type = ps.normalize_exam_session(request.form.get("exam_type", "End of Term (E.O.T)"))
        marks_raw = request.form.get("marks", "").strip()
        teacher_remark = request.form.get("teacher_remark", "").strip()
        teacher_initials = request.form.get("teacher_initials", "").strip()
        back_q = request.form.get("back_q", "").strip()
        back_section = request.form.get("back_section", "all").strip()

        try:
            marks = int(marks_raw)
            if not (0 <= marks <= 100):
                raise ValueError
        except ValueError:
            conn.close()
            flash("Marks must be between 0 and 100.", "error")
            return redirect(url_for("staff_marks", section=back_section, q=back_q))

        student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
        if not student or not subject:
            conn.close()
            flash("Student and subject are required.", "error")
            return redirect(url_for("staff_marks", section=back_section, q=back_q))

        full_name = (session.get("full_name") or "").strip()
        if not teacher_initials and full_name:
            teacher_initials = "".join(p[0].upper() + "." for p in full_name.split()[:2])

        grade, _pts, auto_rem = ps.grade_for_class(marks, student["class_name"])
        if not teacher_remark:
            teacher_remark = auto_rem

        dup = conn.execute(
            "SELECT id FROM results WHERE student_id=? AND subject=? AND term=? AND exam_type=?",
            (student_id, subject, term, exam_type),
        ).fetchone()
        if dup:
            conn.execute(
                "UPDATE results SET marks=?, entered_by=?, teacher_remark=?, teacher_initials=? WHERE id=?",
                (marks, full_name or "Teacher", teacher_remark, teacher_initials, dup["id"]),
            )
        else:
            conn.execute(
                """INSERT INTO results
                   (student_id, subject, class_name, stream, term, exam_type, marks, entered_by, teacher_remark, teacher_initials)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (student_id, subject, student["class_name"], student["stream"], term, exam_type,
                 marks, full_name or "Teacher", teacher_remark, teacher_initials),
            )
        conn.commit()
        conn.close()
        flash(f"Saved {subject}: {marks}% ({grade}) for {student['full_name']} [{exam_type}].", "success")
        return redirect(url_for("staff_marks", section=back_section, q=back_q))

    q = request.args.get("q", "").strip()
    section = request.args.get("section", "all").strip().lower()
    if section not in ("all", "nursery", "lower", "upper"):
        section = "all"

    sql = "SELECT id, reg_no, COALESCE(lin,'') AS lin, full_name, class_name, stream FROM students WHERE status = 'Active'"
    params = []
    if section in ("nursery", "lower", "upper"):
        sec_classes = ps.classes_for_section(section)
        placeholders = ",".join("?" for _ in sec_classes)
        sql += f" AND class_name IN ({placeholders})"
        params.extend(sec_classes)
    if q:
        like = f"%{q}%"
        sql += " AND (full_name LIKE ? OR reg_no LIKE ? OR COALESCE(lin,'') LIKE ?)"
        params.extend([like, like, like])

    students = sorted(
        conn.execute(sql, params).fetchall(),
        key=lambda s: (ps.sort_key_class(s["class_name"]), s["stream"] or "", s["full_name"] or ""),
    )
    enriched = []
    for s in students:
        d = dict(s)
        d["subjects"] = ps.subject_names_for_class(s["class_name"])
        d["is_lower"] = ps.is_lower_primary(s["class_name"]) or ps.is_nursery(s["class_name"])
        d["is_nursery"] = ps.is_nursery(s["class_name"])
        enriched.append(d)

    conn.close()
    return render_template(
        "staff_marks.html",
        active_nav="marks",
        q=q,
        section=section,
        students=enriched,
        exam_sessions=ps.EXAM_SESSIONS,
        terms=ps.TERMS,
    )


@app.route("/staff/attendance", methods=["GET", "POST"])
def staff_attendance():
    guard = _require_teacher()
    if guard:
        return guard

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
        for st in students:
            status = request.form.get(f"status_{st['id']}", "Present")
            if status not in ("Present", "Absent", "Late", "Excused"):
                status = "Present"
            conn.execute(
                """INSERT INTO attendance_records
                   (student_id, class_name, stream, attendance_date, status, notes, marked_by)
                   VALUES (?, ?, ?, ?, ?, '', ?)
                   ON CONFLICT(student_id, attendance_date) DO UPDATE SET
                     status=excluded.status, marked_by=excluded.marked_by""",
                (st["id"], class_name, stream, att_date, status, marked_by),
            )
        conn.commit()
        conn.close()
        flash(f"Attendance saved for {len(students)} student(s) on {att_date}.", "success")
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
        """SELECT s.id, s.reg_no, s.full_name, COALESCE(a.status, 'Present') AS att_status
           FROM students s
           LEFT JOIN attendance_records a ON a.student_id = s.id AND a.attendance_date = ?
           WHERE s.status='Active' AND s.class_name=? AND s.stream=?
           ORDER BY s.full_name""",
        (att_date, sel_class, sel_stream),
    ).fetchall()
    conn.close()
    return render_template(
        "staff_attendance.html",
        active_nav="attendance",
        classes=classes,
        streams=streams,
        sel_class=sel_class,
        sel_stream=sel_stream,
        att_date=att_date,
        students=students,
    )


# ---------------- Student Mobile Routes ----------------

@app.route("/student")
def student_home():
    guard = _require_student()
    if guard:
        return guard

    conn = get_db()
    ps.ensure_primary_schema(conn)
    student = conn.execute("SELECT * FROM students WHERE id = ?", (session["student_id"],)).fetchone()
    if not student:
        conn.close()
        session.clear()
        return redirect(url_for("login", role="student"))

    att_rows = conn.execute(
        "SELECT status FROM attendance_records WHERE student_id = ?", (student["id"],)
    ).fetchall()
    present_cnt = sum(1 for r in att_rows if r["status"] in ("Present", "Late"))
    att_rate = round((present_cnt / len(att_rows)) * 100) if att_rows else None

    res_cnt = conn.execute(
        "SELECT COUNT(*) FROM results WHERE student_id = ?", (student["id"],)
    ).fetchone()[0]
    conn.close()

    return render_template(
        "student_home.html",
        active_nav="home",
        student=student,
        is_lower=ps.is_lower_primary(student["class_name"]) or ps.is_nursery(student["class_name"]),
        is_nursery=ps.is_nursery(student["class_name"]),
        att_rate=att_rate,
        res_cnt=res_cnt,
    )


@app.route("/student/results")
def student_results():
    guard = _require_student()
    if guard:
        return guard

    term = request.args.get("term", "Term 1").strip() or "Term 1"
    conn = get_db()
    ps.ensure_primary_schema(conn)
    student = conn.execute("SELECT * FROM students WHERE id = ?", (session["student_id"],)).fetchone()
    report = conn.execute(
        "SELECT * FROM academic_reports WHERE student_id = ? AND term = ?",
        (student["id"], term),
    ).fetchone()
    raw = conn.execute(
        """SELECT subject, marks, exam_type, COALESCE(teacher_remark,'') AS teacher_remark,
                  COALESCE(teacher_initials,'') AS teacher_initials
           FROM results WHERE student_id = ? AND term = ? ORDER BY id ASC""",
        (student["id"], term),
    ).fetchall()
    conn.close()

    by_subj = {}
    for name in ps.subject_names_for_class(student["class_name"]):
        by_subj[name] = {"subject": name, "bot": None, "mid": None, "eot": None, "marks": None, "grade": "—", "remark": "", "initials": ""}

    for r in raw:
        e = by_subj.setdefault(r["subject"], {"subject": r["subject"], "bot": None, "mid": None, "eot": None, "marks": None, "grade": "—", "remark": "", "initials": ""})
        sess = ps.normalize_exam_session(r["exam_type"])
        if sess == "Beginning of Term (B.O.T)":
            e["bot"] = r["marks"]
        elif sess == "Mid-Term":
            e["mid"] = r["marks"]
        else:
            e["eot"] = r["marks"]
        if r["teacher_remark"]:
            e["remark"] = r["teacher_remark"]
        if r["teacher_initials"]:
            e["initials"] = r["teacher_initials"]

    rows = []
    for e in by_subj.values():
        sc = e["eot"] if e["eot"] is not None else (e["mid"] if e["mid"] is not None else e["bot"])
        e["marks"] = sc
        if sc is not None:
            g, _pts, auto_rem = ps.grade_for_class(sc, student["class_name"])
            e["grade"] = g
            if not e["remark"]:
                e["remark"] = auto_rem
        rows.append(e)

    return render_template(
        "student_results.html",
        active_nav="results",
        student=student,
        report=report,
        rows=rows,
        selected_term=term,
        terms=ps.TERMS,
        is_lower=ps.is_lower_primary(student["class_name"]) or ps.is_nursery(student["class_name"]),
        is_nursery=ps.is_nursery(student["class_name"]),
        is_term_three=(term.lower() == "term 3"),
    )


@app.route("/student/timetable")
def student_timetable():
    guard = _require_student()
    if guard:
        return guard

    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (session["student_id"],)).fetchone()
    items = conn.execute(
        """SELECT * FROM timetables
           WHERE class_name = ? OR class_name = 'All'
           ORDER BY exam_date ASC, start_time ASC""",
        (student["class_name"],),
    ).fetchall()
    conn.close()
    return render_template("student_timetable.html", active_nav="timetable", student=student, items=items)


@app.route("/student/attendance")
def student_attendance():
    guard = _require_student()
    if guard:
        return guard

    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (session["student_id"],)).fetchone()
    records = conn.execute(
        "SELECT * FROM attendance_records WHERE student_id = ? ORDER BY attendance_date DESC LIMIT 40",
        (student["id"],),
    ).fetchall()
    conn.close()
    present = sum(1 for r in records if r["status"] == "Present")
    absent = sum(1 for r in records if r["status"] == "Absent")
    late = sum(1 for r in records if r["status"] == "Late")
    return render_template(
        "student_attendance.html",
        active_nav="attendance",
        student=student,
        records=records,
        present=present,
        absent=absent,
        late=late,
    )


# ---------------- Shared Announcements ----------------


@app.route("/install")
def install_page():
    return render_template("install.html", active_nav="install")


@app.route("/announcements")
def announcements():
    if not _is_logged_in():
        return redirect(url_for("login"))

    aud = "staff" if session.get("mode") == "staff" else "students"
    conn = get_db()
    rows = conn.execute(
        """SELECT title, body, created_by, created_at
           FROM announcements
           WHERE published = 1 AND audience IN ('all', ?)
           ORDER BY created_at DESC LIMIT 20""",
        (aud,),
    ).fetchall()
    conn.close()
    return render_template("announcements.html", active_nav="news", announcements=rows)



@app.route("/.well-known/assetlinks.json")
def asset_links():
    pkg = os.environ.get("ANDROID_PACKAGE_NAME", "ug.emps.mobileapp")
    sha256 = [value.strip() for value in os.environ.get("ANDROID_SHA256_FINGERPRINT", "").split(",") if value.strip()]
    from flask import jsonify
    return jsonify([
        {
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {
                "namespace": "android_app",
                "package_name": pkg,
                "sha256_cert_fingerprints": sha256,
            },
        }
    ] if sha256 else [])


if __name__ == "__main__":
    print("EMPS Unified Mobile App (Student + Staff PWA)")
    print("  Open on PC or Phone: http://127.0.0.1:5006/")
    app.run(host="0.0.0.0", port=5006, debug=False)
