# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
import frappe.client
from frappe.desk.search import search_link

from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0.revoke_staff_course_evaluator_read import execute

STAFF_ROLES = ("Course Creator", "Batch Evaluator")


class TestCourseEvaluatorRead(BaseTestUtils):
	"""An evaluator's hours are for them and Moderators; other staff only pick the evaluator."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.evaluator = cls._create_user(
			f"cer-eval-{hash}@example.com", f"Cereval{hash}", "Uator", ["Batch Evaluator"]
		).name
		cls._create_evaluator(cls.evaluator)
		cls.staff = [
			cls._create_user(f"cer-{i}-{hash}@example.com", "Cer", "Staff", [role]).name
			for i, role in enumerate(STAFF_ROLES)
		]

	def test_other_staff_pick_but_do_not_open(self):
		for user in self.staff:
			with self.subTest(user=user):
				frappe.set_user(user)
				with self.assertRaises(frappe.PermissionError):
					frappe.client.get("Course Evaluator", self.evaluator)
				rows = frappe.client.get_list(
					"Course Evaluator", fields=["name", "unavailable_from"], filters={"name": self.evaluator}
				)
				self.assertEqual(rows, [{"name": self.evaluator}])
				found = search_link("Course Evaluator", self.evaluator)
				self.assertIn(self.evaluator, [row["value"] for row in found])

	def test_the_patch_changes_customised_rows_to_select(self):
		for role in STAFF_ROLES:
			row = frappe.new_doc("Custom DocPerm", role=role, permlevel=0, read=1, print=1)
			row.update({"parent": "Course Evaluator", "parenttype": "DocType", "parentfield": "permissions"})
			row.db_insert()
		execute()
		self.assertEqual(
			frappe.get_all("Custom DocPerm", {"parent": "Course Evaluator"}, ["read", "print", "select"]),
			[{"read": 0, "print": 0, "select": 1}] * 2,
		)
		frappe.clear_cache(doctype="Course Evaluator")
