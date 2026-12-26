import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "1-student-management"))

from db_pg import PgCursor, PgRow, _convert_placeholders
from migrate_sqlite_to_postgres import dependency_order, inspect_sqlite_database


class FakeCursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        rows = self.rows
        self.rows = []
        return rows


class PostgresMigrationTests(unittest.TestCase):
    def test_placeholder_conversion_skips_literals_and_comments(self):
        query = "SELECT '?', \"?\", ? -- ?\n/* ? */ WHERE id = ?"
        self.assertEqual(
            _convert_placeholders(query),
            "SELECT '?', \"?\", %s -- ?\n/* ? */ WHERE id = %s",
        )

    def test_dependency_order_places_parent_before_child(self):
        ordered = dependency_order(
            ["purchase_orders", "vendors"],
            {"purchase_orders": {"vendors"}, "vendors": set()},
        )
        self.assertLess(ordered.index("vendors"), ordered.index("purchase_orders"))

    def test_inspection_counts_rows_and_rejects_unmapped_tables(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database = Path(temp_dir) / "source.db"
            conn = sqlite3.connect(database)
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT)")
            conn.execute(
                "CREATE TABLE students (id INTEGER PRIMARY KEY, "
                "user_id INTEGER REFERENCES users(id))"
            )
            conn.execute("INSERT INTO users VALUES (1, 'sample')")
            conn.execute("INSERT INTO students VALUES (1, 1)")
            conn.commit()
            conn.close()

            counts, columns, order = inspect_sqlite_database(database)
            self.assertEqual(counts, {"students": 1, "users": 1})
            self.assertEqual(columns["users"], ["id", "username"])
            self.assertLess(order.index("users"), order.index("students"))

            conn = sqlite3.connect(database)
            conn.execute("CREATE TABLE unknown_table (value TEXT)")
            conn.commit()
            conn.close()
            with self.assertRaisesRegex(RuntimeError, "no destination"):
                inspect_sqlite_database(database)

    def test_cursor_preserves_returning_row_after_lastrowid(self):
        returned = PgRow({"id": 42})
        cursor = PgCursor(FakeCursor([{"name": "next"}]), lastrowid=42, first_row=returned)

        self.assertEqual(cursor.lastrowid, 42)
        self.assertEqual(cursor.fetchone()["id"], 42)
        self.assertEqual(cursor.fetchone()["name"], "next")


if __name__ == "__main__":
    unittest.main()
