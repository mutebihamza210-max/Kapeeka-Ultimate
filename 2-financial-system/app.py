from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory, jsonify
)
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os
from datetime import date

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "finance-bursar-secret-key")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
DB_PATH = os.path.join(ROOT_DIR, "kapeeka.db")
PHOTO_DIR = os.path.join(ROOT_DIR, "shared_photos")

SCHOOL_NAME = "Kapeeka High School"
SCHOOL_MOTTO = "We Embrace Victory"


@app.context_processor
def inject_school():
    return dict(school_name=SCHOOL_NAME, school_motto=SCHOOL_MOTTO)


@app.template_filter("ugx")
def ugx_filter(value):
    return f"UGX {int(value or 0):,}"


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


def ensure_bursar_account():
    conn = get_db()
    row = conn.execute("SELECT id FROM users WHERE username = ?", ("bursar",)).fetchone()
    if not row:
        conn.execute(
            "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, ?)",
            ("bursar", generate_password_hash("bursar123"), "School Bursar", "bursar"),
        )
        conn.commit()
    conn.close()


def get_uniform_fee(conn):
    row = conn.execute("SELECT value FROM school_settings WHERE key='uniform_fee'").fetchone()
    return int(row["value"]) if row else 220000


def get_fee_structure(conn, level, residence):
    row = conn.execute(
        "SELECT * FROM fee_structures WHERE level=? AND residence=?",
        (level or "O-Level", residence or "Day"),
    ).fetchone()
    if not row:
        return {
            "level": level or "O-Level",
            "residence": residence or "Day",
            "tuition_fees": 0, "requirements": 0, "medical": 0,
            "practical": 0, "total_fees": 0,
        }
    return dict(row)


def get_student_finances(conn, student, term):
    """Calculate itemized school fees + optional Uniform (220,000 UGX)."""
    struct = get_fee_structure(conn, student["level"], student["residence"])
    total_fees = struct["total_fees"]

    # School fees paid for term
    paid = conn.execute("""
        SELECT COALESCE(SUM(amount), 0) AS paid
        FROM fee_payments
        WHERE student_id = ? AND term = ? AND COALESCE(fee_category, 'School Fees') = 'School Fees'
    """, (student["id"], term)).fetchone()["paid"]

    balance = total_fees - paid
    cleared = (total_fees > 0 and balance <= 0)

    # Uniform tracking
    uniform_fee = get_uniform_fee(conn)
    uniform_paid = conn.execute("""
        SELECT COALESCE(SUM(amount), 0) AS up
        FROM fee_payments
        WHERE student_id = ? AND fee_category = 'Uniform'
    """, (student["id"],)).fetchone()["up"]
    needs_uniform = bool(student["pays_uniform"])
    uniform_balance = max(0, uniform_fee - uniform_paid) if needs_uniform else 0
    uniform_cleared = (not needs_uniform) or (uniform_paid >= uniform_fee)

    return {
        "student": dict(student),
        "term": term,
        "structure": struct,
        "total_fees": total_fees,
        "paid": paid,
        "balance": balance,
        "cleared": cleared,
        "uniform_fee": uniform_fee,
        "needs_uniform": needs_uniform,
        "uniform_paid": uniform_paid,
        "uniform_balance": uniform_balance,
        "uniform_cleared": uniform_cleared,
    }


# ---------------- Auth ----------------

@app.before_request
def require_login():
    allowed = {"login", "static", "serve_photo", "api_fees_status"}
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
            flash(f"Welcome, {user['full_name']} ({user['role']}).", "success")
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


# ---------------- Dashboard / Filtered Students Fees ----------------

@app.route("/")
def dashboard():
    conn = get_db()
    term = request.args.get("term", "Term 1").strip() or "Term 1"
    class_filter = request.args.get("class", "").strip()
    level_filter = request.args.get("level", "").strip()
    res_filter = request.args.get("residence", "").strip()
    type_filter = request.args.get("type", "").strip()
    status_filter = request.args.get("status", "").strip()

    sql = "SELECT * FROM students WHERE 1=1"
    params = []
    if class_filter:
        sql += " AND class_name = ?"
        params.append(class_filter)
    if level_filter:
        sql += " AND level = ?"
        params.append(level_filter)
    if res_filter:
        sql += " AND residence = ?"
        params.append(res_filter)
    if type_filter:
        sql += " AND student_type = ?"
        params.append(type_filter)
    sql += " ORDER BY level, class_name, stream, full_name"

    students = conn.execute(sql, params).fetchall()

    rows = []
    total_expected = total_collected = 0
    cleared_count = defaulter_count = 0
    uniform_collected = 0

    for s in students:
        fin = get_student_finances(conn, s, term)
        total_expected += fin["total_fees"]
        total_collected += fin["paid"]
        uniform_collected += fin["uniform_paid"]
        if fin["cleared"]:
            cleared_count += 1
        else:
            defaulter_count += 1

        if status_filter == "Cleared" and not fin["cleared"]:
            continue
        if status_filter == "Defaulters" and fin["cleared"]:
            continue
        rows.append(fin)

    classes = [r["class_name"] for r in conn.execute(
        "SELECT DISTINCT class_name FROM students ORDER BY class_name"
    ).fetchall()]
    structures = conn.execute(
        "SELECT * FROM fee_structures ORDER BY level, residence"
    ).fetchall()
    uniform_fee = get_uniform_fee(conn)

    summary = {
        "term": term,
        "total_students": len(students),
        "total_expected": total_expected,
        "total_collected": total_collected,
        "total_outstanding": total_expected - total_collected,
        "cleared_count": cleared_count,
        "defaulter_count": defaulter_count,
        "uniform_collected": uniform_collected,
        "uniform_fee": uniform_fee,
    }
    conn.close()

    return render_template(
        "dashboard.html",
        rows=rows,
        summary=summary,
        classes=classes,
        structures=structures,
        selected_term=term,
        class_filter=class_filter,
        level_filter=level_filter,
        res_filter=res_filter,
        type_filter=type_filter,
        status_filter=status_filter,
    )


# ---------------- Assign Pay Code ----------------

@app.route("/student/<int:student_id>/pay-code", methods=["POST"])
def assign_pay_code(student_id):
    pay_code = request.form.get("pay_code", "").strip().upper()
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    if not pay_code:
        pay_code = "PAY-" + student["reg_no"].replace("/", "-")

    try:
        conn.execute("UPDATE students SET pay_code = ? WHERE id = ?", (pay_code, student_id))
        log_audit(conn, "ASSIGN_PAY_CODE", "student", student_id, f"{student['reg_no']} -> {pay_code}")
        conn.commit()
        flash(f"School Pay Code for {student['full_name']} set to {pay_code}.", "success")
    except sqlite3.IntegrityError:
        flash("That Pay Code is already assigned to another student.", "error")

    conn.close()
    return redirect(request.referrer or url_for("dashboard"))


# ---------------- Fee Structure View ----------------

@app.route("/class-fees")
def class_fees():
    conn = get_db()
    structures = conn.execute(
        "SELECT * FROM fee_structures ORDER BY level, residence"
    ).fetchall()
    uniform_fee = get_uniform_fee(conn)
    conn.close()
    return render_template("class_fees.html", structures=structures, uniform_fee=uniform_fee)


# ---------------- Student Fee Detail & Payments ----------------

@app.route("/student/<int:student_id>")
def student_fees(student_id):
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    term = request.args.get("term", "Term 1").strip() or "Term 1"
    fin = get_student_finances(conn, student, term)

    payments = conn.execute(
        """SELECT * FROM fee_payments
           WHERE student_id = ?
           ORDER BY date DESC, id DESC""",
        (student_id,),
    ).fetchall()

    conn.close()
    return render_template(
        "student_fees.html",
        fin=fin,
        payments=payments,
        today=date.today().isoformat(),
    )


@app.route("/student/<int:student_id>/pay", methods=["POST"])
def record_payment(student_id):
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    amount_raw = request.form.get("amount", "").strip()
    pay_date = request.form.get("date") or date.today().isoformat()
    term = request.form.get("term", "Term 1").strip() or "Term 1"
    method = request.form.get("method", "Cash").strip() or "Cash"
    receipt_no = request.form.get("receipt_no", "").strip() or None
    fee_category = request.form.get("fee_category", "School Fees").strip() or "School Fees"

    try:
        amount = int(amount_raw)
        if amount <= 0:
            raise ValueError
    except ValueError:
        conn.close()
        flash("Payment amount must be a positive whole number (UGX).", "error")
        return redirect(url_for("student_fees", student_id=student_id, term=term))

    try:
        conn.execute(
            """INSERT INTO fee_payments
               (student_id, amount, date, term, method, receipt_no, recorded_by, fee_category)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (student_id, amount, pay_date, term, method, receipt_no,
             session.get("full_name", "Bursar"), fee_category),
        )
        log_audit(conn, "RECORD_PAYMENT", "fee_payment", student_id,
                  f"{student['reg_no']} paid {amount} ({fee_category}) for {term}")
        conn.commit()
        flash(f"{fee_category} payment of UGX {amount:,} recorded for {student['full_name']}.", "success")
    except sqlite3.IntegrityError:
        flash("That receipt number has already been used.", "error")

    conn.close()
    return redirect(url_for("student_fees", student_id=student_id, term=term))


# ---------------- Defaulters (Newcomers vs Ongoing) ----------------

@app.route("/defaulters")
def defaulters():
    conn = get_db()
    term = request.args.get("term", "Term 1").strip() or "Term 1"
    level_filter = request.args.get("level", "").strip()
    res_filter = request.args.get("residence", "").strip()

    sql = "SELECT * FROM students WHERE 1=1"
    params = []
    if level_filter:
        sql += " AND level = ?"
        params.append(level_filter)
    if res_filter:
        sql += " AND residence = ?"
        params.append(res_filter)
    students = conn.execute(sql, params).fetchall()

    newcomers, ongoing = [], []
    total_new_owed = total_ongoing_owed = 0

    for s in students:
        fin = get_student_finances(conn, s, term)
        if not fin["cleared"]:
            if s["student_type"] == "Newcomer":
                newcomers.append(fin)
                total_new_owed += fin["balance"]
            else:
                ongoing.append(fin)
                total_ongoing_owed += fin["balance"]

    conn.close()
    return render_template(
        "defaulters.html",
        term=term,
        newcomers=newcomers,
        ongoing=ongoing,
        total_new_owed=total_new_owed,
        total_ongoing_owed=total_ongoing_owed,
    )


# ---------------- API for Portal & AMS ----------------

@app.route("/api/fees-status/<path:reg_no>")
def api_fees_status(reg_no):
    term = request.args.get("term", "Term 1").strip() or "Term 1"
    conn = get_db()
    student = conn.execute(
        "SELECT * FROM students WHERE UPPER(reg_no) = ?", (reg_no.upper(),)
    ).fetchone()
    if not student:
        conn.close()
        return jsonify({"error": "Student not found"}), 404

    fin = get_student_finances(conn, student, term)
    conn.close()
    return jsonify({
        "reg_no": student["reg_no"],
        "full_name": student["full_name"],
        "level": student["level"],
        "residence": student["residence"],
        "class_name": student["class_name"],
        "stream": student["stream"],
        "term": fin["term"],
        "structure": fin["structure"],
        "total_fees": fin["total_fees"],
        "paid": fin["paid"],
        "balance": fin["balance"],
        "cleared": fin["cleared"],
        "uniform_fee": fin["uniform_fee"],
        "needs_uniform": fin["needs_uniform"],
        "uniform_paid": fin["uniform_paid"],
        "uniform_balance": fin["uniform_balance"],
        "uniform_cleared": fin["uniform_cleared"],
    })

# ---------------- Printable Official Fee Receipt ----------------

@app.route("/receipt/<int:payment_id>")
def fee_receipt(payment_id):
    conn = get_db()
    p = conn.execute("""
        SELECT fp.*, s.reg_no, s.full_name, s.class_name, s.stream,
               s.level, s.residence, s.pays_uniform, s.photo_filename
        FROM fee_payments fp
        JOIN students s ON s.id = fp.student_id
        WHERE fp.id = ?
    """, (payment_id,)).fetchone()

    if not p:
        conn.close()
        flash("Payment not found.", "error")
        return redirect(url_for("dashboard"))

    category = p["fee_category"] or "School Fees"

    if category == "Uniform":
        uniform_fee = get_uniform_fee(conn)
        total_due = uniform_fee
        items = [{"name": "School Uniform", "amount": uniform_fee}]
        paid_to_date = conn.execute("""
            SELECT COALESCE(SUM(amount), 0) FROM fee_payments
            WHERE student_id = ? AND COALESCE(fee_category, 'School Fees') = 'Uniform'
              AND (date < ? OR (date = ? AND id <= ?))
        """, (p["student_id"], p["date"], p["date"], p["id"])).fetchone()[0]
        balance_after = max(0, total_due - paid_to_date)
    else:
        struct = get_fee_structure(conn, p["level"], p["residence"])
        total_due = struct["total_fees"]
        items = []
        if struct["tuition_fees"]:
            items.append({"name": "Tuition / School Fees", "amount": struct["tuition_fees"]})
        if struct["requirements"]:
            items.append({"name": "Requirements", "amount": struct["requirements"]})
        if struct["medical"]:
            items.append({"name": "Medical", "amount": struct["medical"]})
        if struct["practical"]:
            items.append({"name": "Practical Skills", "amount": struct["practical"]})

        paid_to_date = conn.execute("""
            SELECT COALESCE(SUM(amount), 0) FROM fee_payments
            WHERE student_id = ? AND term = ? AND COALESCE(fee_category, 'School Fees') = 'School Fees'
              AND (date < ? OR (date = ? AND id <= ?))
        """, (p["student_id"], p["term"], p["date"], p["date"], p["id"])).fetchone()[0]
        balance_after = total_due - paid_to_date

    conn.close()

    return render_template(
        "fee_receipt.html",
        p=p,
        category=category,
        items=items,
        total_due=total_due,
        paid_to_date=paid_to_date,
        balance_after=balance_after,
        printed_on=date.today().isoformat(),
    )

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="127.0.0.1", port=5001, debug=debug_mode)