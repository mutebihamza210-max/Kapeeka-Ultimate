import json
import math
from datetime import date

from .db import DB


def score_to_grade(raw_score: float, max_score: float):
    if max_score <= 0:
        pct = 0.0
    else:
        pct = (raw_score / max_score) * 100.0
    if pct >= 80:
        return "A", 4.0
    if pct >= 75:
        return "B+", 3.5
    if pct >= 70:
        return "B", 3.0
    if pct >= 65:
        return "C+", 2.5
    if pct >= 60:
        return "C", 2.0
    if pct >= 55:
        return "D+", 1.5
    if pct >= 50:
        return "D", 1.0
    return "F", 0.0


def log_audit(db: DB, user_id, action, entity, entity_id=None, details=None):
    db.execute(
        "INSERT INTO audit_logs (user_id, action, entity, entity_id, details) VALUES (?, ?, ?, ?, ?)",
        (user_id, action, entity, entity_id, json.dumps(details or {})),
    )


def create_admission(data: dict, db: DB = None):
    db = db or DB()
    year = date.today().year
    count_row = db.query_one("SELECT COUNT(*) AS c FROM students")
    next_num = (count_row["c"] if count_row else 0) + 1
    admission_no = data.get("admission_no") or f"KHS/{year}/{next_num:04d}"

    db.execute(
        """
        INSERT INTO students (admission_no, full_name, dob, gender, class_id, status, medical_info)
        VALUES (?, ?, ?, ?, ?, 'applicant', ?)
        """,
        (
            admission_no,
            data["full_name"],
            data.get("dob"),
            data.get("gender"),
            data.get("class_id"),
            data.get("medical_info"),
        ),
    )
    student = db.query_one("SELECT * FROM students WHERE admission_no = ?", (admission_no,))

    guardian_data = data.get("guardian")
    if guardian_data:
        db.execute(
            "INSERT INTO guardians (full_name, phone, email, relationship) VALUES (?, ?, ?, ?)",
            (
                guardian_data.get("full_name", ""),
                guardian_data.get("phone"),
                guardian_data.get("email"),
                guardian_data.get("relationship"),
            ),
        )
        g = db.query_one("SELECT id FROM guardians ORDER BY id DESC LIMIT 1")
        db.execute(
            "INSERT INTO student_guardians (student_id, guardian_id, is_primary) VALUES (?, ?, 1)",
            (student["id"], g["id"]),
        )

    return student


def approve_admission(student_id: int, class_id: int = None, term_id: int = None, db: DB = None):
    db = db or DB()
    student = db.query_one("SELECT * FROM students WHERE id = ?", (student_id,))
    if not student:
        return None
    target_class = class_id or student["class_id"]
    db.execute(
        "UPDATE students SET status = 'active', class_id = ? WHERE id = ?",
        (target_class, student_id),
    )
    if target_class:
        term = term_id or (db.query_one("SELECT id FROM academic_terms ORDER BY id ASC LIMIT 1") or {}).get("id")
        db.execute(
            "INSERT OR IGNORE INTO enrollments (student_id, class_id, term_id) VALUES (?, ?, ?)",
            (student_id, target_class, term),
        )
    return db.query_one("SELECT * FROM students WHERE id = ?", (student_id,))


def bulk_promote(class_id: int, target_class_id: int, db: DB = None):
    db = db or DB()
    students = db.query_all("SELECT id FROM students WHERE class_id = ? AND status = 'active'", (class_id,))
    for s in students:
        db.execute("UPDATE students SET class_id = ? WHERE id = ?", (target_class_id, s["id"]))
    return {"promoted": len(students), "from_class": class_id, "to_class": target_class_id}


def create_course(data: dict, db: DB = None):
    db = db or DB()
    db.execute(
        "INSERT INTO courses (code, title, credit_hours, class_id, prerequisites) VALUES (?, ?, ?, ?, ?)",
        (
            data["code"],
            data["title"],
            int(data.get("credit_hours", 1)),
            data.get("class_id"),
            json.dumps(data.get("prerequisites", [])),
        ),
    )
    return db.query_one("SELECT * FROM courses WHERE code = ?", (data["code"],))


def create_timetable_slot(data: dict, db: DB = None):
    db = db or DB()
    conflict = db.query_one(
        """
        SELECT * FROM timetable_slots
        WHERE day_of_week = ? AND period_no = ?
          AND (room = ? OR teacher_id = ?)
        """,
        (data["day_of_week"], int(data["period_no"]), data.get("room"), int(data["teacher_id"])),
    )
    if conflict:
        return {"conflict": True, "existing": conflict}
    db.execute(
        "INSERT INTO timetable_slots (course_id, teacher_id, room, day_of_week, period_no) VALUES (?, ?, ?, ?, ?)",
        (int(data["course_id"]), int(data["teacher_id"]), data.get("room"), data["day_of_week"], int(data["period_no"])),
    )
    slot = db.query_one("SELECT * FROM timetable_slots ORDER BY id DESC LIMIT 1")
    return {"conflict": False, "slot": slot}


def record_attendance(records: list, recorded_by: int, db: DB = None):
    db = db or DB()
    saved = 0
    for rec in records:
        db.execute(
            "INSERT INTO attendance (student_id, timetable_slot_id, status, recorded_by) VALUES (?, ?, ?, ?)",
            (int(rec["student_id"]), int(rec["timetable_slot_id"]), rec["status"], recorded_by),
        )
        saved += 1
    return saved


def save_grades(assessment_id: int, grade_rows: list, entered_by: int, db: DB = None):
    db = db or DB()
    assessment = db.query_one("SELECT * FROM assessments WHERE id = ?", (assessment_id,))
    if not assessment:
        raise ValueError("Assessment not found")
    computed = []
    for row in grade_rows:
        raw = float(row["raw_score"])
        letter, gpa = score_to_grade(raw, float(assessment["max_score"]))
        db.execute(
            """
            INSERT INTO grades (assessment_id, student_id, raw_score, grade_letter, gpa_points, entered_by)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(assessment_id, student_id)
            DO UPDATE SET raw_score = excluded.raw_score,
                          grade_letter = excluded.grade_letter,
                          gpa_points = excluded.gpa_points,
                          entered_by = excluded.entered_by,
                          updated_at = CURRENT_TIMESTAMP
            """,
            (assessment_id, int(row["student_id"]), raw, letter, gpa, entered_by),
        )
        computed.append({
            "student_id": int(row["student_id"]),
            "raw_score": raw,
            "grade_letter": letter,
            "gpa_points": gpa,
        })
    return computed


def build_report_card(student_id: int, term_id: int, db: DB = None):
    db = db or DB()
    student = db.query_one("SELECT * FROM students WHERE id = ?", (student_id,))
    rows = db.query_all(
        """
        SELECT c.code AS course_code, c.title AS course_title,
               a.title AS assessment_title, a.max_score, a.weight,
               g.raw_score, g.grade_letter, g.gpa_points
        FROM grades g
        JOIN assessments a ON a.id = g.assessment_id
        JOIN courses c ON c.id = a.course_id
        WHERE g.student_id = ? AND (a.term_id = ? OR ? IS NULL)
        ORDER BY c.code, a.id
        """,
        (student_id, term_id, term_id),
    )
    total_gpa = sum((r["gpa_points"] or 0.0) for r in rows)
    avg_gpa = round(total_gpa / len(rows), 2) if rows else 0.0
    return {
        "student": {"id": student["id"], "admission_no": student["admission_no"], "full_name": student["full_name"]},
        "term_id": term_id,
        "results": rows,
        "average_gpa": avg_gpa,
    }


def generate_bulk_invoices(class_id: int, term_id: int, due_date: str = None, categories=None, db: DB = None):
    db = db or DB()
    fees = db.query_all(
        "SELECT * FROM fee_structures WHERE class_id = ? AND term_id = ? AND is_mandatory = 1",
        (class_id, term_id),
    )
    if categories:
        fees = [f for f in fees if f["category"] in categories]

    students = db.query_all("SELECT id, admission_no FROM students WHERE class_id = ? AND status = 'active'", (class_id,))
    generated = 0
    total_billed = 0.0

    for st in students:
        gross = sum(float(f["amount"]) for f in fees)
        sch = db.query_one(
            "SELECT COALESCE(SUM(amount), 0) AS s FROM scholarships WHERE student_id = ? AND (term_id = ? OR term_id IS NULL)",
            (st["id"], term_id),
        )
        scholarship = float(sch["s"]) if sch else 0.0
        net = max(0.0, gross - scholarship)
        invoice_no = f"INV/{term_id}/{st['id']}/{generated + 1}"

        existing = db.query_one("SELECT id FROM invoices WHERE student_id = ? AND term_id = ?", (st["id"], term_id))
        if existing:
            invoice_id = existing["id"]
            db.execute(
                "UPDATE invoices SET total_amount = ?, balance = MAX(0, ? - amount_paid), due_date = ? WHERE id = ?",
                (net, net, due_date, invoice_id),
            )
        else:
            db.execute(
                """
                INSERT INTO invoices (invoice_no, student_id, term_id, total_amount, amount_paid, balance, status, due_date)
                VALUES (?, ?, ?, ?, 0, ?, 'unpaid', ?)
                """,
                (invoice_no, st["id"], term_id, net, net, due_date),
            )
            inv = db.query_one("SELECT id FROM invoices ORDER BY id DESC LIMIT 1")
            invoice_id = inv["id"]
            db.execute("DELETE FROM invoice_items WHERE invoice_id = ?", (invoice_id,))
            for f in fees:
                db.execute(
                    "INSERT INTO invoice_items (invoice_id, fee_structure_id, description, amount) VALUES (?, ?, ?, ?)",
                    (invoice_id, f["id"], f["category"].title(), float(f["amount"])),
                )
            if scholarship > 0:
                db.execute(
                    "INSERT INTO invoice_items (invoice_id, fee_structure_id, description, amount) VALUES (?, NULL, ?, ?)",
                    (invoice_id, "Scholarship / Discount", -scholarship),
                )

        generated += 1
        total_billed += net
        recalculate_clearance(st["id"], term_id, db=db)

    return {"term_id": term_id, "class_id": class_id, "generated_count": generated, "total_billed": round(total_billed, 2)}


def record_payment(data: dict, received_by: int = None, db: DB = None):
    db = db or DB()
    try:
        invoice_id = int(data["invoice_id"])
        student_id = int(data["student_id"])
        amount = float(data["amount"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("Invoice, student, and amount are required.") from error
    invoice = db.query_one("SELECT * FROM invoices WHERE id = ?", (invoice_id,))
    if not invoice or int(invoice["student_id"]) != student_id:
        raise ValueError("The invoice does not belong to the supplied student.")
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("Payment amount must be greater than zero.")
    status = data.get("status", "confirmed")
    if status not in {"confirmed", "pending", "failed"}:
        raise ValueError("Invalid payment status.")

    db.execute(
        """
        INSERT INTO payments (invoice_id, student_id, amount, method, reference_no, status, received_by)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            invoice_id,
            student_id,
            amount,
            data.get("method", "cash"),
            data.get("reference_no"),
            status,
            received_by,
        ),
    )
    payment = db.query_one("SELECT * FROM payments ORDER BY id DESC LIMIT 1")
    if status == "confirmed":
        new_paid = float(invoice["amount_paid"]) + amount
        balance = max(0.0, float(invoice["total_amount"]) - new_paid)
        if balance == 0:
            status = "paid"
        elif new_paid > 0:
            status = "partial"
        else:
            status = "unpaid"
        db.execute(
            "UPDATE invoices SET amount_paid = ?, balance = ?, status = ? WHERE id = ?",
            (new_paid, balance, status, invoice_id),
        )
        clearance = recalculate_clearance(student_id, invoice["term_id"], db=db)
        log_audit(db, received_by, "PAYMENT_CONFIRMED", "payments", payment["id"], {"amount": amount, "method": data.get("method")})
    else:
        clearance = recalculate_clearance(student_id, invoice["term_id"], db=db)

    updated_invoice = db.query_one("SELECT * FROM invoices WHERE id = ?", (invoice_id,))
    return {
        "payment_id": payment["id"],
        "invoice_status": updated_invoice["status"],
        "balance": updated_invoice["balance"],
        "clearance": clearance,
    }


def recalculate_clearance(student_id: int, term_id: int, db: DB = None):
    db = db or DB()
    inv = db.query_one(
        "SELECT COALESCE(SUM(total_amount),0) AS billed, COALESCE(SUM(amount_paid),0) AS paid FROM invoices WHERE student_id = ? AND term_id = ?",
        (student_id, term_id),
    )
    sch = db.query_one(
        "SELECT COALESCE(SUM(amount),0) AS total FROM scholarships WHERE student_id = ? AND (term_id = ? OR term_id IS NULL)",
        (student_id, term_id),
    )
    rule = db.query_one(
        "SELECT min_paid_pct, blocks_exams, blocks_reports FROM clearance_rules WHERE term_id = ? ORDER BY id DESC LIMIT 1",
        (term_id,),
    )
    min_pct = float(rule["min_paid_pct"]) if rule else 70.0
    total_billed = float(inv["billed"])
    total_paid = float(inv["paid"]) + float(sch["total"])

    paid_pct = 100.0 if total_billed == 0 else round(min(100.0, (total_paid / total_billed) * 100.0), 2)
    allowed = paid_pct >= min_pct
    can_take_exam = 1 if (allowed or not rule or not rule["blocks_exams"]) else 0
    can_get_report = 1 if (allowed or not rule or not rule["blocks_reports"]) else 0
    reason = None if allowed else f"Paid {paid_pct}% (minimum {min_pct}% required)"

    db.execute(
        """
        INSERT INTO student_clearances (student_id, term_id, paid_pct, can_take_exam, can_get_report, reason, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(student_id, term_id)
        DO UPDATE SET paid_pct = excluded.paid_pct,
                      can_take_exam = excluded.can_take_exam,
                      can_get_report = excluded.can_get_report,
                      reason = excluded.reason,
                      updated_at = CURRENT_TIMESTAMP
        """,
        (student_id, term_id, paid_pct, can_take_exam, can_get_report, reason),
    )
    log_audit(db, None, "CLEARANCE_UPDATED", "student_clearances", student_id, {
        "term_id": term_id, "paid_pct": paid_pct, "can_take_exam": can_take_exam, "can_get_report": can_get_report
    })
    return {
        "student_id": student_id,
        "term_id": term_id,
        "paid_pct": paid_pct,
        "can_take_exam": bool(can_take_exam),
        "can_get_report": bool(can_get_report),
        "reason": reason,
    }


def financial_cashflow_report(term_id: int = None, db: DB = None):
    db = db or DB()
    if term_id:
        invoices = db.query_all("SELECT * FROM invoices WHERE term_id = ?", (term_id,))
        payments = db.query_all(
            "SELECT p.* FROM payments p JOIN invoices i ON i.id = p.invoice_id WHERE i.term_id = ? AND p.status = 'confirmed'",
            (term_id,),
        )
    else:
        invoices = db.query_all("SELECT * FROM invoices")
        payments = db.query_all("SELECT * FROM payments WHERE status = 'confirmed'")

    billed = sum(float(i["total_amount"]) for i in invoices)
    collected = sum(float(p["amount"]) for p in payments)
    outstanding = round(billed - collected, 2)
    collection_rate = round((collected / billed) * 100.0, 2) if billed > 0 else 0.0
    by_method = {}
    for p in payments:
        by_method[p["method"]] = round(by_method.get(p["method"], 0.0) + float(p["amount"]), 2)
    return {
        "term_id": term_id,
        "total_billed": round(billed, 2),
        "total_collected": round(collected, 2),
        "outstanding": outstanding,
        "collection_rate_pct": collection_rate,
        "by_method": by_method,
    }
