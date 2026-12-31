# Copyright (c) 2026, Frappe and Contributors
# See license.txt

"""Frappe returns a document's change history to all its readers, whatever each field's permlevel."""

import frappe
from frappe.desk.form.load import get_docinfo

from lms.lms.test_helpers import BaseTestUtils


class TestChangeHistoryScope(BaseTestUtils):
	def test_a_learner_gets_no_history_of_restricted_fields(self):
		hash = frappe.generate_hash(length=6)
		learner = self._create_user(f"ch-{hash}@example.com", "Ch", "Learner", ["LMS Student"]).name
		instructor = self._create_user(f"ch-ins-{hash}@example.com", "Ch", "Ins", ["Course Creator"]).name
		course = self._create_course(title=f"CH Course {hash}", instructor=instructor).name
		self._create_enrollment(learner, course)
		assignment = self._create_assignment(title=f"CH Assignment {hash}")
		self._place_in_lesson(course, "LMS Assignment", assignment.name)
		frappe.get_doc(
			{"doctype": "Version", "ref_doctype": "LMS Assignment", "docname": assignment.name, "data": "{}"}
		).insert()

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(learner)
		get_docinfo(doctype="LMS Assignment", name=assignment.name)
		self.assertEqual(frappe.response["docinfo"]["versions"], [])
