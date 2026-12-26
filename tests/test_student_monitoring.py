import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SMS_DIR = ROOT / "1-student-management"
FINANCE_DIR = ROOT / "2-financial-system"
sys.path.insert(0, str(SMS_DIR))


def load_app(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


sms_app = load_app("student_management_app", SMS_DIR / "app.py")
finance_app = load_app("finance_monitoring_app", FINANCE_DIR / "app.py")


class FakeCursor:
    def __init__(self, rows=None, lastrowid=None):
        self.rows = list(rows or [])
        self.lastrowid = lastrowid

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        rows = self.rows
        self.rows = []
        return rows


class FakeRegistrationConnection:
    def __init__(self):
        self.executed = []

    def execute(self, query, params=()):
        self.executed.append((query, params))
        if query.lstrip().upper().startswith("SELECT REG_NO"):
            return FakeCursor([None])
        if query.lstrip().upper().startswith("INSERT INTO STUDENTS"):
            return FakeCursor(lastrowid=17)
        return FakeCursor()

    def commit(self):
        pass

    def close(self):
        pass


class FakeDashboardConnection:
    def __init__(self, aggregate):
        self.aggregate = aggregate

    def execute(self, query, params=()):
        normalized = " ".join(query.lower().split())
        if "count(*) filter" in normalized:
            return FakeCursor([self.aggregate])
        if "select distinct class_name from students" in normalized:
            return FakeCursor([{"class_name": "S.1"}])
        if "select distinct admission_year" in normalized:
            return FakeCursor([{"admission_year": 2026}])
        if "where admission_term = ?" in normalized:
            return FakeCursor([(2,)])
        if "from approval_requests" in normalized:
            return FakeCursor([(0,)])
        return FakeCursor()

    def close(self):
        pass


class SchemaRecordingConnection:
    def __init__(self):
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)


class StudentMonitoringTests(unittest.TestCase):
    def test_newcomers_require_a_valid_term_and_year(self):
        self.assertEqual(
            sms_app.parse_admission_period("Newcomer", "Term 2", "2026"),
            ("Term 2", 2026),
        )
        with self.assertRaisesRegex(ValueError, "required"):
            sms_app.parse_admission_period("Newcomer", "", "")
        with self.assertRaisesRegex(ValueError, "valid admission term"):
            sms_app.parse_admission_period("Newcomer", "Term 4", "2026")

    def test_ongoing_students_can_have_no_admission_period(self):
        self.assertEqual(
            sms_app.parse_admission_period("Ongoing", "", ""),
            ("", None),
        )

    def test_registration_saves_religion_and_intake_period(self):
        connection = FakeRegistrationConnection()
        sms_app.get_db = lambda: connection
        sms_app.app.config["TESTING"] = True
        client = sms_app.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 1
        response = client.post(
            "/register",
            data={
                "full_name": "Example Student",
                "age": "15",
                "gender": "Female",
                "class_name": "S.1",
                "stream": "Blue",
                "level": "O-Level",
                "residence": "Day",
                "student_type": "Newcomer",
                "religion": "Christian",
                "admission_term": "Term 2",
                "admission_year": "2026",
            },
        )

        self.assertEqual(response.status_code, 302)
        insert = next(
            (query, params)
            for query, params in connection.executed
            if query.lstrip().upper().startswith("INSERT INTO STUDENTS")
        )
        self.assertEqual(insert[1][-3:], ("Christian", "Term 2", 2026))

    def test_registration_rejects_unconfigured_religion_values(self):
        connection = FakeRegistrationConnection()
        sms_app.get_db = lambda: connection
        client = sms_app.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 1

        response = client.post(
            "/register",
            data={
                "full_name": "Example Student",
                "class_name": "S.1",
                "student_type": "Newcomer",
                "religion": "Hindu",
                "admission_term": "Term 2",
                "admission_year": "2026",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            any(
                query.lstrip().upper().startswith("INSERT INTO STUDENTS")
                for query, _ in connection.executed
            )
        )

    def test_student_dashboard_shows_school_and_intake_counts(self):
        aggregate = {
            "total": 5,
            "active": 4,
            "newcomers": 2,
            "ongoing": 3,
            "olevel": 4,
            "alevel": 1,
            "day": 3,
            "boarding": 2,
            "male": 2,
            "female": 2,
            "gender_unrecorded": 0,
            "christian": 3,
            "muslim": 1,
            "religion_unrecorded": 0,
        }
        sms_app.get_db = lambda: FakeDashboardConnection(aggregate)
        client = sms_app.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 1

        response = client.get("/?admission_term=Term%202&admission_year=2026")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Currently Enrolled", response.data)
        self.assertIn(b"New Students \xe2\x80\x94 Term 2, 2026", response.data)

    def test_finance_dashboard_shows_school_wide_counts(self):
        aggregate = {
            "enrolled": 4,
            "male": 2,
            "female": 2,
            "gender_unrecorded": 0,
            "christian": 3,
            "muslim": 1,
            "religion_unrecorded": 0,
        }
        finance_app.get_db = lambda: FakeDashboardConnection(aggregate)
        client = finance_app.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 1
            session["role"] = "admin"

        response = client.get("/?term=Term%202&admission_year=2026")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"School Enrollment", response.data)
        self.assertIn(b"New Students \xe2\x80\x94 Term 2, 2026", response.data)

    def test_finance_webhook_is_disabled_without_a_signing_secret(self):
        finance_app.GATEWAY_SECRET = ""
        response = finance_app.app.test_client().post(
            "/api/gateway/webhook",
            data=b"{}",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 503)

    def test_invalid_installment_count_does_not_open_database(self):
        finance_app.get_db = lambda: self.fail("Database should not be opened")
        client = finance_app.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 1
            session["role"] = "admin"

        response = client.post(
            "/billing/plan",
            data={"invoice_id": "1", "total_installments": "not-a-number"},
        )

        self.assertEqual(response.status_code, 302)

    def test_schema_initializer_adds_new_columns_for_existing_databases(self):
        from init_pg_schema import initialize_schema

        connection = SchemaRecordingConnection()
        initialize_schema(connection)
        statements = "\n".join(connection.statements)

        self.assertIn("ADD COLUMN IF NOT EXISTS religion", statements)
        self.assertIn("ADD COLUMN IF NOT EXISTS admission_term", statements)
        self.assertIn("ADD COLUMN IF NOT EXISTS admission_year", statements)
        self.assertIn("ADD COLUMN IF NOT EXISTS guardian_name", statements)


if __name__ == "__main__":
    unittest.main()
