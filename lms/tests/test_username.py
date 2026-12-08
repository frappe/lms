import frappe

from lms.lms.test_helpers import BaseTestUtils
from lms.lms.user import MIN_USERNAME_LENGTH


class TestUsername(BaseTestUtils):
	"""Usernames are public, so they never come from the email."""

	def _new_user(self, first_name: str) -> str:
		email = f"tom.smith.{frappe.generate_hash(length=6)}@example.com"
		return self._create_user(email, first_name, None, ["LMS Student"]).username

	def test_a_short_name_gets_a_padded_username_not_the_email(self):
		first, second = self._new_user("Al"), self._new_user("Al")
		for username in (first, second):
			self.assertGreaterEqual(len(username), MIN_USERNAME_LENGTH)
			self.assertTrue(username.startswith("al"))
			self.assertNotIn("example", username)
		self.assertNotEqual(first, second)

	def test_a_taken_username_gets_a_number(self):
		name = f"Rowan{frappe.generate_hash(length=4)}"
		first, second = self._new_user(name), self._new_user(name)
		self.assertEqual(first, name.lower())
		self.assertEqual(second, f"{name.lower()}-1")

	def test_the_patch_gives_a_user_without_a_username_one(self):
		from lms.patches.v2_0.replace_email_usernames import execute

		user = frappe.db.get_value("User", {"username": self._new_user("Nameless")})
		frappe.db.set_value("User", user, "username", None, update_modified=False)
		execute()
		self.assertTrue(frappe.db.get_value("User", user, "username").startswith("nameless"))

	def test_a_saved_user_always_has_a_username(self):
		taken = self._new_user(f"Taken{frappe.generate_hash(length=4)}")
		for username in ("", None, taken):
			with self.subTest(username=username):
				# nosemgrep: lms-unjustified-ignore-permissions - test fixture
				user = frappe.get_doc(
					{
						"doctype": "User",
						"email": f"{frappe.generate_hash(length=8)}@example.com",
						"first_name": "Blank",
						"username": username,
						"send_welcome_email": False,
					}
				).insert(ignore_permissions=True)
				self.assertTrue(user.username)
				self.assertNotEqual(user.username, taken)
