from unittest.mock import patch

import frappe

from lms.lms.roles import Role
from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v1_0.custom_perm_for_discussions import execute

DOCTYPES = ("Discussion Topic", "Discussion Reply")


class TestCustomPermForDiscussionsPatch(BaseTestUtils):
	"""The patch runs after rename_staff_roles, so it grants the renamed evaluator role."""

	def tearDown(self):
		super().tearDown()
		for doctype in DOCTYPES:
			frappe.clear_cache(doctype=doctype)

	def test_it_grants_the_current_evaluator_role(self):
		filters = {"parent": ("in", DOCTYPES), "role": Role.EVALUATOR}
		frappe.db.delete("Custom DocPerm", filters)
		for doctype in DOCTYPES:
			frappe.clear_cache(doctype=doctype)

		# The patch commits; the test's savepoint must undo its rows.
		with patch.object(frappe.db, "commit"):
			execute()

		self.assertEqual(frappe.db.count("Custom DocPerm", filters), 2)
		self.assertFalse(frappe.db.exists("Custom DocPerm", {"role": "Class Evaluator"}))
