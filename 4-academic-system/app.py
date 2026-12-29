from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory, jsonify, abort, Response
)
from werkzeug.security import check_password_hash
import os
import sys
import hashlib
import hmac
import csv
import io
from datetime import date
from pathlib import Path

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import primary_school as ps
import notifications as notification_service
import academic_features as academic_features_module
from db_sqlite import get_db, IntegrityError
from academic_features import academic_features
from web_security import init_csrf, init_login_rate_limit

app = Flask(__name__)
init_csrf(app)
init_login_rate_limit(app)
master_secret = os.environ.get("SECRET_KEY")
if not master_secret and os.environ.get("APP_ENV", "").lower() == "production":
    raise RuntimeError("SECRET_KEY must be set in production.")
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


PHOTO_DIR = os.path.join(ROOT_DIR, "shared_photos")
SCHOOL_NAME = ps.SCHOOL_NAME
SCHOOL_MOTTO = ps.SCHOOL_MOTTO
SCHOOL_CONTACT = ps.SCHOOL_CONTACT


@app.context_processor
def inject_school():
    return dict(
        school_name=SCHOOL_NAME,
        school_motto=SCHOOL_MOTTO,
        school_contact=SCHOOL_CONTACT,
    )


@app.context_processor
def inject_decline_alert_count():
    if not session.get("user_id"):
        return {"decline_alert_count": 0, "unread_notification_count": 0}
    conn = get_db()
    try:
        alerts = academic_features_module.visible_decline_alerts(
            conn, session.get("role"), session.get("username"), session.get("full_name")
        )
        return {
            "decline_alert_count": len(alerts),
            "unread_notification_count": notification_service.unread_count(
                conn, "user", session.get("user_id")
            ),
        }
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


@app.template_filter("ugx")
def ugx_filter(value):
    return f"UGX {int(value or 0):,}"


def _ensure_schema():
    conn = get_db()
    try:
        ps.ensure_primary_schema(conn)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS school_year_promotions (
                target_year INTEGER PRIMARY KEY,
                promoted_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS nursery_year_promotions (
                target_year INTEGER PRIMARY KEY,
                promoted_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()
    finally:
        conn.close()


_ensure_schema()

_automatic_promotion_checked = False


def _run_automatic_year_promotion():
    """Advance every active primary student once when a new calendar year starts."""
    global _automatic_promotion_checked
    if _automatic_promotion_checked:
        return

    target_year = max(date.today().year, 2027)
    conn = get_db()
    try:
        # Serialize simultaneous first requests so a year can never be promoted twice.
        conn.execute("BEGIN IMMEDIATE")
        already_done = conn.execute(
            "SELECT 1 FROM school_year_promotions WHERE target_year = ?",
            (target_year,),
        ).fetchone()
        if already_done:
            nursery_done = conn.execute(
                "SELECT 1 FROM nursery_year_promotions WHERE target_year = ?",
                (target_year,),
            ).fetchone()
            nursery_promoted = 0
            if not nursery_done:
                nursery_students = conn.execute(
                    """SELECT id, class_name FROM students
                       WHERE status = 'Active'
                         AND UPPER(REPLACE(REPLACE(class_name, ' ', ''), '-', ''))
                             IN ('BABYCLASS', 'MIDDLECLASS', 'TOPCLASS')
                         AND COALESCE(admission_year, ?) < ?""",
                    (target_year - 1, target_year),
                ).fetchall()
                for student in nursery_students:
                    next_class, next_level = ps.next_primary_class_and_level(student["class_name"])
                    conn.execute(
                        "UPDATE students SET class_name = ?, level = ? WHERE id = ?",
                        (next_class, next_level, student["id"]),
                    )
                    nursery_promoted += 1
                conn.execute(
                    "INSERT INTO nursery_year_promotions (target_year, promoted_count) VALUES (?, ?)",
                    (target_year, nursery_promoted),
                )
                log_audit(
                    conn, "AUTO_PROMOTE_NURSERY", "academic", target_year,
                    f"target_year={target_year} count={nursery_promoted}",
                )
            conn.commit()
            _automatic_promotion_checked = True
            return

        students = conn.execute(
            """SELECT id, class_name FROM students
               WHERE status = 'Active' AND COALESCE(admission_year, ?) < ?""",
            (target_year - 1, target_year),
        ).fetchall()
        promoted = 0
        for student in students:
            next_class, next_level = ps.next_primary_class_and_level(student["class_name"])
            if next_class == student["class_name"]:
                continue
            new_status = "Graduated" if next_class == "Completed" else "Active"
            target_class = student["class_name"] if next_class == "Completed" else next_class
            conn.execute(
                "UPDATE students SET class_name = ?, level = ?, status = ? WHERE id = ?",
                (target_class, next_level, new_status, student["id"]),
            )
            promoted += 1

        conn.execute(
            "INSERT INTO school_year_promotions (target_year, promoted_count) VALUES (?, ?)",
            (target_year, promoted),
        )
        nursery_count = sum(
            1 for student in students
            if ps.is_nursery(student["class_name"])
        )
        conn.execute(
            "INSERT INTO nursery_year_promotions (target_year, promoted_count) VALUES (?, ?)",
            (target_year, nursery_count),
        )
        log_audit(
            conn, "AUTO_PROMOTE_SCHOOL_YEAR", "academic", target_year,
            f"target_year={target_year} count={promoted}",
        )
        conn.commit()
        app.logger.info(
            "Automatically promoted %s active student(s) for school year %s.",
            promoted, target_year,
        )
        _automatic_promotion_checked = True
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def log_audit(conn, action, entity, entity_id, details=""):
    conn.execute(
        "INSERT INTO audit_log (action, entity, entity_id, details) VALUES (?, ?, ?, ?)",
        (action, entity, entity_id, details),
    )


def grade_and_points(marks, class_name="P.7"):
    """Return (grade, points, remark) according to class level (P.1-P.3 vs P.4-P.7)."""
    return ps.grade_for_class(marks, class_name)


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
    invoice_total = conn.execute(
        "SELECT COALESCE(SUM(total_amount), 0) FROM invoices WHERE student_id = ? AND term = ?",
        (student["id"], term),
    ).fetchone()[0]
    total_fees = invoice_total or get_class_fee(conn, student["class_name"], student["stream"], term)
    paid = conn.execute(
        "SELECT COALESCE(SUM(amount),0) AS paid FROM fee_payments WHERE student_id=? AND term=? AND COALESCE(voided, 0) = 0",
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


def _row_get(row, key, default=""):
    try:
        val = row[key]
        return default if val is None else val
    except (KeyError, IndexError, TypeError):
        return default


def _build_subject_rows(conn, student_id, class_name, term, academic_year=None):
    """Build per-subject rows showing Full Marks (100), B.O.T, Mid-Term, E.O.T.
    Each exam session (B.O.T, Mid-Term, E.O.T) is graded independently."""
    raw_rows = conn.execute("""
        SELECT id, subject, marks, exam_type,
               COALESCE(teacher_remark, '') AS teacher_remark,
               COALESCE(teacher_initials, '') AS teacher_initials
        FROM results
        WHERE student_id = ? AND term = ? AND academic_year = ?
        ORDER BY id ASC
    """, (student_id, term, academic_year or date.today().year)).fetchall()

    def _blank_entry(subj):
        return {
            "subject": subj,
            "full_marks": 100,
            "bot": None,
            "mid": None,
            "eot": None,
            "marks": None,
            "bot_grade": "—",
            "mid_grade": "—",
            "eot_grade": "—",
            "teacher_remark": "",
            "teacher_initials": "",
        }

    by_subj = {}
    for r in raw_rows:
        subj = r["subject"]
        sess = ps.normalize_exam_session(r["exam_type"])
        entry = by_subj.setdefault(subj, _blank_entry(subj))
        if sess == "Beginning of Term (B.O.T)":
            entry["bot"] = r["marks"]
        elif sess == "Mid-Term":
            entry["mid"] = r["marks"]
        elif sess == "End of Term (E.O.T)":
            entry["eot"] = r["marks"]
        else:
            entry["eot"] = r["marks"]
        if r["teacher_remark"]:
            entry["teacher_remark"] = r["teacher_remark"]
        if r["teacher_initials"]:
            entry["teacher_initials"] = r["teacher_initials"]

    # Ensure all canonical subjects for the class appear on the report card in order
    ordered_names = ps.subject_names_for_class(class_name)
    for name in ordered_names:
        by_subj.setdefault(name, _blank_entry(name))

    rows = []
    all_names = ordered_names + sorted(k for k in by_subj.keys() if k not in ordered_names)
    for subj in all_names:
        item = by_subj[subj]

        # --- Grade B.O.T, Mid-Term, and E.O.T independently ---
        for sess_key in ("bot", "mid", "eot"):
            val = item[sess_key]
            if val is not None:
                g, _pts, _rem = ps.grade_for_class(val, class_name)
                item[f"{sess_key}_grade"] = g
            else:
                item[f"{sess_key}_grade"] = "—"

        # Primary score for the report card: E.O.T preferred, then Mid-Term, then B.O.T
        score = item["eot"] if item["eot"] is not None else (
            item["mid"] if item["mid"] is not None else item["bot"]
        )
        item["marks"] = score
        if score is not None:
            g, pts, rem = ps.grade_for_class(score, class_name)
            item["grade"] = g
            item["points"] = pts
            item["auto_remark"] = rem
            if not item["teacher_remark"]:
                item["teacher_remark"] = rem
        else:
            item["grade"] = "—"
            item["points"] = 0
            item["auto_remark"] = ""
        rows.append(item)

    return rows


# ---------------- Auth ----------------

@app.before_request
def require_login():
    _run_automatic_year_promotion()
    allowed = {
        "login", "static",
        "academic_features.apply_admission", "academic_features.admission_status",
    }
    if request.endpoint in allowed or request.endpoint is None:
        return
    if not session.get("user_id"):
        return redirect(url_for("login"))
    if session.get("role") not in {"admin", "head_teacher", "academic", "teacher"}:
        abort(403)
    manager_endpoints = {
        "compute_rankings", "update_report",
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
    search_q = request.args.get("q", "").strip()

    section_classes = ps.classes_for_section(section)
    if selected_class and selected_class not in section_classes:
        section = ps.section_for_class(selected_class)
        section_classes = ps.classes_for_section(section)

    class_rows = conn.execute("""
        SELECT DISTINCT class_name, stream FROM students
        WHERE status = 'Active'
    """).fetchall()

    # Combine canonical primary classes for this tab with any active classes in that tab
    db_classes = {r["class_name"] for r in class_rows if r["class_name"] in section_classes}
    classes = sorted(set(section_classes) | db_classes, key=ps.sort_key_class)

    streams = sorted({
        r["stream"] for r in class_rows
        if r["stream"] and (not selected_class or r["class_name"] == selected_class)
        and r["class_name"] in section_classes
    })

    student_stats = conn.execute("""
        SELECT COUNT(*) AS total,
               COUNT(*) FILTER (WHERE status = 'Active') AS active,
               COUNT(*) FILTER (WHERE gender = 'Male' AND status = 'Active') AS male,
               COUNT(*) FILTER (WHERE gender = 'Female' AND status = 'Active') AS female
        FROM students
    """).fetchone()

    # Students sorted by class (P.1 -> P.7), then stream, then name
    # When searching by name/reg/LIN, search across ALL primary classes so the student is always found
    if search_q:
        st_sql = """
            SELECT id, reg_no, full_name, class_name, stream, gender, status, COALESCE(lin, '') AS lin
            FROM students
            WHERE status = 'Active'
              AND (full_name LIKE ? OR reg_no LIKE ? OR COALESCE(lin, '') LIKE ?)
        """
        like = f"%{search_q}%"
        st_params = [like, like, like]
    else:
        placeholders = ",".join("?" for _ in section_classes)
        st_sql = f"""
            SELECT id, reg_no, full_name, class_name, stream, gender, status, COALESCE(lin, '') AS lin
            FROM students
            WHERE status = 'Active' AND class_name IN ({placeholders})
        """
        st_params = list(section_classes)
        if selected_class:
            st_sql += " AND class_name = ?"
            st_params.append(selected_class)
        if selected_stream:
            st_sql += " AND stream = ?"
            st_params.append(selected_stream)
    raw_students = conn.execute(st_sql, st_params).fetchall()
    raw_students = sorted(
        raw_students,
        key=lambda s: (ps.sort_key_class(s["class_name"]), s["stream"] or "", s["full_name"] or ""),
    )

    class_roster = []
    if selected_class:
        roster_sql = """SELECT reg_no, full_name, class_name, stream, gender,
                               COALESCE(lin, '') AS lin
                        FROM students WHERE status = 'Active' AND class_name = ?"""
        roster_params = [selected_class]
        if selected_stream:
            roster_sql += " AND stream = ?"
            roster_params.append(selected_stream)
        roster_sql += " ORDER BY stream, full_name"
        class_roster = conn.execute(roster_sql, roster_params).fetchall()

    # Attach marks loaded by teachers for the selected term
    all_section_students = []
    for s in raw_students:
        d = dict(s)
        s_rows = _build_subject_rows(conn, s["id"], s["class_name"], selected_term, selected_year)
        loaded_rows = [r for r in s_rows if r["marks"] is not None]
        d["marks_rows"] = s_rows
        d["subjects_loaded"] = len(loaded_rows)
        d["subjects_expected"] = len(ps.subject_names_for_class(s["class_name"]))
        d["total_entries"] = conn.execute(
            "SELECT COUNT(*) FROM results WHERE student_id = ? AND term = ? AND academic_year = ?",
            (s["id"], selected_term, selected_year),
        ).fetchone()[0]
        d["all_terms_entries"] = conn.execute(
            "SELECT COUNT(*) FROM results WHERE student_id = ?",
            (s["id"],),
        ).fetchone()[0]
        all_section_students.append(d)

    reports = []
    if selected_class and selected_stream:
        raw_reports = conn.execute("""
            SELECT ar.*, s.full_name, s.reg_no, s.class_name, s.stream, s.photo_filename,
                   COALESCE(s.lin, '') AS lin
            FROM academic_reports ar
            JOIN students s ON s.id = ar.student_id
            WHERE s.class_name = ? AND s.stream = ? AND ar.term = ? AND ar.academic_year = ?
            ORDER BY ar.position ASC, ar.total_marks DESC, s.full_name ASC
        """, (selected_class, selected_stream, selected_term, selected_year)).fetchall()

        enriched = []
        for r in raw_reports:
            student_row = conn.execute("SELECT * FROM students WHERE id = ?", (r["student_id"],)).fetchone()
            fee = get_fee_status(conn, student_row, selected_term)
            d = dict(r)
            d["fee"] = fee
            enriched.append(d)
        reports = enriched

    default_class = "Baby Class" if section == "nursery" else ("P.1" if section == "lower" else "P.4")
    subjects = ps.subjects_for_class(selected_class or default_class)
    academic_years = sorted({selected_year, *(r["academic_year"] for r in conn.execute(
        "SELECT DISTINCT academic_year FROM results WHERE academic_year IS NOT NULL"
    ).fetchall())}, reverse=True)
    conn.close()

    return render_template(
        "dashboard.html",
        section=section,
        classes=classes,
        streams=streams,
        selected_class=selected_class,
        selected_stream=selected_stream,
        selected_term=selected_term,
        selected_year=selected_year,
        academic_years=academic_years,
        search_q=search_q,
        reports=reports,
        students_list=all_section_students,
        class_roster=class_roster,
        student_stats=student_stats,
        subjects=subjects,
        social_items=ps.SOCIAL_EMOTIONAL_ITEMS,
        exam_sessions=ps.EXAM_SESSIONS,
        terms=ps.TERMS,
    )


@app.route("/compute", methods=["POST"])
def compute_rankings():
    class_name = request.form.get("class_name", "").strip()
    stream = request.form.get("stream", "").strip()
    term = request.form.get("term", "Term 1").strip() or "Term 1"
    try:
        academic_year = int(request.form.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        academic_year = date.today().year
    if not 2000 <= academic_year <= 2100:
        academic_year = date.today().year
    section = ps.section_for_class(class_name) if class_name else "upper"

    if not class_name or not stream:
        flash("Please select both Class and Stream first.", "error")
        return redirect(url_for("dashboard", section=section))

    conn = get_db()
    ps.ensure_primary_schema(conn)
    students = conn.execute("""
        SELECT * FROM students
        WHERE class_name = ? AND stream = ? AND status = 'Active'
        ORDER BY full_name
    """, (class_name, stream)).fetchall()

    if not students:
        conn.close()
        flash("No active students found in that Class & Stream.", "error")
        return redirect(url_for("dashboard", section=section, **{"class": class_name, "stream": stream, "term": term}))

    canonical_subjects = set(ps.subject_names_for_class(class_name))
    computed = []
    for s in students:
        rows = conn.execute("""
            SELECT subject, marks, exam_type FROM results
            WHERE student_id = ? AND term = ? AND academic_year = ?
            ORDER BY id ASC
        """, (s["id"], term, academic_year)).fetchall()

        if not rows:
            continue

        # Prefer End of Term (E.O.T); fallback to latest exam session for that subject
        eot_by_subject = {}
        fallback_by_subject = {}
        for r in rows:
            sess = ps.normalize_exam_session(r["exam_type"])
            fallback_by_subject[r["subject"]] = r["marks"]
            if sess == "End of Term (E.O.T)":
                eot_by_subject[r["subject"]] = r["marks"]

        latest_by_subject = dict(fallback_by_subject)
        latest_by_subject.update(eot_by_subject)
        # If any canonical subjects exist for this student, prioritize them for primary aggregate/division
        core_marks = {k: v for k, v in latest_by_subject.items() if k in canonical_subjects}
        use_marks = core_marks if core_marks else latest_by_subject

        total_marks = sum(use_marks.values())
        count = len(use_marks)
        avg = round(total_marks / count, 2) if count else 0
        agg = sum(ps.grade_for_class(m, class_name)[1] for m in use_marks.values())
        grade, _, _ = ps.grade_for_class(avg, class_name)
        division = ps.division_from_aggregate(agg, class_name, subject_count=count)

        computed.append({
            "student_id": s["id"],
            "full_name": s["full_name"],
            "total_marks": total_marks,
            "average_marks": avg,
            "grade": grade,
            "aggregate": agg,
            "division": division,
            "subject_count": count,
        })

    # Rank by total_marks descending (primary standard)
    computed.sort(key=lambda x: (-x["total_marks"], x["full_name"]))
    out_of = len(computed)

    for idx, item in enumerate(computed, start=1):
        conn.execute("""
            INSERT INTO academic_reports
                (student_id, academic_year, term, total_marks, average_marks, grade, aggregate, division, position, out_of, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(student_id, term) DO UPDATE SET
                academic_year = excluded.academic_year,
                total_marks = excluded.total_marks,
                average_marks = excluded.average_marks,
                grade = excluded.grade,
                aggregate = excluded.aggregate,
                division = excluded.division,
                position = excluded.position,
                out_of = excluded.out_of,
                updated_at = CURRENT_TIMESTAMP
        """, (
            item["student_id"], academic_year, term, item["total_marks"], item["average_marks"],
            item["grade"], item["aggregate"], item["division"], idx, out_of
        ))

        conn.execute(
            """INSERT INTO student_term_history
               (student_id, academic_year, term, class_name, stream, total_marks,
                average_marks, grade, aggregate, division, position, out_of, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(student_id, academic_year, term) DO UPDATE SET
                 class_name=excluded.class_name, stream=excluded.stream,
                 total_marks=excluded.total_marks, average_marks=excluded.average_marks,
                 grade=excluded.grade, aggregate=excluded.aggregate,
                 division=excluded.division, position=excluded.position,
                 out_of=excluded.out_of, updated_at=CURRENT_TIMESTAMP""",
            (item["student_id"], academic_year, term, class_name, stream,
             item["total_marks"], item["average_marks"], item["grade"],
             item["aggregate"], item["division"], idx, out_of),
        )

    log_audit(conn, "COMPUTE_RANKINGS", "academic", 0, f"{class_name} {stream} {term} {academic_year}")
    conn.commit()
    conn.close()

    flash(f"Computed and ranked {len(computed)} student(s) for {class_name} ({stream}) — {term}.", "success")
    return redirect(url_for("dashboard", section=section, **{"class": class_name, "stream": stream, "term": term}))


@app.route("/report/<int:report_id>/update", methods=["POST"])
def update_report(report_id):
    teacher_comment = request.form.get("teacher_comment", "").strip()
    teacher_name = request.form.get("teacher_name", "").strip()
    teacher_initials = request.form.get("teacher_initials", "").strip()
    head_comment = request.form.get("head_comment", "").strip()
    promotion_status = request.form.get("promotion_status", "").strip()
    next_term_begins = request.form.get("next_term_begins", "").strip()
    parent_name = request.form.get("parent_name", "").strip()
    lin_value = request.form.get("lin", None)
    publish_requested = 1 if request.form.get("published") == "1" else 0

    class_name = request.form.get("back_class", "").strip()
    stream = request.form.get("back_stream", "").strip()
    term = request.form.get("back_term", "Term 1").strip()
    section = ps.section_for_class(class_name) if class_name else "upper"

    conn = get_db()
    ps.ensure_primary_schema(conn)
    report = conn.execute("SELECT * FROM academic_reports WHERE id = ?", (report_id,)).fetchone()
    if not report:
        conn.close()
        flash("Report not found.", "error")
        return redirect(url_for("dashboard", section=section))

    student = conn.execute("SELECT * FROM students WHERE id = ?", (report["student_id"],)).fetchone()
    fee = get_fee_status(conn, student, report["term"])

    if publish_requested and not fee["cleared"]:
        conn.close()
        flash(
            f"Cannot publish results for {student['full_name']}: fees not cleared (Outstanding {fee['balance']:,} UGX).",
            "error",
        )
        return redirect(url_for("dashboard", section=section, **{"class": class_name, "stream": stream, "term": term, "academic_year": report["academic_year"]}))

    sed_fields = {}
    for key, _label in ps.SOCIAL_EMOTIONAL_ITEMS:
        sed_fields[key] = request.form.get(key, "").strip()
        sed_fields[f"{key}_remark"] = request.form.get(f"{key}_remark", "").strip()

    conn.execute("""
        UPDATE academic_reports
        SET teacher_comment = ?, teacher_name = ?, teacher_initials = ?,
            head_comment = ?, promotion_status = ?, next_term_begins = ?,
            parent_name = ?, published = ?,
            sed_responsibility = ?, sed_responsibility_remark = ?,
            sed_teamwork = ?, sed_teamwork_remark = ?,
            sed_property = ?, sed_property_remark = ?,
            sed_leadership = ?, sed_leadership_remark = ?,
            sed_attitude = ?, sed_attitude_remark = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (
        teacher_comment, teacher_name, teacher_initials,
        head_comment, promotion_status, next_term_begins,
        parent_name, publish_requested,
        sed_fields["sed_responsibility"], sed_fields["sed_responsibility_remark"],
        sed_fields["sed_teamwork"], sed_fields["sed_teamwork_remark"],
        sed_fields["sed_property"], sed_fields["sed_property_remark"],
        sed_fields["sed_leadership"], sed_fields["sed_leadership_remark"],
        sed_fields["sed_attitude"], sed_fields["sed_attitude_remark"],
        report_id,
    ))

    if lin_value is not None:
        conn.execute("UPDATE students SET lin = ? WHERE id = ?", (lin_value.strip(), student["id"]))

    log_audit(conn, "UPDATE_REPORT", "academic_report", report_id, f"published={publish_requested}")
    conn.commit()
    conn.close()

    flash(f"Report updated for {student['full_name']}.", "success")
    return redirect(url_for("dashboard", section=section, **{"class": class_name, "stream": stream, "term": term, "academic_year": report["academic_year"]}))


@app.route("/student/<int:student_id>/lin", methods=["POST"])
def update_student_lin(student_id):
    lin = request.form.get("lin", "").strip()
    section = request.form.get("section", "upper").strip()
    class_name = request.form.get("class_name", "").strip()
    stream = request.form.get("stream", "").strip()
    term = request.form.get("term", "Term 1").strip()
    try:
        academic_year = int(request.form.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        academic_year = date.today().year
    conn = get_db()
    ps.ensure_primary_schema(conn)
    conn.execute("UPDATE students SET lin = ? WHERE id = ?", (lin, student_id))
    conn.commit()
    conn.close()
    flash("Learner's Identification Number (LIN) saved.", "success")
    return redirect(url_for("dashboard", section=section, **{"class": class_name, "stream": stream, "term": term, "academic_year": academic_year}))


# ---------------- Printable Report Card ----------------

@app.route("/report-card/<int:student_id>")
def report_card(student_id):
    term = request.args.get("term", "Term 1").strip() or "Term 1"
    try:
        academic_year = int(request.args.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        academic_year = date.today().year
    if not 2000 <= academic_year <= 2100:
        academic_year = date.today().year

    conn = get_db()
    ps.ensure_primary_schema(conn)
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    report = conn.execute(
        "SELECT * FROM academic_reports WHERE student_id = ? AND term = ? AND academic_year = ?",
        (student_id, term, academic_year),
    ).fetchone()
    if not report:
        conn.close()
        flash("No computed report found for this student and term. Run Compute first.", "error")
        return redirect(url_for(
            "dashboard",
            section=ps.section_for_class(student["class_name"]),
            **{"class": student["class_name"], "stream": student["stream"], "term": term, "academic_year": academic_year},
        ))

    subject_rows = _build_subject_rows(conn, student_id, student["class_name"], term, academic_year)
    total_possible = len(ps.subject_names_for_class(student["class_name"])) * 100
    is_nursery = ps.is_nursery(student["class_name"])
    is_lower = ps.is_lower_primary(student["class_name"]) or is_nursery
    division = _row_get(report, "division", "")
    if not division:
        agg_val = _row_get(report, "aggregate", 0) or 0
        core_count = sum(1 for r in subject_rows if r["marks"] is not None and r["subject"] in ps.subject_names_for_class(student["class_name"]))
        division = ps.division_from_aggregate(agg_val, student["class_name"], subject_count=core_count)

    sed_rows = []
    for key, label in ps.SOCIAL_EMOTIONAL_ITEMS:
        sed_rows.append({
            "label": label,
            "rating": _row_get(report, key, ""),
            "remark": _row_get(report, f"{key}_remark", ""),
        })

    fee = get_fee_status(conn, student, term)
    conn.close()

    return render_template(
        "report_card.html",
        student=student,
        report=report,
        subject_rows=subject_rows,
        total_possible=total_possible,
        is_lower=is_lower,
        is_nursery=is_nursery,
        division=division,
        sed_rows=sed_rows,
        fee=fee,
        is_term_three=(term.strip().lower() == "term 3"),
        printed_on=date.today().isoformat(),
        academic_year=academic_year,
    )


# ---------------- API for Student Portal (with Fee Gate) ----------------

@app.route("/api/report/<path:reg_no>")
def api_report(reg_no):
    term = request.args.get("term", "Term 1").strip() or "Term 1"
    conn = get_db()
    ps.ensure_primary_schema(conn)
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
        "SELECT * FROM academic_reports WHERE student_id = ? AND term = ? AND academic_year = ?",
        (student["id"], term, date.today().year),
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

    subject_rows = _build_subject_rows(conn, student["id"], student["class_name"], term, date.today().year)
    subjects_data = [
        {
            "subject": r["subject"],
            "full_marks": 100,
            "bot": r["bot"],
            "mid": r["mid"],
            "eot": r["eot"],
            "marks": r["marks"],
            "grade": r["grade"],
            "points": r["points"],
            "remark": r["teacher_remark"],
            "teacher_initials": r["teacher_initials"],
        }
        for r in subject_rows if r["marks"] is not None
    ]

    conn.close()
    return jsonify({
        "reg_no": student["reg_no"],
        "lin": _row_get(student, "lin", ""),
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
        "division": _row_get(report, "division", ""),
        "position": report["position"],
        "out_of": report["out_of"],
        "teacher_comment": report["teacher_comment"],
        "head_comment": report["head_comment"],
        "promotion_status": report["promotion_status"],
        "next_term_begins": _row_get(report, "next_term_begins", ""),
        "subjects": subjects_data,
    })


@app.route("/transcript/<int:student_id>")
def official_transcript(student_id):
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        abort(404)
    reports = conn.execute(
        "SELECT * FROM academic_reports WHERE student_id = ? ORDER BY term ASC", (student_id,)
    ).fetchall()
    results = conn.execute(
        """SELECT * FROM results WHERE student_id = ?
           ORDER BY academic_year ASC,
                    CASE term WHEN 'Term 1' THEN 1 WHEN 'Term 2' THEN 2 WHEN 'Term 3' THEN 3 ELSE 4 END,
                    subject ASC, id ASC""", (student_id,)
    ).fetchall()
    grouped = {}
    for r in results:
        grouped.setdefault((r["academic_year"] or "Year not recorded", r["term"]), []).append(r)
    overall_avg = round(sum(float(r["marks"] or 0) for r in results) / len(results), 2) if results else 0
    conn.close()
    return render_template(
        "transcript.html",
        student=student, reports=reports, grouped=grouped,
        overall_avg=overall_avg, generated_on=date.today().isoformat(),
    )


@app.route("/reports/merit.csv")
def export_merit_csv():
    term = request.args.get("term", "Term 1").strip()
    class_name = request.args.get("class", "").strip()
    try:
        academic_year = int(request.args.get("academic_year", date.today().year))
    except (TypeError, ValueError):
        academic_year = date.today().year
    conn = get_db()
    ps.ensure_primary_schema(conn)
    if class_name:
        rows = conn.execute(
            """SELECT r.position, r.out_of, s.reg_no, COALESCE(s.lin, '') AS lin, s.full_name,
                      s.class_name, s.stream, r.term, r.academic_year, r.total_marks, r.average_marks,
                      r.grade, r.aggregate, COALESCE(r.division, '') AS division, r.promotion_status
               FROM academic_reports r
               JOIN students s ON s.id = r.student_id
               WHERE r.term = ? AND r.academic_year = ? AND s.class_name = ?
               ORDER BY r.position ASC, r.total_marks DESC""",
            (term, academic_year, class_name),
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT r.position, r.out_of, s.reg_no, COALESCE(s.lin, '') AS lin, s.full_name,
                      s.class_name, s.stream, r.term, r.academic_year, r.total_marks, r.average_marks,
                      r.grade, r.aggregate, COALESCE(r.division, '') AS division, r.promotion_status
               FROM academic_reports r
               JOIN students s ON s.id = r.student_id
               WHERE r.term = ? AND r.academic_year = ?
               ORDER BY s.class_name, s.stream, r.position ASC""",
            (term, academic_year),
        ).fetchall()
    conn.close()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Position", "Out Of", "Reg No", "LIN", "Student Name", "Class", "Stream", "Term", "Academic Year", "Total", "Average", "Grade", "Aggregate", "Division", "Promotion"])
    for r in rows:
        w.writerow([r[k] for k in ("position", "out_of", "reg_no", "lin", "full_name", "class_name", "stream", "term", "academic_year", "total_marks", "average_marks", "grade", "aggregate", "division", "promotion_status")])
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=emps_merit_{academic_year}_{term.replace(' ', '_')}.csv"},
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5004, debug=False)
