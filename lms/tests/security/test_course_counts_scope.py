import frappe

from lms.lms.test_helpers import BaseTestUtils

COUNTS = {"enrollments": 500, "rating": "5", "lessons": 40, "notification_sent": 1}


class TestCourseCountsScope(BaseTestUtils):
	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=6).lower()
		self.creator = self._create_user(
			f"counts-{suffix}@example.com", "Counts", "Creator", ["Course Creator"]
		).name
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(self.creator)
		self.course = frappe.get_doc(
			{
				"doctype": "LMS Course",
				"title": f"Counts {suffix}",
				"short_introduction": "Intro",
				"description": "Description",
				"instructors": [{"instructor": self.creator}],
				**COUNTS,
			}
		).insert()

	def get_counts(self):
		row = frappe.db.get_value("LMS Course", self.course.name, list(COUNTS), as_dict=True)
		return {field: frappe.utils.flt(value) for field, value in row.items()}

	def test_a_new_course_starts_with_no_counts(self):
		self.assertEqual(self.get_counts(), dict.fromkeys(COUNTS, 0))

	def test_a_save_keeps_the_stored_counts(self):
		stored = {"enrollments": 3, "rating": "4.5", "lessons": 2, "notification_sent": 0}
		frappe.db.set_value("LMS Course", self.course.name, dict(stored))
		course = frappe.get_doc("LMS Course", self.course.name)
		course.update({**COUNTS, "short_introduction": "Changed"})
		course.save()
		self.assertEqual(
			self.get_counts(), {field: frappe.utils.flt(value) for field, value in stored.items()}
		)
		self.assertEqual(frappe.db.get_value("LMS Course", self.course.name, "short_introduction"), "Changed")
