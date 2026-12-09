import frappe
from frappe.tests import IntegrationTestCase

from lms.lms.roles import LMS_ROLES, Role

LEARNER = "role-email-learner@example.com"


class TestLMSRolesCannotEmail(IntegrationTestCase):
	"""For a System User, frappe's email.make sends to any recipient once they hold
	`email` on the record. Learners become System Users, so no LMS role holds it."""

	def test_no_lms_role_holds_email_on_an_lms_doctype(self):
		doctypes = frappe.get_all("DocType", {"module": ("in", ["LMS", "Job"])}, pluck="name")
		for table in ("DocPerm", "Custom DocPerm"):
			rows = frappe.get_all(
				table,
				{"parent": ("in", doctypes), "role": ("in", list(LMS_ROLES)), "email": 1},
				["parent", "role"],
			)
			self.assertEqual(rows, [], f"{table} rows still grant email")

	def test_a_learner_holds_email_on_no_lms_doctype(self):
		"""Learners hold no DocPerm on these doctypes at all, Industry included, which has
		no permission hook. A share is covered in test_learner_desk_access."""
		# nosemgrep: lms-exists-then-insert - test fixture setup, run by one test at a time
		if not frappe.db.exists("User", LEARNER):
			user = frappe.new_doc("User")
			user.update({"email": LEARNER, "first_name": "Learner", "send_welcome_email": False})
			user.append("roles", {"role": Role.STUDENT})
			# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
			user.insert(ignore_permissions=True)
		doctypes = frappe.get_all("DocType", {"module": ("in", ["LMS", "Job"])}, pluck="name")
		self.assertIn("Industry", doctypes)
		for doctype in doctypes:
			with self.subTest(doctype=doctype):
				self.assertFalse(frappe.has_permission(doctype, "email", user=LEARNER))
