import frappe
from frappe.tests import IntegrationTestCase

from lms.patches.v2_0.hide_job_profile_user_fields import JOB_PROFILE_FIELDS, execute


class TestHideJobProfileFieldsPatch(IntegrationTestCase):
	def test_the_fields_are_hidden_and_keep_their_data(self):
		frappe.db.set_value("Custom Field", {"dt": "User", "fieldname": "college"}, "hidden", 0)
		frappe.db.set_value("User", "Administrator", "college", "Kept College")

		execute()
		execute()

		hidden = frappe.get_all(
			"Custom Field", {"dt": "User", "fieldname": ("in", JOB_PROFILE_FIELDS)}, pluck="hidden"
		)
		self.assertEqual(set(hidden), {1})
		self.assertEqual(len(hidden), len(JOB_PROFILE_FIELDS))
		self.assertEqual(frappe.db.get_value("User", "Administrator", "college"), "Kept College")
		self.assertFalse(frappe.get_meta("User").get_field("profession").hidden)
