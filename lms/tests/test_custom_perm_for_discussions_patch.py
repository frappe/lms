import frappe
from frappe.tests import IntegrationTestCase

from lms.lms.roles import Role
from lms.patches.v1_0.custom_perm_for_discussions import execute


class TestCustomPermForDiscussionsPatch(IntegrationTestCase):
	"""The patch runs after rename_staff_roles, so it grants the renamed evaluator role.
	It commits, so this restores the rows it deleted."""

	def test_it_grants_the_current_evaluator_role(self):
		filters = {"parent": ("in", ["Discussion Topic", "Discussion Reply"]), "role": Role.EVALUATOR}
		frappe.db.delete("Custom DocPerm", filters)
		frappe.clear_cache(doctype="Discussion Topic")
		frappe.clear_cache(doctype="Discussion Reply")

		execute()

		self.assertEqual(frappe.db.count("Custom DocPerm", filters), 2)
		self.assertFalse(frappe.db.exists("Custom DocPerm", {"role": "Class Evaluator"}))
