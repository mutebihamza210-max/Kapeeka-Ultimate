import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from flask import Flask
from sms_core.api import register_sms
from sms_core.db import init_db

os.environ["ALLOW_DEMO_DATA"] = "1"
init_db()

app = Flask(__name__)
app.secret_key = "test-secret"
register_sms(app)

client = app.test_client()


def show(label, resp):
    print(f"\n=== {label} [{resp.status_code}] ===")
    try:
        print(json.dumps(resp.get_json(), indent=2))
    except Exception:
        print(resp.get_data(as_text=True)[:500])


# 1. Login
login_html = client.get("/sms/login").get_data(as_text=True)
csrf = re.search(r'name="csrf_token" value="([^"]+)"', login_html).group(1)
r = client.post("/sms/login", data={
    "username": "admin", "password": "admin123", "csrf_token": csrf,
})
show("Login", r)

# 2. Create admission
r = client.post("/sms/api/sis/admissions", json={
    "full_name": "Okello Peter",
    "dob": "2011-04-20",
    "gender": "Male",
    "class_id": 1,
    "guardian": {
        "full_name": "Okello John",
        "phone": "+256771234567",
        "email": "john@example.com",
        "relationship": "Father",
    },
})
show("Create admission", r)
student_id = r.get_json()["student_id"]

# 3. Approve admission
r = client.post(f"/sms/api/sis/admissions/{student_id}/approve", json={"class_id": 1, "term_id": 1})
show("Approve admission", r)

# 4. Generate bulk invoices for class 1, term 1
r = client.post("/sms/api/finance/invoices/generate", json={
    "class_id": 1,
    "term_id": 1,
    "due_date": "2026-04-01",
})
show("Bulk invoice generation", r)

# 5. Find this student's invoice
from sms_core.db import DB
db = DB()
inv = db.query_one("SELECT * FROM invoices WHERE student_id = ? AND term_id = 1", (student_id,))
print("\n=== Invoice ===")
print(json.dumps(inv, indent=2, default=str))

# 6. Try report card BEFORE payment -> expect 403 CLEARANCE_REQUIRED
r = client.get(f"/sms/api/academic/report-card/{student_id}?term_id=1")
show("Report card (unpaid)", r)

# 7. Pay 60%
total = float(inv["total_amount"])
r = client.post("/sms/api/finance/payments", json={
    "invoice_id": inv["id"],
    "student_id": student_id,
    "amount": round(total * 0.60, 2),
    "method": "mtn_momo",
    "reference_no": f"MOMO-SMOKE-{student_id}-1",
})
show("Payment 60%", r)

# 8. Try report card AFTER 60% -> still blocked
r = client.get(f"/sms/api/academic/report-card/{student_id}?term_id=1")
show("Report card (60% paid)", r)

# 9. Pay remaining 40%
r = client.post("/sms/api/finance/payments", json={
    "invoice_id": inv["id"],
    "student_id": student_id,
    "amount": round(total * 0.40, 2),
    "method": "airtel_money",
    "reference_no": f"AIRTEL-SMOKE-{student_id}-2",
})
show("Payment 40% remaining", r)

# 10. Report card AFTER full payment -> expect 200
r = client.get(f"/sms/api/academic/report-card/{student_id}?term_id=1")
show("Report card (fully paid)", r)

# 11. Cashflow report
r = client.get("/sms/api/finance/reports/cashflow?term_id=1")
show("Cashflow", r)

print("\nSmoke test finished.")
