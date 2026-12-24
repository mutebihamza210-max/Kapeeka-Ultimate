import sqlite3
import os
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "kapeeka.db")

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
conn.execute("PRAGMA foreign_keys = ON")


def add_column(table, col, definition):
    cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {definition}")


# 1. Add void / approval columns to fee_payments
add_column("fee_payments", "voided", "INTEGER DEFAULT 0")
add_column("fee_payments", "void_reason", "TEXT DEFAULT ''")
add_column("fee_payments", "voided_by", "TEXT DEFAULT ''")
add_column("fee_payments", "voided_at", "TEXT DEFAULT ''")
add_column("fee_payments", "approved_by", "TEXT DEFAULT ''")

# 2. Add approval status to purchase_orders, supplier_invoices, payroll_runs
add_column("purchase_orders", "approval_status", "TEXT DEFAULT 'Pending'")
add_column("supplier_invoices", "approval_status", "TEXT DEFAULT 'Pending'")
add_column("payroll_runs", "approval_status", "TEXT DEFAULT 'Pending'")

conn.executescript("""
-- Approval workflow table
CREATE TABLE IF NOT EXISTS approval_requests (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    request_type        TEXT NOT NULL, -- EXPENSE, LPO, SUPPLIER_BILL, PAYROLL, VOID_RECEIPT
    reference_id        INTEGER,
    reference_no        TEXT DEFAULT '',
    description         TEXT DEFAULT '',
    amount              INTEGER NOT NULL DEFAULT 0,
    requested_by        TEXT NOT NULL,
    requested_role      TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'Pending', -- Pending, Approved_Level1, Approved_Final, Rejected
    requires_level2     INTEGER NOT NULL DEFAULT 0,
    level1_by           TEXT DEFAULT '',
    level1_at           TEXT DEFAULT '',
    level2_by           TEXT DEFAULT '',
    level2_at           TEXT DEFAULT '',
    rejection_reason    TEXT DEFAULT '',
    created_at          TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Immutable snapshot of voided/edited receipts
CREATE TABLE IF NOT EXISTS receipt_snapshots (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    payment_id  INTEGER NOT NULL,
    action      TEXT NOT NULL, -- VOID_REQUESTED, VOIDED, EDITED
    snapshot_json TEXT NOT NULL,
    performed_by TEXT NOT NULL,
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Backup logs
CREATE TABLE IF NOT EXISTS backup_logs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    backup_file  TEXT NOT NULL,
    size_bytes   INTEGER NOT NULL DEFAULT 0,
    sha256       TEXT NOT NULL,
    destination  TEXT NOT NULL DEFAULT 'Local',
    created_by   TEXT NOT NULL DEFAULT 'System',
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP
);
""")

# 3. Enforce immutable audit_log using SQLite triggers
conn.executescript("""
DROP TRIGGER IF EXISTS prevent_audit_update;
CREATE TRIGGER prevent_audit_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'Audit log is immutable: UPDATE not allowed');
END;

DROP TRIGGER IF EXISTS prevent_audit_delete;
CREATE TRIGGER prevent_audit_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'Audit log is immutable: DELETE not allowed');
END;
""")

# 4. Seed role-based accounts
seed_users = [
    ("bursar", "bursar123", "School Bursar", "bursar"),
    ("accountant", "acc123", "Accountant / Reconciler", "accountant"),
    ("headteacher", "head123", "Head Teacher", "head_teacher"),
    ("smc", "smc123", "SMC / Board Treasurer", "smc_treasurer"),
    ("auditor", "audit123", "Internal Auditor", "auditor"),
    ("admin", "admin123", "System Admin", "admin"),
]

for username, pw, full_name, role in seed_users:
    row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if row:
        conn.execute(
            "UPDATE users SET password_hash=?, full_name=?, role=? WHERE id=?",
            (generate_password_hash(pw), full_name, role, row["id"]),
        )
    else:
        conn.execute(
            "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, ?)",
            (username, generate_password_hash(pw), full_name, role),
        )

conn.commit()
conn.close()
print("Internal controls schema, triggers, and role users created successfully.")