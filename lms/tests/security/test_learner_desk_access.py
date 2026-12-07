import frappe
from frappe.desk.search import search_link
from frappe.tests import IntegrationTestCase

from lms.lms.learner_access import get_names_for_mentions
from lms.lms.roles import Role
from lms.lms.test_helpers import BaseTestUtils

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

	def test_a_document_shared_with_a_learner_does_not_let_them_mail_from_it(self):
		"""Frappe grants `email` on a shared document without asking permission hooks."""
		from lms.lms.learner_access import make_communication

		note = frappe.get_doc({"doctype": "Note", "title": "shared"}).insert()
		frappe.share.add("Note", note.name, LEARNER, read=1, notify=0)
		frappe.set_user(LEARNER)
		self.assertTrue(frappe.has_permission("Note", "email", note))
		with self.assertRaises(frappe.PermissionError):
			make_communication(
				doctype="Note", name=note.name, recipients="someone@example.org", content="x", send_email=1
			)

	def test_a_learner_shares_nothing(self):
		"""A share hands read, and `email` with it, past every permission hook."""
		from frappe.modules.utils import get_module_list

		frappe.set_user(LEARNER)
		modules = get_module_list("lms")
		for doctype in frappe.get_all("DocType", {"module": ("in", modules), "istable": 0}, pluck="name"):
			with self.subTest(doctype=doctype):
				self.assertFalse(frappe.has_permission(doctype, "share"))

	def test_a_learner_finds_only_themselves_among_users(self):
		frappe.set_user(LEARNER)
		self.assertEqual(frappe.get_list("User", pluck="name"), [LEARNER])
		username = frappe.db.get_value("User", LEARNER, "username")
		self.assertEqual([row["value"] for row in search_link("User", "desk-access")], [username])

	def test_staff_keep_what_desk_user_gives(self):
		frappe.set_user(MODERATOR)
		self.assertIn(LEARNER, frappe.get_list("User", pluck="name", limit=0))
		event = self.new_event().insert()
		self.assertTrue(frappe.has_permission("Event", "email", event))


class TestStaffUserSearch(BaseTestUtils):
	"""Staff who may not read User find people by name or username, never by user ID or
	email, and get usernames back; the User Link search and @mentions both."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.creator = cls._create_user_with_other_email("Cass", [Role.COURSE_CREATOR])
		cls.colleague = cls._create_user_with_other_email("Quill", [Role.COURSE_CREATOR])
		cls.colleague.db_set("user_type", "System User")

	def tearDown(self):
		frappe.set_user("Administrator")

	def identifiers(self) -> list[str]:
		return [self.colleague.name, frappe.db.get_value("User", self.colleague.name, "email")]

	def test_the_user_link_search_names_people_by_username(self):
		frappe.set_user(self.creator.name)
		rows = search_link("User", self.colleague.username)
		self.assertEqual(
			[(row["value"], row["description"]) for row in rows],
			[(self.colleague.username, self.colleague.full_name)],
		)
		for identifier in self.identifiers():
			with self.subTest(identifier=identifier):
				self.assertEqual(search_link("User", identifier), [])

	def test_a_system_manager_keeps_the_full_user_search(self):
		self.assertIn(self.colleague.name, [row["value"] for row in search_link("User", self.colleague.name)])

	def test_mentions_name_people_by_username(self):
		frappe.set_user(self.creator.name)
		mentions = get_names_for_mentions(self.colleague.first_name)
		mention = next(row for row in mentions if row["id"] == self.colleague.username)
		self.assertEqual(set(mention), {"id", "value", "link"})
		for identifier in self.identifiers():
			self.assertEqual(get_names_for_mentions(identifier), [])

	def test_a_mention_by_username_notifies_the_user(self):
		frappe.set_user(self.creator.name)
		note = frappe.get_doc({"doctype": "Note", "title": "mention"}).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Comment",
				"comment_type": "Comment",
				"reference_doctype": "Note",
				"reference_name": note.name,
				"content": f'<span class="mention" data-id="{self.colleague.username}">@Quill</span>',
			}
		).insert(ignore_permissions=True)
		self.assertTrue(
			frappe.db.exists(
				"Notification Log", {"for_user": self.colleague.name, "document_name": note.name}
			)
		)


class TestLearnersAreSystemUsers(IntegrationTestCase):
	def new_user(self, email: str, *roles: str):
		user = frappe.new_doc("User")
		user.update({"email": email, "first_name": "New", "send_welcome_email": False})
		for role in roles:
			user.append("roles", {"role": role})
		return user.insert(ignore_permissions=True)

	def test_a_new_learner_is_a_system_user_sent_to_lms(self):
		"""No daily digest of other people's Public events."""
		user = self.new_user(f"{frappe.generate_hash(length=8)}@example.com")
		self.assertEqual(user.user_type, "System User")
		self.assertEqual(user.default_app, "lms")
		self.assertEqual(
			frappe.db.get_value("Notification Settings", user.name, "enable_email_event_reminders"), 0
		)

	def test_someone_who_works_in_desk_keeps_desk_defaults(self):
		user = self.new_user(f"{frappe.generate_hash(length=8)}@example.com", "Website Manager")
		self.assertFalse(user.default_app)

	def test_the_patch_moves_existing_learners_and_leaves_staff_defaults(self):
		from lms.patches.v2_0.make_lms_users_system_users import execute

		learner = self.new_user(f"{frappe.generate_hash(length=8)}@example.com")
		staff = self.new_user(f"{frappe.generate_hash(length=8)}@example.com", "Website Manager")
		for user in (learner, staff):
			frappe.db.set_value(
				"User",
				user.name,
				{"user_type": "Website User", "default_app": None},
			)
			frappe.db.set_value("Notification Settings", user.name, "enable_email_event_reminders", 1)
		frappe.db.set_value("Role", Role.STUDENT, "desk_access", 0)

		execute()

		self.assertEqual(frappe.db.get_value("Role", Role.STUDENT, "desk_access"), 1)
		rows = {
			user.name: frappe.db.get_value("User", user.name, ["user_type", "default_app"], as_dict=True)
			for user in (learner, staff)
		}
		self.assertEqual(rows[learner.name], {"user_type": "System User", "default_app": "lms"})
		self.assertEqual(rows[staff.name], {"user_type": "System User", "default_app": None})
		self.assertEqual(
			frappe.db.get_value("Notification Settings", learner.name, "enable_email_event_reminders"), 0
		)
