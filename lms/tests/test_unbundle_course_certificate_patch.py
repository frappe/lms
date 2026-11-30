import frappe

from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0.unbundle_course_certificate import execute

FIELDS = ["enable_certification", "evaluation", "paid_certificate"]


class TestUnbundleCourseCertificatePatch(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._create_user("frappe@example.com", "Frappe", "Admin", ["Moderator", "Course Creator"])

	def test_a_paid_certificate_stays_evaluated_and_a_completion_one_does_not(self):
		paid = self._create_course(title="Unbundle Paid Certificate")
		completion = self._create_course(title="Unbundle Completion Certificate")
		paid_course = self._create_course(title="Unbundle Paid Course And Certificate")
		frappe.db.set_value(
			"LMS Course", paid.name, {"paid_certificate": 1, "enable_certification": 0, "evaluation": 0}
		)
		frappe.db.set_value(
			"LMS Course", completion.name, {"paid_certificate": 0, "enable_certification": 1, "evaluation": 0}
		)

		frappe.db.set_value(
			"LMS Course",
			paid_course.name,
			{"paid_course": 1, "paid_certificate": 1, "enable_certification": 0, "evaluation": 0},
		)

		execute()
		execute()

		self.assertEqual(
			frappe.db.get_value("LMS Course", paid.name, FIELDS, as_dict=True),
			{"enable_certification": 1, "evaluation": 1, "paid_certificate": 1},
		)
		self.assertEqual(
			frappe.db.get_value("LMS Course", completion.name, FIELDS, as_dict=True),
			{"enable_certification": 1, "evaluation": 0, "paid_certificate": 0},
		)
		self.assertEqual(
			frappe.db.get_value("LMS Course", paid_course.name, FIELDS, as_dict=True),
			{"enable_certification": 1, "evaluation": 1, "paid_certificate": 0},
		)
