import sqlite3
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "kapeeka.db")

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
conn.execute("PRAGMA foreign_keys = ON")


def add_column(table, col, definition):
    cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {definition}")


# 1. Extend students table
add_column("students", "level", "TEXT DEFAULT 'O-Level'")       # O-Level / A-Level
add_column("students", "residence", "TEXT DEFAULT 'Day'")       # Day / Boarding
add_column("students", "pays_uniform", "INTEGER DEFAULT 0")     # 1 if buying school uniform

# 2. Extend fee_payments table
add_column("fee_payments", "fee_category", "TEXT DEFAULT 'School Fees'")  # School Fees / Uniform

# 3. Create official fee_structures table
conn.executescript("""
CREATE TABLE IF NOT EXISTS fee_structures (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    level          TEXT NOT NULL,          -- O-Level / A-Level
    residence      TEXT NOT NULL,          -- Day / Boarding
    tuition_fees   INTEGER NOT NULL,
    requirements   INTEGER NOT NULL DEFAULT 0,
    medical        INTEGER NOT NULL DEFAULT 0,
    practical      INTEGER NOT NULL DEFAULT 0,
    total_fees     INTEGER NOT NULL,
    UNIQUE(level, residence)
);

CREATE TABLE IF NOT EXISTS school_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
""")

# 4. Seed exact High School fee structures
structures = [
    ("O-Level", "Day",      300000, 50000,     0, 60000),
    ("O-Level", "Boarding", 600000, 60000, 20000, 60000),
    ("A-Level", "Day",      350000, 50000,     0,     0),
    ("A-Level", "Boarding", 650000, 60000, 20000,     0),
]

for level, res, tuition, req, med, prac in structures:
    total = tuition + req + med + prac
    conn.execute("""
        INSERT INTO fee_structures (level, residence, tuition_fees, requirements, medical, practical, total_fees)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(level, residence) DO UPDATE SET
            tuition_fees = excluded.tuition_fees,
            requirements = excluded.requirements,
            medical = excluded.medical,
            practical = excluded.practical,
            total_fees = excluded.total_fees
    """, (level, res, tuition, req, med, prac, total))

# 5. Seed uniform fee
conn.execute(
    "INSERT INTO school_settings (key, value) VALUES ('uniform_fee', '220000') ON CONFLICT(key) DO UPDATE SET value='220000'"
)

# 6. Auto-classify existing students based on class_name
existing = conn.execute("SELECT id, class_name FROM students").fetchall()
for s in existing:
    cls = (s["class_name"] or "").upper().replace(" ", "")
    level = "A-Level" if ("S.5" in cls or "S.6" in cls) else "O-Level"
    conn.execute("UPDATE students SET level = ? WHERE id = ?", (level, s["id"]))

conn.commit()
conn.close()
print("Database upgraded with O-Level / A-Level, Day / Boarding, itemized fees, and Uniform (220,000 UGX).")