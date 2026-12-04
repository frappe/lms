import frappe
from frappe.desk.search import search_link
from frappe.tests import IntegrationTestCase

from lms.lms.roles import Role

LEARNER = "desk-access-learner@example.com"
MODERATOR = "desk-access-moderator@example.com"


def make_system_user(email: str, role: str) -> None:
	"""A System User, as learners are once they hold Desk User."""
	if not frappe.db.exists("User", email):
		user = frappe.new_doc("User")
		user.update({"email": email, "first_name": email.split("@")[0], "send_welcome_email": False})
		user.append("roles", {"role": role})
		user.insert(ignore_permissions=True)
	frappe.db.set_value("User", email, "user_type", "System User")
	frappe.clear_cache(user=email)


class TestLearnerDeskAccess(IntegrationTestCase):
	"""Desk User's grants on core doctypes suit staff, not anyone who signs up."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_system_user(LEARNER, Role.STUDENT)
		make_system_user(MODERATOR, Role.MODERATOR)

	def tearDown(self):
		frappe.set_user("Administrator")

	def new_event(self):
		return frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "Desk access",
				"starts_on": frappe.utils.now(),
				"event_type": "Public",
			}
		)

	def test_a_learner_holds_desk_user_but_cannot_mail_or_post_events(self):
		frappe.set_user(LEARNER)
		self.assertIn("Desk User", frappe.get_roles())
		note = frappe.get_doc({"doctype": "Note", "title": "mine"}).insert()
		self.assertTrue(frappe.has_permission("Note", "read", note))
		self.assertFalse(frappe.has_permission("Note", "email", note))
		with self.assertRaises(frappe.PermissionError):
			self.new_event().insert()

	def test_a_learner_finds_only_themselves_among_users(self):
		frappe.set_user(LEARNER)
		self.assertEqual(frappe.get_list("User", pluck="name"), [LEARNER])
		self.assertEqual([row["value"] for row in search_link("User", "desk-access")], [LEARNER])

	def test_staff_keep_what_desk_user_gives(self):
		frappe.set_user(MODERATOR)
		self.assertIn(LEARNER, frappe.get_list("User", pluck="name", limit=0))
		event = self.new_event().insert()
		self.assertTrue(frappe.has_permission("Event", "email", event))
