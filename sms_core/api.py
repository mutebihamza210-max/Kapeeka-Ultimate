import json
from flask import Blueprint, request, jsonify, render_template_string, redirect, session

from .db import DB, init_db
from .auth import (
    authenticate,
    can_access_student,
    login_session,
    current_user,
    login_required,
    roles_required,
    require_clearance,
)
from . import services

sms = Blueprint("sms", __name__)


# =========================================================
# LOGIN PAGE
# =========================================================
LOGIN_HTML = """
<!doctype html>
<title>Kapeeka Ultimate Login</title>
<style>
body{font-family:Segoe UI,sans-serif;background:#0f172a;color:#e2e8f0;display:flex;align-items:center;justify-content:center;height:100vh;margin:0}
.card{background:#1e293b;padding:28px;border-radius:12px;width:340px;box-shadow:0 10px 30px rgba(0,0,0,.4)}
input{width:100%;padding:10px;margin:8px 0;border-radius:6px;border:1px solid #334155;background:#0f172a;color:#fff}
button{width:100%;padding:10px;background:#2563eb;color:#fff;border:0;border-radius:6px;cursor:pointer;margin-top:10px}
.msg{color:#f87171;margin-top:8px;font-size:13px}
.demo{font-size:12px;color:#94a3b8;margin-top:12px;line-height:1.6}
</style>
<div class="card">
  <h2>Kapeeka Ultimate</h2>
  <form method="post" action="/sms/login">
    <input type="hidden" name="csrf_token" value="{{ csrf_token_value() }}">
    <input name="username" placeholder="Username" required>
    <input name="password" type="password" placeholder="Password" required>
    <button type="submit">Sign In</button>
  </form>
  {% if error %}<div class="msg">{{ error }}</div>{% endif %}
</div>
"""


@sms.route("/login", methods=["GET", "POST"])
def login_page():
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        user = authenticate(username, password)
        if not user:
            return render_template_string(LOGIN_HTML, error="Invalid credentials"), 401
        login_session(user)
        return redirect("/sms/dashboard")
    return render_template_string(LOGIN_HTML, error=None)


@sms.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect("/sms/login")


# =========================================================
# DASHBOARD HTML (defined BEFORE the route)
# =========================================================
DASHBOARD_HTML = """
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Kapeeka Ultimate — SMS Dashboard</title>
<style>
  :root {
    --bg:#0f172a; --card:#1e293b; --line:#334155; --text:#e2e8f0;
    --muted:#94a3b8; --blue:#2563eb; --green:#16a34a; --red:#dc2626; --amber:#d97706;
  }
  * { box-sizing:border-box; }
  body { margin:0; font-family:Segoe UI,system-ui,sans-serif; background:var(--bg); color:var(--text); }
  header { display:flex; justify-content:space-between; align-items:center; padding:14px 22px; background:#111827; border-bottom:1px solid var(--line); }
  header h1 { margin:0; font-size:18px; }
  header .who { font-size:13px; color:var(--muted); }
  header a { color:#93c5fd; text-decoration:none; margin-left:14px; }
  main { padding:22px; max-width:1280px; margin:0 auto; }
  .cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:14px; margin-bottom:22px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:16px; }
  .card .label { color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.04em; }
  .card .value { font-size:26px; font-weight:600; margin-top:6px; }
  .tabs { display:flex; gap:8px; margin-bottom:16px; flex-wrap:wrap; }
  .tab { padding:8px 14px; border-radius:8px; border:1px solid var(--line); background:#0b1220; color:var(--text); cursor:pointer; }
  .tab.active { background:var(--blue); border-color:var(--blue); }
  .panel { display:none; background:var(--card); border:1px solid var(--line); border-radius:10px; padding:18px; }
  .panel.active { display:block; }
  h3 { margin-top:0; }
  input, select { width:100%; padding:9px; margin:6px 0 12px; border-radius:6px; border:1px solid var(--line); background:#0b1220; color:var(--text); }
  button { padding:9px 16px; border:0; border-radius:6px; background:var(--blue); color:#fff; cursor:pointer; font-weight:500; margin-right:6px; margin-bottom:6px; }
  button.green { background:var(--green); }
  button.amber { background:var(--amber); }
  button.red { background:var(--red); }
  table { width:100%; border-collapse:collapse; margin-top:12px; font-size:13px; }
  th, td { border-bottom:1px solid var(--line); padding:8px; text-align:left; }
  pre { background:#0b1220; border:1px solid var(--line); border-radius:8px; padding:12px; overflow:auto; font-size:12px; max-height:300px; }
  .row { display:grid; grid-template-columns:1fr 1fr; gap:14px; }
  @media (max-width:760px) { .row { grid-template-columns:1fr; } }
  .hint { color:var(--muted); font-size:12px; }
  .badge { display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; }
  .badge.ok { background:#14532d; color:#86efac; }
  .badge.no { background:#7f1d1d; color:#fca5a5; }
  .badge.part { background:#78350f; color:#fcd34d; }
</style>
</head>
<body>
<header>
  <h1>Kapeeka Ultimate — Integrated School Management System</h1>
  <div class="who">
    {{ username }} ({{ role }})
    <form method="post" action="/sms/logout" style="display:inline">
      <input type="hidden" name="csrf_token" value="{{ csrf_token_value() }}">
      <button type="submit">Logout</button>
    </form>
  </div>
</header>

<main>
  <div class="cards">
    <div class="card"><div class="label">Students</div><div class="value" id="stat-students">{{ students }}</div></div>
    <div class="card"><div class="label">Invoices</div><div class="value" id="stat-invoices">{{ invoices }}</div></div>
    <div class="card"><div class="label">Courses</div><div class="value" id="stat-courses">{{ courses }}</div></div>
    <div class="card"><div class="label">Collected (UGX)</div><div class="value" id="stat-payments">{{ payments }}</div></div>
  </div>

  <div class="tabs">
    <button class="tab active" onclick="showTab('demo', this)">▶ Live Demo Flow</button>
    <button class="tab" onclick="showTab('sis', this)">SIS / Admissions</button>
    <button class="tab" onclick="showTab('academic', this)">Academic</button>
    <button class="tab" onclick="showTab('finance', this)">Finance</button>
    <button class="tab" onclick="showTab('clearance', this)">Clearance & Reports</button>
  </div>

  <!-- LIVE DEMO -->
  <section id="tab-demo" class="panel active">
    <h3>End-to-End Integration Demo</h3>
    <p class="hint">
      Watch how the Financial module automatically unlocks or blocks Academic report cards / exams:
      1) Create Admission → 2) Invoice → 3) Report Card blocked (403) → 4) Pay 60% still blocked →
      5) Pay remaining 40% → 6) Clearance unlocked → 7) Course + Assessment + Grade → 8) Report Card succeeds.
    </p>
    <button class="green" onclick="runFullDemo()">Run Full End-to-End Demo</button>
    <button class="amber" onclick="refreshLists()">Refresh Data Tables</button>
    <pre id="demo-out">Click "Run Full End-to-End Demo" above.</pre>

    <h3 style="margin-top:20px">Live Students</h3>
    <table>
      <thead><tr><th>ID</th><th>Admission No</th><th>Name</th><th>Class ID</th><th>Status</th></tr></thead>
      <tbody id="tbl-students"><tr><td colspan="5">Loading...</td></tr></tbody>
    </table>

    <h3 style="margin-top:20px">Live Invoices &amp; Clearance</h3>
    <table>
      <thead><tr><th>Invoice ID</th><th>Student</th><th>Total</th><th>Paid</th><th>Balance</th><th>Status</th><th>Clearance</th></tr></thead>
      <tbody id="tbl-invoices"><tr><td colspan="7">Loading...</td></tr></tbody>
    </table>
  </section>

  <!-- SIS -->
  <section id="tab-sis" class="panel">
    <h3>New Admission</h3>
    <div class="row">
      <div>
        <label>Full Name</label>
        <input id="adm-name" placeholder="e.g. Okello Peter">
        <label>Gender</label>
        <select id="adm-gender"><option>Male</option><option>Female</option></select>
        <label>Class ID</label>
        <input id="adm-class" type="number" value="1">
      </div>
      <div>
        <label>Guardian Name</label>
        <input id="adm-gname" placeholder="Guardian full name">
        <label>Guardian Phone</label>
        <input id="adm-gphone" placeholder="+2567...">
        <label>Guardian Relationship</label>
        <input id="adm-grel" value="Parent">
      </div>
    </div>
    <button onclick="createAdmission()">Create Admission</button>
    <button class="green" onclick="approveAdmission()">Approve Last Student</button>
    <pre id="sis-out">Ready.</pre>
  </section>

  <!-- Academic -->
  <section id="tab-academic" class="panel">
    <h3>1. Create Course</h3>
    <div class="row">
      <div>
        <label>Course Code</label>
        <input id="crs-code" placeholder="MATH101">
        <label>Course Title</label>
        <input id="crs-title" placeholder="Mathematics">
      </div>
      <div>
        <label>Credit Hours</label>
        <input id="crs-credits" type="number" value="3">
        <label>Class ID</label>
        <input id="crs-class" type="number" value="1">
      </div>
    </div>
    <button onclick="createCourse()">Create Course</button>

    <h3 style="margin-top:24px">2. Create Assessment</h3>
    <div class="row">
      <div>
        <label>Course ID</label>
        <input id="ass-course" type="number" value="1">
        <label>Assessment Title</label>
        <input id="ass-title" value="Midterm Exam">
      </div>
      <div>
        <label>Max Score</label>
        <input id="ass-max" type="number" value="100">
        <label>Term ID</label>
        <input id="ass-term" type="number" value="1">
      </div>
    </div>
    <button onclick="createAssessment()">Create Assessment</button>

    <h3 style="margin-top:24px">3. Enter Grades</h3>
    <div class="row">
      <div>
        <label>Assessment ID</label>
        <input id="gr-assess" type="number" value="1">
        <label>Student ID</label>
        <input id="gr-student" type="number" value="1">
      </div>
      <div>
        <label>Raw Score</label>
        <input id="gr-score" type="number" value="78">
      </div>
    </div>
    <button onclick="enterGrade()">Save Grade</button>
    <pre id="acad-out">Ready.</pre>
  </section>

  <!-- Finance -->
  <section id="tab-finance" class="panel">
    <h3>Generate Bulk Invoices</h3>
    <div class="row">
      <div>
        <label>Class ID</label>
        <input id="inv-class" type="number" value="1">
        <label>Term ID</label>
        <input id="inv-term" type="number" value="1">
      </div>
      <div>
        <label>Due Date</label>
        <input id="inv-due" type="date" value="2026-04-01">
      </div>
    </div>
    <button onclick="generateInvoices()">Generate Invoices</button>

    <h3 style="margin-top:24px">Record Payment</h3>
    <div class="row">
      <div>
        <label>Invoice ID</label>
        <input id="pay-inv" type="number" value="1">
        <label>Student ID</label>
        <input id="pay-student" type="number" value="1">
        <label>Amount (UGX)</label>
        <input id="pay-amount" type="number" value="500000">
      </div>
      <div>
        <label>Method</label>
        <select id="pay-method">
          <option value="cash">Cash</option>
          <option value="mtn_momo">MTN MoMo</option>
          <option value="airtel_money">Airtel Money</option>
          <option value="card">Card</option>
          <option value="bank">Bank</option>
        </select>
        <label>Reference No</label>
        <input id="pay-ref" placeholder="MOMO-123456">
      </div>
    </div>
    <button class="green" onclick="recordPayment()">Record Payment</button>
    <pre id="fin-out">Ready.</pre>
  </section>

  <!-- Clearance & Reports -->
  <section id="tab-clearance" class="panel">
    <h3>Check Clearance &amp; Report Card</h3>
    <div class="row">
      <div>
        <label>Student ID</label>
        <input id="cl-student" type="number" value="1">
      </div>
      <div>
        <label>Term ID</label>
        <input id="cl-term" type="number" value="1">
      </div>
    </div>
    <button onclick="checkClearance()">Check Clearance</button>
    <button onclick="getReportCard()">Get Report Card</button>
    <button onclick="getCashflow()">Cashflow Report</button>
    <pre id="cl-out">Ready.</pre>
  </section>
</main>

<script>
let lastStudentId = null;

function showTab(id, btn) {
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-' + id).classList.add('active');
  btn.classList.add('active');
  if (id === 'demo') refreshLists();
}

function out(id, data) {
  document.getElementById(id).textContent = typeof data === 'string' ? data : JSON.stringify(data, null, 2);
}

async function api(method, url, body) {
  const opts = { method, headers: { 'Content-Type': 'application/json' } };
  if (body) opts.body = JSON.stringify(body);
  const res = await fetch(url, opts);
  let data;
  try { data = await res.json(); } catch { data = await res.text(); }
  return { status: res.status, data };
}

async function refreshLists() {
  const st = await api('GET', '/sms/api/sis/students');
  const stBody = document.getElementById('tbl-students');
  if (st.status === 200 && Array.isArray(st.data)) {
    stBody.innerHTML = st.data.map(s => `
      <tr>
        <td>${s.id}</td><td>${s.admission_no}</td><td>${s.full_name}</td>
        <td>${s.class_id ?? ''}</td><td>${s.status}</td>
      </tr>`).join('') || '<tr><td colspan="5">No students</td></tr>';
  }

  const inv = await api('GET', '/sms/api/finance/invoices');
  const invBody = document.getElementById('tbl-invoices');
  if (inv.status === 200 && Array.isArray(inv.data)) {
    invBody.innerHTML = inv.data.map(i => {
      const badge = i.can_get_report
        ? '<span class="badge ok">CLEARED</span>'
        : '<span class="badge no">BLOCKED</span>';
      return `<tr>
        <td>${i.id}</td><td>${i.student_id}</td>
        <td>${i.total_amount}</td><td>${i.amount_paid}</td>
        <td>${i.balance}</td><td>${i.status}</td>
        <td>${badge} (${i.paid_pct ?? 0}%)</td>
      </tr>`;
    }).join('') || '<tr><td colspan="7">No invoices</td></tr>';
  }
}

async function runFullDemo() {
  const log = [];
  const step = async (label, method, url, body) => {
    const r = await api(method, url, body);
    log.push({ step: label, status: r.status, response: r.data });
    return r;
  };

  // 1. Admission
  const adm = await step("1. Create Admission", "POST", "/sms/api/sis/admissions", {
    full_name: "Demo Student " + Date.now().toString().slice(-4),
    gender: "Female",
    class_id: 1,
    guardian: { full_name: "Demo Parent", phone: "+256770000001", relationship: "Parent" }
  });
  const sid = adm.data.student_id;
  lastStudentId = sid;

  // 2. Approve
  await step("2. Approve Admission", "POST", `/sms/api/sis/admissions/${sid}/approve`, { class_id: 1, term_id: 1 });

  // 3. Generate Invoices
  await step("3. Generate Bulk Invoices", "POST", "/sms/api/finance/invoices/generate", {
    class_id: 1, term_id: 1, due_date: "2026-04-01"
  });

  // Find this student's invoice
  const invList = await api('GET', '/sms/api/finance/invoices');
  const myInv = (invList.data || []).find(i => i.student_id === sid);
  const total = parseFloat(myInv ? myInv.total_amount : 1000000);
  const invId = myInv ? myInv.id : 1;

  // 4. Try Report Card while unpaid -> 403
  await step("4. Report Card BEFORE payment (expect 403)", "GET", `/sms/api/academic/report-card/${sid}?term_id=1`);

  // 5. Pay 60%
  await step("5. Pay 60% via MTN MoMo", "POST", "/sms/api/finance/payments", {
    invoice_id: invId,
    student_id: sid,
    amount: Math.round(total * 0.60),
    method: "mtn_momo",
    reference_no: "MOMO-DEMO-" + sid
  });

  // 6. Try Report Card at 60% -> still 403
  await step("6. Report Card at 60% paid (expect 403)", "GET", `/sms/api/academic/report-card/${sid}?term_id=1`);

  // 7. Pay remaining 40%
  await step("7. Pay remaining 40% via Airtel Money", "POST", "/sms/api/finance/payments", {
    invoice_id: invId,
    student_id: sid,
    amount: Math.round(total * 0.40),
    method: "airtel_money",
    reference_no: "AIRTEL-DEMO-" + sid
  });

  // 8. Create Course + Assessment + Grade
  await step("8. Create Course", "POST", "/sms/api/academic/courses", {
    code: "DEMO" + Date.now().toString().slice(-4),
    title: "Demo Mathematics",
    credit_hours: 3,
    class_id: 1
  });
  const courseList = await api('GET', '/sms/api/academic/courses');
  const cid = Array.isArray(courseList.data) && courseList.data.length ? courseList.data[courseList.data.length - 1].id : 1;

  const ass = await step("9. Create Assessment", "POST", "/sms/api/academic/assessments", {
    course_id: cid, title: "Demo Exam", type: "exam", max_score: 100, weight: 100, term_id: 1
  });
  const aid = ass.data.id;

  await step("10. Enter Grade (82/100)", "POST", "/sms/api/academic/grades/entry", {
    assessment_id: aid,
    grades: [{ student_id: sid, raw_score: 82 }]
  });

  // 11. Report Card AFTER full payment -> 200
  await step("11. Report Card AFTER full payment (expect 200)", "GET", `/sms/api/academic/report-card/${sid}?term_id=1`);

  // 12. Cashflow
  await step("12. Cashflow Report", "GET", "/sms/api/finance/reports/cashflow?term_id=1");

  out('demo-out', log);
  refreshLists();
}

async function createAdmission() {
  const payload = {
    full_name: document.getElementById('adm-name').value,
    gender: document.getElementById('adm-gender').value,
    class_id: parseInt(document.getElementById('adm-class').value) || 1,
    guardian: {
      full_name: document.getElementById('adm-gname').value,
      phone: document.getElementById('adm-gphone').value,
      relationship: document.getElementById('adm-grel').value
    }
  };
  const r = await api('POST', '/sms/api/sis/admissions', payload);
  if (r.data && r.data.student_id) lastStudentId = r.data.student_id;
  out('sis-out', r);
  refreshLists();
}

async function approveAdmission() {
  const id = lastStudentId || 1;
  const r = await api('POST', `/sms/api/sis/admissions/${id}/approve`, { class_id: 1, term_id: 1 });
  out('sis-out', r);
  refreshLists();
}

async function createCourse() {
  const r = await api('POST', '/sms/api/academic/courses', {
    code: document.getElementById('crs-code').value,
    title: document.getElementById('crs-title').value,
    credit_hours: parseInt(document.getElementById('crs-credits').value) || 1,
    class_id: parseInt(document.getElementById('crs-class').value) || 1
  });
  out('acad-out', r);
}

async function createAssessment() {
  const r = await api('POST', '/sms/api/academic/assessments', {
    course_id: parseInt(document.getElementById('ass-course').value) || 1,
    title: document.getElementById('ass-title').value,
    type: "exam",
    max_score: parseFloat(document.getElementById('ass-max').value) || 100,
    weight: 100,
    term_id: parseInt(document.getElementById('ass-term').value) || 1
  });
  out('acad-out', r);
}

async function enterGrade() {
  const r = await api('POST', '/sms/api/academic/grades/entry', {
    assessment_id: parseInt(document.getElementById('gr-assess').value) || 1,
    grades: [{
      student_id: parseInt(document.getElementById('gr-student').value) || 1,
      raw_score: parseFloat(document.getElementById('gr-score').value) || 0
    }]
  });
  out('acad-out', r);
}

async function generateInvoices() {
  const r = await api('POST', '/sms/api/finance/invoices/generate', {
    class_id: parseInt(document.getElementById('inv-class').value) || 1,
    term_id: parseInt(document.getElementById('inv-term').value) || 1,
    due_date: document.getElementById('inv-due').value
  });
  out('fin-out', r);
  refreshLists();
}

async function recordPayment() {
  const r = await api('POST', '/sms/api/finance/payments', {
    invoice_id: parseInt(document.getElementById('pay-inv').value) || 1,
    student_id: parseInt(document.getElementById('pay-student').value) || 1,
    amount: parseFloat(document.getElementById('pay-amount').value) || 0,
    method: document.getElementById('pay-method').value,
    reference_no: document.getElementById('pay-ref').value || ('REF-' + Date.now())
  });
  out('fin-out', r);
  refreshLists();
}

async function checkClearance() {
  const sid = document.getElementById('cl-student').value;
  const tid = document.getElementById('cl-term').value;
  const r = await api('GET', `/sms/api/integration/clearance/${sid}?term_id=${tid}`);
  out('cl-out', r);
}

async function getReportCard() {
  const sid = document.getElementById('cl-student').value;
  const tid = document.getElementById('cl-term').value;
  const r = await api('GET', `/sms/api/academic/report-card/${sid}?term_id=${tid}`);
  out('cl-out', r);
}

async function getCashflow() {
  const tid = document.getElementById('cl-term').value;
  const r = await api('GET', `/sms/api/finance/reports/cashflow?term_id=${tid}`);
  out('cl-out', r);
}

refreshLists();
</script>
</body>
</html>
"""


# =========================================================
# DASHBOARD ROUTE (decorator directly above def)
# =========================================================
@sms.route("/dashboard")
@login_required
def dashboard():
    user = current_user()
    db = DB()
    stats = {
        "students": (db.query_one("SELECT COUNT(*) AS c FROM students") or {}).get("c", 0),
        "invoices": (db.query_one("SELECT COUNT(*) AS c FROM invoices") or {}).get("c", 0),
        "courses": (db.query_one("SELECT COUNT(*) AS c FROM courses") or {}).get("c", 0),
        "payments": (db.query_one("SELECT COALESCE(SUM(amount),0) AS s FROM payments WHERE status='confirmed'") or {}).get("s", 0),
    }
    return render_template_string(
        DASHBOARD_HTML,
        username=user["username"],
        role=user["role"],
        students=stats["students"],
        invoices=stats["invoices"],
        courses=stats["courses"],
        payments=round(stats["payments"], 2),
    )


# =========================================================
# SIS ENDPOINTS
# =========================================================
@sms.route("/api/sis/admissions", methods=["POST"])
@login_required
@roles_required("super_admin")
def api_create_admission():
    data = request.get_json(force=True)
    if not data.get("full_name"):
        return jsonify({"error": "full_name required"}), 400
    student = services.create_admission(data)
    return jsonify({
        "student_id": student["id"],
        "admission_no": student["admission_no"],
        "status": student["status"],
        "message": "Application received",
    }), 201


@sms.route("/api/sis/admissions/<int:student_id>/approve", methods=["POST"])
@login_required
@roles_required("super_admin")
def api_approve_admission(student_id):
    data = request.get_json(silent=True) or {}
    student = services.approve_admission(student_id, data.get("class_id"), data.get("term_id"))
    if not student:
        return jsonify({"error": "Student not found"}), 404
    return jsonify({"student": student, "message": "Approved and enrolled"})


@sms.route("/api/sis/students", methods=["GET"])
@login_required
@roles_required("super_admin", "accountant", "teacher")
def api_list_students():
    db = DB()
    return jsonify(db.query_all("SELECT id, admission_no, full_name, class_id, status FROM students ORDER BY id DESC LIMIT 50"))


@sms.route("/api/sis/students/<int:student_id>", methods=["GET"])
@login_required
def api_get_student(student_id):
    db = DB()
    if not can_access_student(student_id, db=db):
        return jsonify({"error": "FORBIDDEN"}), 403
    student = db.query_one("SELECT * FROM students WHERE id = ?", (student_id,))
    if not student:
        return jsonify({"error": "Not found"}), 404
    student["guardians"] = db.query_all(
        "SELECT g.* FROM guardians g JOIN student_guardians sg ON sg.guardian_id = g.id WHERE sg.student_id = ?",
        (student_id,),
    )
    return jsonify(student)


@sms.route("/api/sis/promotions", methods=["POST"])
@login_required
@roles_required("super_admin")
def api_bulk_promote():
    data = request.get_json(force=True)
    res = services.bulk_promote(int(data["class_id"]), int(data["target_class_id"]))
    return jsonify(res)


# =========================================================
# ACADEMIC ENDPOINTS
# =========================================================
@sms.route("/api/academic/courses", methods=["GET"])
@login_required
def api_list_courses():
    return jsonify(DB().query_all("SELECT * FROM courses ORDER BY id DESC LIMIT 50"))


@sms.route("/api/academic/courses", methods=["POST"])
@login_required
@roles_required("super_admin", "teacher")
def api_create_course():
    data = request.get_json(force=True)
    course = services.create_course(data)
    return jsonify(course), 201


@sms.route("/api/academic/timetable", methods=["POST"])
@login_required
@roles_required("super_admin")
def api_create_timetable():
    data = request.get_json(force=True)
    res = services.create_timetable_slot(data)
    if res.get("conflict"):
        return jsonify({"error": "TIMETABLE_CONFLICT", "existing": res["existing"]}), 409
    return jsonify(res["slot"]), 201


@sms.route("/api/academic/attendance", methods=["POST"])
@login_required
@roles_required("super_admin", "teacher")
def api_record_attendance():
    data = request.get_json(force=True)
    saved = services.record_attendance(data.get("records", []), current_user()["id"])
    return jsonify({"saved": saved})


@sms.route("/api/academic/assessments", methods=["POST"])
@login_required
@roles_required("super_admin", "teacher")
def api_create_assessment():
    data = request.get_json(force=True)
    db = DB()
    db.execute(
        "INSERT INTO assessments (course_id, title, type, max_score, weight, term_id) VALUES (?, ?, ?, ?, ?, ?)",
        (
            int(data["course_id"]),
            data["title"],
            data.get("type", "exam"),
            float(data.get("max_score", 100)),
            float(data.get("weight", 100)),
            data.get("term_id", 1),
        ),
    )
    row = db.query_one("SELECT * FROM assessments ORDER BY id DESC LIMIT 1")
    return jsonify(row), 201


@sms.route("/api/academic/grades/entry", methods=["POST"])
@login_required
@roles_required("super_admin", "teacher")
def api_enter_grades():
    data = request.get_json(force=True)
    computed = services.save_grades(int(data["assessment_id"]), data.get("grades", []), current_user()["id"])
    return jsonify({
        "assessment_id": int(data["assessment_id"]),
        "saved": len(computed),
        "computed": computed,
    })


@sms.route("/api/academic/report-card/<int:student_id>", methods=["GET"])
@login_required
@require_clearance("report")
def api_report_card(student_id, term_id=None):
    card = services.build_report_card(student_id, term_id)
    return jsonify(card)


@sms.route("/api/academic/lms/quiz/<int:quiz_id>/start", methods=["POST"])
@login_required
@require_clearance("exam")
def api_start_quiz(quiz_id, student_id=None, term_id=None):
    return jsonify({
        "quiz_id": quiz_id,
        "student_id": student_id,
        "status": "STARTED",
        "message": "Exam clearance verified",
    })


# =========================================================
# FINANCIAL ENDPOINTS
# =========================================================
@sms.route("/api/finance/fee-structures", methods=["POST"])
@login_required
@roles_required("super_admin", "accountant")
def api_create_fee_structure():
    data = request.get_json(force=True)
    db = DB()
    db.execute(
        "INSERT INTO fee_structures (class_id, term_id, category, amount, is_mandatory) VALUES (?, ?, ?, ?, ?)",
        (int(data["class_id"]), int(data["term_id"]), data["category"], float(data["amount"]), int(data.get("is_mandatory", 1))),
    )
    return jsonify(db.query_one("SELECT * FROM fee_structures ORDER BY id DESC LIMIT 1")), 201


@sms.route("/api/finance/invoices", methods=["GET"])
@login_required
@roles_required("super_admin", "accountant")
def api_list_invoices():
    db = DB()
    invoices = db.query_all("SELECT * FROM invoices ORDER BY id DESC LIMIT 50")
    for inv in invoices:
        cl = db.query_one(
            "SELECT paid_pct, can_get_report FROM student_clearances WHERE student_id = ? AND term_id = ?",
            (inv["student_id"], inv["term_id"]),
        )
        inv["paid_pct"] = cl["paid_pct"] if cl else 0
        inv["can_get_report"] = bool(cl["can_get_report"]) if cl else False
    return jsonify(invoices)


@sms.route("/api/finance/invoices/generate", methods=["POST"])
@login_required
@roles_required("super_admin", "accountant")
def api_generate_invoices():
    data = request.get_json(force=True)
    res = services.generate_bulk_invoices(
        int(data["class_id"]),
        int(data["term_id"]),
        data.get("due_date"),
        data.get("categories"),
    )
    return jsonify(res), 201


@sms.route("/api/finance/invoices/<int:invoice_id>", methods=["GET"])
@login_required
def api_get_invoice(invoice_id):
    db = DB()
    inv = db.query_one("SELECT * FROM invoices WHERE id = ?", (invoice_id,))
    if not inv:
        return jsonify({"error": "Not found"}), 404
    if not can_access_student(inv["student_id"], db=db):
        return jsonify({"error": "FORBIDDEN"}), 403
    inv["items"] = db.query_all("SELECT * FROM invoice_items WHERE invoice_id = ?", (invoice_id,))
    inv["payments"] = db.query_all("SELECT * FROM payments WHERE invoice_id = ?", (invoice_id,))
    return jsonify(inv)


@sms.route("/api/finance/payments", methods=["POST"])
@login_required
@roles_required("super_admin", "accountant")
def api_record_payment():
    data = request.get_json(force=True)
    try:
        res = services.record_payment(data, received_by=current_user()["id"])
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return jsonify(res), 201


@sms.route("/api/finance/payments/<int:payment_id>/reconcile", methods=["POST"])
@login_required
@roles_required("super_admin", "accountant")
def api_reconcile_payment(payment_id):
    db = DB()
    p = db.query_one("SELECT * FROM payments WHERE id = ?", (payment_id,))
    if not p:
        return jsonify({"error": "Payment not found"}), 404
    if p["status"] == "confirmed":
        return jsonify({"message": "Already confirmed", "payment_id": payment_id})
    db.execute("UPDATE payments SET status = 'confirmed' WHERE id = ?", (payment_id,))
    inv = db.query_one("SELECT * FROM invoices WHERE id = ?", (p["invoice_id"],))
    new_paid = float(inv["amount_paid"]) + float(p["amount"])
    balance = max(0.0, float(inv["total_amount"]) - new_paid)
    status = "paid" if balance == 0 else ("partial" if new_paid > 0 else "unpaid")
    db.execute("UPDATE invoices SET amount_paid = ?, balance = ?, status = ? WHERE id = ?", (new_paid, balance, status, inv["id"]))
    clearance = services.recalculate_clearance(inv["student_id"], inv["term_id"])
    return jsonify({"payment_id": payment_id, "invoice_status": status, "balance": balance, "clearance": clearance})


@sms.route("/api/finance/reports/cashflow", methods=["GET"])
@login_required
@roles_required("super_admin", "accountant")
def api_cashflow():
    term_id = request.args.get("term_id", type=int)
    return jsonify(services.financial_cashflow_report(term_id))


# =========================================================
# INTEGRATION CLEARANCE ENDPOINT
# =========================================================
@sms.route("/api/integration/clearance/<int:student_id>", methods=["GET"])
@login_required
def api_clearance(student_id):
    db = DB()
    if not can_access_student(student_id, db=db):
        return jsonify({"error": "FORBIDDEN"}), 403
    term_id = request.args.get("term_id", type=int) or 1
    return jsonify(services.recalculate_clearance(student_id, term_id, db=db))


def register_sms(app):
    init_db()
    if "sms" not in app.blueprints:
        app.register_blueprint(sms, url_prefix="/sms")
