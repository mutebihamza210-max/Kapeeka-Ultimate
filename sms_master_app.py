import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from flask import Flask, jsonify, render_template_string
from sms_core.api import register_sms
from web_security import init_csrf, init_login_rate_limit

app = Flask(__name__)
init_csrf(app)
init_login_rate_limit(app)
master_secret = os.environ.get("SECRET_KEY")
if not master_secret and os.environ.get("APP_ENV", "").lower() == "production":
    raise RuntimeError("SECRET_KEY must be set in production.")
app.secret_key = master_secret or os.urandom(32)
register_sms(app)

PORTALS = [
    ("0-portal-hub", "Portal Hub", 5005),
    ("1-student-management", "Student Management (SIS)", 5003),
    ("3-staff-portal", "Staff Portal", 5002),
    ("4-academic-system", "Academic System", 5004),
    ("5-student-portal", "Student Portal", 5001),
    ("6-mobile-app", "Unified Mobile App (Student & Staff)", 5006),
]


def check_port(url: str) -> str:
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=0.4) as resp:
            return "UP" if resp.status < 500 else "DOWN"
    except Exception:
        return "OFFLINE"


HUB_HTML = """
<!doctype html>
<title>Kapeeka Ultimate — Master Hub</title>
<style>
body{font-family:Inter,Segoe UI,sans-serif;background:#F3F6FB;color:#0F172A;padding:0;margin:0}
h1{margin:0;padding:28px 32px;background:linear-gradient(135deg,#122645,#1B365D 60%,#24477A);color:#fff;border-bottom:4px solid #F59E0B}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px;margin:20px 32px}
.card{background:#FFFFFF;border:1px solid #E2E8F0;border-top:4px solid #0D9488;border-radius:12px;padding:20px;box-shadow:0 2px 8px rgba(15,23,42,.06)}
a{color:#1B365D;text-decoration:none;font-weight:700}
.big{display:inline-block;margin:20px 32px 0;padding:11px 18px;background:#0D9488;border-radius:8px;color:#fff}
.status{font-size:12px;color:#64748B;margin-top:8px}
</style>
<h1>Kapeeka Ultimate — Master Hub</h1>
<p><a class="big" href="/sms/dashboard">Open SMS Core Lab (separate database)</a></p>

<div class="grid">
  {% for folder, name, port in portals %}
  <div class="card">
    <div><a href="http://127.0.0.1:{{ port }}" target="_blank">{{ name }}</a></div>
    <div class="status">Folder: {{ folder }} | Port: {{ port }} | Status: {{ statuses[folder] }}</div>
  </div>
  {% endfor %}
</div>
"""


@app.route("/")
def home():
    statuses = {folder: check_port(f"http://127.0.0.1:{port}") for folder, _, port in PORTALS}
    return render_template_string(HUB_HTML, portals=PORTALS, statuses=statuses)


@app.route("/health")
def health():
    return jsonify({"status": "ok", "sms_dashboard": "/sms/dashboard"})


if __name__ == "__main__":
    print("Kapeeka Ultimate Master Server")
    print("  Hub:       http://127.0.0.1:8080/")
    print("  SMS Login: http://127.0.0.1:8080/sms/login")
    app.run(host="0.0.0.0", port=8080, debug=False)
