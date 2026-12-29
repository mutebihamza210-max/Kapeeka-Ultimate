import hashlib
import hmac
import json
from functools import wraps
from flask import session, jsonify, redirect, url_for, request
from werkzeug.security import check_password_hash, generate_password_hash

from .db import DB

_LEGACY_SALT = "kapeeka-ultimate-salt-2026"


def hash_password(password: str) -> str:
    return generate_password_hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    if password_hash.startswith("pbkdf2:") or password_hash.startswith("scrypt:"):
        return check_password_hash(password_hash, password)
    # Existing SMS users used a fixed-salt PBKDF2 hex digest. Accept it only to
    # migrate the account to Werkzeug's per-password salt after a valid login.
    legacy = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), _LEGACY_SALT.encode("utf-8"), 120000
    ).hex()
    return hmac.compare_digest(legacy, password_hash)


def get_user_by_username(username: str, db: DB = None):
    db = db or DB()
    row = db.query_one(
        """
        SELECT u.id, u.username, u.email, u.password_hash, u.is_active,
               r.name AS role, r.permissions
        FROM users u JOIN roles r ON r.id = u.role_id
        WHERE u.username = ?
        """,
        (username,),
    )
    if row:
        row["permissions"] = json.loads(row["permissions"] or "[]")
    return row


def authenticate(username: str, password: str, db: DB = None):
    user = get_user_by_username(username, db=db)
    if not user or not user["is_active"]:
        return None
    if not verify_password(password, user["password_hash"]):
        return None
    if not user["password_hash"].startswith(("pbkdf2:", "scrypt:")):
        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(password), user["id"]),
        )
    return {
        "id": user["id"],
        "username": user["username"],
        "email": user["email"],
        "role": user["role"],
        "permissions": user["permissions"],
        "email": user["email"],
    }


def login_session(user: dict):
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]
    session["permissions"] = user["permissions"]
    session["email"] = user.get("email", "")


def current_user():
    if "user_id" not in session:
        return None
    return {
        "id": session.get("user_id"),
        "username": session.get("username"),
        "role": session.get("role"),
        "permissions": session.get("permissions", []),
        "email": session.get("email", ""),
    }


def can_access_student(student_id: int, db: DB = None) -> bool:
    user = current_user()
    if not user:
        return False
    if user["role"] in {"super_admin", "accountant", "teacher"}:
        return True
    db = db or DB()
    if user["role"] == "student":
        return bool(db.query_one(
            "SELECT 1 FROM students WHERE id = ? AND user_id = ?",
            (student_id, user["id"]),
        ))
    if user["role"] == "parent" and user.get("email"):
        return bool(db.query_one(
            """SELECT 1 FROM student_guardians sg
               JOIN guardians g ON g.id = sg.guardian_id
               WHERE sg.student_id = ? AND lower(g.email) = lower(?)""",
            (student_id, user["email"]),
        ))
    return False


def has_permission(perm: str) -> bool:
    user = current_user()
    if not user:
        return False
    perms = user.get("permissions") or []
    return "*" in perms or perm in perms


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user():
            if request.path.startswith("/api/"):
                return jsonify({"error": "AUTH_REQUIRED"}), 401
            return redirect(url_for("sms.login_page"))
        return fn(*args, **kwargs)
    return wrapper


def roles_required(*allowed_roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = current_user()
            if not user:
                return jsonify({"error": "AUTH_REQUIRED"}), 401
            if user["role"] not in allowed_roles and user["role"] != "super_admin":
                return jsonify({"error": "FORBIDDEN", "role": user["role"]}), 403
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def require_clearance(kind: str = "report"):
    """
    kind: 'exam' or 'report'
    Blocks academic access if student has not met financial clearance threshold.
    """
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            db = DB()
            user = current_user()
            if not user:
                return jsonify({"error": "AUTH_REQUIRED"}), 401

            # Super admin bypasses
            if user["role"] == "super_admin":
                return fn(*args, **kwargs)

            student_id = kwargs.get("student_id") or request.args.get("student_id")
            if not student_id and user["role"] == "student":
                st = db.query_one("SELECT id FROM students WHERE user_id = ?", (user["id"],))
                student_id = st["id"] if st else None

            term_id = kwargs.get("term_id") or request.args.get("term_id")
            if not term_id:
                term = db.query_one("SELECT id FROM academic_terms ORDER BY id ASC LIMIT 1")
                term_id = term["id"] if term else None

            if not student_id or not term_id:
                return jsonify({"error": "MISSING_STUDENT_OR_TERM"}), 400
            try:
                student_id = int(student_id)
            except (TypeError, ValueError):
                return jsonify({"error": "INVALID_STUDENT"}), 400
            if not can_access_student(student_id, db=db):
                return jsonify({"error": "FORBIDDEN"}), 403

            col = "can_take_exam" if kind == "exam" else "can_get_report"
            row = db.query_one(
                f"SELECT {col} AS allowed, reason, paid_pct FROM student_clearances WHERE student_id = ? AND term_id = ?",
                (student_id, term_id),
            )
            if not row:
                # Evaluate now if not yet computed
                from .services import recalculate_clearance
                res = recalculate_clearance(int(student_id), int(term_id), db=db)
                allowed = res["can_take_exam"] if kind == "exam" else res["can_get_report"]
                reason = res.get("reason")
                paid_pct = res.get("paid_pct", 0)
            else:
                allowed = bool(row["allowed"])
                reason = row["reason"]
                paid_pct = row["paid_pct"]

            if not allowed:
                return jsonify({
                    "error": "CLEARANCE_REQUIRED",
                    "kind": kind,
                    "student_id": int(student_id),
                    "term_id": int(term_id),
                    "paid_pct": paid_pct,
                    "reason": reason or "Financial clearance not met",
                }), 403

            kwargs["student_id"] = int(student_id)
            kwargs["term_id"] = int(term_id)
            return fn(*args, **kwargs)
        return wrapper
    return decorator
