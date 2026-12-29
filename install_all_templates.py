"""Generates all templates, theme.css, ui.js, PWA files for all 5 Kapeeka Ultimate systems."""
import os

ROOT = os.path.dirname(os.path.abspath(__file__))

BASE_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{% block title %}{{ school_name }}{% endblock %}</title>
  <link rel="stylesheet" href="{{ url_for('static', filename='theme.css') }}">
  <link rel="stylesheet" href="{{ url_for('static', filename='css/style.css') }}">
</head>
<body>
  <header>
    <div>
      <h1>{{ school_name }} — {% block portal_name %}System{% endblock %}</h1>
      <p class="muted" style="margin:2px 0 0;font-size:12px;">"{{ school_motto }}"</p>
    </div>
    <nav>
      {% if session.get('user_id') or session.get('student_id') %}
        {% block nav %}{% endblock %}
        {% if session.get('user_id') %}
        <form method="post" action="{{ url_for('logout') }}" style="display:inline">
          <button type="submit" class="danger">Logout ({{ session.username }})</button>
        </form>
        {% else %}
        <form method="post" action="{{ url_for('logout') }}" style="display:inline">
          <button type="submit" class="danger">Logout ({{ session.reg_no }})</button>
        </form>
        {% endif %}
      {% endif %}
    </nav>
  </header>
  <div class="drawer-backdrop" id="drawerBackdrop"></div>
  <main>
    {% with messages = get_flashed_messages(with_categories=true) %}
      {% for category, message in messages %}
        <div class="flash {{ category }}">{{ message }}</div>
      {% endfor %}
    {% endwith %}
    {% block content %}{% endblock %}
  </main>
  <script src="{{ url_for('static', filename='ui.js') }}"></script>
  <script>
    (() => {
      const token = {{ csrf_token_value()|tojson }};
      document.querySelectorAll('form').forEach((form) => {
        if ((form.method || 'get').toLowerCase() !== 'post' || form.querySelector('[name="csrf_token"]')) return;
        const input = document.createElement('input');
        input.type = 'hidden'; input.name = 'csrf_token'; input.value = token;
        form.appendChild(input);
      });
    })();
  </script>
  {% block scripts %}{% endblock %}
</body>
</html>
"""

UI_JS = """
function openDrawer(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.classList.add("open");
  const bd = document.getElementById("drawerBackdrop");
  if (bd) bd.classList.add("open");
}
function closeDrawer(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.classList.remove("open");
  const bd = document.getElementById("drawerBackdrop");
  if (bd) bd.classList.remove("open");
}
document.addEventListener("DOMContentLoaded", function () {
  document.querySelectorAll(".flash").forEach(function (el) {
    setTimeout(function () {
      el.style.opacity = "0";
      setTimeout(function () { el.remove(); }, 250);
    }, 4500);
  });
  const bd = document.getElementById("drawerBackdrop");
  if (bd) bd.addEventListener("click", function () {
    document.querySelectorAll(".drawer.open").forEach(function (d) { d.classList.remove("open"); });
    bd.classList.remove("open");
  });
  document.querySelectorAll(".progress[data-pct]").forEach(function (el) {
    var pct = parseInt(el.dataset.pct, 10) || 0;
    if (pct > 100) pct = 100;
    if (pct < 0) pct = 0;
    var bar = el.querySelector("span");
    if (bar) bar.style.width = pct + "%";
  });
});
"""

STYLE_CSS = """
:root {
  --bg: #F4F7FA; --surface: #fff; --border: #DCE5EE; --text: #0F172A; --muted: #64748B;
  --primary: #0F2942; --primary-hover: #1E3A8A; --primary-soft: #E6F0FA;
  --accent: #059669; --success: #059669; --success-bg: #D1FAE5;
  --warn: #D97706; --warn-bg: #FEF3C7; --danger: #DC2626; --danger-bg: #FEE2E2;
  --radius: 10px; --shadow: 0 1px 3px rgba(15,41,66,.08);
}
* { box-sizing: border-box; }
body { font-family: Inter, system-ui, -apple-system, sans-serif; margin:0; padding:16px; background:var(--bg); color:var(--text); font-size:14px; }
header { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; background:#fff; padding:12px 16px; border-radius:10px; border:1px solid var(--border); border-top:3px solid var(--primary); margin-bottom:16px; }
header h1 { font-size:17px; margin:0; color:var(--primary); }
nav { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
nav a { text-decoration:none; color:var(--primary); font-weight:600; font-size:13px; padding:4px 8px; border-radius:6px; }
nav a:hover { background:var(--primary-soft); }
main { max-width:1200px; margin:0 auto; }
h2 { font-size:16px; margin:18px 0 8px; color:var(--primary); }
h3 { font-size:14px; margin:0 0 8px; }
.cards, .kpi-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:12px; margin:12px 0; }
.card { background:#fff; padding:14px; border-radius:10px; border:1px solid var(--border); box-shadow:var(--shadow); margin-bottom:12px; }
.card h3 { margin:0 0 6px; font-size:11.5px; color:var(--muted); text-transform:uppercase; }
.card p, .kpi-value { margin:0; font-size:20px; font-weight:700; }
.card.income p, .cleared { color:var(--success); }
.card.expense p, .owed { color:var(--danger); }
.card.balance p { color:#1D4ED8; }
.form label { display:block; margin-bottom:10px; font-weight:600; font-size:13px; }
.form input, .form select { width:100%; padding:8px; margin-top:4px; border:1px solid #CBD5E1; border-radius:7px; font-size:14px; background:#fff; }
.inline-form { display:flex; gap:8px; align-items:end; flex-wrap:wrap; }
.inline-form label { font-size:12px; font-weight:600; color:var(--muted); display:flex; flex-direction:column; gap:4px; }
.inline-form input, .inline-form select { padding:7px; border:1px solid #CBD5E1; border-radius:6px; font-size:13px; }
button, .btn { padding:8px 14px; border:0; border-radius:8px; background:var(--primary); color:#fff; font-weight:600; font-size:13px; cursor:pointer; text-decoration:none; display:inline-block; }
button:hover, .btn:hover { background:var(--primary-hover); }
button.danger { background:var(--danger); padding:4px 9px; font-size:12px; }
.btn-small { background:var(--primary-soft); color:var(--primary); border:1px solid #BFDBFE; padding:4px 9px; border-radius:6px; font-size:12px; font-weight:600; text-decoration:none; cursor:pointer; display:inline-block; }
.table-wrap { overflow-x:auto; margin:8px 0 20px; }
table { width:100%; border-collapse:collapse; background:#fff; border-radius:8px; overflow:hidden; font-size:13px; border:1px solid var(--border); }
th, td { padding:8px; border-bottom:1px solid #E8EEF5; text-align:left; vertical-align:middle; }
th { background:#EEF4FA; color:#1E3A5F; font-size:11.5px; text-transform:uppercase; }
tr:hover { background:#F8FAFC; }
.num { text-align:right; font-variant-numeric:tabular-nums; }
.tag { font-size:11.5px; padding:2px 8px; border-radius:999px; font-weight:600; background:#E2E8F0; display:inline-block; }
.tag.success, .tag.ongoing { background:var(--success-bg); color:#065F46; }
.tag.pending, .tag.newcomer { background:var(--warn-bg); color:#92400E; }
.tag.overdue, .tag.owed { background:var(--danger-bg); color:#991B1B; }
.flash { position:fixed; top:14px; right:14px; z-index:9999; padding:10px 14px; border-radius:8px; background:var(--warn-bg); color:#92400E; box-shadow:var(--shadow); font-weight:500; max-width:420px; }
.flash.success { background:var(--success-bg); color:#065F46; }
.flash.error { background:var(--danger-bg); color:#991B1B; }
.muted { color:var(--muted); font-size:12.5px; }
.empty { color:var(--muted); font-style:italic; padding:10px 0; }
code { background:#EEF4FA; padding:2px 6px; border-radius:4px; font-size:12px; }
.progress { height:8px; background:#E2E8F0; border-radius:999px; overflow:hidden; }
.progress > span { display:block; height:100%; background:var(--success); border-radius:999px; }
.progress > span.bg-success { background:var(--success); }
.progress > span.bg-warn { background:var(--warn); }
.drawer-backdrop { position:fixed; inset:0; background:rgba(15,41,66,.4); opacity:0; pointer-events:none; transition:opacity .2s; z-index:1000; }
.drawer-backdrop.open { opacity:1; pointer-events:auto; }
.drawer { position:fixed; top:0; right:0; height:100vh; width:min(440px,92vw); background:#fff; box-shadow:-4px 0 20px rgba(0,0,0,.15); transform:translateX(100%); transition:transform .22s ease-out; z-index:1001; display:flex; flex-direction:column; }
.drawer.open { transform:translateX(0); }
.drawer-header { display:flex; justify-content:space-between; align-items:center; padding:14px 16px; background:var(--primary); color:#fff; }
.drawer-header h3 { margin:0; color:#fff; }
.drawer-body { padding:16px; overflow-y:auto; flex:1; }
.marks-grid th, .marks-grid td { border:1px solid var(--border); padding:5px; text-align:center; }
.mark-input { width:55px; padding:4px; text-align:center; border:1px solid #CBD5E1; border-radius:5px; }
.report-card { background:#fff; padding:24px; border-radius:10px; border:1px solid var(--border); max-width:900px; margin:0 auto; }
.rc-header { display:flex; justify-content:space-between; flex-wrap:wrap; gap:12px; }
.rc-header h1 { margin:0; font-size:20px; color:var(--primary); }
.rc-header h2 { margin:0; font-size:16px; }
.gate-box { padding:18px; border-radius:10px; margin:18px 0; text-align:center; }
.gate-blocked { background:var(--danger-bg); color:#7F1D1D; border:2px solid #FCA5A5; }
.gate-warn { background:var(--warn-bg); color:#78350F; border:2px solid #FCD34D; }
.login-wrapper { max-width:400px; margin:40px auto; }
.login-card { background:#fff; border-radius:14px; overflow:hidden; box-shadow:0 6px 24px rgba(0,0,0,.12); border:1px solid var(--border); }
.login-head { background:linear-gradient(135deg,#0F2942,#1E3A8A); color:#fff; text-align:center; padding:20px 16px; }
.login-head h2 { margin:6px 0 2px; color:#fff; }
.login-head p { margin:0; color:#DBEAFE; font-size:12.5px; }
.student-banner { display:flex; align-items:center; gap:12px; background:#fff; padding:12px 16px; border-radius:10px; border:1px solid var(--border); margin-bottom:12px; }
.student-photo { width:60px; height:74px; object-fit:cover; border-radius:6px; border:2px solid #E2E8F0; }
@media print { body > header, nav, .no-print, .flash, .statement-toolbar { display:none !important; } body { background:#fff !important; padding:0; } .report-card, .card { box-shadow:none !important; border:0 !important; } }
"""

def write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)

def setup_static(app_folder, title):
    base = os.path.join(ROOT, app_folder)
    write(os.path.join(base, "static", "theme.css"), STYLE_CSS)
    write(os.path.join(base, "static", "ui.js"), UI_JS)
    write(os.path.join(base, "static", "css", "style.css"), "/* merged into theme.css */\n")
    write(os.path.join(base, "templates", "base.html"), BASE_HTML)

# 1. STUDENT MANAGEMENT
setup_static("1-student-management", "SMS")
write(os.path.join(ROOT, "1-student-management", "templates", "login.html"), """{% extends "base.html" %}
{% block content %}
<div class="login-wrapper"><div class="login-card">
  <div class="login-head"><h2>Student Management Login</h2><p>"We Embrace Victory"</p></div>
  <form method="post" class="form" style="padding:20px;">
    <label>Username <input type="text" name="username" placeholder="admin" required autofocus></label>
    <label>Password <input type="password" name="password" required></label>
    <button type="submit" style="width:100%;">Login</button>
  </form>
</div></div>
{% endblock %}""")

write(os.path.join(ROOT, "1-student-management", "templates", "register.html"), """{% extends "base.html" %}
{% block content %}
<p><a href="{{ url_for('dashboard') }}">← Back to students</a></p>
<h2>Register New Student</h2>
<form method="post" enctype="multipart/form-data" class="form card" style="max-width:620px;">
  <label>Full Name * <input type="text" name="full_name" required></label>
  <label>Age <input type="number" name="age" min="3" max="30"></label>
  <label>Gender <select name="gender"><option value="">Select</option><option>Male</option><option>Female</option></select></label>
  <label>Class * <input type="text" id="classInput" name="class_name" required placeholder="S.1, S.2, S.5, S.6" oninput="autoLevel()"></label>
  <label>Stream * <input type="text" name="stream" required placeholder="Blue, Green"></label>
  <label>Level * <select name="level" id="levelSelect"><option value="O-Level">O-Level (S.1–S.4)</option><option value="A-Level">A-Level (S.5–S.6)</option></select></label>
  <label>Residence * <select name="residence"><option value="Day">Day Scholar</option><option value="Boarding">Boarding Student</option></select></label>
  <label style="display:flex;align-items:center;gap:8px;"><input type="checkbox" name="pays_uniform" value="1" style="width:auto;"> Include School Uniform (UGX 220,000)</label>
  <label>Student Type <select name="student_type"><option value="Newcomer">Newcomer</option><option value="Ongoing">Ongoing</option></select></label>
  <label>Previous School <input type="text" name="previous_school"></label>
  <label>Passport Photo <input type="file" name="photo" accept=".jpg,.jpeg,.png,.webp"></label>
  <button type="submit">Register Student & Generate Reg No</button>
</form>
<script>
function autoLevel() {
  var c = (document.getElementById("classInput").value || "").toUpperCase().replace(/\\s+/g, "");
  if (c.indexOf("S.5") >= 0 || c.indexOf("S.6") >= 0) document.getElementById("levelSelect").value = "A-Level";
  else if (c.indexOf("S.") >= 0) document.getElementById("levelSelect").value = "O-Level";
}
</script>
{% endblock %}""")

write(os.path.join(ROOT, "1-student-management", "templates", "dashboard.html"), """{% extends "base.html" %}
{% block portal_name %}Student Management{% endblock %}
{% block nav %}<a href="{{ url_for('dashboard') }}">Students</a><a href="{{ url_for('register_student') }}">+ Register</a>{% endblock %}
{% block content %}
<section class="kpi-grid">
  <div class="card"><h3>Total</h3><p>{{ counts.total }}</p></div>
  <div class="card"><h3>O-Level</h3><p>{{ counts.olevel }}</p></div>
  <div class="card"><h3>A-Level</h3><p>{{ counts.alevel }}</p></div>
  <div class="card"><h3>Day</h3><p>{{ counts.day }}</p></div>
  <div class="card"><h3>Boarding</h3><p>{{ counts.boarding }}</p></div>
</section>
<div class="card">
  <form method="get" class="inline-form">
    <label>Level <select name="level"><option value="">All</option><option value="O-Level" {% if level_filter=='O-Level' %}selected{% endif %}>O-Level</option><option value="A-Level" {% if level_filter=='A-Level' %}selected{% endif %}>A-Level</option></select></label>
    <label>Residence <select name="residence"><option value="">All</option><option value="Day" {% if res_filter=='Day' %}selected{% endif %}>Day</option><option value="Boarding" {% if res_filter=='Boarding' %}selected{% endif %}>Boarding</option></select></label>
    <label>Class <select name="class"><option value="">All</option>{% for c in classes %}<option value="{{ c }}" {% if c==class_filter %}selected{% endif %}>{{ c }}</option>{% endfor %}</select></label>
    <label>Type <select name="type"><option value="">All</option><option value="Newcomer" {% if type_filter=='Newcomer' %}selected{% endif %}>Newcomer</option><option value="Ongoing" {% if type_filter=='Ongoing' %}selected{% endif %}>Ongoing</option></select></label>
    <button type="submit">Filter</button>
    <a class="btn-small" href="{{ url_for('register_student') }}">+ Register Student</a>
  </form>
</div>
<div class="table-wrap"><table>
  <thead><tr><th>Photo</th><th>Reg No</th><th>Full Name</th><th>Level</th><th>Class</th><th>Residence</th><th>Type</th><th>Pay Code</th><th>Action</th></tr></thead>
  <tbody>
  {% for s in students %}
  <tr>
    <td>{% if s.photo_filename %}<img src="{{ url_for('serve_photo', filename=s.photo_filename) }}" style="width:36px;height:36px;border-radius:50%;object-fit:cover;">{% else %}—{% endif %}</td>
    <td><code>{{ s.reg_no }}</code></td>
    <td><strong>{{ s.full_name }}</strong></td>
    <td><span class="tag">{{ s.level }}</span></td>
    <td>{{ s.class_name }} ({{ s.stream }})</td>
    <td><span class="tag {% if s.residence=='Boarding' %}pending{% else %}success{% endif %}">{{ s.residence }}</span></td>
    <td>{{ s.student_type }}</td>
    <td>{% if s.pay_code %}<code>{{ s.pay_code }}</code>{% else %}<span class="tag pending">Pending</span>{% endif %}</td>
    <td><form method="post" action="{{ url_for('reset_student_password', student_id=s.id) }}" onsubmit="return confirm('Reset password?');"><button type="submit" class="btn-small">Reset PW</button></form></td>
  </tr>
  {% else %}<tr><td colspan="9" class="empty">No students yet.</td></tr>{% endfor %}
  </tbody>
</table></div>
{% endblock %}""")

# 3. STAFF PORTAL
setup_static("3-staff-portal", "Staff Portal")
write(os.path.join(ROOT, "3-staff-portal", "templates", "login.html"), """{% extends "base.html" %}
{% block content %}
<div class="login-wrapper"><div class="login-card">
  <div class="login-head"><h2>Teacher / Staff Login</h2><p>"We Embrace Victory"</p></div>
  <form method="post" class="form" style="padding:20px;">
    <label>Username <input type="text" name="username" placeholder="teacher" required autofocus></label>
    <label>Password <input type="password" name="password" required></label>
    <button type="submit" style="width:100%;">Login</button>
  </form>
</div></div>
{% endblock %}""")

write(os.path.join(ROOT, "3-staff-portal", "templates", "dashboard.html"), """{% extends "base.html" %}
{% block portal_name %}Staff Portal{% endblock %}
{% block nav %}<a href="{{ url_for('dashboard') }}">Marks &amp; Timetable</a>{% endblock %}
{% block content %}
<div class="card"><form method="get" class="inline-form">
  <label>Class <select name="class"><option value="">All</option>{% for c in classes %}<option value="{{ c }}" {% if c==selected_class %}selected{% endif %}>{{ c }}</option>{% endfor %}</select></label>
  <label>Stream <select name="stream"><option value="">All</option>{% for st in streams %}<option value="{{ st }}" {% if st==selected_stream %}selected{% endif %}>{{ st }}</option>{% endfor %}</select></label>
  <label>Term <select name="term">{% for t in ["Term 1","Term 2","Term 3"] %}<option {% if t==selected_term %}selected{% endif %}>{{ t }}</option>{% endfor %}</select></label>
  <button type="submit">Apply</button>
</form></div>
<div class="card"><h3>Termly Marks Entry Grid — {{ selected_class or "—" }} ({{ selected_stream or "—" }}) · {{ selected_term }}</h3>
{% if students and selected_class and selected_stream %}
<form method="post" action="{{ url_for('save_results_grid') }}">
  <input type="hidden" name="class_name" value="{{ selected_class }}">
  <input type="hidden" name="stream" value="{{ selected_stream }}">
  <input type="hidden" name="term" value="{{ selected_term }}">
  <div class="inline-form" style="margin-bottom:8px;"><label>Exam Type <select name="exam_type"><option>End of Term</option><option>Mid-Term Test</option><option>Weekly Test</option><option>Mock Exam</option></select></label><button type="submit">💾 Save All Marks</button></div>
  <div class="table-wrap"><table class="marks-grid"><thead><tr><th>#</th><th>Reg No</th><th>Student Name</th>{% for sub in subjects %}<th>{{ sub.code or sub.name }}</th>{% endfor %}</tr></thead>
  <tbody>{% for s in students %}<tr><td>{{ loop.index }}</td><td><code>{{ s.reg_no }}</code></td><td><strong>{{ s.full_name }}</strong></td>{% for sub in subjects %}{% set val = existing_marks.get((s.id, sub.name), '') if existing_marks else '' %}<td><input type="number" min="0" max="100" name="mark_{{ s.id }}_{{ sub.name }}" value="{{ val }}" class="mark-input"></td>{% endfor %}</tr>{% endfor %}</tbody></table></div>
</form>
{% else %}<p class="empty">Select Class and Stream above, then click Apply to load the marks grid.</p>{% endif %}
</div>
<h2>Recent Marks Entered ({{ recent_results|length }})</h2>
<table><thead><tr><th>Student</th><th>Class</th><th>Term</th><th>Exam</th><th>Subject</th><th>Marks</th><th>By</th><th></th></tr></thead>
<tbody>{% for r in recent_results %}<tr><td>{{ r.full_name }} <code>{{ r.reg_no }}</code></td><td>{{ r.class_name }} ({{ r.stream }})</td><td>{{ r.term }}</td><td>{{ r.exam_type }}</td><td>{{ r.subject }}</td><td><strong>{{ r.marks }}%</strong></td><td>{{ r.entered_by }}</td>
<td><form method="post" action="{{ url_for('delete_result', result_id=r.id) }}" onsubmit="return confirm('Delete?');"><button type="submit" class="danger">Delete</button></form></td></tr>{% else %}<tr><td colspan="8" class="empty">No marks yet.</td></tr>{% endfor %}</tbody></table>
<div class="card"><h3>Add Exam / Test Timetable Entry</h3>
<form method="post" action="{{ url_for('add_timetable') }}" class="inline-form">
  <label>Class <input type="text" name="class_name" list="class-list" required>{% for c in classes %}<datalist id="class-list"><option value="{{ c }}"></datalist>{% endfor %}</label>
  <label>Stream <input type="text" name="stream" value="All"></label>
  <label>Type <select name="item_type"><option value="exam">Exam</option><option value="test">Test</option></select></label>
  <label>Subject <select name="subject" required>{% for sub in subjects %}<option value="{{ sub.name }}">{{ sub.name }}</option>{% endfor %}</select></label>
  <label>Title <input type="text" name="title" required></label>
  <label>Date <input type="date" name="exam_date" required></label>
  <label>Start <input type="time" name="start_time" required></label>
  <label>End <input type="time" name="end_time" required></label>
  <label>Venue <input type="text" name="venue" value="Main Hall"></label>
  <label>Term <select name="term"><option>Term 1</option><option>Term 2</option><option>Term 3</option></select></label>
  <button type="submit">Save Timetable</button>
</form></div>
<h2>Exam / Test Timetables ({{ timetables|length }})</h2>
<table><thead><tr><th>Class</th><th>Type</th><th>Subject</th><th>Title</th><th>Date</th><th>Time</th><th>Venue</th><th></th></tr></thead>
<tbody>{% for t in timetables %}<tr><td>{{ t.class_name }} ({{ t.stream }})</td><td><span class="tag">{{ t.item_type }}</span></td><td>{{ t.subject }}</td><td>{{ t.title }}</td><td>{{ t.exam_date }}</td><td>{{ t.start_time }}–{{ t.end_time }}</td><td>{{ t.venue }}</td><td><form method="post" action="{{ url_for('delete_timetable', tt_id=t.id) }}"><button type="submit" class="danger">Delete</button></form></td></tr>{% else %}<tr><td colspan="8" class="empty">No timetable entries.</td></tr>{% endfor %}</tbody></table>
{% endblock %}""")

# 4. ACADEMIC SYSTEM
setup_static("4-academic-system", "Academic")
write(os.path.join(ROOT, "4-academic-system", "templates", "login.html"), """{% extends "base.html" %}
{% block content %}
<div class="login-wrapper"><div class="login-card">
  <div class="login-head"><h2>Academic Office Login</h2><p>"We Embrace Victory"</p></div>
  <form method="post" class="form" style="padding:20px;">
    <label>Username <input type="text" name="username" placeholder="academic" required autofocus></label>
    <label>Password <input type="password" name="password" required></label>
    <button type="submit" style="width:100%;">Login</button>
  </form>
</div></div>
{% endblock %}""")

write(os.path.join(ROOT, "4-academic-system", "templates", "dashboard.html"), """{% extends "base.html" %}
{% block portal_name %}Academic Management{% endblock %}
{% block nav %}<a href="{{ url_for('dashboard') }}">Rankings &amp; Reports</a>{% endblock %}
{% block content %}
<div class="card"><form method="get" class="inline-form">
  <label>Class <select name="class"><option value="">-- Select --</option>{% for c in classes %}<option value="{{ c }}" {% if c==selected_class %}selected{% endif %}>{{ c }}</option>{% endfor %}</select></label>
  <label>Stream <select name="stream"><option value="">-- Select --</option>{% for st in streams %}<option value="{{ st }}" {% if st==selected_stream %}selected{% endif %}>{{ st }}</option>{% endfor %}</select></label>
  <label>Term <select name="term">{% for t in ["Term 1","Term 2","Term 3"] %}<option {% if t==selected_term %}selected{% endif %}>{{ t }}</option>{% endfor %}</select></label>
  <button type="submit">Load</button>
</form></div>
{% if selected_class and selected_stream %}
<div class="card" style="display:flex;gap:12px;flex-wrap:wrap;align-items:center;">
  <form method="post" action="{{ url_for('compute_rankings') }}"><input type="hidden" name="class_name" value="{{ selected_class }}"><input type="hidden" name="stream" value="{{ selected_stream }}"><input type="hidden" name="term" value="{{ selected_term }}"><button type="submit" class="btn">Compute Rankings</button></form>
  <form method="post" action="{{ url_for('promote_class') }}" style="display:inline-flex;gap:6px;align-items:center;" onsubmit="return confirm('Promote class? S.4 becomes A-Level.');">
    <input type="hidden" name="class_name" value="{{ selected_class }}"><input type="hidden" name="stream" value="{{ selected_stream }}"><input type="hidden" name="term" value="{{ selected_term }}">
    <label style="margin:0;">New Stream <input type="text" name="new_stream" value="{{ selected_stream }}" style="width:85px;"></label>
    <button type="submit" class="btn-small">⬆ Promote Class</button>
  </form>
</div>
<h2>{{ selected_class }} ({{ selected_stream }}) — {{ selected_term }} Reports ({{ reports|length }})</h2>
<div class="table-wrap"><table>
  <thead><tr><th>Pos</th><th>Reg No</th><th>Student</th><th class="num">Total</th><th>Average</th><th>Grade</th><th>Agg</th><th>Fees</th><th>Comments &amp; Promotion</th><th>Report</th></tr></thead>
  <tbody>{% for r in reports %}
  <tr>
    <td><strong>{{ r.position }}</strong>/{{ r.out_of }}</td>
    <td><code>{{ r.reg_no }}</code></td>
    <td><strong>{{ r.full_name }}</strong></td>
    <td class="num"><strong>{{ r.total_marks }}</strong></td>
    <td>{{ r.average_marks }}%</td>
    <td><span class="tag">{{ r.grade }}</span></td>
    <td>{{ r.aggregate }}</td>
    <td>{% if r.fee.cleared %}<span class="tag success">CLEARED</span>{% else %}<span class="tag overdue">OWING</span>{% endif %}</td>
    <td style="min-width:260px;"><form method="post" action="{{ url_for('update_report', report_id=r.id) }}">
      <input type="hidden" name="back_class" value="{{ selected_class }}"><input type="hidden" name="back_stream" value="{{ selected_stream }}"><input type="hidden" name="back_term" value="{{ selected_term }}">
      <input type="text" name="teacher_comment" value="{{ r.teacher_comment or '' }}" placeholder="Teacher Comment" style="width:100%;margin-bottom:3px;padding:4px;">
      <input type="text" name="head_comment" value="{{ r.head_comment or '' }}" placeholder="Head Comment" style="width:100%;margin-bottom:3px;padding:4px;">
      <input type="text" name="promotion_status" value="{{ r.promotion_status or '' }}" placeholder="Promotion Status" style="width:100%;margin-bottom:3px;padding:4px;">
      <label style="font-size:12px;"><input type="checkbox" name="published" value="1" {% if r.published %}checked{% endif %}> Publish</label>
      <button type="submit" class="btn-small">Save</button>
    </form></td>
    <td><a class="btn-small" target="_blank" href="{{ url_for('report_card', student_id=r.student_id, term=selected_term) }}">🖨 Report Card</a></td>
  </tr>
  {% else %}<tr><td colspan="10" class="empty">No computed reports yet. Click "Compute Rankings".</td></tr>{% endfor %}</tbody>
</table></div>
{% else %}<p class="empty">Choose Class and Stream above, then click Load.</p>{% endif %}
{% endblock %}""")

write(os.path.join(ROOT, "4-academic-system", "templates", "report_card.html"), """{% extends "base.html" %}
{% block content %}
<div class="no-print" style="display:flex;justify-content:space-between;margin-bottom:10px;"><a class="btn-small" href="{{ url_for('dashboard', **{'class': student.class_name, 'stream': student.stream, 'term': report.term}) }}">← Back</a><button type="button" onclick="window.print()">🖨 Print / PDF</button></div>
<div class="report-card">
  <div class="rc-header"><div><h1>{{ school_name }}</h1><p>{{ school_contact }}</p><p><em>"{{ school_motto }}"</em></p></div><div style="text-align:right;"><h2>TERMINAL REPORT CARD</h2><p>Term: {{ report.term }}</p><p>Date: {{ printed_on }}</p></div></div>
  <hr>
  <table><tr><th>Student Name</th><td>{{ student.full_name }}</td><th>Reg No</th><td><code>{{ student.reg_no }}</code></td></tr><tr><th>Class &amp; Stream</th><td>{{ student.class_name }} ({{ student.stream }})</td><th>Fees Status</th><td>{% if fee.cleared %}CLEARED{% else %}OWING {{ fee.balance | ugx }}{% endif %}</td></tr></table>
  <table><thead><tr><th>Subject</th><th class="num">Marks</th><th class="num">Grade</th><th class="num">Points</th><th>Remark</th></tr></thead><tbody>{% for row in subject_rows %}<tr><td>{{ row.subject }}</td><td class="num">{{ row.marks }}</td><td class="num"><strong>{{ row.grade }}</strong></td><td class="num">{{ row.points }}</td><td>{{ row.remark }}</td></tr>{% endfor %}</tbody></table>
  <table style="max-width:520px;"><tbody><tr><th>Total Marks</th><td>{{ report.total_marks }}</td><th>Average</th><td>{{ report.average_marks }}%</td></tr><tr><th>Overall Grade</th><td>{{ report.grade }}</td><th>Aggregate</th><td>{{ report.aggregate }}</td></tr><tr><th>Position</th><td colspan="3"><strong>{{ report.position }} / {{ report.out_of }}</strong></td></tr></tbody></table>
  <p><strong>Class Teacher:</strong> {{ report.teacher_comment or "—" }}</p>
  <p><strong>Head Teacher:</strong> {{ report.head_comment or "—" }}</p>
  <p><strong>Promotion:</strong> {{ report.promotion_status or "—" }}</p>
  <div style="display:flex;justify-content:space-between;margin-top:30px;"><div><p>___________________</p><p>Class Teacher</p></div><div><p>___________________</p><p>Head Teacher</p></div></div>
</div>
{% endblock %}""")

# 5. STUDENT PORTAL
setup_static("5-student-portal", "Student Portal")
write(os.path.join(ROOT, "5-student-portal", "templates", "login.html"), """{% extends "base.html" %}
{% block content %}
<div class="login-wrapper"><div class="login-card">
  <div class="login-head"><h2>{{ school_name }}</h2><p>Student Portal — "{{ school_motto }}"</p></div>
  <form method="post" class="form" style="padding:20px;">
    <label>Registration Number <input type="text" name="reg_no" placeholder="e.g. KHS/2026/001" required autofocus></label>
    <label>Password <input type="password" name="password" required></label>
    <button type="submit" style="width:100%;">Login to Student Portal</button>
  </form>
  <p class="muted" style="text-align:center;padding:0 12px 14px;">Use Reg No + Password issued by the school office.</p>
</div></div>
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "dashboard.html"), """{% extends "base.html" %}
{% block portal_name %}Student Portal{% endblock %}
{% block nav %}<a href="{{ url_for('dashboard') }}">Dashboard</a><a href="{{ url_for('results') }}">Results</a><a href="{{ url_for('fees') }}">Fees</a><a href="{{ url_for('timetable') }}">Timetable</a><a href="{{ url_for('portal_features.announcements') }}">Announcements</a><a href="{{ url_for('portal_features.assignments') }}">Assignments</a><a href="{{ url_for('portal_features.quizzes') }}">Quizzes</a><a href="{{ url_for('portal_features.attendance') }}">Attendance</a><a href="{{ url_for('change_password') }}">Password</a>{% endblock %}
{% block content %}
<div class="student-banner">{% if student.photo_filename %}<img src="{{ url_for('serve_photo', filename=student.photo_filename) }}" class="student-photo">{% endif %}
  <div><h2 style="margin:0;">{{ student.full_name }}</h2><p class="muted"><code>{{ student.reg_no }}</code> · <strong>{{ student.level }}</strong> · {{ student.class_name }} ({{ student.stream }}) · <span class="tag">{{ student.residence }}</span></p></div>
</div>
{% set paid_pct = ((fee.paid / fee.total_fees * 100) | round(0) | int) if fee.total_fees > 0 else 0 %}
<div class="card"><h3>Fees Clearance ({{ current_term }})</h3><div class="progress" data-pct="{{ paid_pct }}" style="margin:6px 0;"><span class="{% if fee.cleared %}bg-success{% else %}bg-warn{% endif %}"></span></div>
<p>Total: <strong>{{ fee.total_fees | ugx }}</strong> · Paid: <strong>{{ fee.paid | ugx }}</strong> · Balance: <strong class="{% if fee.balance > 0 %}owed{% else %}cleared{% endif %}">{{ fee.balance | ugx }}</strong></p>
{% if fee.cleared %}<span class="tag success">✅ CLEARED</span>{% else %}<span class="tag overdue">🔒 OWING</span>{% endif %}</div>
<section class="kpi-grid"><a class="card" href="{{ url_for('results') }}" style="text-decoration:none;"><h3>Results</h3><p style="font-size:15px;color:var(--primary);">View Report Card →</p></a><a class="card" href="{{ url_for('fees') }}" style="text-decoration:none;"><h3>Fees</h3><p style="font-size:15px;color:var(--primary);">Balance &amp; History →</p></a><a class="card" href="{{ url_for('timetable') }}" style="text-decoration:none;"><h3>Timetable</h3><p style="font-size:15px;color:var(--primary);">Exams &amp; Lessons →</p></a></section>
{% if latest_report %}<div class="card"><h3>Latest Published Report — {{ latest_report.term }}</h3><p>Total: {{ latest_report.total_marks }} · Average: {{ latest_report.average_marks }}% · Grade: <span class="tag">{{ latest_report.grade }}</span> · Position: {{ latest_report.position }}/{{ latest_report.out_of }}</p><a class="btn-small" href="{{ url_for('results', term=latest_report.term) }}">Open Report</a></div>{% endif %}
<h2>Upcoming Exams &amp; Tests</h2>{% for u in upcoming %}<div class="card"><strong>{{ u.subject }} — {{ u.title }}</strong> <span class="muted">({{ u.exam_date }} {{ u.start_time }}–{{ u.end_time }} · {{ u.venue }})</span> <span class="tag">{{ u.item_type }}</span></div>{% else %}<p class="empty">No upcoming exams.</p>{% endfor %}
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "results.html"), """{% extends "base.html" %}
{% block content %}
<h2>Results — {{ student.full_name }}</h2>
<form method="get" class="inline-form no-print" style="margin-bottom:10px;"><label>Term <select name="term">{% for t in terms %}<option value="{{ t }}" {% if t==selected_term %}selected{% endif %}>{{ t }}</option>{% else %}<option value="">No terms</option>{% endfor %}</select></label><button type="submit">Show</button>{% if gate=='ok' %} <button type="button" onclick="window.print()">🖨 Print</button>{% endif %}</form>
{% if gate=='no_fee_structure' %}<div class="gate-box gate-warn">Fee structure for {{ selected_term }} not set yet.</div>
{% elif gate=='blocked_fees' %}<div class="gate-box gate-blocked"><h3>🔒 Results Withheld</h3><p>Clear your outstanding balance of <strong>{{ fee.balance | ugx }}</strong> to view {{ selected_term }} results.</p><p>Total: {{ fee.total_fees | ugx }} · Paid: {{ fee.paid | ugx }}</p></div>
{% elif gate=='pending_publish' %}<div class="gate-box gate-warn"><h3>Fees Cleared ✅ — Results Pending Publication</h3><p>Check back later after Academic Office publishes {{ selected_term }}.</p></div>
{% else %}
<div class="report-card"><div class="rc-header"><div><h1>{{ school_name }}</h1><p><em>"{{ school_motto }}"</em></p></div><div style="text-align:right;"><h2>TERMINAL REPORT CARD</h2><p>Term: {{ selected_term }}</p></div></div><hr>
<table><tr><th>Student</th><td>{{ student.full_name }}</td><th>Reg No</th><td><code>{{ student.reg_no }}</code></td></tr><tr><th>Class</th><td>{{ student.class_name }} ({{ student.stream }})</td><th>Fees</th><td>CLEARED</td></tr></table>
<table><thead><tr><th>Subject</th><th class="num">Marks</th><th class="num">Grade</th><th class="num">Points</th><th>Remark</th></tr></thead><tbody>{% for row in subject_rows %}<tr><td>{{ row.subject }}</td><td class="num">{{ row.marks }}</td><td class="num"><strong>{{ row.grade }}</strong></td><td class="num">{{ row.points }}</td><td>{{ row.remark }}</td></tr>{% endfor %}</tbody></table>
<table style="max-width:520px;"><tbody><tr><th>Total</th><td>{{ report.total_marks }}</td><th>Average</th><td>{{ report.average_marks }}%</td></tr><tr><th>Grade</th><td>{{ report.grade }}</td><th>Aggregate</th><td>{{ report.aggregate }}</td></tr><tr><th>Position</th><td colspan="3"><strong>{{ report.position }} / {{ report.out_of }}</strong></td></tr></tbody></table>
<p><strong>Class Teacher:</strong> {{ report.teacher_comment or "—" }}</p><p><strong>Head Teacher:</strong> {{ report.head_comment or "—" }}</p><p><strong>Promotion:</strong> {{ report.promotion_status or "—" }}</p></div>
{% endif %}
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "fees.html"), """{% extends "base.html" %}
{% block content %}
<h2>Fees Balance — {{ student.full_name }}</h2>
<h3>Per-Term Summary</h3>
<table><thead><tr><th>Term</th><th class="num">Tuition</th><th class="num">Req.</th><th class="num">Med.</th><th class="num">Prac.</th><th class="num">Total</th><th class="num">Paid</th><th class="num">Balance</th><th>Status</th></tr></thead>
<tbody>{% for t in terms_summary %}<tr><td>{{ t.term }}</td><td class="num">{{ t.structure.tuition_fees | ugx }}</td><td class="num">{{ t.structure.requirements | ugx }}</td><td class="num">{{ t.structure.medical | ugx }}</td><td class="num">{{ t.structure.practical | ugx }}</td><td class="num"><strong>{{ t.total_fees | ugx }}</strong></td><td class="num">{{ t.paid | ugx }}</td><td class="num {% if t.balance > 0 %}owed{% else %}cleared{% endif %}">{{ t.balance | ugx }}</td><td>{% if t.cleared %}<span class="tag success">CLEARED</span>{% else %}<span class="tag pending">OWING</span>{% endif %}</td></tr>{% endfor %}</tbody></table>
{% if student.pays_uniform %}<h3>School Uniform ({{ terms_summary[0].uniform_fee | ugx }})</h3><p>Paid: <strong>{{ terms_summary[0].uniform_paid | ugx }}</strong> · Balance: <strong>{{ terms_summary[0].uniform_balance | ugx }}</strong></p>{% endif %}
<h2>Payment History ({{ payments|length }})</h2>
<table><thead><tr><th>Date</th><th>Category</th><th>Term</th><th class="num">Amount</th><th>Method</th><th>Receipt</th></tr></thead><tbody>{% for p in payments %}<tr><td>{{ p.date }}</td><td><span class="tag">{{ p.fee_category or 'School Fees' }}</span></td><td>{{ p.term }}</td><td class="num"><strong>{{ p.amount | ugx }}</strong></td><td>{{ p.method }}</td><td>{{ p.receipt_no or "—" }}</td></tr>{% else %}<tr><td colspan="6" class="empty">No payments yet.</td></tr>{% endfor %}</tbody></table>
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "timetable.html"), """{% extends "base.html" %}
{% block content %}
<h2>Exams &amp; Tests — {{ student.class_name }} ({{ student.stream }})</h2>
<table><thead><tr><th>Date</th><th>Time</th><th>Type</th><th>Subject</th><th>Title</th><th>Term</th><th>Venue</th></tr></thead><tbody>{% for e in upcoming %}<tr><td>{{ e.exam_date }}</td><td>{{ e.start_time }}–{{ e.end_time }}</td><td><span class="tag">{{ e.item_type }}</span></td><td>{{ e.subject }}</td><td>{{ e.title }}</td><td>{{ e.term }}</td><td>{{ e.venue }}</td></tr>{% else %}<tr><td colspan="7" class="empty">No upcoming exams.</td></tr>{% endfor %}</tbody></table>
{% if lesson_rows %}<h2>Lesson Timetable</h2><table><thead><tr><th>Day</th><th>Subject</th><th>Time</th><th>Room</th></tr></thead><tbody>{% for l in lesson_rows %}<tr><td>{{ l.weekday }}</td><td>{{ l.subject }}</td><td>{{ l.starts_at }}–{{ l.ends_at }}</td><td>{{ l.room }}</td></tr>{% endfor %}</tbody></table>{% endif %}
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "change_password.html"), """{% extends "base.html" %}
{% block content %}
<p><a href="{{ url_for('dashboard') }}">← Back</a></p>
<h2>Change Password</h2>
<form method="post" class="form card" style="max-width:400px;">
  <label>Current Password <input type="password" name="current" required></label>
  <label>New Password (min 6) <input type="password" name="new" minlength="6" required></label>
  <label>Confirm New Password <input type="password" name="confirm" minlength="6" required></label>
  <button type="submit">Update Password</button>
</form>
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "privacy.html"), """{% extends "base.html" %}
{% block content %}
<h2>Privacy Policy — {{ school_name }}</h2>
<p>This portal is operated by {{ school_name }} for students and parents to view fees, timetables, and published results.</p>
<p>Data collected: Reg No, Name, Class/Stream, Photo, Fee Payments, Results. Used strictly for school administration. Contact: {{ school_contact }}</p>
{% endblock %}""")

# Portal feature templates
write(os.path.join(ROOT, "5-student-portal", "templates", "announcements.html"), """{% extends "base.html" %}
{% block content %}
<h2>School Announcements</h2>
{% for a in announcements %}<div class="card"><h3>{{ a.title }}</h3><p>{{ a.body }}</p><p class="muted">{{ a.created_at }} · {{ a.created_by }}</p></div>{% else %}<p class="empty">No announcements yet.</p>{% endfor %}
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "syllabi.html"), """{% extends "base.html" %}
{% block content %}
<h2>Class Syllabi — {{ student.class_name }} ({{ student.stream }})</h2>
{% for s in syllabi %}<div class="card"><h3>{{ s.subject }} — {{ s.title }} ({{ s.term }})</h3><p>{{ s.content }}</p></div>{% else %}<p class="empty">No syllabi published yet.</p>{% endfor %}
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "student_assignments.html"), """{% extends "base.html" %}
{% block content %}
<h2>Assignments — {{ student.class_name }} ({{ student.stream }})</h2>
{% for a in assignments %}
<div class="card">
  <h3>{{ a.title }} <span class="tag">{{ a.subject }}</span></h3>
  <p>{{ a.description }}</p>
  <p class="muted">Due: {{ a.due_at or "No deadline" }} · Type: {{ a.submission_type }}</p>
  {% if a.submission_id %}
    <p><span class="tag success">Submitted</span> at {{ a.submitted_at }} {% if a.score is not none %} · Score: {{ a.score }}{% endif %}</p>
    {% if a.feedback %}<p>Feedback: {{ a.feedback }}</p>{% endif %}
    <a class="btn-small" href="{{ url_for('portal_features.submit_assignment', assignment_id=a.id) }}">Update Submission</a>
  {% else %}
    <a class="btn" href="{{ url_for('portal_features.submit_assignment', assignment_id=a.id) }}">Submit Assignment</a>
  {% endif %}
</div>
{% else %}<p class="empty">No assignments published for your class.</p>{% endfor %}
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "assignment_submit.html"), """{% extends "base.html" %}
{% block content %}
<p><a href="{{ url_for('portal_features.assignments') }}">← Back to Assignments</a></p>
<h2>{{ assignment.title }}</h2>
<div class="card"><p>{{ assignment.description }}</p><p class="muted">Due: {{ assignment.due_at or "No deadline" }} · Submission type: {{ assignment.submission_type }}</p>
<form method="post" enctype="multipart/form-data" class="form">
  <label>Written Answer <textarea name="answer_text" rows="5" style="width:100%;padding:8px;border:1px solid #CBD5E1;border-radius:7px;">{{ existing.answer_text if existing else '' }}</textarea></label>
  <label>Upload Document (PDF/DOC/JPG/PNG, max 10 MB) <input type="file" name="document" accept=".pdf,.doc,.docx,.jpg,.jpeg,.png"></label>
  <button type="submit">Submit Assignment</button>
</form></div>
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "course_registration.html"), """{% extends "base.html" %}
{% block content %}
<h2>Course Registration</h2>
<form method="get" class="inline-form" style="margin-bottom:10px;">
  <label>Term <select name="term">{% for t in ["Term 1","Term 2","Term 3"] %}<option {% if t==term %}selected{% endif %}>{{ t }}</option>{% endfor %}</select></label>
  <label>Year <input type="number" name="academic_year" value="{{ academic_year }}" style="width:90px;"></label>
  <button type="submit">Load</button>
</form>
<form method="post" class="card form">
  <input type="hidden" name="term" value="{{ term }}">
  <input type="hidden" name="academic_year" value="{{ academic_year }}">
  {% for s in subjects %}
  <label style="display:flex;align-items:center;gap:8px;">
    <input type="checkbox" name="subject_names" value="{{ s.name }}" {% if s.name in enrolled %}checked{% endif %}>
    {{ s.name }} {% if s.name in enrolled %}<span class="tag">{{ enrolled[s.name] }}</span>{% endif %}
  </label>
  {% endfor %}
  <button type="submit">Save Course Selections</button>
</form>
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "student_quizzes.html"), """{% extends "base.html" %}
{% block content %}
<h2>Quizzes — {{ student.class_name }} ({{ student.stream }})</h2>
{% for q in quizzes %}
<div class="card">
  <h3>{{ q.title }} <span class="tag">{{ q.subject }}</span></h3>
  <p>{{ q.instructions }}</p>
  <p class="muted">Opens: {{ q.opens_at or "Anytime" }} · Closes: {{ q.closes_at or "No limit" }}</p>
  {% if q.submitted_at %}
    <p><span class="tag success">Submitted</span> Score: {{ q.score }} / {{ q.max_score }}</p>
  {% else %}
    <a class="btn" href="{{ url_for('portal_features.take_quiz', quiz_id=q.id) }}">Take Quiz</a>
  {% endif %}
</div>
{% else %}<p class="empty">No quizzes available.</p>{% endfor %}
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "take_quiz.html"), """{% extends "base.html" %}
{% block content %}
<p><a href="{{ url_for('portal_features.quizzes') }}">← Back to Quizzes</a></p>
<h2>{{ quiz.title }}</h2>
<div class="card"><p>{{ quiz.instructions }}</p>
<form method="post" class="form">
  {% for q in questions %}
  <div class="card">
    <p><strong>{{ loop.index }}. {{ q.question_text }}</strong> ({{ q.points }} pts)</p>
    <label style="display:block;"><input type="radio" name="question_{{ q.id }}" value="A"> {{ q.option_a }}</label>
    <label style="display:block;"><input type="radio" name="question_{{ q.id }}" value="B"> {{ q.option_b }}</label>
    <label style="display:block;"><input type="radio" name="question_{{ q.id }}" value="C"> {{ q.option_c }}</label>
    <label style="display:block;"><input type="radio" name="question_{{ q.id }}" value="D"> {{ q.option_d }}</label>
  </div>
  {% endfor %}
  <button type="submit">Submit Quiz (1 attempt only)</button>
</form></div>
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "student_scholarships.html"), """{% extends "base.html" %}
{% block content %}
<h2>Scholarships &amp; Awards</h2>
<table><thead><tr><th>Name</th><th>Sponsor</th><th class="num">Amount</th><th>Year</th><th>Term</th><th>Status</th></tr></thead>
<tbody>{% for a in awards %}<tr><td>{{ a.name }}</td><td>{{ a.sponsor }}</td><td class="num">{{ a.currency }} {{ a.award_amount }}</td><td>{{ a.academic_year }}</td><td>{{ a.term }}</td><td><span class="tag success">{{ a.status }}</span></td></tr>{% else %}<tr><td colspan="6" class="empty">No scholarships recorded.</td></tr>{% endfor %}</tbody></table>
{% endblock %}""")

write(os.path.join(ROOT, "5-student-portal", "templates", "student_attendance.html"), """{% extends "base.html" %}
{% block content %}
<h2>Attendance Records</h2>
{% if alerts %}<div class="card"><h3>Absence Alerts</h3>{% for a in alerts %}<p><span class="tag overdue">{{ a.status }}</span> {{ a.attendance_date }} — {{ a.alert_text }}</p>{% endfor %}</div>{% endif %}
<table><thead><tr><th>Date</th><th>Status</th><th>Notes</th></tr></thead><tbody>{% for r in records %}<tr><td>{{ r.attendance_date }}</td><td><span class="tag {% if r.status=='Present' %}success{% else %}overdue{% endif %}">{{ r.status }}</span></td><td>{{ r.notes or "—" }}</td></tr>{% else %}<tr><td colspan="3" class="empty">No attendance records.</td></tr>{% endfor %}</tbody></table>
{% endblock %}""")

# PWA manifest + sw for Student Portal
write(os.path.join(ROOT, "5-student-portal", "static", "manifest.json"), """{
  "name": "Kapeeka High School Student Portal",
  "short_name": "KHS Portal",
  "start_url": "/login",
  "display": "standalone",
  "background_color": "#F4F7FA",
  "theme_color": "#1E3A8A"
}""")
write(os.path.join(ROOT, "5-student-portal", "static", "sw.js"), """self.addEventListener("install", e => self.skipWaiting());
self.addEventListener("activate", e => self.clients.claim());
self.addEventListener("fetch", e => { if (e.request.method === "GET") e.respondWith(fetch(e.request).catch(() => caches.match(e.request))); });""")

print("ALL templates, theme.css, ui.js and PWA files installed successfully for all 5 systems!")
