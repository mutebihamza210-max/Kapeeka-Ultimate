import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ACADEMIC_APP_DIR = ROOT / "4-academic-system"
sys.path.insert(0, str(ACADEMIC_APP_DIR))
spec = importlib.util.spec_from_file_location(
    "academic_app", ACADEMIC_APP_DIR / "app.py"
)
academic_app = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = academic_app
spec.loader.exec_module(academic_app)


class EmptyCursor:
    def fetchall(self):
        return []

    def fetchone(self):
        return {"total": 0, "active": 0, "male": 0, "female": 0}


class EmptyConnection:
    def execute(self, query, params=()):
        return EmptyCursor()

    def close(self):
        pass


class AcademicDashboardTests(unittest.TestCase):
    def test_dashboard_renders_without_staff_portal_endpoints(self):
        academic_app.app.config["TESTING"] = True
        academic_app.get_db = EmptyConnection
        client = academic_app.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 1
            session["role"] = "academic"

        response = client.get("/?class=S.1&stream=Blue")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Compute / Refresh Rankings", response.data)


if __name__ == "__main__":
    unittest.main()
