from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory, send_file
)
from werkzeug.security import generate_password_hash, check_password_hash
import os
import secrets
import string
import hashlib
import hmac
import csv
import io
from datetime import date, datetime
from pathlib import Path
from flask import Response, abort
from io import BytesIO
from zipfile import BadZipFile
from werkzeug.utils import secure_filename
import sys as _ps_sys
_ps_root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
if _ps_root not in _ps_sys.path:
    _ps_sys.path.insert(0, _ps_root)
import primary_school as ps
import notifications as notification_service
from db_sqlite import get_db, IntegrityError
from web_security import init_csrf, init_login_rate_limit

app = Flask(__name__)
init_csrf(app)
init_login_rate_limit(app)
master_secret = os.environ.get("SECRET_KEY")
if not master_secret and os.environ.get("APP_ENV", "").lower() == "production":
    raise RuntimeError("SECRET_KEY must be set in production.")
if master_secret:
    app.secret_key = hmac.new(
        master_secret.encode("utf-8"), b"kapeeka-student-management",
        hashlib.sha256,
    ).digest()
else:
    app.secret_key = os.urandom(32)
    app.logger.warning("SECRET_KEY is unset; student-management sessions reset on restart.")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
)


@app.after_request
def add_security_headers(response):
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
PHOTO_DIR = os.path.join(ROOT_DIR, "shared_photos")

os.makedirs(PHOTO_DIR, exist_ok=True)

SCHOOL_NAME = "English Medium Nursery & Primary School"
SCHOOL_MOTTO = "We Embrace Victory"
ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp"}
RELIGIONS = {"", "Christian", "Muslim"}
ADMISSION_TERMS = {"Term 1", "Term 2", "Term 3"}


def suggest_gender_from_title(full_name):
    """Suggest gender only when an explicit gendered title is present."""
    first_word = (full_name or "").strip().split(maxsplit=1)[0].strip(".,") if (full_name or "").strip() else ""
    title = first_word.casefold()
    if title in {"mr", "master", "sir"}:
        return "Male"
    if title in {"mrs", "miss", "ms", "madam"}:
        return "Female"
    return ""


def _first_name_key(full_name):
    words = (full_name or "").strip().split()
    if words and words[0].strip(".,").casefold() in {
        "mr", "master", "sir", "mrs", "miss", "ms", "madam",
    }:
        words = words[1:]
    if not words:
        return ""
    return "".join(ch.casefold() for ch in words[0] if ch.isalnum())


def existing_name_gender_map(conn):
    """Build suggestions only for first names with one consistent recorded gender."""
    seen = {}
    for row in conn.execute(
        "SELECT full_name, gender FROM students WHERE gender IN ('Male', 'Female')"
    ).fetchall():
        key = _first_name_key(row["full_name"])
        if key:
            seen.setdefault(key, set()).add(row["gender"])
    return {key: next(iter(genders)) for key, genders in seen.items() if len(genders) == 1}


def suggest_gender_from_name(full_name, name_gender_map):
    return suggest_gender_from_title(full_name) or name_gender_map.get(_first_name_key(full_name), "")


def parse_admission_period(student_type, term, year_value):
    if student_type not in {"Newcomer", "Ongoing"}:
        raise ValueError("Select a valid student type.")

    if term and term not in ADMISSION_TERMS:
        raise ValueError("Select a valid admission term.")

    if not year_value:
        year = None
    else:
        try:
            year = int(year_value)
        except ValueError as error:
            raise ValueError("Admission year must be a valid year.") from error
        if year < 2000 or year > 2100:
            raise ValueError("Admission year must be between 2000 and 2100.")

    if student_type == "Newcomer" and (not term or year is None):
        raise ValueError("Admission term and year are required for new students.")

    if (term and year is None) or (year is not None and not term):
        raise ValueError("Enter both an admission term and year, or leave both blank.")

    return term, year


@app.context_processor
def inject_school():
    return dict(school_name=SCHOOL_NAME, school_motto=SCHOOL_MOTTO,
                academic_base_url=os.environ.get("ACADEMIC_APP_URL", "http://127.0.0.1:5004"),
                staff_portal_url=os.environ.get("STAFF_PORTAL_URL", "http://127.0.0.1:5002"))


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


def log_audit(conn, action, entity, entity_id, details=""):
    actor = session.get("username", "system")
    details = f"by {actor}" + (f" · {details}" if details else "")
    conn.execute(
        "INSERT INTO audit_log (action, entity, entity_id, details) VALUES (?, ?, ?, ?)",
        (action, entity, entity_id, details),
    )


def generate_reg_no(conn):
    year = date.today().year
    prefix = f"KHS/{year}/"
    row = conn.execute(
        "SELECT reg_no FROM students WHERE reg_no LIKE ? ORDER BY id DESC LIMIT 1",
        (prefix + "%",),
    ).fetchone()
    last_num = 0
    if row:
        try:
            last_num = int(row["reg_no"].split("/")[-1])
        except ValueError:
            last_num = 0
    return f"{prefix}{last_num + 1:03d}"


def generate_temp_password(length=12):
    chars = string.ascii_letters + string.digits
    return "".join(secrets.choice(chars) for _ in range(length))


def infer_level(class_name):
    return ps.level_for_class(class_name)


# ---------------- Auth ----------------

@app.before_request
def require_login():
    allowed = {"login", "static"}
    if request.endpoint in allowed or request.endpoint is None:
        return
    if not session.get("user_id"):
        return redirect(url_for("login"))
    role = (session.get("role") or "").lower()
    role_rules = {
        "register_student": {"admin", "head_teacher", "registrar"},
        "import_students_excel": {"admin", "head_teacher", "registrar"},
        "download_student_import_template": {"admin", "head_teacher", "registrar"},
        "edit_student": {"admin", "head_teacher", "registrar"},
        "update_student_status": {"admin", "head_teacher", "registrar"},
        "reset_student_password": {"admin", "registrar"},
        "delete_student": {"admin"},
        "audit_history": {"admin", "head_teacher"},
        "export_students_csv": {"admin", "head_teacher", "registrar"},
        "manage_users": {"admin"},
        "edit_user": {"admin"},
        "delete_user": {"admin"},
        "reset_user_password": {"admin"},
    }
    allowed_roles = role_rules.get(request.endpoint)
    if allowed_roles and role not in allowed_roles:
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
            flash("Welcome to the Student Management System.", "success")
            return redirect(url_for("dashboard"))
        flash("Invalid username or password.", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("login"))


@app.route("/account/password", methods=["GET", "POST"])
def change_own_password():
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")
        conn = get_db()
        user = conn.execute("SELECT password_hash FROM users WHERE id = ?", (session["user_id"],)).fetchone()
        if not user or not check_password_hash(user["password_hash"], current_password):
            conn.close()
            flash("Current password is incorrect.", "error")
            return redirect(url_for("change_own_password"))
        if len(new_password) < 10 or new_password != confirm_password:
            conn.close()
            flash("New passwords must match and contain at least 10 characters.", "error")
            return redirect(url_for("change_own_password"))
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new_password), session["user_id"]))
        log_audit(conn, "CHANGE_STAFF_PASSWORD", "user", session["user_id"])
        conn.commit()
        conn.close()
        flash("Your password has been changed.", "success")
        return redirect(url_for("dashboard"))
    return render_template("change_password.html")


@app.route("/users", methods=["GET", "POST"])
def manage_users():
    roles = ("admin", "head_teacher", "registrar", "academic", "teacher", "staff")
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        full_name = request.form.get("full_name", "").strip()
        role = request.form.get("role", "").strip().lower()
        if not username or not full_name or len(username) > 80 or role not in roles:
            flash("Enter a username, full name, and valid role.", "error")
            return redirect(url_for("manage_users"))
        temp_password = generate_temp_password(10)
        conn = get_db()
        try:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, ?)",
                (username, generate_password_hash(temp_password), full_name, role),
            )
            user_id = cur.lastrowid
            log_audit(conn, "CREATE_STAFF_USER", "user", user_id, f"{username} role={role}")
            conn.commit()
            flash(f"Account created for {full_name}. Temporary password: {temp_password}", "success")
        except IntegrityError:
            conn.rollback()
            flash("That username already exists.", "error")
        finally:
            conn.close()
        return redirect(url_for("manage_users"))
    conn = get_db()
    users = conn.execute("SELECT id, username, full_name, role, created_at FROM users ORDER BY full_name, username").fetchall()
    conn.close()
    return render_template("users.html", users=users, roles=roles)


@app.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
def edit_user(user_id):
    roles = ("admin", "head_teacher", "registrar", "academic", "teacher", "staff")
    conn = get_db()
    user = conn.execute(
        "SELECT id, username, full_name, role, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if not user:
        conn.close()
        flash("Staff account not found.", "error")
        return redirect(url_for("manage_users"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        full_name = request.form.get("full_name", "").strip()
        role = request.form.get("role", "").strip().lower()
        if not username or len(username) > 80 or not full_name or len(full_name) > 120 or role not in roles:
            conn.close()
            flash("Enter a username, full name, and valid role.", "error")
            return redirect(url_for("edit_user", user_id=user_id))
        try:
            conn.execute(
                "UPDATE users SET username = ?, full_name = ?, role = ? WHERE id = ?",
                (username, full_name, role, user_id),
            )
            log_audit(conn, "EDIT_STAFF_USER", "user", user_id,
                      f"username={username} role={role}")
            conn.commit()
        except IntegrityError:
            conn.rollback()
            conn.close()
            flash("That username already belongs to another account.", "error")
            return redirect(url_for("edit_user", user_id=user_id))
        conn.close()
        if user_id == session.get("user_id"):
            session["username"] = username
            session["full_name"] = full_name
            session["role"] = role
        flash(f"Staff account for {full_name} was updated.", "success")
        return redirect(url_for("manage_users"))

    conn.close()
    return render_template("staff_user_edit.html", user=user, roles=roles)


@app.route("/users/<int:user_id>/delete", methods=["POST"])
def delete_user(user_id):
    if user_id == session.get("user_id"):
        flash("You cannot delete the account you are currently using.", "error")
        return redirect(url_for("manage_users"))

    conn = get_db()
    user = conn.execute(
        "SELECT id, username, full_name, role FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if not user:
        conn.close()
        flash("Staff account not found.", "error")
        return redirect(url_for("manage_users"))
    if user["role"] == "admin":
        admin_count = conn.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'admin'"
        ).fetchone()[0]
        if admin_count <= 1:
            conn.close()
            flash("The last administrator account cannot be deleted.", "error")
            return redirect(url_for("manage_users"))

    log_audit(conn, "DELETE_STAFF_USER", "user", user_id,
              f"username={user['username']} full_name={user['full_name']}")
    tables = {
        row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    if "admission_applications" in tables:
        conn.execute(
            "UPDATE admission_applications SET created_by = NULL WHERE created_by = ?",
            (user_id,),
        )
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()
    flash(f"Staff account for {user['full_name']} was deleted.", "success")
    return redirect(url_for("manage_users"))


@app.route("/users/<int:user_id>/reset-password", methods=["POST"])
def reset_user_password(user_id):
    if user_id == session.get("user_id"):
        flash("Use Change Password to update your own password.", "error")
        return redirect(url_for("manage_users"))
    conn = get_db()
    user = conn.execute("SELECT id, username, full_name FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user:
        conn.close()
        flash("User not found.", "error")
        return redirect(url_for("manage_users"))
    temp_password = generate_temp_password(10)
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(temp_password), user_id))
    log_audit(conn, "RESET_STAFF_PASSWORD", "user", user_id, user["username"])
    conn.commit()
    conn.close()
    flash(f"Temporary password for {user['full_name']}: {temp_password}", "success")
    return redirect(url_for("manage_users"))


@app.route("/photos/<path:filename>")
def serve_photo(filename):
    return send_from_directory(PHOTO_DIR, filename)

app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 8 MB, including Excel uploads


# ---------------- Dashboard with Filters ----------------

@app.route("/")
def dashboard():
    conn = get_db()
    level_filter = request.args.get("level", "").strip()
    res_filter = request.args.get("residence", "").strip()
    class_filter = request.args.get("class", "").strip()
    type_filter = request.args.get("type", "").strip()
    search = request.args.get("q", "").strip()[:100]
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1
    per_page = 50

    sql = "SELECT * FROM students WHERE 1=1"
    params = []
    if level_filter:
        sql += " AND level = ?"
        params.append(level_filter)
    if res_filter:
        sql += " AND residence = ?"
        params.append(res_filter)
    if class_filter:
        sql += " AND class_name = ?"
        params.append(class_filter)
    if type_filter:
        sql += " AND student_type = ?"
        params.append(type_filter)
    if search:
        sql += " AND (full_name LIKE ? OR reg_no LIKE ? OR guardian_phone LIKE ?)"
        params.extend([f"%{search}%"] * 3)
    total_filtered = conn.execute("SELECT COUNT(*) FROM students WHERE 1=1" + sql.split("WHERE 1=1", 1)[1], params).fetchone()[0]
    sql += " ORDER BY level, class_name, stream, full_name"
    sql += " LIMIT ? OFFSET ?"
    page_params = params + [per_page, (page - 1) * per_page]
    students = sorted(conn.execute(sql, page_params).fetchall(), key=lambda s: (ps.sort_key_class(s['class_name']), s['stream'] or '', s['full_name'] or ''))
    all_students = conn.execute(
        "SELECT DISTINCT class_name FROM students ORDER BY class_name"
    ).fetchall()
    counts = conn.execute("""
        SELECT COUNT(*) AS total,
               COUNT(*) FILTER (WHERE status = 'Active') AS active,
               COUNT(*) FILTER (WHERE student_type = 'Newcomer') AS newcomers,
               COUNT(*) FILTER (WHERE student_type = 'Ongoing') AS ongoing,
               COUNT(*) FILTER (WHERE level = 'Nursery') AS nursery,
               COUNT(*) FILTER (WHERE level = 'Lower Primary') AS olevel,
               COUNT(*) FILTER (WHERE level = 'Upper Primary') AS alevel,
               COUNT(*) FILTER (WHERE residence = 'Day') AS day,
               COUNT(*) FILTER (WHERE residence = 'Boarding') AS boarding,
               COUNT(*) FILTER (WHERE status = 'Active' AND gender = 'Male') AS male,
               COUNT(*) FILTER (WHERE status = 'Active' AND gender = 'Female') AS female,
               COUNT(*) FILTER (
                   WHERE status = 'Active' AND COALESCE(gender, '') NOT IN ('Male', 'Female')
               ) AS gender_unrecorded,
               COUNT(*) FILTER (WHERE status = 'Active' AND religion = 'Christian') AS christian,
               COUNT(*) FILTER (WHERE status = 'Active' AND religion = 'Muslim') AS muslim,
               COUNT(*) FILTER (
                   WHERE status = 'Active' AND COALESCE(religion, '') NOT IN ('Christian', 'Muslim')
               ) AS religion_unrecorded
        FROM students
    """).fetchone()
    admission_term = request.args.get("admission_term", "Term 1").strip()
    if admission_term not in ADMISSION_TERMS:
        admission_term = "Term 1"
    year_rows = conn.execute(
        "SELECT DISTINCT admission_year FROM students "
        "WHERE admission_year IS NOT NULL ORDER BY admission_year DESC"
    ).fetchall()
    admission_years = sorted(
        {date.today().year, *(row["admission_year"] for row in year_rows)},
        reverse=True,
    )
    try:
        admission_year = int(request.args.get("admission_year", date.today().year))
    except ValueError:
        admission_year = date.today().year
    if admission_year < 2000 or admission_year > 2100:
        admission_year = date.today().year
    counts["newcomers_in_period"] = conn.execute(
        "SELECT COUNT(*) FROM students "
        "WHERE admission_term = ? AND admission_year = ?",
        (admission_term, admission_year),
    ).fetchone()[0]
    classes = sorted(set(ps.ALL_PRIMARY_CLASSES) | {row["class_name"] for row in all_students}, key=ps.sort_key_class)
    conn.close()

    page_args = request.args.to_dict()
    page_args["page"] = str(max(1, page - 1))
    previous_url = url_for("dashboard", **page_args)
    page_args["page"] = str(min(max(1, (total_filtered + per_page - 1) // per_page), page + 1))
    next_url = url_for("dashboard", **page_args)
    return render_template(
        "dashboard.html",
        students=students,
        counts=counts,
        classes=classes,
        level_filter=level_filter,
        res_filter=res_filter,
        class_filter=class_filter,
        type_filter=type_filter,
        admission_term=admission_term,
        admission_year=admission_year,
        admission_years=admission_years,
        search=search,
        page=page,
        per_page=per_page,
        total_filtered=total_filtered,
        total_pages=max(1, (total_filtered + per_page - 1) // per_page),
        previous_url=previous_url,
        next_url=next_url,
    )


# ---------------- Register Student ----------------

@app.route("/register", methods=["GET", "POST"])
def register_student():
    conn = get_db()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        age_raw = request.form.get("age", "").strip()
        gender = request.form.get("gender", "").strip()
        if not gender:
            gender = suggest_gender_from_name(full_name, existing_name_gender_map(conn))
        class_name = request.form.get("class_name", "").strip()
        stream = request.form.get("stream", "").strip() or "Main"
        level = request.form.get("level", "").strip() or infer_level(class_name)
        residence = request.form.get("residence", "Day").strip() or "Day"
        previous_school = request.form.get("previous_school", "").strip()
        student_type = request.form.get("student_type", "Newcomer").strip()
        guardian_name = request.form.get("guardian_name", "").strip()
        guardian_phone = request.form.get("guardian_phone", "").strip()
        guardian_email = request.form.get("guardian_email", "").strip()
        lin_val = request.form.get("lin", "").strip()
        religion = request.form.get("religion", "").strip()
        admission_term = request.form.get("admission_term", "").strip()
        admission_year_raw = request.form.get("admission_year", "").strip()

        if not full_name or not class_name:
            conn.close()
            flash("Full Name and Class are required.", "error")
            return redirect(url_for("register_student"))

        if class_name not in ps.ALL_PRIMARY_CLASSES or level != infer_level(class_name):
            conn.close()
            flash("Select a valid primary class and matching level.", "error")
            return redirect(url_for("register_student"))
        if gender not in {"", "Male", "Female"} or residence not in {"Day", "Boarding"} or student_type not in {"Newcomer", "Ongoing"}:
            conn.close()
            flash("Select valid gender, residence, and student type values.", "error")
            return redirect(url_for("register_student"))
        if age_raw and (not age_raw.isdigit() or not 3 <= int(age_raw) <= 30):
            conn.close()
            flash("Age must be a whole number from 3 to 30.", "error")
            return redirect(url_for("register_student"))

        if religion not in RELIGIONS:
            conn.close()
            flash("Select Christian or Muslim, or leave religion unrecorded.", "error")
            return redirect(url_for("register_student"))

        try:
            admission_term, admission_year = parse_admission_period(
                student_type, admission_term, admission_year_raw
            )
        except ValueError as error:
            conn.close()
            flash(str(error), "error")
            return redirect(url_for("register_student"))

        age = int(age_raw) if age_raw else 0

        reg_no = generate_reg_no(conn)
        temp_password = generate_temp_password()

        photo = request.files.get("photo")
        photo_filename = ""
        if photo and photo.filename:
            ext = os.path.splitext(photo.filename)[1].lower()
            if ext not in ALLOWED_EXT:
                conn.close()
                flash("Photo must be JPG, PNG, or WEBP.", "error")
                return redirect(url_for("register_student"))
            safe_reg = reg_no.replace("/", "_")
            photo_filename = f"{safe_reg}{ext}"
            photo.save(os.path.join(PHOTO_DIR, photo_filename))

        cur = conn.execute(
            """INSERT INTO students
               (reg_no, full_name, age, gender, class_name, stream, level, residence,
                previous_school, student_type, photo_filename, password_hash,
                guardian_name, guardian_phone, guardian_email,
                religion, admission_term, admission_year)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
            (
                reg_no, full_name, age, gender, class_name, stream, level, residence,
                previous_school, student_type, photo_filename,
                generate_password_hash(temp_password),
                guardian_name, guardian_phone, guardian_email,
                religion, admission_term, admission_year,
            ),
        )
        student_id = cur.lastrowid
        ps.ensure_primary_schema(conn)
        if lin_val and student_id:
            conn.execute("UPDATE students SET lin = ? WHERE id = ?", (lin_val, student_id))
        academic_term = admission_term or "Term 1"
        # Auto-sync straight to Academic System (initial report row + primary subject enrollments)
        try:
            conn.execute(
                """INSERT INTO academic_reports
                   (student_id, term, total_marks, average_marks, grade, aggregate, division, position, out_of, published, updated_at)
                   VALUES (?, ?, 0, 0, '—', 0, ?, 0, 0, 0, CURRENT_TIMESTAMP)
                   ON CONFLICT(student_id, term) DO NOTHING""",
                (student_id, academic_term, "N/A" if ps.is_lower_primary(class_name) or ps.is_nursery(class_name) else "Ungraded"),
            )
            for sub in ps.subject_names_for_class(class_name):
                conn.execute(
                    """INSERT OR IGNORE INTO subject_enrollments (student_id, subject_name, class_name, term)
                       VALUES (?, ?, ?, ?)""",
                    (student_id, sub, class_name, academic_term),
                )
        except Exception:
            pass
        log_audit(conn, "REGISTER_STUDENT", "student", student_id, f"{reg_no} {full_name} {level} {residence}")
        conn.commit()
        conn.close()

        flash(
            f"Student registered! Reg No: {reg_no} | Portal Password: {temp_password} "
            f"| Level: {level} | Residence: {residence} | Synced to Academic System ({class_name} {stream}, {academic_term}).",
            "success",
        )
        return redirect(url_for("dashboard"))

    name_gender_map = existing_name_gender_map(conn)
    conn.close()
    return render_template("register.html", current_year=date.today().year,
                           classes=ps.ALL_PRIMARY_CLASSES, name_gender_map=name_gender_map)


EXCEL_STUDENT_COLUMNS = [
    "Full Name*", "Class*", "Stream", "Age", "Gender", "Religion",
    "Residence", "Student Type", "Previous School", "Admission Term",
    "Admission Year", "Guardian Name", "Guardian Phone", "Guardian Email", "LIN",
]


def _excel_text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _normalize_excel_header(value):
    key = "".join(ch.lower() if ch.isalnum() else "_" for ch in _excel_text(value))
    key = "_".join(part for part in key.split("_") if part)
    aliases = {
        "name": "full_name", "student_name": "full_name", "full_name": "full_name",
        "class": "class_name", "class_name": "class_name",
        "stream": "stream", "age": "age", "gender": "gender",
        "religion": "religion", "residence": "residence",
        "student_type": "student_type", "type": "student_type",
        "previous_school": "previous_school", "admission_term": "admission_term",
        "term": "admission_term", "admission_year": "admission_year", "year": "admission_year",
        "guardian_name": "guardian_name", "parent_guardian_name": "guardian_name",
        "guardian_phone": "guardian_phone", "parent_guardian_phone": "guardian_phone",
        "guardian_email": "guardian_email", "parent_guardian_email": "guardian_email",
        "lin": "lin", "learners_id_number": "lin",
    }
    return aliases.get(key, key)


def _student_import_template():
    from openpyxl import Workbook
    from openpyxl.styles import Font

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Students"
    sheet.append(EXCEL_STUDENT_COLUMNS)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:{chr(64 + len(EXCEL_STUDENT_COLUMNS))}1"
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for col, width in enumerate([26, 14, 14, 10, 12, 14, 16, 16, 24, 18, 16, 24, 20, 28, 20], start=1):
        sheet.column_dimensions[chr(64 + col)].width = width
    instructions = workbook.create_sheet("Instructions")
    instructions.append(["Bulk student upload"])
    instructions.append(["Fill in one student per row on the Students sheet, then save as .xlsx and upload it."])
    instructions.append(["Required: Full Name and Class. Stream defaults to Main; Residence defaults to Day; Student Type defaults to Ongoing."])
    instructions.append(["Class values: Baby Class, Middle Class, Top Class, P.1, P.2, P.3, P.4, P.5, P.6, P.7. Level is assigned automatically from Class."])
    instructions.append(["Gender: Male or Female. Religion: Christian or Muslim. Residence: Day or Boarding."])
    instructions.append(["For Newcomer students, include Admission Term (Term 1/2/3) and Admission Year."])
    instructions.append(["Rows with validation errors stop the whole upload; no students will be added until corrected."])
    instructions.append(["After a successful upload, the downloaded workbook contains each student's Reg No and one-time portal password."])
    instructions.column_dimensions["A"].width = 110
    for cell in instructions[1]:
        cell.font = Font(bold=True)
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output


@app.route("/students/import/template.xlsx")
def download_student_import_template():
    try:
        template = _student_import_template()
    except ImportError:
        flash("Excel upload needs the openpyxl package. Install the updated Student Management requirements, then restart the app.", "error")
        return redirect(url_for("register_student"))
    return send_file(template, as_attachment=True,
                     download_name="student_upload_template.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/students/import", methods=["POST"])
def import_students_excel():
    uploaded = request.files.get("student_file")
    if not uploaded or not uploaded.filename:
        flash("Choose an Excel workbook (.xlsx) to upload.", "error")
        return redirect(url_for("register_student"))
    if not uploaded.filename.lower().endswith(".xlsx"):
        flash("Please save the workbook as .xlsx and upload it again.", "error")
        return redirect(url_for("register_student"))

    workbook_bytes = uploaded.read()
    try:
        from openpyxl import Workbook, load_workbook
        from openpyxl.styles import Font
        from openpyxl.utils.exceptions import InvalidFileException
    except ImportError:
        flash("Excel upload needs the openpyxl package. Install the updated Student Management requirements, then restart the app.", "error")
        return redirect(url_for("register_student"))

    try:
        workbook = load_workbook(BytesIO(workbook_bytes), read_only=True, data_only=True)
        sheet = workbook["Students"] if "Students" in workbook.sheetnames else workbook.active
        rows = sheet.iter_rows(values_only=True)
        header_row = next(rows, None)
        if not header_row:
            raise ValueError("The workbook is empty.")
        headers = [_normalize_excel_header(value) for value in header_row]
        if len(headers) != len(set(h for h in headers if h)):
            raise ValueError("The header row has duplicate column names.")
        missing_headers = {"full_name", "class_name"} - set(headers)
        if missing_headers:
            raise ValueError("The workbook must include Full Name and Class columns.")

        parsed = []
        errors = []
        lookup_conn = get_db()
        try:
            name_gender_map = existing_name_gender_map(lookup_conn)
        finally:
            lookup_conn.close()
        for excel_row, values in enumerate(rows, start=2):
            if not any(value not in (None, "") for value in values):
                continue
            if len(parsed) + len(errors) >= 500:
                errors.append(f"Row {excel_row}: maximum upload size is 500 students.")
                break
            record = {header: _excel_text(values[i] if i < len(values) else None)
                      for i, header in enumerate(headers) if header}
            full_name = record.get("full_name", "").strip()
            class_raw = record.get("class_name", "").strip()
            class_key = "".join(ch for ch in class_raw.upper() if ch.isalnum())
            class_lookup = {"".join(ch for ch in value.upper() if ch.isalnum()): value
                            for value in ps.ALL_PRIMARY_CLASSES}
            class_lookup.update({"P1": "P.1", "P2": "P.2", "P3": "P.3", "P4": "P.4",
                                 "P5": "P.5", "P6": "P.6", "P7": "P.7"})
            class_name = class_lookup.get(class_key, class_raw)
            stream = record.get("stream", "").strip() or "Main"
            age_raw = record.get("age", "").strip()
            gender = record.get("gender", "").strip().title()
            if not gender:
                gender = suggest_gender_from_name(full_name, name_gender_map)
            religion = record.get("religion", "").strip().title()
            residence = record.get("residence", "").strip().title() or "Day"
            if residence == "Day Scholar":
                residence = "Day"
            if residence == "Boarding Student":
                residence = "Boarding"
            student_type = record.get("student_type", "").strip().title() or "Ongoing"
            if student_type in {"Continuing", "Existing"}:
                student_type = "Ongoing"
            row_errors = []
            if not full_name:
                row_errors.append("Full Name is required")
            if class_name not in ps.ALL_PRIMARY_CLASSES:
                row_errors.append("Class must be Baby Class, Middle Class, Top Class, or P.1 through P.7")
            if gender not in {"", "Male", "Female"}:
                row_errors.append("Gender must be Male or Female")
            if religion not in RELIGIONS:
                row_errors.append("Religion must be Christian or Muslim")
            if residence not in {"Day", "Boarding"}:
                row_errors.append("Residence must be Day or Boarding")
            if student_type not in {"Newcomer", "Ongoing"}:
                row_errors.append("Student Type must be Newcomer or Ongoing")
            age = 0
            if age_raw:
                try:
                    age_number = float(age_raw)
                    if not age_number.is_integer() or not 3 <= age_number <= 30:
                        raise ValueError
                    age = int(age_number)
                except ValueError:
                    row_errors.append("Age must be a whole number from 3 to 30")
            try:
                term, admission_year = parse_admission_period(
                    student_type, record.get("admission_term", "").strip(),
                    record.get("admission_year", "").strip(),
                )
            except ValueError as error:
                row_errors.append(str(error))
                term, admission_year = None, None
            if row_errors:
                errors.append(f"Row {excel_row}: " + "; ".join(row_errors))
                continue
            parsed.append({
                "excel_row": excel_row, "full_name": full_name, "age": age,
                "gender": gender, "class_name": class_name, "stream": stream,
                "level": infer_level(class_name), "residence": residence,
                "student_type": student_type, "previous_school": record.get("previous_school", ""),
                "religion": religion, "term": term, "admission_year": admission_year,
                "guardian_name": record.get("guardian_name", ""),
                "guardian_phone": record.get("guardian_phone", ""),
                "guardian_email": record.get("guardian_email", ""),
                "lin": record.get("lin", ""),
            })
        workbook.close()
    except (BadZipFile, InvalidFileException, OSError, ValueError) as error:
        flash(f"Could not read this Excel workbook: {error}", "error")
        return redirect(url_for("register_student"))

    if not parsed and not errors:
        errors.append("The Students sheet does not contain any student rows.")
    if errors:
        preview = " | ".join(errors[:8])
        if len(errors) > 8:
            preview += f" | plus {len(errors) - 8} more row error(s)"
        flash(f"No students were imported. Fix these issues and upload again: {preview}", "error")
        return redirect(url_for("register_student"))

    archive_path = None
    try:
        archive_dir = Path(ROOT_DIR) / "backups" / "student_imports"
        archive_dir.mkdir(parents=True, exist_ok=True)
        original_name = secure_filename(uploaded.filename) or "students.xlsx"
        archive_name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(4)}_{original_name}"
        archive_path = archive_dir / archive_name
        archive_path.write_bytes(workbook_bytes)
    except OSError:
        app.logger.exception("Could not archive uploaded student workbook")
        flash("The student list could not be backed up, so no students were imported. Check the backups folder and try again.", "error")
        return redirect(url_for("register_student"))

    conn = get_db()
    credentials = []
    try:
        ps.ensure_primary_schema(conn)
        for student in parsed:
            reg_no = generate_reg_no(conn)
            temp_password = generate_temp_password()
            cursor = conn.execute(
                """INSERT INTO students
                   (reg_no, full_name, age, gender, class_name, stream, level, residence,
                    previous_school, student_type, password_hash, guardian_name,
                    guardian_phone, guardian_email, religion, admission_term, admission_year)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
                (reg_no, student["full_name"], student["age"], student["gender"],
                 student["class_name"], student["stream"], student["level"], student["residence"],
                 student["previous_school"], student["student_type"],
                 generate_password_hash(temp_password), student["guardian_name"],
                 student["guardian_phone"], student["guardian_email"], student["religion"],
                 student["term"], student["admission_year"]),
            )
            student_id = cursor.lastrowid
            if student["lin"]:
                conn.execute("UPDATE students SET lin = ? WHERE id = ?", (student["lin"], student_id))
            academic_term = student["term"] or "Term 1"
            try:
                conn.execute(
                    """INSERT INTO academic_reports
                       (student_id, term, total_marks, average_marks, grade, aggregate, division,
                        position, out_of, published, updated_at)
                       VALUES (?, ?, 0, 0, '—', 0, ?, 0, 0, 0, CURRENT_TIMESTAMP)
                       ON CONFLICT(student_id, term) DO NOTHING""",
                    (student_id, academic_term,
                     "N/A" if ps.is_lower_primary(student["class_name"]) or ps.is_nursery(student["class_name"]) else "Ungraded"),
                )
                for subject in ps.subject_names_for_class(student["class_name"]):
                    conn.execute(
                        "INSERT OR IGNORE INTO subject_enrollments (student_id, subject_name, class_name, term) VALUES (?, ?, ?, ?)",
                        (student_id, subject, student["class_name"], academic_term),
                    )
            except Exception:
                pass
            log_audit(conn, "REGISTER_STUDENT", "student", student_id,
                      f"{reg_no} {student['full_name']} {student['level']} {student['residence']} (Excel import)")
            credentials.append((reg_no, temp_password, student))
        conn.commit()
    except Exception:
        conn.rollback()
        app.logger.exception("Bulk student import failed")
        flash("The upload failed before completion; no students were added. Please check the workbook and try again.", "error")
        return redirect(url_for("register_student"))
    finally:
        conn.close()

    result = Workbook()
    sheet = result.active
    sheet.title = "Portal Credentials"
    sheet.append(["Reg No", "Temporary Portal Password", "Full Name", "Class", "Stream"])
    for reg_no, password, student in credentials:
        sheet.append([reg_no, password, student["full_name"], student["class_name"], student["stream"]])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:E{len(credentials) + 1}"
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for column, width in {"A": 22, "B": 26, "C": 30, "D": 14, "E": 16}.items():
        sheet.column_dimensions[column].width = width
    instructions = result.create_sheet("Read Me")
    instructions.append([f"Upload complete: {len(credentials)} student(s) registered."])
    instructions.append(["Keep this workbook private. Temporary portal passwords are shown only here and cannot be recovered later."])
    instructions.column_dimensions["A"].width = 105
    output = BytesIO()
    result.save(output)
    output.seek(0)
    return send_file(
        output, as_attachment=True, download_name="student_portal_credentials.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/student/<int:student_id>/reset-password", methods=["POST"])
def reset_student_password(student_id):
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    new_pw = generate_temp_password()
    conn.execute(
        "UPDATE students SET password_hash = ? WHERE id = ?",
        (generate_password_hash(new_pw), student_id),
    )
    log_audit(conn, "RESET_PASSWORD", "student", student_id, student["reg_no"])
    conn.commit()
    conn.close()

    flash(f"Password reset for {student['full_name']} ({student['reg_no']}): {new_pw}", "success")
    return redirect(url_for("dashboard"))


# ---------------- Standard Registrar Features ----------------

STUDENT_STATUSES = ("Active", "Transferred", "Suspended", "Graduated", "Withdrawn")


@app.route("/student/<int:student_id>")
def student_profile(student_id):
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    reports = conn.execute(
        "SELECT * FROM academic_reports WHERE student_id = ? ORDER BY term DESC, updated_at DESC",
        (student_id,),
    ).fetchall()
    att = conn.execute(
        """SELECT COUNT(*) AS total,
                  SUM(CASE WHEN status IN ('Present','Late') THEN 1 ELSE 0 END) AS attended
           FROM attendance_records WHERE student_id = ?""",
        (student_id,),
    ).fetchone()
    att_total = int(att["total"] or 0) if att else 0
    att_attended = int(att["attended"] or 0) if att else 0
    att_rate = round(100.0 * att_attended / att_total, 1) if att_total else None
    conn.close()

    return render_template(
        "student_profile.html",
        student=student,
        reports=reports,
        att_total=att_total,
        att_attended=att_attended,
        att_rate=att_rate,
        statuses=STUDENT_STATUSES,
    )


@app.route("/audit")
def audit_history():
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1
    per_page = 100
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM audit_log ORDER BY id DESC LIMIT ? OFFSET ?",
        (per_page, (page - 1) * per_page),
    ).fetchall()
    conn.close()
    return render_template("audit.html", rows=rows, page=page, has_next=len(rows) == per_page)


@app.route("/student/<int:student_id>/edit", methods=["GET", "POST"])
def edit_student(student_id):
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        age_raw = request.form.get("age", "").strip()
        gender = request.form.get("gender", "").strip()
        if not gender:
            gender = suggest_gender_from_name(full_name, existing_name_gender_map(conn))
        class_name = request.form.get("class_name", student["class_name"]).strip()
        stream = request.form.get("stream", student["stream"]).strip() or "Main"
        residence = request.form.get("residence", student["residence"]).strip() or "Day"
        student_type = request.form.get("student_type", student["student_type"]).strip() or "Ongoing"
        previous_school = request.form.get("previous_school", "").strip()
        guardian_name = request.form.get("guardian_name", "").strip()
        guardian_phone = request.form.get("guardian_phone", "").strip()
        guardian_email = request.form.get("guardian_email", "").strip()
        religion = request.form.get("religion", "").strip()
        lin = request.form.get("lin", "").strip()
        level = ps.level_for_class(class_name)

        if not full_name:
            conn.close()
            flash("Student full name is required.", "error")
            return redirect(url_for("edit_student", student_id=student_id))

        if class_name not in ps.ALL_PRIMARY_CLASSES or gender not in {"", "Male", "Female"}:
            conn.close()
            flash("Select a valid class and gender.", "error")
            return redirect(url_for("edit_student", student_id=student_id))
        if residence not in {"Day", "Boarding"} or student_type not in {"Newcomer", "Ongoing"} or religion not in RELIGIONS:
            conn.close()
            flash("Select valid residence, student type, and religion values.", "error")
            return redirect(url_for("edit_student", student_id=student_id))
        if age_raw and (not age_raw.isdigit() or not 3 <= int(age_raw) <= 30):
            conn.close()
            flash("Age must be a whole number from 3 to 30.", "error")
            return redirect(url_for("edit_student", student_id=student_id))

        age = int(age_raw) if age_raw else 0

        photo_filename = student["photo_filename"] or ""
        photo = request.files.get("photo")
        if photo and photo.filename:
            ext = os.path.splitext(photo.filename)[1].lower()
            if ext not in ALLOWED_EXT:
                conn.close()
                flash("Photo must be JPG, PNG, or WEBP.", "error")
                return redirect(url_for("edit_student", student_id=student_id))
            safe_reg = student["reg_no"].replace("/", "_")
            photo_filename = f"{safe_reg}{ext}"
            photo.save(os.path.join(PHOTO_DIR, photo_filename))

        conn.execute(
            """UPDATE students
               SET full_name=?, age=?, gender=?, class_name=?, stream=?, level=?, lin=?,
                   residence=?, student_type=?, previous_school=?,
                   guardian_name=?, guardian_phone=?, guardian_email=?, religion=?,
                   photo_filename=?
               WHERE id=?""",
            (
                full_name, age, gender, class_name, stream, level, lin,
                residence, student_type, previous_school,
                guardian_name, guardian_phone, guardian_email, religion,
                photo_filename, student_id,
            ),
        )
        log_audit(conn, "EDIT_STUDENT", "student", student_id, f"{student['reg_no']} {full_name} {class_name} {stream}")
        conn.commit()
        conn.close()
        flash(f"Updated profile for {full_name}. Changes are now live across all portals.", "success")
        return redirect(url_for("student_profile", student_id=student_id))

    conn.close()
    return render_template("student_edit.html", student=student, classes=ps.ALL_PRIMARY_CLASSES)


@app.route("/student/<int:student_id>/status", methods=["POST"])
def update_student_status(student_id):
    new_status = request.form.get("status", "Active").strip()
    leave_reason = request.form.get("leave_reason", "").strip()
    leave_date = request.form.get("leave_date", "").strip() or ("" if new_status == "Active" else date.today().isoformat())
    if new_status not in STUDENT_STATUSES:
        flash("Invalid status value.", "error")
        return redirect(url_for("student_profile", student_id=student_id))

    conn = get_db()
    student = conn.execute("SELECT id, reg_no, full_name FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    conn.execute(
        "UPDATE students SET status = ?, leave_reason = ?, leave_date = ? WHERE id = ?",
        (new_status, leave_reason, leave_date, student_id),
    )
    log_audit(conn, "STUDENT_STATUS", "student", student_id, f"{student['reg_no']} -> {new_status} ({leave_reason})")
    conn.commit()
    conn.close()
    flash(f"{student['full_name']} status updated to {new_status}.", "success")
    return redirect(url_for("student_profile", student_id=student_id))


@app.route("/student/<int:student_id>/transcript")
def student_transcript(student_id):
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    reports = conn.execute(
        "SELECT * FROM academic_reports WHERE student_id = ? ORDER BY term ASC",
        (student_id,),
    ).fetchall()
    results = conn.execute(
        "SELECT * FROM results WHERE student_id = ? ORDER BY term ASC, subject ASC",
        (student_id,),
    ).fetchall()
    grouped = {}
    for r in results:
        grouped.setdefault(r["term"], []).append(r)
    overall_avg = round(sum(float(r["marks"] or 0) for r in results) / len(results), 2) if results else 0
    conn.close()

    return render_template(
        "student_transcript.html",
        student=student,
        reports=reports,
        grouped=grouped,
        overall_avg=overall_avg,
        generated_on=date.today().isoformat(),
    )


@app.route("/export/students.csv")
def export_students_csv():
    conn = get_db()
    rows = conn.execute(
        """SELECT reg_no, full_name, age, gender, religion, level, class_name,
                  stream, residence, student_type, guardian_name, guardian_phone,
                  guardian_email, admission_term, admission_year, status, created_at
           FROM students
           ORDER BY class_name, stream, full_name"""
    ).fetchall()
    conn.close()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Reg No", "Full Name", "Age", "Gender", "Religion", "Level",
        "Class", "Stream", "Residence", "Type", "Guardian Name", "Guardian Phone",
        "Guardian Email", "Admission Term", "Admission Year", "Status", "Registered At",
    ])
    for r in rows:
        writer.writerow([r[k] for k in (
            "reg_no", "full_name", "age", "gender", "religion", "level",
            "class_name", "stream", "residence", "student_type", "guardian_name",
            "guardian_phone", "guardian_email", "admission_term", "admission_year",
            "status", "created_at",
        )])
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=kapeeka_students_{date.today().isoformat()}.csv"},
    )

@app.route("/student/<int:student_id>/delete", methods=["POST"])
def delete_student(student_id):
    if session.get("role") not in {"admin", "head_teacher", "registrar", "academic"}:
        flash("You do not have permission to delete students.", "error")
        return redirect(url_for("dashboard"))

    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    reg_no = student["reg_no"]
    full_name = student["full_name"]
    photo_filename = student["photo_filename"] or ""

    # Clean up related records across all tables referencing student_id
    child_tables = [
        "absence_alerts",
        "academic_reports",
        "assignment_submissions",
        "attendance_records",
        "fee_payments",
        "payment_plans",
        "invoices",
        "quiz_attempts",
        "results",
        "scholarship_awards",
        "subject_enrollments",
    ]
    existing_tables = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    for tbl in child_tables:
        if tbl in existing_tables:
            try:
                conn.execute(f"DELETE FROM {tbl} WHERE student_id = ?", (student_id,))
            except Exception:
                pass
    if "admission_applications" in existing_tables:
        try:
            conn.execute("UPDATE admission_applications SET student_id = NULL WHERE student_id = ?", (student_id,))
        except Exception:
            pass

    conn.execute("DELETE FROM students WHERE id = ?", (student_id,))
    log_audit(conn, "DELETE_STUDENT", "student", student_id, f"Deleted {reg_no} ({full_name})")
    conn.commit()
    conn.close()

    if photo_filename:
        photo_path = os.path.join(PHOTO_DIR, photo_filename)
        if os.path.exists(photo_path):
            try:
                os.remove(photo_path)
            except OSError:
                pass

    flash(f"Deleted student {full_name} ({reg_no}) and their related records.", "success")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5003, debug=False)
