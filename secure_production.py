"""Rotate known starter credentials and bootstrap one production administrator."""
import os
import secrets
import sqlite3
from pathlib import Path

from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "kapeeka.db"
BOOTSTRAP_KEY = "production_default_credentials_rotated_v1"
DEFAULT_USERNAMES = ("admin", "bursar", "accountant", "headteacher", "smc", "auditor", "teacher", "academic")
DEMO_STUDENTS = ("KHS/2026/001", "KHS/2026/002")


def main():
    username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "").strip()
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    if not DB_PATH.is_file():
        raise RuntimeError(f"Primary database not found: {DB_PATH}")

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS school_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("BEGIN IMMEDIATE")
        marker = conn.execute("SELECT value FROM school_settings WHERE key = ?", (BOOTSTRAP_KEY,)).fetchone()
        if not marker:
            if not username or len(password) < 14:
                raise RuntimeError("First production start requires BOOTSTRAP_ADMIN_USERNAME and a BOOTSTRAP_ADMIN_PASSWORD of at least 14 characters.")
            user_row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            password_hash = generate_password_hash(password)
            if user_row:
                conn.execute(
                    "UPDATE users SET password_hash = ?, role = 'admin', full_name = COALESCE(NULLIF(full_name, ''), 'System Administrator') WHERE id = ?",
                    (password_hash, user_row[0]),
                )
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, 'System Administrator', 'admin')",
                    (username, password_hash),
                )
            for default_username in DEFAULT_USERNAMES:
                if default_username != username:
                    conn.execute(
                        "UPDATE users SET password_hash = ? WHERE username = ?",
                        (generate_password_hash(secrets.token_urlsafe(40)), default_username),
                    )
            for reg_no in DEMO_STUDENTS:
                conn.execute(
                    "UPDATE students SET password_hash = ? WHERE reg_no = ?",
                    (generate_password_hash(secrets.token_urlsafe(40)), reg_no),
                )
            conn.execute("INSERT INTO school_settings (key, value) VALUES (?, 'done')", (BOOTSTRAP_KEY,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    print("Production administrator configured; known starter passwords rotated.")


if __name__ == "__main__":
    main()
