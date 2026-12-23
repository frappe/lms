import frappe

from lms.tests.test_helpers import BaseTestUtils
from lms.www._lms import get_boot


class TestBootLanguage(BaseTestUtils):
	def test_a_user_without_a_language_gets_the_site_language(self):
		"""#2857: the page loads translations for `boot.lang`."""
		user = self._user("Boot")
		frappe.db.set_value("User", user, "language", None)
		frappe.db.set_single_value("System Settings", "language", "es")
		frappe.set_user(user)
		self.assertEqual(get_boot().lang, "es")
