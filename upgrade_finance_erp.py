import sqlite3
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "kapeeka.db")

conn = sqlite3.connect(DB_PATH)
conn.execute("PRAGMA foreign_keys = ON")

conn.executescript("""
-- 1. Invoices & Payment Plans
CREATE TABLE IF NOT EXISTS invoices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_no      TEXT UNIQUE NOT NULL,
    student_id      INTEGER NOT NULL,
    term            TEXT NOT NULL,
    tuition         INTEGER NOT NULL DEFAULT 0,
    boarding_meals  INTEGER NOT NULL DEFAULT 0,
    transport       INTEGER NOT NULL DEFAULT 0,
    requirements    INTEGER NOT NULL DEFAULT 0,
    medical         INTEGER NOT NULL DEFAULT 0,
    practical       INTEGER NOT NULL DEFAULT 0,
    uniform         INTEGER NOT NULL DEFAULT 0,
    total_amount    INTEGER NOT NULL DEFAULT 0,
    due_date        TEXT DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'Unpaid', -- Unpaid, Partial, Paid
    created_at      TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS payment_plans (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id         INTEGER NOT NULL,
    invoice_id         INTEGER NOT NULL,
    total_installments INTEGER NOT NULL DEFAULT 3,
    paid_installments  INTEGER NOT NULL DEFAULT 0,
    next_due_date      TEXT DEFAULT '',
    notes              TEXT DEFAULT '',
    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE,
    FOREIGN KEY(invoice_id) REFERENCES invoices(id) ON DELETE CASCADE
);

-- 2. Payment Gateway Transactions
CREATE TABLE IF NOT EXISTS gateway_transactions (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    provider             TEXT NOT NULL, -- MTN MoMo, Airtel Money, Bank, Card
    tx_ref               TEXT UNIQUE NOT NULL,
    student_reg_no       TEXT DEFAULT '',
    invoice_no           TEXT DEFAULT '',
    amount               INTEGER NOT NULL,
    status               TEXT NOT NULL DEFAULT 'Pending', -- Pending, Reconciled, Failed
    reconciled_payment_id INTEGER DEFAULT NULL,
    raw_payload          TEXT DEFAULT '',
    created_at           TEXT DEFAULT CURRENT_TIMESTAMP
);

-- 3. Payroll & HR
CREATE TABLE IF NOT EXISTS hr_staff (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    staff_no      TEXT UNIQUE NOT NULL,
    full_name     TEXT NOT NULL,
    role          TEXT DEFAULT 'Teacher',
    department    TEXT DEFAULT 'Academics',
    basic_salary  INTEGER NOT NULL DEFAULT 0,
    allowances    INTEGER NOT NULL DEFAULT 0,
    overtime_rate INTEGER NOT NULL DEFAULT 5000, -- per hour
    bank_momo     TEXT DEFAULT '',
    nssf_number   TEXT DEFAULT '',
    tin_number    TEXT DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'Active'
);

CREATE TABLE IF NOT EXISTS payroll_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    month_year   TEXT UNIQUE NOT NULL, -- e.g. 2026-12
    status       TEXT DEFAULT 'Processed',
    processed_by TEXT DEFAULT 'Bursar',
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS payslips (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    payroll_run_id  INTEGER NOT NULL,
    staff_id        INTEGER NOT NULL,
    basic_pay       INTEGER NOT NULL,
    allowances      INTEGER NOT NULL DEFAULT 0,
    overtime_hours  INTEGER NOT NULL DEFAULT 0,
    overtime_pay    INTEGER NOT NULL DEFAULT 0,
    gross_pay       INTEGER NOT NULL,
    nssf_employee   INTEGER NOT NULL DEFAULT 0,
    nssf_employer   INTEGER NOT NULL DEFAULT 0,
    paye_tax        INTEGER NOT NULL DEFAULT 0,
    other_deductions INTEGER NOT NULL DEFAULT 0,
    net_pay         INTEGER NOT NULL,
    generated_at    TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(payroll_run_id) REFERENCES payroll_runs(id) ON DELETE CASCADE,
    FOREIGN KEY(staff_id) REFERENCES hr_staff(id) ON DELETE CASCADE
);

-- 4. Accounts Payable & Procurement
CREATE TABLE IF NOT EXISTS vendors (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    category     TEXT DEFAULT 'Supplier', -- Supplier, Utility, Contractor
    phone        TEXT DEFAULT '',
    email        TEXT DEFAULT '',
    tin          TEXT DEFAULT '',
    contract_ref TEXT DEFAULT '',
    bank_details TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    po_number    TEXT UNIQUE NOT NULL,
    vendor_id    INTEGER NOT NULL,
    description  TEXT NOT NULL,
    amount       INTEGER NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'Approved', -- Draft, Approved, Received, Cancelled
    requested_by TEXT DEFAULT '',
    approved_by  TEXT DEFAULT '',
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(vendor_id) REFERENCES vendors(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS supplier_invoices (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_no   TEXT NOT NULL,
    vendor_id    INTEGER NOT NULL,
    po_id        INTEGER DEFAULT NULL,
    category     TEXT DEFAULT 'Supplier Bill', -- Utility, Supplier Bill, Rent, Contract
    amount       INTEGER NOT NULL,
    due_date     TEXT DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'Unpaid', -- Unpaid, Paid
    paid_date    TEXT DEFAULT '',
    payment_ref  TEXT DEFAULT '',
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(vendor_id, invoice_no), -- Prevents duplicate payment entry
    FOREIGN KEY(vendor_id) REFERENCES vendors(id) ON DELETE CASCADE,
    FOREIGN KEY(po_id) REFERENCES purchase_orders(id)
);

-- 5. Inventory & Asset Management
CREATE TABLE IF NOT EXISTS inventory_items (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    item_code     TEXT UNIQUE NOT NULL,
    name          TEXT NOT NULL,
    category      TEXT DEFAULT 'Consumable', -- Food, Stationery, Lab, Other
    unit          TEXT DEFAULT 'Pcs',
    quantity      INTEGER NOT NULL DEFAULT 0,
    reorder_level INTEGER NOT NULL DEFAULT 10,
    unit_cost     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS stock_movements (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id      INTEGER NOT NULL,
    movement_type TEXT NOT NULL CHECK(movement_type IN ('IN','OUT')),
    quantity     INTEGER NOT NULL,
    reference    TEXT DEFAULT '',
    recorded_by  TEXT DEFAULT 'Storekeeper',
    created_at   TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(item_id) REFERENCES inventory_items(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS fixed_assets (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_tag           TEXT UNIQUE NOT NULL,
    name                TEXT NOT NULL,
    category            TEXT DEFAULT 'Equipment', -- Bus, Computer, Building, Furniture
    purchase_date       TEXT NOT NULL,
    purchase_cost       INTEGER NOT NULL,
    salvage_value       INTEGER NOT NULL DEFAULT 0,
    useful_life_years   INTEGER NOT NULL DEFAULT 5,
    status              TEXT DEFAULT 'Active'
);
""")

conn.commit()
conn.close()
print("Finance ERP tables created successfully.")