import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sms_core.db import DB, init_db
from sms_core import services


class SMSFullIntegrationTests(unittest.TestCase):
    def setUp(self):
        init_db()
        self.db = DB()

    def test_admission_invoice_payment_clearance_flow(self):
        # 1. Admission
        student = services.create_admission({
            "full_name": "Test Student",
            "dob": "2011-01-01",
            "gender": "Male",
            "class_id": 1,
            "guardian": {"full_name": "Test Guardian", "phone": "+256700000000"},
        })
        student = services.approve_admission(student["id"], class_id=1, term_id=1)

        # 2. Bulk invoice generation (total = 1,000,000 in seed data)
        inv_res = services.generate_bulk_invoices(class_id=1, term_id=1, due_date="2026-04-01")
        self.assertGreaterEqual(inv_res["generated_count"], 1)

        invoice = self.db.query_one("SELECT * FROM invoices WHERE student_id = ? AND term_id = 1", (student["id"],))
        self.assertIsNotNone(invoice)
        total = float(invoice["total_amount"])
        self.assertGreater(total, 0)

        # 3. Pay 60% -> should be BLOCKED (<70%)
        partial = round(total * 0.60, 2)
        pay1 = services.record_payment({
            "invoice_id": invoice["id"],
            "student_id": student["id"],
            "amount": partial,
            "method": "mtn_momo",
            "reference_no": f"MOMO-{student['id']}-1",
        })
        self.assertFalse(pay1["clearance"]["can_take_exam"])
        self.assertFalse(pay1["clearance"]["can_get_report"])

        # 4. Pay remaining 40% -> should UNLOCK (>=70%)
        remaining = round(total - partial, 2)
        pay2 = services.record_payment({
            "invoice_id": invoice["id"],
            "student_id": student["id"],
            "amount": remaining,
            "method": "airtel_money",
            "reference_no": f"AIRTEL-{student['id']}-2",
        })
        self.assertTrue(pay2["clearance"]["can_take_exam"])
        self.assertTrue(pay2["clearance"]["can_get_report"])
        self.assertEqual(pay2["invoice_status"], "paid")

        # 5. Report card should be accessible after clearance
        card = services.build_report_card(student["id"], 1)
        self.assertEqual(card["student"]["id"], student["id"])


if __name__ == "__main__":
    unittest.main()