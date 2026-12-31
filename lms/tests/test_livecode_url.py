import frappe
import frappe.client

from lms.lms.test_helpers import BaseTestUtils


class TestLivecodeUrl(BaseTestUtils):
	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _save_as(self, role, **values):
		user = self._create_user(
			f"livecode-{frappe.scrub(role)}@example.com", "Livecode", role, ["Moderator", role]
		)
		frappe.set_user(user.name)
		frappe.client.set_value("LMS Settings", "LMS Settings", values)

	def _setting(self, field):
		return frappe.db.get_single_value("LMS Settings", field, cache=False)

	def test_a_moderator_cannot_change_the_livecode_url(self):
		before = self._setting("livecode_url")
		with self.assertRaises(frappe.PermissionError):
			self._save_as("Moderator", livecode_url="https://other.example.com")
		self.assertEqual(self._setting("livecode_url"), before)

	def test_a_moderator_saves_the_other_settings(self):
		self._save_as(
			"Moderator",
			contact_us_url="https://help.example.com",
			livecode_url=self._setting("livecode_url"),
		)
		self.assertEqual(self._setting("contact_us_url"), "https://help.example.com")

	def test_a_system_manager_changes_the_livecode_url(self):
		self._save_as("System Manager", livecode_url="https://code.example.com")
		self.assertEqual(self._setting("livecode_url"), "https://code.example.com")
