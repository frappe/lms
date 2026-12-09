import frappe
import frappe.client
from frappe.core.api.user_invitation import invite_by_email

from lms.lms.roles import Member, Role
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.user import delete_member, set_member_roles, update_member


class TestModeratorsAndSystemManagers(BaseTestUtils):
	"""A Moderator grants, revokes and deletes Moderators, but never touches System Manager."""

	def setUp(self):
		super().setUp()
		self.moderator = self._create_user_with_other_email("Acting Moderator", [Role.MODERATOR]).name
		self.other = self._create_user_with_other_email("Other Moderator", [Role.MODERATOR]).name
		self.admin = self._create_user_with_other_email("Site Admin", [Role.SYSTEM_MANAGER]).name
		self.learner = self._create_user_with_other_email("Plain Learner", [Role.STUDENT]).name
		self._require(
			not Member(self.moderator).is_site_administrator, "the actor must not be a System Manager"
		)
		frappe.set_user(self.moderator)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_a_moderator_grants_and_revokes_moderator(self):
		self.assertIn(Role.MODERATOR, set_member_roles(self.learner, [Role.STUDENT, Role.MODERATOR]))
		self.assertNotIn(Role.MODERATOR, set_member_roles(self.learner, [Role.STUDENT]))

	def test_a_moderator_deletes_another_moderator(self):
		delete_member(self.other)
		self.assertFalse(frappe.db.exists("User", self.other))

	def test_a_moderator_cannot_grant_system_manager(self):
		with self.assertRaises(frappe.PermissionError):
			set_member_roles(self.learner, [Role.STUDENT, Role.SYSTEM_MANAGER])
		with self.assertRaises(frappe.ValidationError):
			invite_by_email("new-admin@example.com", [Role.SYSTEM_MANAGER], "/lms", "lms")
		self.assertNotIn(Role.SYSTEM_MANAGER, frappe.get_roles(self.learner))

	def test_a_moderator_cannot_change_delete_or_disable_a_system_manager(self):
		for action in (
			lambda: set_member_roles(self.admin, [Role.STUDENT]),
			lambda: update_member(self.admin, {"first_name": "Renamed"}),
			lambda: delete_member(self.admin),
			lambda: frappe.client.set_value("User", self.admin, "enabled", 0),
		):
			with self.assertRaises(frappe.PermissionError):
				action()
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("User", self.admin, "enabled"), 1)
		self.assertIn(Role.SYSTEM_MANAGER, frappe.get_roles(self.admin))
