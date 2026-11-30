import frappe
from frappe.tests import IntegrationTestCase

from lms.lms.roles import Member, Role, moderators_among
from lms.lms.utils import has_moderator_role

OUTSIDER = "roles-outsider@example.com"
MODERATOR = "roles-moderator@example.com"


class TestMember(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for email, roles in ((OUTSIDER, []), (MODERATOR, [Role.MODERATOR])):
			if frappe.db.exists("User", email):
				continue
			user = frappe.new_doc("User")
			user.update({"email": email, "first_name": email.split("@")[0], "send_welcome_email": False})
			for role in roles:
				user.append("roles", {"role": role})
			user.insert(ignore_permissions=True)

	def test_role_row_on_another_doctype_grants_nothing(self):
		"""A Has Role row whose parent is named like the user, on a non-User doctype, is not a role."""
		frappe.get_doc(
			{
				"doctype": "Has Role",
				"parent": OUTSIDER,
				"parenttype": "Custom HTML Block",
				"parentfield": "roles",
				"role": Role.MODERATOR,
			}
		).db_insert()
		frappe.clear_cache(user=OUTSIDER)

		self.assertFalse(Member(OUTSIDER).is_moderator)
		self.assertFalse(has_moderator_role(OUTSIDER))
		self.assertEqual(moderators_among({OUTSIDER}), set())

	def test_role_on_the_user_counts(self):
		self.assertTrue(Member(MODERATOR).is_moderator)
		self.assertEqual(moderators_among({MODERATOR, OUTSIDER}), {MODERATOR})

	def test_administrator_holds_every_role(self):
		administrator = Member("Administrator")
		self.assertTrue(administrator.is_moderator)
		self.assertTrue(administrator.is_site_administrator)
		self.assertEqual(moderators_among({"Administrator"}), {"Administrator"})
