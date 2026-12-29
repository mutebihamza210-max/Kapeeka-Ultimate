import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ACADEMIC_DIR = ROOT / "4-academic-system"
sys.path.insert(0, str(ACADEMIC_DIR))
spec = importlib.util.spec_from_file_location(
    "academic_features", ACADEMIC_DIR / "academic_features.py"
)
academic_features = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = academic_features
spec.loader.exec_module(academic_features)


class EmptyCursor:
    lastrowid = None

    def fetchall(self):
        return []

    def fetchone(self):
        return {"total": 0, "active": 0, "male": 0, "female": 0}


class EmptyConnection:
    def execute(self, query, params=()):
        return EmptyCursor()

    def close(self):
        pass

    def commit(self):
        pass


class AcademicFeatureTests(unittest.TestCase):
    def test_timetable_overlap_detects_partial_and_touching_intervals(self):
        self.assertTrue(
            academic_features.time_ranges_overlap("09:00", "10:00", "09:45", "10:30")
        )
        self.assertFalse(
            academic_features.time_ranges_overlap("09:00", "10:00", "10:00", "10:30")
        )

    def test_admission_and_assessment_tables_are_in_shared_schema(self):
        import sqlite3

        conn = sqlite3.connect(str(ROOT / "kapeeka.db"))
        try:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
        finally:
            conn.close()

        for table_name in (
            "admission_applications", "admission_documents", "attendance_records",
            "absence_alerts", "lesson_timetables", "syllabi", "announcements",
            "subject_enrollments", "assignments", "assignment_submissions", "quizzes", "quiz_questions",
            "quiz_attempts", "quiz_answers", "scholarship_awards",
        ):
            self.assertIn(table_name, tables)

    def test_public_application_page_renders_without_staff_login(self):
        import importlib

        app_spec = importlib.util.spec_from_file_location(
            "academic_features_test_app", ACADEMIC_DIR / "app.py"
        )
        app_module = importlib.util.module_from_spec(app_spec)
        sys.modules[app_spec.name] = app_module
        app_spec.loader.exec_module(app_module)
        app_module.app.config["TESTING"] = True

        response = app_module.app.test_client().get("/admissions/apply")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"School Admission Application", response.data)

    def test_public_application_requires_csrf_token(self):
        app_module = self.load_academic_app()
        response = app_module.app.test_client().post("/admissions/apply", data={})
        self.assertEqual(response.status_code, 400)

    def test_teacher_cannot_access_admissions_or_attendance_records(self):
        app_module = self.load_academic_app()
        client = app_module.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 1
            session["username"] = "teacher"
            session["role"] = "teacher"

        self.assertEqual(client.get("/admissions").status_code, 403)
        self.assertEqual(client.get("/attendance").status_code, 403)

    def test_student_portal_feature_pages_render_for_authenticated_student(self):
        portal_dir = ROOT / "5-student-portal"
        sys.path.insert(0, str(portal_dir))
        portal_spec = importlib.util.spec_from_file_location(
            "student_portal_features_test_app", portal_dir / "app.py"
        )
        portal_module = importlib.util.module_from_spec(portal_spec)
        sys.modules[portal_spec.name] = portal_module
        portal_spec.loader.exec_module(portal_module)

        class PortalConnection(EmptyConnection):
            def execute(self, query, params=()):
                if "FROM students WHERE id = ? AND status = 'Active'" in query:
                    return StudentCursor({
                        "id": 1, "full_name": "Example Student", "reg_no": "KHS/2026/001",
                        "class_name": "S.1", "stream": "Blue", "status": "Active",
                    })
                return EmptyCursor()

        class StudentCursor(EmptyCursor):
            def __init__(self, row):
                self.row = row

            def fetchone(self):
                return self.row

        portal_module.get_db = PortalConnection
        portal_module.app.config["TESTING"] = True
        client = portal_module.app.test_client()
        with client.session_transaction() as session:
            session["student_id"] = 1

        for path in (
            "/announcements",
            "/syllabi",
            "/assignments",
            "/course-registration",
            "/quizzes",
            "/scholarships",
            "/attendance",
        ):
            with self.subTest(path=path):
                self.assertEqual(client.get(path).status_code, 200)

    def test_manager_feature_pages_render(self):
        app_module = self.load_academic_app()
        app_module.get_db = EmptyConnection
        app_module.app.config["TESTING"] = True
        client = app_module.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 1
            session["username"] = "academic"
            session["role"] = "academic"

        for path in (
            "/",
            "/admissions",
            "/curriculum",
            "/course-registration",
            "/attendance",
            "/announcements",
            "/scholarships",
            "/analytics",
            "/assignments",
            "/quizzes",
        ):
            with self.subTest(path=path):
                self.assertEqual(client.get(path).status_code, 200)

    @staticmethod
    def load_academic_app():
        app_spec = importlib.util.spec_from_file_location(
            "academic_features_test_app", ACADEMIC_DIR / "app.py"
        )
        app_module = importlib.util.module_from_spec(app_spec)
        sys.modules[app_spec.name] = app_module
        app_spec.loader.exec_module(app_module)
        return app_module


if __name__ == "__main__":
    unittest.main()
