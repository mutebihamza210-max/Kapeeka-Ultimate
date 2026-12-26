import argparse
import os

import psycopg
from werkzeug.security import generate_password_hash


DEMO_USERS = [
    ("admin", "admin123", "Head Teacher / Admin", "admin"),
    ("bursar", "bursar123", "School Bursar", "bursar"),
    ("accountant", "acc123", "Accountant / Reconciler", "accountant"),
    ("headteacher", "head123", "Head Teacher", "head_teacher"),
    ("smc", "smc123", "SMC / Board Treasurer", "smc_treasurer"),
    ("auditor", "audit123", "Internal Auditor", "auditor"),
    ("teacher", "teacher123", "Class Teacher", "teacher"),
    ("academic", "academic123", "Academic Office", "academic"),
]


def main():
    parser = argparse.ArgumentParser(description="Add optional demo data to PostgreSQL.")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Explicitly add demo users and, if empty, demo students.",
    )
    args = parser.parse_args()
    if not args.demo:
        parser.error("This script adds known-password demo accounts; pass --demo to continue.")

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        parser.error("Set DATABASE_URL to your PostgreSQL connection URL.")

    with psycopg.connect(database_url) as conn:
        for username, password, full_name, role in DEMO_USERS:
            conn.execute(
                """
                INSERT INTO users (username, password_hash, full_name, role)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (username) DO NOTHING
                """,
                (username, generate_password_hash(password), full_name, role),
            )

        student_count = conn.execute("SELECT COUNT(*) FROM students").fetchone()[0]
        if student_count == 0:
            demo_students = [
                (
                    "KHS/2026/001", "Jane Doe", 15, "Female", "S.2", "Blue",
                    "O-Level", "Boarding", "Newcomer", 1, "student123",
                ),
                (
                    "KHS/2026/002", "Nakato Shifrah", 17, "Female", "S.5",
                    "Science", "A-Level", "Day", "Newcomer", 1, "student123",
                ),
            ]
            for student in demo_students:
                (
                    reg_no, full_name, age, gender, class_name, stream, level,
                    residence, student_type, pays_uniform, password,
                ) = student
                conn.execute(
                    """
                    INSERT INTO students
                        (reg_no, full_name, age, gender, class_name, stream,
                         level, residence, student_type, pays_uniform,
                         password_hash, status)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'Active')
                    ON CONFLICT (reg_no) DO NOTHING
                    """,
                    (
                        reg_no, full_name, age, gender, class_name, stream,
                        level, residence, student_type, pays_uniform,
                        generate_password_hash(password),
                    ),
                )

    print("Demo data inserted without overwriting existing accounts.")


if __name__ == "__main__":
    main()
