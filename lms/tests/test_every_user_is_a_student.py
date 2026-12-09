from unittest.mock import patch

import frappe
import frappe.client

from lms.lms.roles import Role
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.user import add_member, sign_up
from lms.lms.utils import create_user


class TestEveryUserIsAStudent(BaseTestUtils):
	"""User.before_insert gives LMS Student, so every way a user is made gets it."""

	def email(self, label):
		return f"student-{label}-{frappe.generate_hash(length=6)}@example.com"

	def assert_student(self, email):
		user = frappe.db.get_value("User", {"email": email})
		self.assertTrue(user, email)
		self.assertIn(Role.STUDENT, frappe.get_roles(user))

	def test_a_user_made_with_other_roles_is_a_student_too(self):
		email = self.email("staff")
		self._create_user(email, "Staff", "Member", [Role.INSTRUCTOR])
		self.assert_student(email)

	def test_the_rest_api_insert(self):
		email = self.email("rest")
		frappe.client.insert(
			{"doctype": "User", "email": email, "first_name": "Rest", "send_welcome_email": 0}
		)
		self.assert_student(email)

	def test_website_sign_up(self):
		email = self.email("signup")
		with patch("lms.lms.user.is_signup_disabled", return_value=False):
			sign_up(email, "Sign Up", True, "Student")
		self.assert_student(email)

	def test_the_members_screen_and_imports(self):
		moderator = self._create_user(self.email("mod"), "Mo", "Derator", [Role.MODERATOR])
		frappe.set_user(moderator.name)
		added = self.email("member")
		add_member(added, "Added")
		frappe.set_user("Administrator")
		imported = self.email("import")
		# nosemgrep: lms-unjustified-ignore-permissions - the course import's own call, made as Administrator
		create_user(imported, "Imported", roles=[Role.INSTRUCTOR], ignore_permissions=True)
		for email in (added, imported):
			self.assert_student(email)
