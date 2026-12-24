from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory
)
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os
import random
import string
from datetime import date

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "sms-master-secret-key")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
DB_PATH = os.path.join(ROOT_DIR, "kapeeka.db")
PHOTO_DIR = os.path.join(ROOT_DIR, "shared_photos")

os.makedirs(PHOTO_DIR, exist_ok=True)

SCHOOL_NAME = "Kapeeka High School"
SCHOOL_MOTTO = "We Embrace Victory"
ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp"}


@app.context_processor
def inject_school():
    return dict(school_name=SCHOOL_NAME, school_motto=SCHOOL_MOTTO)


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def log_audit(conn, action, entity, entity_id, details=""):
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


def generate_temp_password(length=6):
    chars = string.ascii_letters + string.digits
    return "".join(random.choice(chars) for _ in range(length))


def infer_level(class_name):
    c = (class_name or "").upper().replace(" ", "")
    if "S.5" in c or "S.6" in c:
        return "A-Level"
    return "O-Level"


# ---------------- Auth ----------------

@app.before_request
def require_login():
    allowed = {"login", "static", "serve_photo"}
    if request.endpoint in allowed or request.endpoint is None:
        return
    if not session.get("user_id"):
        return redirect(url_for("login"))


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


@app.route("/photos/<path:filename>")
def serve_photo(filename):
    return send_from_directory(PHOTO_DIR, filename)

app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB


# ---------------- Dashboard with Filters ----------------

@app.route("/")
def dashboard():
    conn = get_db()
    level_filter = request.args.get("level", "").strip()
    res_filter = request.args.get("residence", "").strip()
    class_filter = request.args.get("class", "").strip()
    type_filter = request.args.get("type", "").strip()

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
    sql += " ORDER BY level, class_name, stream, full_name"

    students = conn.execute(sql, params).fetchall()
    all_students = conn.execute("SELECT level, residence, student_type, class_name FROM students").fetchall()

    counts = {
        "total": len(all_students),
        "newcomers": sum(1 for s in all_students if s["student_type"] == "Newcomer"),
        "ongoing": sum(1 for s in all_students if s["student_type"] == "Ongoing"),
        "olevel": sum(1 for s in all_students if s["level"] == "O-Level"),
        "alevel": sum(1 for s in all_students if s["level"] == "A-Level"),
        "day": sum(1 for s in all_students if s["residence"] == "Day"),
        "boarding": sum(1 for s in all_students if s["residence"] == "Boarding"),
    }
    classes = sorted({s["class_name"] for s in all_students})
    conn.close()

    return render_template(
        "dashboard.html",
        students=students,
        counts=counts,
        classes=classes,
        level_filter=level_filter,
        res_filter=res_filter,
        class_filter=class_filter,
        type_filter=type_filter,
    )


# ---------------- Register Student ----------------

@app.route("/register", methods=["GET", "POST"])
def register_student():
    conn = get_db()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        age_raw = request.form.get("age", "").strip()
        gender = request.form.get("gender", "").strip()
        class_name = request.form.get("class_name", "").strip()
        stream = request.form.get("stream", "").strip() or "Main"
        level = request.form.get("level", "").strip() or infer_level(class_name)
        residence = request.form.get("residence", "Day").strip() or "Day"
        pays_uniform = 1 if request.form.get("pays_uniform") == "1" else 0
        previous_school = request.form.get("previous_school", "").strip()
        student_type = request.form.get("student_type", "Newcomer").strip()

        if not full_name or not class_name:
            conn.close()
            flash("Full Name and Class are required.", "error")
            return redirect(url_for("register_student"))

        try:
            age = int(age_raw) if age_raw else 0
        except ValueError:
            age = 0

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
                pays_uniform, previous_school, student_type, photo_filename, password_hash)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                reg_no, full_name, age, gender, class_name, stream, level, residence,
                pays_uniform, previous_school, student_type, photo_filename,
                generate_password_hash(temp_password),
            ),
        )
        log_audit(conn, "REGISTER_STUDENT", "student", cur.lastrowid, f"{reg_no} {full_name} {level} {residence}")
        conn.commit()
        conn.close()

        flash(
            f"Student registered! Reg No: {reg_no} | Portal Password: {temp_password} "
            f"| Level: {level} | Residence: {residence}",
            "success",
        )
        return redirect(url_for("dashboard"))

    conn.close()
    return render_template("register.html")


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


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="127.0.0.1", port=5001, debug=debug_mode)