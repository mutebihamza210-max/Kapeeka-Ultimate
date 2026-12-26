from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory, jsonify, send_file
)
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import os
import json
import hmac
import hashlib
import zipfile
import tempfile
from datetime import date, datetime
from db_pg import get_db, IntegrityError

app = Flask(__name__)
master_secret = os.environ.get("SECRET_KEY")
if master_secret:
    app.secret_key = hmac.new(
        master_secret.encode("utf-8"), b"kapeeka-finance",
        hashlib.sha256,
    ).digest()
else:
    app.secret_key = os.urandom(32)
    app.logger.warning("SECRET_KEY is unset; Finance sessions reset on restart.")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
PHOTO_DIR = os.path.join(ROOT_DIR, "shared_photos")
BACKUP_DIR = os.path.join(ROOT_DIR, "backups")
os.makedirs(BACKUP_DIR, exist_ok=True)

SCHOOL_NAME = "Kapeeka High School"
SCHOOL_MOTTO = "We Embrace Victory"
GATEWAY_SECRET = os.environ.get("GATEWAY_SECRET", "")
CLOUD_BACKUP_DIR = os.environ.get("CLOUD_BACKUP_DIR", "")  # e.g. OneDrive/Google Drive synced folder


@app.context_processor
def inject_school():
    return dict(
        school_name=SCHOOL_NAME,
        school_motto=SCHOOL_MOTTO,
        current_role=session.get("role", ""),
        current_user=session.get("username", ""),
    )


@app.template_filter("ugx")
def ugx_filter(value):
    return f"UGX {int(value or 0):,}"


def log_audit(conn, action, entity, entity_id, details=""):
    conn.execute(
        "INSERT INTO audit_log (action, entity, entity_id, details) VALUES (?, ?, ?, ?)",
        (action, entity, entity_id, details),
    )


def recalculate_payment_plan_progress(conn, student_id, term):
    plans = conn.execute(
        """
        SELECT p.id, p.total_installments, i.total_amount
        FROM payment_plans p
        JOIN invoices i ON i.id = p.invoice_id
        WHERE p.student_id = ? AND i.term = ?
        """,
        (student_id, term),
    ).fetchall()
    if not plans:
        return
    paid = conn.execute(
        """
        SELECT COALESCE(SUM(amount), 0) AS total_paid
        FROM fee_payments
        WHERE student_id = ? AND term = ? AND COALESCE(voided, 0) = 0
          AND COALESCE(fee_category, 'School Fees') IN ('School Fees','Uniform')
        """,
        (student_id, term),
    ).fetchone()["total_paid"]
    for plan in plans:
        invoice_total = plan["total_amount"]
        if invoice_total > 0:
            completed = min(
                plan["total_installments"],
                paid * plan["total_installments"] // invoice_total,
            )
        else:
            completed = 0
        conn.execute(
            "UPDATE payment_plans SET paid_installments = ? WHERE id = ?",
            (completed, plan["id"]),
        )


# ---------------- RBAC & Segregation Helpers ----------------

ROLE_PERMISSIONS = {
    "bursar": {
        "view_ledger", "record_payment", "billing", "request_void",
        "payroll", "procurement", "inventory", "gateways_view", "backups"
    },
    "accountant": {
        "view_ledger", "record_payment", "billing", "gateways_view", "reconcile_gateway",
        "payroll", "procurement", "inventory", "backups"
    },
    "head_teacher": {
        "view_ledger", "billing", "approvals", "approve", "gateways_view",
        "payroll", "procurement", "inventory", "backups", "audit_view"
    },
    "smc_treasurer": {
        "view_ledger", "approvals", "approve", "audit_view", "backups"
    },
    "auditor": {
        "view_ledger", "audit_view", "approvals_view", "backups"
    },
    "admin": {
        "view_ledger", "record_payment", "billing", "approvals", "approve",
        "payroll", "procurement", "inventory", "gateways_view", "reconcile_gateway",
        "audit_view", "backups", "void_payment"
    },
}


def has_perm(perm):
    role = session.get("role", "")
    return perm in ROLE_PERMISSIONS.get(role, set())


def require_perm(perm):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not session.get("user_id"):
                return redirect(url_for("login"))
            if not has_perm(perm):
                flash(f"Access denied: your role ({session.get('role')}) cannot perform this action.", "error")
                return redirect(url_for("dashboard"))
            return fn(*args, **kwargs)
        return wrapper
    return decorator


# ---------------- Fee / Payroll Calculations ----------------

def get_uniform_fee(conn):
    row = conn.execute("SELECT value FROM school_settings WHERE key='uniform_fee'").fetchone()
    return int(row["value"]) if row else 220000


def get_fee_structure(conn, level, residence):
    row = conn.execute(
        "SELECT * FROM fee_structures WHERE level=? AND residence=?",
        (level or "O-Level", residence or "Day"),
    ).fetchone()
    if not row:
        return {"level": level or "O-Level", "residence": residence or "Day",
                "tuition_fees": 0, "requirements": 0, "medical": 0, "practical": 0, "total_fees": 0}
    return dict(row)


def get_student_finances(conn, student, term):
    struct = get_fee_structure(conn, student["level"], student["residence"])
    total_fees = struct["total_fees"]

    paid = conn.execute("""
        SELECT COALESCE(SUM(amount), 0) AS paid
        FROM fee_payments
        WHERE student_id = ? AND term = ?
          AND COALESCE(fee_category, 'School Fees') = 'School Fees'
          AND COALESCE(voided, 0) = 0
    """, (student["id"], term)).fetchone()["paid"]

    balance = total_fees - paid
    cleared = (total_fees > 0 and balance <= 0)

    uniform_fee = get_uniform_fee(conn)
    uniform_paid = conn.execute("""
        SELECT COALESCE(SUM(amount), 0) AS up
        FROM fee_payments
        WHERE student_id = ? AND fee_category = 'Uniform' AND COALESCE(voided, 0) = 0
    """, (student["id"],)).fetchone()["up"]

    needs_uniform = bool(student["pays_uniform"])
    uniform_balance = max(0, uniform_fee - uniform_paid) if needs_uniform else 0
    uniform_cleared = (not needs_uniform) or (uniform_paid >= uniform_fee)

    return {
        "student": dict(student), "term": term, "structure": struct,
        "total_fees": total_fees, "paid": paid, "balance": balance, "cleared": cleared,
        "uniform_fee": uniform_fee, "needs_uniform": needs_uniform,
        "uniform_paid": uniform_paid, "uniform_balance": uniform_balance,
        "uniform_cleared": uniform_cleared,
    }


def calculate_paye(taxable_income):
    tax = 0
    if taxable_income > 410000:
        tax += (taxable_income - 410000) * 0.30
        tax += 75000 * 0.20
        tax += 100000 * 0.10
    elif taxable_income > 335000:
        tax += (taxable_income - 335000) * 0.20
        tax += 100000 * 0.10
    elif taxable_income > 235000:
        tax += (taxable_income - 235000) * 0.10
    return int(round(tax))


def calculate_payslip(basic, allowances, overtime_hours, overtime_rate):
    overtime_pay = overtime_hours * overtime_rate
    gross = basic + allowances + overtime_pay
    nssf_emp = int(round(gross * 0.05))
    nssf_emp_r = int(round(gross * 0.10))
    taxable = max(0, gross - nssf_emp)
    paye = calculate_paye(taxable)
    net = max(0, gross - nssf_emp - paye)
    return {
        "basic": basic, "allowances": allowances,
        "overtime_hours": overtime_hours, "overtime_pay": overtime_pay,
        "gross": gross, "nssf_employee": nssf_emp, "nssf_employer": nssf_emp_r,
        "paye": paye, "net": net,
    }


# ---------------- Approval Workflow Helper ----------------

def create_approval_request(conn, req_type, ref_id, ref_no, description, amount, requested_by, requested_role):
    requires_level2 = 1 if amount >= 500000 else 0
    cur = conn.execute("""
        INSERT INTO approval_requests
            (request_type, reference_id, reference_no, description, amount,
             requested_by, requested_role, requires_level2)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id
    """, (req_type, ref_id, ref_no, description, amount, requested_by, requested_role, requires_level2))
    log_audit(conn, "REQUEST_APPROVAL", req_type, cur.lastrowid,
              f"{ref_no} UGX {amount} by {requested_by} (level2={requires_level2})")
    return cur.lastrowid


# ---------------- Auth ----------------

@app.before_request
def require_login():
    allowed = {"login", "static", "serve_photo", "api_fees_status", "gateway_webhook"}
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
            session.clear()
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


# ---------------- Dashboard / Fee Ledger ----------------

@app.route("/")
@require_perm("view_ledger")
def dashboard():
    conn = get_db()
    term = request.args.get("term", "Term 1").strip() or "Term 1"
    try:
        admission_year = int(request.args.get("admission_year", date.today().year))
    except ValueError:
        admission_year = date.today().year
    if admission_year < 2000 or admission_year > 2100:
        admission_year = date.today().year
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

    pending_approvals = conn.execute(
        "SELECT COUNT(*) FROM approval_requests WHERE status IN ('Pending','Approved_Level1')"
    ).fetchone()[0]
    student_monitoring = conn.execute("""
        SELECT COUNT(*) FILTER (WHERE status = 'Active') AS enrolled,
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
    student_monitoring["newcomers_in_period"] = conn.execute(
        "SELECT COUNT(*) FROM students "
        "WHERE admission_term = ? AND admission_year = ?",
        (term, admission_year),
    ).fetchone()[0]
    year_rows = conn.execute(
        "SELECT DISTINCT admission_year FROM students "
        "WHERE admission_year IS NOT NULL ORDER BY admission_year DESC"
    ).fetchall()
    admission_years = sorted(
        {date.today().year, *(row["admission_year"] for row in year_rows)},
        reverse=True,
    )
    classes = [r["class_name"] for r in conn.execute("SELECT DISTINCT class_name FROM students ORDER BY class_name").fetchall()]
    summary = {
        "term": term, "total_students": len(students),
        "total_expected": total_expected, "total_collected": total_collected,
        "total_outstanding": total_expected - total_collected,
        "cleared_count": cleared_count, "defaulter_count": defaulter_count,
        "uniform_collected": uniform_collected, "pending_approvals": pending_approvals,
    }
    conn.close()
    return render_template("dashboard.html", rows=rows, summary=summary, classes=classes,
                           student_monitoring=student_monitoring,
                           admission_year=admission_year, admission_years=admission_years,
                           selected_term=term, class_filter=class_filter, level_filter=level_filter,
                           res_filter=res_filter, type_filter=type_filter, status_filter=status_filter)


# ---------------- Student Billing & Plans ----------------

@app.route("/billing")
@require_perm("billing")
def billing():
    conn = get_db()
    invoices = conn.execute("""
        SELECT i.*, s.full_name, s.reg_no, s.class_name, s.stream
        FROM invoices i JOIN students s ON s.id = i.student_id
        ORDER BY i.id DESC
    """).fetchall()
    plans = conn.execute("""
        SELECT p.*, s.full_name, s.reg_no, i.invoice_no
        FROM payment_plans p
        JOIN students s ON s.id = p.student_id
        JOIN invoices i ON i.id = p.invoice_id
        ORDER BY p.id DESC
    """).fetchall()
    students = conn.execute("SELECT * FROM students ORDER BY full_name").fetchall()
    conn.close()
    return render_template("billing.html", invoices=invoices, plans=plans, students=students, today=date.today().isoformat())


@app.route("/billing/generate", methods=["POST"])
@require_perm("billing")
def generate_invoice():
    student_id = request.form.get("student_id", "").strip()
    term = request.form.get("term", "Term 1").strip()
    transport = int(request.form.get("transport") or 0)
    boarding_meals = int(request.form.get("boarding_meals") or 0)
    due_date = request.form.get("due_date", "")

    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("billing"))

    struct = get_fee_structure(conn, student["level"], student["residence"])
    uniform_fee = get_uniform_fee(conn) if student["pays_uniform"] else 0
    total = struct["total_fees"] + transport + boarding_meals + uniform_fee

    inv_no = f"INV-{date.today().year}-{student['reg_no'].replace('/', '')}-{term[-1]}"
    existing = conn.execute("SELECT id FROM invoices WHERE invoice_no=?", (inv_no,)).fetchone()
    if existing:
        conn.execute("""
            UPDATE invoices SET tuition=?, boarding_meals=?, transport=?, requirements=?, medical=?, practical=?, uniform=?, total_amount=?, due_date=?
            WHERE id=?
        """, (struct["tuition_fees"], boarding_meals, transport, struct["requirements"],
              struct["medical"], struct["practical"], uniform_fee, total, due_date, existing["id"]))
        flash(f"Invoice {inv_no} updated (Total: UGX {total:,}).", "success")
    else:
        conn.execute("""
            INSERT INTO invoices (invoice_no, student_id, term, tuition, boarding_meals, transport,
                requirements, medical, practical, uniform, total_amount, due_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (inv_no, student_id, term, struct["tuition_fees"], boarding_meals, transport,
              struct["requirements"], struct["medical"], struct["practical"], uniform_fee, total, due_date))
        flash(f"Invoice {inv_no} generated for {student['full_name']} (Total: UGX {total:,}).", "success")

    recalculate_payment_plan_progress(conn, student_id, term)
    conn.commit()
    conn.close()
    return redirect(url_for("billing"))


@app.route("/billing/plan", methods=["POST"])
@require_perm("billing")
def create_payment_plan():
    invoice_id = request.form.get("invoice_id", "").strip()
    installments_raw = request.form.get("total_installments", "3").strip()
    next_due = request.form.get("next_due_date", "")
    notes = request.form.get("notes", "").strip()
    try:
        installments = int(installments_raw)
    except ValueError:
        flash("Installment count must be a positive whole number.", "error")
        return redirect(url_for("billing"))
    if installments < 1 or not invoice_id.isdigit():
        flash("Choose an invoice and enter a positive installment count.", "error")
        return redirect(url_for("billing"))
    if next_due:
        try:
            date.fromisoformat(next_due)
        except ValueError:
            flash("Choose a valid next installment due date.", "error")
            return redirect(url_for("billing"))

    conn = get_db()
    inv = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
    if not inv:
        conn.close()
        flash("Invoice not found.", "error")
        return redirect(url_for("billing"))

    plan = conn.execute(
        "SELECT id, paid_installments FROM payment_plans WHERE invoice_id = ? "
        "ORDER BY id DESC LIMIT 1",
        (invoice_id,),
    ).fetchone()
    if plan and installments < plan["paid_installments"]:
        conn.close()
        flash("Installment count cannot be lower than installments already paid.", "error")
        return redirect(url_for("billing"))
    if plan:
        conn.execute(
            """
            UPDATE payment_plans
            SET total_installments = ?, next_due_date = ?, notes = ?
            WHERE id = ?
            """,
            (installments, next_due, notes, plan["id"]),
        )
    else:
        conn.execute("""
            INSERT INTO payment_plans (student_id, invoice_id, total_installments, next_due_date, notes)
            VALUES (?, ?, ?, ?, ?)
        """, (inv["student_id"], invoice_id, installments, next_due, notes))
    recalculate_payment_plan_progress(conn, inv["student_id"], inv["term"])
    conn.commit()
    conn.close()
    flash(f"Payment plan saved ({installments} installments).", "success")
    return redirect(url_for("billing"))


# ---------------- Payment Gateways & Reconciliation ----------------

@app.route("/gateways")
@require_perm("gateways_view")
def gateways():
    conn = get_db()
    txs = conn.execute("SELECT * FROM gateway_transactions ORDER BY id DESC LIMIT 50").fetchall()
    conn.close()
    return render_template("gateways.html", txs=txs)


@app.route("/api/gateway/webhook", methods=["POST"])
def gateway_webhook():
    if not GATEWAY_SECRET:
        return jsonify({"error": "Gateway webhook is not configured"}), 503
    raw = request.get_data()
    sig = request.headers.get("X-Signature", "")
    expected = hmac.new(GATEWAY_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return jsonify({"error": "Invalid signature"}), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Expected a JSON object"}), 400
    provider = str(data.get("provider") or "MTN MoMo").strip()
    tx_ref = str(data.get("tx_ref") or data.get("receipt_no") or "").strip()
    reg_no = str(data.get("student_reg_no") or "").strip().upper()
    try:
        raw_amount = data.get("amount")
        if isinstance(raw_amount, bool):
            raise ValueError
        amount = int(raw_amount)
    except (TypeError, ValueError):
        return jsonify({"error": "amount must be a positive whole number"}), 400
    term = str(data.get("term") or "Term 1").strip()
    category = str(data.get("fee_category") or "School Fees").strip()

    if (
        not tx_ref or len(tx_ref) > 128 or not reg_no or len(reg_no) > 80
        or amount <= 0 or not provider or len(provider) > 80
        or term not in {"Term 1", "Term 2", "Term 3"}
        or category not in {"School Fees", "Uniform"}
    ):
        return jsonify({"error": "Provide a valid reference, student, provider, term, category, and positive amount"}), 400

    conn = get_db()
    lock_key = int.from_bytes(hashlib.sha256(tx_ref.encode("utf-8")).digest()[:4], "big", signed=True)
    conn.execute("SELECT pg_advisory_xact_lock(61002, ?)", (lock_key,))
    dup = conn.execute("SELECT id FROM gateway_transactions WHERE tx_ref=?", (tx_ref,)).fetchone()
    if dup:
        conn.close()
        return jsonify({"status": "duplicate ignored"}), 200

    student = conn.execute("SELECT * FROM students WHERE UPPER(reg_no)=?", (reg_no,)).fetchone()
    if not student:
        conn.execute("""
            INSERT INTO gateway_transactions (provider, tx_ref, student_reg_no, amount, status, raw_payload)
            VALUES (?, ?, ?, ?, 'Failed', ?)
        """, (provider, tx_ref, reg_no, amount, json.dumps(data)))
        conn.commit()
        conn.close()
        return jsonify({"error": "student not found"}), 404

    cur = conn.execute("""
        INSERT INTO fee_payments (student_id, amount, date, term, method, receipt_no, recorded_by, fee_category, voided)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0) RETURNING id
    """, (student["id"], amount, date.today().isoformat(), term, provider, tx_ref, f"Gateway:{provider}", category))
    pay_id = cur.lastrowid
    recalculate_payment_plan_progress(conn, student["id"], term)

    conn.execute("""
        INSERT INTO gateway_transactions (provider, tx_ref, student_reg_no, amount, status, reconciled_payment_id, raw_payload)
        VALUES (?, ?, ?, ?, 'Reconciled', ?, ?)
    """, (provider, tx_ref, reg_no, amount, pay_id, json.dumps(data)))
    log_audit(conn, "GATEWAY_RECONCILE", "fee_payment", pay_id, f"{provider} {tx_ref} {amount}")
    conn.commit()
    conn.close()
    return jsonify({"status": "reconciled", "payment_id": pay_id, "receipt_no": tx_ref}), 200


@app.route("/gateways/simulate", methods=["POST"])
@require_perm("reconcile_gateway")
def simulate_gateway_payment():
    if not GATEWAY_SECRET:
        flash("Configure GATEWAY_SECRET before simulating or accepting gateway payments.", "error")
        return redirect(url_for("gateways"))
    provider = request.form.get("provider", "MTN MoMo")
    reg_no = request.form.get("student_reg_no", "").strip().upper()
    try:
        amount = int(request.form.get("amount") or 0)
    except ValueError:
        flash("Payment amount must be a positive whole number.", "error")
        return redirect(url_for("gateways"))
    term = request.form.get("term", "Term 1").strip()
    if amount <= 0 or term not in {"Term 1", "Term 2", "Term 3"} or not reg_no:
        flash("Enter a student, positive amount, and valid term.", "error")
        return redirect(url_for("gateways"))
    tx_ref = request.form.get("tx_ref") or f"TX-{datetime.now().strftime('%H%M%S')}"

    payload = {"provider": provider, "tx_ref": tx_ref, "student_reg_no": reg_no,
               "amount": amount, "term": term, "fee_category": "School Fees"}
    body = json.dumps(payload).encode()
    sig = hmac.new(GATEWAY_SECRET.encode(), body, hashlib.sha256).hexdigest()

    with app.test_client() as client:
        resp = client.post("/api/gateway/webhook", data=body,
                           content_type="application/json", headers={"X-Signature": sig})
    if resp.status_code == 200:
        flash(f"Gateway payment {tx_ref} ({provider}) reconciled automatically for {reg_no}.", "success")
    else:
        flash(f"Gateway error: {resp.get_json()}", "error")
    return redirect(url_for("gateways"))


# ---------------- Payroll & HR ----------------

@app.route("/payroll")
@require_perm("payroll")
def payroll():
    conn = get_db()
    staff = conn.execute("SELECT * FROM hr_staff ORDER BY full_name").fetchall()
    runs = conn.execute("SELECT * FROM payroll_runs ORDER BY id DESC").fetchall()
    payslips = conn.execute("""
        SELECT ps.*, st.full_name, st.staff_no, st.role, pr.month_year, pr.approval_status
        FROM payslips ps
        JOIN hr_staff st ON st.id = ps.staff_id
        JOIN payroll_runs pr ON pr.id = ps.payroll_run_id
        ORDER BY ps.id DESC LIMIT 40
    """).fetchall()
    conn.close()
    return render_template("payroll.html", staff=staff, runs=runs, payslips=payslips)


@app.route("/payroll/staff/add", methods=["POST"])
@require_perm("payroll")
def add_hr_staff():
    staff_no = request.form.get("staff_no", "").strip().upper()
    full_name = request.form.get("full_name", "").strip()
    role = request.form.get("role", "Teacher").strip()
    basic = int(request.form.get("basic_salary") or 0)
    allowances = int(request.form.get("allowances") or 0)
    overtime_rate = int(request.form.get("overtime_rate") or 5000)
    bank_momo = request.form.get("bank_momo", "").strip()
    nssf_number = request.form.get("nssf_number", "").strip()
    tin_number = request.form.get("tin_number", "").strip()

    if not staff_no or not full_name:
        flash("Staff No and Full Name are required.", "error")
        return redirect(url_for("payroll"))

    conn = get_db()
    try:
        conn.execute("""
            INSERT INTO hr_staff (staff_no, full_name, role, basic_salary, allowances, overtime_rate, bank_momo, nssf_number, tin_number)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (staff_no, full_name, role, basic, allowances, overtime_rate, bank_momo, nssf_number, tin_number))
        conn.commit()
        flash(f"Staff {full_name} added to HR.", "success")
    except IntegrityError:
        flash(f"Staff No {staff_no} already exists.", "error")
    conn.close()
    return redirect(url_for("payroll"))


@app.route("/payroll/run", methods=["POST"])
@require_perm("payroll")
def run_payroll():
    month_year = request.form.get("month_year", "").strip() or datetime.now().strftime("%Y-%m")
    conn = get_db()
    run = conn.execute("SELECT id FROM payroll_runs WHERE month_year=?", (month_year,)).fetchone()
    if run:
        run_id = run["id"]
    else:
        cur = conn.execute(
            "INSERT INTO payroll_runs (month_year, processed_by, approval_status) VALUES (?, ?, 'Pending Approval') RETURNING id",
            (month_year, session.get("full_name", "Bursar"))
        )
        run_id = cur.lastrowid

    staff = conn.execute("SELECT * FROM hr_staff WHERE status='Active'").fetchall()
    total_gross = 0
    for st in staff:
        ot_raw = request.form.get(f"ot_{st['id']}", "0").strip()
        ot_hours = int(ot_raw) if ot_raw.isdigit() else 0
        calc = calculate_payslip(st["basic_salary"], st["allowances"], ot_hours, st["overtime_rate"])
        total_gross += calc["gross"]
        existing = conn.execute(
            "SELECT id FROM payslips WHERE payroll_run_id=? AND staff_id=?", (run_id, st["id"])
        ).fetchone()
        if not existing:
            conn.execute("""
                INSERT INTO payslips (payroll_run_id, staff_id, basic_pay, allowances, overtime_hours, overtime_pay,
                    gross_pay, nssf_employee, nssf_employer, paye_tax, net_pay)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (run_id, st["id"], calc["basic"], calc["allowances"], calc["overtime_hours"], calc["overtime_pay"],
                  calc["gross"], calc["nssf_employee"], calc["nssf_employer"], calc["paye"], calc["net"]))

    # Create approval request for the payroll run
    create_approval_request(
        conn, "PAYROLL", run_id, f"PAYROLL-{month_year}",
        f"Monthly Payroll for {month_year} ({len(staff)} staff)", total_gross,
        session.get("full_name", "Bursar"), session.get("role", "bursar")
    )
    conn.commit()
    conn.close()
    flash(f"Payroll {month_year} prepared for {len(staff)} staff. Sent for Head Teacher / SMC approval.", "success")
    return redirect(url_for("payroll"))


@app.route("/payslip/<int:payslip_id>")
@require_perm("payroll")
def payslip_view(payslip_id):
    conn = get_db()
    ps = conn.execute("""
        SELECT ps.*, st.staff_no, st.full_name, st.role, st.department, st.bank_momo, st.nssf_number, st.tin_number, pr.month_year
        FROM payslips ps
        JOIN hr_staff st ON st.id = ps.staff_id
        JOIN payroll_runs pr ON pr.id = ps.payroll_run_id
        WHERE ps.id = ?
    """, (payslip_id,)).fetchone()
    conn.close()
    if not ps:
        flash("Payslip not found.", "error")
        return redirect(url_for("payroll"))
    return render_template("payslip.html", ps=ps, printed_on=date.today().isoformat())


# ---------------- Accounts Payable & Procurement ----------------

@app.route("/procurement")
@require_perm("procurement")
def procurement():
    conn = get_db()
    vendors = conn.execute("SELECT * FROM vendors ORDER BY name").fetchall()
    pos = conn.execute("""
        SELECT p.*, v.name AS vendor_name FROM purchase_orders p
        JOIN vendors v ON v.id = p.vendor_id ORDER BY p.id DESC
    """).fetchall()
    bills = conn.execute("""
        SELECT b.*, v.name AS vendor_name, p.po_number
        FROM supplier_invoices b
        JOIN vendors v ON v.id = b.vendor_id
        LEFT JOIN purchase_orders p ON p.id = b.po_id
        ORDER BY b.id DESC
    """).fetchall()
    conn.close()
    return render_template("procurement.html", vendors=vendors, pos=pos, bills=bills)


@app.route("/procurement/vendor/add", methods=["POST"])
@require_perm("procurement")
def add_vendor():
    name = request.form.get("name", "").strip()
    category = request.form.get("category", "Supplier").strip()
    phone = request.form.get("phone", "").strip()
    tin = request.form.get("tin", "").strip()
    contract_ref = request.form.get("contract_ref", "").strip()
    if not name:
        flash("Vendor name required.", "error")
        return redirect(url_for("procurement"))
    conn = get_db()
    conn.execute("INSERT INTO vendors (name, category, phone, tin, contract_ref) VALUES (?, ?, ?, ?, ?)",
                 (name, category, phone, tin, contract_ref))
    conn.commit()
    conn.close()
    flash(f"Vendor {name} saved.", "success")
    return redirect(url_for("procurement"))


@app.route("/procurement/po/add", methods=["POST"])
@require_perm("procurement")
def add_po():
    vendor_id = request.form.get("vendor_id")
    description = request.form.get("description", "").strip()
    amount = int(request.form.get("amount") or 0)
    po_no = request.form.get("po_number", "").strip().upper() or f"LPO-{date.today().year}-{datetime.now().strftime('%H%M%S')}"
    conn = get_db()
    cur = conn.execute("""
        INSERT INTO purchase_orders (po_number, vendor_id, description, amount, requested_by, approved_by, approval_status)
        VALUES (?, ?, ?, ?, ?, ?, 'Pending Approval') RETURNING id
    """, (po_no, vendor_id, description, amount, session.get("full_name", "Bursar"), "Pending"))
    po_id = cur.lastrowid
    create_approval_request(
        conn, "LPO", po_id, po_no, description, amount,
        session.get("full_name", "Bursar"), session.get("role", "bursar")
    )
    conn.commit()
    conn.close()
    flash(f"LPO {po_no} submitted for approval (Threshold rules applied).", "success")
    return redirect(url_for("procurement"))


@app.route("/procurement/bill/add", methods=["POST"])
@require_perm("procurement")
def add_supplier_bill():
    invoice_no = request.form.get("invoice_no", "").strip().upper()
    vendor_id = request.form.get("vendor_id")
    po_id = request.form.get("po_id") or None
    category = request.form.get("category", "Supplier Bill").strip()
    amount = int(request.form.get("amount") or 0)
    due_date = request.form.get("due_date", "")

    if not invoice_no or not vendor_id or amount <= 0:
        flash("Invoice No, Vendor, and Amount are required.", "error")
        return redirect(url_for("procurement"))

    conn = get_db()
    try:
        cur = conn.execute("""
            INSERT INTO supplier_invoices (invoice_no, vendor_id, po_id, category, amount, due_date, approval_status)
            VALUES (?, ?, ?, ?, ?, ?, 'Pending Approval') RETURNING id
        """, (invoice_no, vendor_id, po_id, category, amount, due_date))
        bill_id = cur.lastrowid
        create_approval_request(
            conn, "SUPPLIER_BILL", bill_id, invoice_no, f"{category} from vendor #{vendor_id}",
            amount, session.get("full_name", "Bursar"), session.get("role", "bursar")
        )
        conn.commit()
        flash(f"Supplier bill {invoice_no} recorded and sent for approval (Duplicate protection active).", "success")
    except IntegrityError:
        flash(f"DUPLICATE BLOCKED: Invoice {invoice_no} for this vendor already exists.", "error")
    conn.close()
    return redirect(url_for("procurement"))


@app.route("/procurement/bill/<int:bill_id>/pay", methods=["POST"])
@require_perm("approve")
def pay_supplier_bill(bill_id):
    conn = get_db()
    bill = conn.execute("SELECT * FROM supplier_invoices WHERE id=?", (bill_id,)).fetchone()
    if not bill or bill["approval_status"] != "Approved":
        conn.close()
        flash("Cannot mark bill Paid until fully approved.", "error")
        return redirect(url_for("procurement"))
    conn.execute("UPDATE supplier_invoices SET status='Paid', paid_date=?, payment_ref=? WHERE id=?",
                 (date.today().isoformat(), request.form.get("payment_ref", "EFT"), bill_id))
    log_audit(conn, "PAY_SUPPLIER_BILL", "supplier_invoice", bill_id, f"Paid UGX {bill['amount']}")
    conn.commit()
    conn.close()
    flash("Supplier bill marked as Paid.", "success")
    return redirect(url_for("procurement"))


# ---------------- Inventory & Fixed Assets ----------------

@app.route("/inventory")
@require_perm("inventory")
def inventory():
    conn = get_db()
    items = conn.execute("SELECT * FROM inventory_items ORDER BY name").fetchall()
    movements = conn.execute("""
        SELECT m.*, i.name AS item_name, i.unit
        FROM stock_movements m JOIN inventory_items i ON i.id = m.item_id
        ORDER BY m.id DESC LIMIT 30
    """).fetchall()
    assets = conn.execute("SELECT * FROM fixed_assets ORDER BY id DESC").fetchall()
    year_now = date.today().year
    asset_rows = []
    for a in assets:
        annual_dep = max(0, (a["purchase_cost"] - a["salvage_value"]) // max(1, a["useful_life_years"]))
        age_years = max(0, year_now - int((a["purchase_date"] or str(year_now))[:4]))
        accum = min(a["purchase_cost"] - a["salvage_value"], annual_dep * age_years)
        book_val = max(a["salvage_value"], a["purchase_cost"] - accum)
        d = dict(a)
        d.update({"annual_dep": annual_dep, "accum_dep": accum, "book_value": book_val})
        asset_rows.append(d)
    conn.close()
    return render_template("inventory.html", items=items, movements=movements, assets=asset_rows)


@app.route("/inventory/item/add", methods=["POST"])
@require_perm("inventory")
def add_inventory_item():
    code = request.form.get("item_code", "").strip().upper()
    name = request.form.get("name", "").strip()
    category = request.form.get("category", "Food").strip()
    unit = request.form.get("unit", "Kg").strip()
    qty = int(request.form.get("quantity") or 0)
    reorder = int(request.form.get("reorder_level") or 10)
    cost = int(request.form.get("unit_cost") or 0)
    conn = get_db()
    try:
        conn.execute("""
            INSERT INTO inventory_items (item_code, name, category, unit, quantity, reorder_level, unit_cost)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (code, name, category, unit, qty, reorder, cost))
        conn.commit()
        flash(f"Item {name} added to inventory.", "success")
    except IntegrityError:
        flash("Item code already exists.", "error")
    conn.close()
    return redirect(url_for("inventory"))


@app.route("/inventory/move", methods=["POST"])
@require_perm("inventory")
def stock_movement():
    item_id = request.form.get("item_id")
    mtype = request.form.get("movement_type", "IN")
    qty = int(request.form.get("quantity") or 0)
    ref = request.form.get("reference", "").strip()
    if qty <= 0:
        flash("Quantity must be positive.", "error")
        return redirect(url_for("inventory"))

    conn = get_db()
    item = conn.execute("SELECT * FROM inventory_items WHERE id=?", (item_id,)).fetchone()
    if not item:
        conn.close()
        flash("Item not found.", "error")
        return redirect(url_for("inventory"))

    delta = qty if mtype == "IN" else -qty
    if item["quantity"] + delta < 0:
        conn.close()
        flash("Insufficient stock for OUT movement.", "error")
        return redirect(url_for("inventory"))

    conn.execute("UPDATE inventory_items SET quantity = quantity + ? WHERE id=?", (delta, item_id))
    conn.execute("""
        INSERT INTO stock_movements (item_id, movement_type, quantity, reference, recorded_by)
        VALUES (?, ?, ?, ?, ?)
    """, (item_id, mtype, qty, ref, session.get("full_name", "Storekeeper")))
    conn.commit()
    conn.close()
    flash(f"Stock {mtype} of {qty} {item['unit']} recorded for {item['name']}.", "success")
    return redirect(url_for("inventory"))


@app.route("/inventory/asset/add", methods=["POST"])
@require_perm("inventory")
def add_fixed_asset():
    tag = request.form.get("asset_tag", "").strip().upper() or f"AST-{datetime.now().strftime('%H%M%S')}"
    name = request.form.get("name", "").strip()
    category = request.form.get("category", "Equipment").strip()
    pdate = request.form.get("purchase_date") or date.today().isoformat()
    cost = int(request.form.get("purchase_cost") or 0)
    salvage = int(request.form.get("salvage_value") or 0)
    life = int(request.form.get("useful_life_years") or 5)

    conn = get_db()
    try:
        conn.execute("""
            INSERT INTO fixed_assets (asset_tag, name, category, purchase_date, purchase_cost, salvage_value, useful_life_years)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (tag, name, category, pdate, cost, salvage, life))
        conn.commit()
        flash(f"Fixed Asset {name} ({tag}) registered.", "success")
    except IntegrityError:
        flash("Asset tag already exists.", "error")
    conn.close()
    return redirect(url_for("inventory"))


# ---------------- Approvals Console & Internal Controls ----------------

@app.route("/approvals")
@require_perm("approvals")
def approvals():
    conn = get_db()
    pending = conn.execute("""
        SELECT * FROM approval_requests
        WHERE status IN ('Pending', 'Approved_Level1')
        ORDER BY id DESC
    """).fetchall()
    history = conn.execute("""
        SELECT * FROM approval_requests
        WHERE status IN ('Approved_Final', 'Rejected')
        ORDER BY id DESC LIMIT 30
    """).fetchall()
    conn.close()
    return render_template("approvals.html", pending=pending, history=history)


@app.route("/approvals/<int:req_id>/approve", methods=["POST"])
@require_perm("approve")
def approve_request(req_id):
    conn = get_db()
    req = conn.execute("SELECT * FROM approval_requests WHERE id=?", (req_id,)).fetchone()
    if not req:
        conn.close()
        flash("Approval request not found.", "error")
        return redirect(url_for("approvals"))

    # SEGREGATION OF DUTIES: requester cannot approve own request
    if req["requested_by"] == session.get("full_name"):
        conn.close()
        flash("Segregation of Duties violation: you cannot approve a request you initiated.", "error")
        return redirect(url_for("approvals"))

    role = session.get("role")
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if req["status"] == "Pending":
        # Level 1 approval (Head Teacher or Admin)
        if role not in ("head_teacher", "admin"):
            conn.close()
            flash("Only the Head Teacher can give Level 1 approval.", "error")
            return redirect(url_for("approvals"))

        if req["requires_level2"]:
            conn.execute("""
                UPDATE approval_requests
                SET status='Approved_Level1', level1_by=?, level1_at=?
                WHERE id=?
            """, (session.get("full_name"), now_str, req_id))
            flash("Level 1 (Head Teacher) approved. Now awaiting SMC / Board Treasurer (Level 2).", "success")
        else:
            conn.execute("""
                UPDATE approval_requests
                SET status='Approved_Final', level1_by=?, level1_at=?
                WHERE id=?
            """, (session.get("full_name"), now_str, req_id))
            _apply_approval_effect(conn, req)
            flash("Approved (single-level under UGX 500,000).", "success")

    elif req["status"] == "Approved_Level1":
        if role not in ("smc_treasurer", "admin"):
            conn.close()
            flash("Only the SMC / Board Treasurer can give Level 2 final approval.", "error")
            return redirect(url_for("approvals"))

        conn.execute("""
            UPDATE approval_requests
            SET status='Approved_Final', level2_by=?, level2_at=?
            WHERE id=?
        """, (session.get("full_name"), now_str, req_id))
        _apply_approval_effect(conn, req)
        flash("Level 2 (SMC / Board Treasurer) approved. Request finalized.", "success")

    log_audit(conn, "APPROVE_REQUEST", "approval_request", req_id, f"{req['request_type']} {req['reference_no']}")
    conn.commit()
    conn.close()
    return redirect(url_for("approvals"))


@app.route("/approvals/<int:req_id>/reject", methods=["POST"])
@require_perm("approve")
def reject_request(req_id):
    reason = request.form.get("reason", "").strip() or "Rejected by approver"
    conn = get_db()
    req = conn.execute("SELECT * FROM approval_requests WHERE id=?", (req_id,)).fetchone()
    if not req:
        conn.close()
        flash("Request not found.", "error")
        return redirect(url_for("approvals"))

    conn.execute("UPDATE approval_requests SET status='Rejected', rejection_reason=? WHERE id=?", (reason, req_id))
    log_audit(conn, "REJECT_REQUEST", "approval_request", req_id, reason)
    conn.commit()
    conn.close()
    flash("Request rejected.", "success")
    return redirect(url_for("approvals"))


def _apply_approval_effect(conn, req):
    rtype = req["request_type"]
    ref_id = req["reference_id"]
    if rtype == "LPO":
        conn.execute("UPDATE purchase_orders SET approval_status='Approved', approved_by=? WHERE id=?",
                     (req["level2_by"] or req["level1_by"], ref_id))
    elif rtype == "SUPPLIER_BILL":
        conn.execute("UPDATE supplier_invoices SET approval_status='Approved' WHERE id=?", (ref_id,))
    elif rtype == "PAYROLL":
        conn.execute("UPDATE payroll_runs SET approval_status='Approved' WHERE id=?", (ref_id,))
    elif rtype == "VOID_RECEIPT":
        p = conn.execute("SELECT * FROM fee_payments WHERE id=?", (ref_id,)).fetchone()
        if p:
            conn.execute("""
                UPDATE fee_payments
                SET voided=1, void_reason=?, voided_by=?, voided_at=?, approved_by=?
                WHERE id=?
            """, (req["description"], req["requested_by"], datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                  req["level2_by"] or req["level1_by"], ref_id))
            recalculate_payment_plan_progress(conn, p["student_id"], p["term"])


@app.route("/internal-controls")
@require_perm("audit_view")
def internal_controls():
    conn = get_db()
    logs = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 100").fetchall()
    backups = conn.execute("SELECT * FROM backup_logs ORDER BY id DESC LIMIT 20").fetchall()
    snapshots = conn.execute("SELECT * FROM receipt_snapshots ORDER BY id DESC LIMIT 30").fetchall()
    conn.close()
    return render_template("internal_controls.html", logs=logs, backups=backups, snapshots=snapshots,
                           cloud_dir=CLOUD_BACKUP_DIR)


# ---------------- Payment Recording & Voiding (No Hard Delete) ----------------

@app.route("/student/<int:student_id>")
@require_perm("view_ledger")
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
        "SELECT * FROM fee_payments WHERE student_id = ? ORDER BY date DESC, id DESC",
        (student_id,)
    ).fetchall()
    conn.close()
    return render_template("student_fees.html", fin=fin, payments=payments, today=date.today().isoformat())


@app.route("/student/<int:student_id>/pay", methods=["POST"])
@require_perm("record_payment")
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
        flash("Amount must be positive UGX.", "error")
        return redirect(url_for("student_fees", student_id=student_id, term=term))

    try:
        conn.execute("""
            INSERT INTO fee_payments (student_id, amount, date, term, method, receipt_no, recorded_by, fee_category, voided)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
        """, (student_id, amount, pay_date, term, method, receipt_no,
              f"{session.get('full_name')} ({session.get('role')})", fee_category))
        recalculate_payment_plan_progress(conn, student_id, term)
        log_audit(conn, "RECORD_PAYMENT", "fee_payment", student_id,
                  f"{student['reg_no']} UGX {amount} {fee_category} by {session.get('username')}")
        conn.commit()
        flash(f"{fee_category} payment of UGX {amount:,} saved.", "success")
    except IntegrityError:
        flash("Receipt No already used.", "error")
    conn.close()
    return redirect(url_for("student_fees", student_id=student_id, term=term))


@app.route("/fee-payment/<int:payment_id>/request-void", methods=["POST"])
@require_perm("request_void")
def request_void_payment(payment_id):
    reason = request.form.get("reason", "").strip()
    term = request.form.get("term", "Term 1")
    if not reason:
        flash("A reason is required to request voiding a receipt.", "error")
        return redirect(url_for("student_fees", student_id=request.form.get("student_id", 1), term=term))

    conn = get_db()
    p = conn.execute("SELECT * FROM fee_payments WHERE id=?", (payment_id,)).fetchone()
    if not p:
        conn.close()
        flash("Payment not found.", "error")
        return redirect(url_for("dashboard"))

    # Snapshot original receipt before any change
    conn.execute("""
        INSERT INTO receipt_snapshots (payment_id, action, snapshot_json, performed_by)
        VALUES (?, 'VOID_REQUESTED', ?, ?)
    """, (payment_id, json.dumps(dict(p)), session.get("full_name", "Unknown")))

    create_approval_request(
        conn, "VOID_RECEIPT", payment_id, p["receipt_no"] or f"PAY-{payment_id}",
        f"Void receipt reason: {reason}", p["amount"],
        session.get("full_name", "Bursar"), session.get("role", "bursar")
    )
    conn.commit()
    conn.close()
    flash("Void request submitted. Receipt remains unchanged until approved by Head Teacher / SMC.", "success")
    return redirect(url_for("student_fees", student_id=p["student_id"], term=p["term"]))


# ---------------- Receipts, Class Fees, Defaulters, API, Backups ----------------

@app.route("/receipt/<int:payment_id>")
@require_perm("view_ledger")
def fee_receipt(payment_id):
    conn = get_db()
    p = conn.execute("""
        SELECT fp.*, s.reg_no, s.full_name, s.class_name, s.stream, s.level, s.residence, s.pays_uniform, s.photo_filename
        FROM fee_payments fp JOIN students s ON s.id = fp.student_id WHERE fp.id = ?
    """, (payment_id,)).fetchone()
    if not p:
        conn.close()
        flash("Payment not found.", "error")
        return redirect(url_for("dashboard"))

    category = p["fee_category"] or "School Fees"
    if category == "Uniform":
        total_due = get_uniform_fee(conn)
        items = [{"name": "School Uniform", "amount": total_due}]
        paid_to_date = conn.execute("""
            SELECT COALESCE(SUM(amount),0) FROM fee_payments
            WHERE student_id=? AND COALESCE(fee_category,'School Fees')='Uniform' AND COALESCE(voided,0)=0
              AND (date < ? OR (date = ? AND id <= ?))
        """, (p["student_id"], p["date"], p["date"], p["id"])).fetchone()[0]
        balance_after = max(0, total_due - paid_to_date)
    else:
        struct = get_fee_structure(conn, p["level"], p["residence"])
        total_due = struct["total_fees"]
        items = [{"name": k, "amount": struct[v]} for k, v in [
            ("Tuition / School Fees", "tuition_fees"), ("Requirements", "requirements"),
            ("Medical", "medical"), ("Practical Skills", "practical")
        ] if struct[v]]
        paid_to_date = conn.execute("""
            SELECT COALESCE(SUM(amount),0) FROM fee_payments
            WHERE student_id=? AND term=? AND COALESCE(fee_category,'School Fees')='School Fees'
              AND COALESCE(voided,0)=0
              AND (date < ? OR (date = ? AND id <= ?))
        """, (p["student_id"], p["term"], p["date"], p["date"], p["id"])).fetchone()[0]
        balance_after = total_due - paid_to_date
    conn.close()
    return render_template("fee_receipt.html", p=p, category=category, items=items,
                           total_due=total_due, paid_to_date=paid_to_date,
                           balance_after=balance_after, printed_on=date.today().isoformat())


@app.route("/class-fees")
@require_perm("view_ledger")
def class_fees():
    conn = get_db()
    structures = conn.execute("SELECT * FROM fee_structures ORDER BY level, residence").fetchall()
    uniform_fee = get_uniform_fee(conn)
    conn.close()
    return render_template("class_fees.html", structures=structures, uniform_fee=uniform_fee)


@app.route("/defaulters")
@require_perm("view_ledger")
def defaulters():
    conn = get_db()
    term = request.args.get("term", "Term 1").strip() or "Term 1"
    students = conn.execute("SELECT * FROM students ORDER BY class_name, stream, full_name").fetchall()
    newcomers, ongoing = [], []
    tot_new = tot_ong = 0
    for s in students:
        fin = get_student_finances(conn, s, term)
        if not fin["cleared"]:
            if s["student_type"] == "Newcomer":
                newcomers.append(fin); tot_new += fin["balance"]
            else:
                ongoing.append(fin); tot_ong += fin["balance"]
    conn.close()
    return render_template("defaulters.html", term=term, newcomers=newcomers, ongoing=ongoing,
                           total_new_owed=tot_new, total_ongoing_owed=tot_ong)


@app.route("/api/fees-status/<path:reg_no>")
def api_fees_status(reg_no):
    term = request.args.get("term", "Term 1").strip() or "Term 1"
    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE UPPER(reg_no)=?", (reg_no.upper(),)).fetchone()
    if not student:
        conn.close()
        return jsonify({"error": "Student not found"}), 404
    fin = get_student_finances(conn, student, term)
    conn.close()
    return jsonify({
        "reg_no": student["reg_no"], "full_name": student["full_name"],
        "level": student["level"], "residence": student["residence"],
        "term": fin["term"], "total_fees": fin["total_fees"],
        "paid": fin["paid"], "balance": fin["balance"], "cleared": fin["cleared"],
        "uniform_fee": fin["uniform_fee"], "uniform_paid": fin["uniform_paid"],
        "uniform_balance": fin["uniform_balance"]
    })


@app.route("/backups/run", methods=["POST"])
@require_perm("backups")
def run_backup():
    import sys

    if ROOT_DIR not in sys.path:
        sys.path.insert(0, ROOT_DIR)
    from postgres_dump import dump_database

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_name = f"kapeeka_backup_{timestamp}.zip"
    local_path = os.path.join(BACKUP_DIR, zip_name)

    file_descriptor, dump_path = tempfile.mkstemp(suffix=".dump")
    os.close(file_descriptor)
    try:
        dump_database(dump_path)
        with zipfile.ZipFile(local_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(dump_path, arcname="postgres.dump")
            if os.path.isdir(PHOTO_DIR):
                for root, _, files in os.walk(PHOTO_DIR):
                    for f in files:
                        full = os.path.join(root, f)
                        rel = os.path.relpath(full, ROOT_DIR)
                        zf.write(full, arcname=rel)

        with open(local_path, "rb") as f:
            data = f.read()
            sha = hashlib.sha256(data).hexdigest()
            size = len(data)

        dest = "Local"
        if CLOUD_BACKUP_DIR and os.path.isdir(CLOUD_BACKUP_DIR):
            cloud_path = os.path.join(CLOUD_BACKUP_DIR, zip_name)
            with open(cloud_path, "wb") as cf:
                cf.write(data)
            dest = f"Local + Cloud ({CLOUD_BACKUP_DIR})"

        conn = get_db()
        conn.execute(
            "INSERT INTO backup_logs (backup_file, size_bytes, sha256, destination, created_by) VALUES (?, ?, ?, ?, ?)",
            (zip_name, size, sha, dest, session.get("username", "system"))
        )
        log_audit(conn, "BACKUP", "database", 0, f"{zip_name} -> {dest}")
        conn.commit()
        conn.close()
        flash(f"Backup created: {zip_name} ({size:,} bytes) -> {dest}", "success")
    except Exception as e:
        flash(f"Backup failed: {e}", "error")
    finally:
        if os.path.exists(dump_path):
            os.remove(dump_path)

    return redirect(url_for("internal_controls"))

# ---------------- Assign School Pay Code ----------------

@app.route("/student/<int:student_id>/pay-code", methods=["POST"])
@require_perm("view_ledger")
def assign_pay_code(student_id):
    pay_code = request.form.get("pay_code", "").strip().upper()

    conn = get_db()
    student = conn.execute(
        "SELECT * FROM students WHERE id = ?", (student_id,)
    ).fetchone()

    if not student:
        conn.close()
        flash("Student not found.", "error")
        return redirect(url_for("dashboard"))

    if not pay_code:
        pay_code = "PAY-" + student["reg_no"].replace("/", "-")

    try:
        conn.execute(
            "UPDATE students SET pay_code = ? WHERE id = ?",
            (pay_code, student_id),
        )
        log_audit(
            conn, "ASSIGN_PAY_CODE", "student", student_id,
            f"{student['reg_no']} -> {pay_code} by {session.get('username')}"
        )
        conn.commit()
        flash(f"School Pay Code for {student['full_name']} set to {pay_code}.", "success")
    except Exception:
        flash("That Pay Code is already assigned to another student.", "error")

    conn.close()
    return redirect(request.referrer or url_for("dashboard"))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)