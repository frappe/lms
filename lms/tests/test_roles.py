from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from lms.lms.doctype.course_lesson.course_lesson import (
	get_permission_query_conditions as lesson_query_conditions,
)
from lms.lms.roles import Member, Role, moderators_among
from lms.lms.user import set_member_roles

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
			# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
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
		self.assertEqual(moderators_among({OUTSIDER}), set())

	def test_role_on_the_user_counts(self):
		self.assertTrue(Member(MODERATOR).is_moderator)
		self.assertEqual(moderators_among({MODERATOR, OUTSIDER}), {MODERATOR})

	def test_administrator_holds_every_role(self):
		administrator = Member("Administrator")
		self.assertTrue(administrator.is_moderator)
		self.assertTrue(administrator.is_site_administrator)
		self.assertEqual(moderators_among({"Administrator"}), {"Administrator"})


SYSTEM_MANAGER = "roles-sysmanager@example.com"
LEARNER = "roles-learner@example.com"


class TestRoleGrants(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for email, roles in (
			(MODERATOR, [Role.MODERATOR]),
			(SYSTEM_MANAGER, [Role.SYSTEM_MANAGER, Role.INSTRUCTOR]),
			(LEARNER, [Role.STUDENT]),
		):
			if frappe.db.exists("User", email):
				continue
			user = frappe.new_doc("User")
			user.update({"email": email, "first_name": email.split("@")[0], "send_welcome_email": False})
			for role in roles:
				user.append("roles", {"role": role})
			# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
			user.insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_a_grant_is_seen_at_once(self):
		"""The grant saves the User, whose on_update clears the cached roles."""
		self.assertFalse(Member(LEARNER).is_instructor)
		frappe.set_user(MODERATOR)
		set_member_roles(LEARNER, [Role.STUDENT, Role.INSTRUCTOR])
		self.assertIn(Role.INSTRUCTOR, frappe.get_roles(LEARNER))

		set_member_roles(LEARNER, [Role.STUDENT])
		self.assertNotIn(Role.INSTRUCTOR, frappe.get_roles(LEARNER))

	def test_a_moderator_cannot_change_a_system_manager(self):
		frappe.set_user(MODERATOR)
		with self.assertRaises(frappe.PermissionError):
			set_member_roles(SYSTEM_MANAGER, [Role.STUDENT])
		self.assertIn(Role.INSTRUCTOR, frappe.get_roles(SYSTEM_MANAGER))

	def test_no_role_for_an_account_that_does_not_exist(self):
		"""A role row for a missing user would make whoever signs up with that email a Moderator."""
		frappe.set_user(MODERATOR)
		with self.assertRaises(frappe.DoesNotExistError):
			set_member_roles("roles-nobody@example.com", [Role.MODERATOR])
		self.assertFalse(frappe.db.exists("Has Role", {"parent": "roles-nobody@example.com"}))

	def test_one_call_grants_and_revokes_together(self):
		frappe.set_user(MODERATOR)
		set_member_roles(LEARNER, [Role.STUDENT, Role.INSTRUCTOR])
		self.assertEqual(set_member_roles(LEARNER, [Role.MODERATOR]), [Role.MODERATOR])
		set_member_roles(LEARNER, [Role.STUDENT])

	def test_removing_an_evaluator_keeps_their_schedule(self):
		"""A certificate may still name them, so only the role goes."""
		# nosemgrep: lms-exists-then-insert - test fixture; the name is the evaluator, so a duplicate fails on the PK
		if not frappe.db.exists("Evaluator Schedule", LEARNER):
			frappe.get_doc({"doctype": "Evaluator Schedule", "evaluator": LEARNER}).insert()
		frappe.set_user(MODERATOR)
		set_member_roles(LEARNER, [Role.STUDENT, Role.EVALUATOR])
		self.assertTrue(Member(LEARNER).is_evaluator)
		set_member_roles(LEARNER, [Role.STUDENT])
		self.assertFalse(Member(LEARNER).is_evaluator)
		self.assertTrue(frappe.db.exists("Evaluator Schedule", LEARNER))


BARE_SYSTEM_MANAGER = "roles-bare-sysmanager@example.com"


class TestSystemManagerModerates(IntegrationTestCase):
	"""A System Manager without the Moderator role passes every moderator gate."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for email, roles in ((BARE_SYSTEM_MANAGER, [Role.SYSTEM_MANAGER]), (LEARNER, [Role.STUDENT])):
			if frappe.db.exists("User", email):
				continue
			user = frappe.new_doc("User")
			user.update({"email": email, "first_name": email.split("@")[0], "send_welcome_email": False})
			for role in roles:
				user.append("roles", {"role": role})
			# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
			user.insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_member_counts_them_as_a_moderator(self):
		self.assertNotIn(Role.MODERATOR, frappe.get_roles(BARE_SYSTEM_MANAGER))
		self.assertTrue(Member(BARE_SYSTEM_MANAGER).is_moderator)
		self.assertEqual(moderators_among({BARE_SYSTEM_MANAGER, OUTSIDER}), {BARE_SYSTEM_MANAGER})

	def test_they_pass_a_moderator_only_endpoint(self):
		frappe.set_user(BARE_SYSTEM_MANAGER)
		self.assertEqual(
			set_member_roles(LEARNER, [Role.STUDENT, Role.INSTRUCTOR]),
			[Role.INSTRUCTOR, Role.STUDENT],
		)
		set_member_roles(LEARNER, [Role.STUDENT])

	def test_a_permission_hook_does_not_narrow_them(self):
		self.assertEqual(lesson_query_conditions(BARE_SYSTEM_MANAGER), "")
