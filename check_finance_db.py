import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
DB_PATH = os.path.join(ROOT_DIR, "kapeeka.db")

print("DB_PATH =", DB_PATH)
print("DB exists:", os.path.exists(DB_PATH))

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
conn.execute("PRAGMA foreign_keys = ON")

tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
print("\nTables:", tables)

cols = [r[1] for r in conn.execute("PRAGMA table_info(fee_payments)")]
print("\nfee_payments columns:", cols)

print("\nUsers:")
for r in conn.execute("SELECT id, username, role, full_name FROM users ORDER BY id"):
    print(" -", dict(r))

print("\nTesting get_student_finances queries...")
try:
    students = conn.execute("SELECT * FROM students").fetchall()
    print("Students count:", len(students))
    for s in students:
        paid = conn.execute("""
            SELECT COALESCE(SUM(amount),0) AS paid
            FROM fee_payments
            WHERE student_id=? AND term='Term 1'
              AND COALESCE(fee_category,'School Fees')='School Fees'
              AND COALESCE(voided,0)=0
        """, (s["id"],)).fetchone()["paid"]
        upaid = conn.execute("""
            SELECT COALESCE(SUM(amount),0) AS up
            FROM fee_payments
            WHERE student_id=? AND fee_category='Uniform' AND COALESCE(voided,0)=0
        """, (s["id"],)).fetchone()["up"]
        print(f" Student {s['reg_no']} {s['full_name']}: school_paid={paid}, uniform_paid={upaid}")
except Exception as e:
    print("QUERY ERROR:", e)

try:
    pending = conn.execute(
        "SELECT COUNT(*) FROM approval_requests WHERE status IN ('Pending','Approved_Level1')"
    ).fetchone()[0]
    print("\nPending approvals:", pending)
except Exception as e:
    print("APPROVAL TABLE ERROR:", e)

conn.close()
print("\nDiagnostic complete.")