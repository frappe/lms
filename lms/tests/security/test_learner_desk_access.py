import frappe
from frappe.desk.form.assign_to import add as add_assignment
from frappe.desk.search import search_link
from frappe.tests import IntegrationTestCase

from lms.lms.learner_access import get_names_for_mentions
from lms.lms.roles import Role
from lms.lms.test_helpers import BaseTestUtils

LEARNER = "desk-access-learner@example.com"
MODERATOR = "desk-access-moderator@example.com"


def make_system_user(email: str, role: str) -> None:
	"""A System User, as learners are once they hold Desk User."""
	# nosemgrep: lms-exists-then-insert - test fixture setup, run by one test at a time
	if not frappe.db.exists("User", email):
		user = frappe.new_doc("User")
		user.update({"email": email, "first_name": email.split("@")[0], "send_welcome_email": False})
		user.append("roles", {"role": role})
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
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
		self.assertEqual([row["value"] for row in search_link("User", "desk-access")], [LEARNER])

	def test_a_learner_reads_nothing_of_a_doctype_without_permission_hooks(self):
		from lms.lms.learner_access import can_read, get_readable_list

		source = frappe.get_doc({"doctype": "LMS Source", "source": "desk-access-source"}).insert(
			ignore_if_duplicate=True
		)
		frappe.set_user(LEARNER)
		self.assertFalse(can_read("LMS Source", source.name))
		self.assertEqual(get_readable_list("LMS Source", pluck="name"), [])

	def test_a_learner_changes_no_one_elses_desk(self):
		frappe.set_user(LEARNER)
		for doctype in ("Desktop Icon", "Workspace Sidebar"):
			with self.subTest(doctype=doctype):
				self.assertFalse(frappe.has_permission(doctype, "delete", frappe.new_doc(doctype)))

	def test_a_learner_reads_no_user_group(self):
		"""A group lists its members by user ID."""
		group = frappe.get_doc(
			{
				"doctype": "User Group",
				"name": "desk-access-group",
				"user_group_members": [{"user": MODERATOR}],
			}
		).insert(ignore_if_duplicate=True)
		frappe.set_user(LEARNER)
		self.assertFalse(frappe.has_permission("User Group", "read", group.name))
		self.assertEqual(frappe.get_list("User Group", pluck="name"), [])
		frappe.set_user(MODERATOR)
		self.assertIn(group.name, frappe.get_list("User Group", pluck="name"))

	def test_a_learner_joins_no_doctype_room(self):
		"""A doctype room's list_update names whoever saved each row by user ID."""
		from lms.lms.discussion import can_join_room

		frappe.set_user(LEARNER)
		with self.assertRaises(frappe.PermissionError):
			can_join_room("Event", "")
		frappe.set_user(MODERATOR)
		self.assertTrue(can_join_room("Event", ""))

	def test_staff_keep_what_desk_user_gives(self):
		frappe.set_user(MODERATOR)
		self.assertIn(LEARNER, frappe.get_list("User", pluck="name", limit=0))
		event = self.new_event().insert()
		self.assertTrue(frappe.has_permission("Event", "email", event))
		self.assertTrue(frappe.has_permission("Desktop Icon", "delete", frappe.new_doc("Desktop Icon")))


class TestStaffUserSearch(BaseTestUtils):
	"""Staff who may not read User find people by name or username, never by user ID or
	email. Desk stores user IDs, so the User Link search and @mentions return them."""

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

	def pick_colleague(self) -> str:
		"""The value Desk saves after picking the colleague in a User Link field."""
		rows = search_link("User", self.colleague.username)
		self.assertEqual(
			[(row["value"], row["label"]) for row in rows],
			[(self.colleague.name, self.colleague.full_name)],
		)
		self.assertIn(self.colleague.username, rows[0]["description"])
		self.assertNotIn(frappe.db.get_value("User", self.colleague.name, "email"), rows[0]["description"])
		return rows[0]["value"]

	def test_the_user_link_search_returns_user_ids_matched_by_name(self):
		frappe.set_user(self.creator.name)
		self.pick_colleague()
		for identifier in self.identifiers():
			with self.subTest(identifier=identifier):
				self.assertEqual(search_link("User", identifier), [])

	def test_a_picked_user_can_be_assigned_and_shared_with(self):
		frappe.set_user(self.creator.name)
		user = self.pick_colleague()
		note = frappe.get_doc({"doctype": "Note", "title": "assign"}).insert()
		add_assignment({"assign_to": [user], "doctype": "Note", "name": note.name})
		frappe.share.add("Note", note.name, user, read=1, notify=0)
		self.assertTrue(frappe.db.exists("ToDo", {"allocated_to": user, "reference_name": note.name}))
		self.assertTrue(frappe.db.exists("DocShare", {"user": user, "share_name": note.name}))

	def test_the_lms_pickers_still_get_usernames(self):
		frappe.set_user(self.creator.name)
		rows = search_link("User", self.colleague.username, query="lms.lms.user.search_users")
		self.assertEqual([row["value"] for row in rows], [self.colleague.username])

	def test_moderator_pickers_name_the_user_they_hold(self):
		"""search_user_ids finds a held ID only for those who may read User, and a Course
		Evaluator search lists evaluators only."""
		query = "lms.lms.user.search_user_ids"
		frappe.set_user(self._create_user_with_other_email("Mona", [Role.MODERATOR]).name)
		self.assertEqual(
			[row["value"] for row in search_link("User", self.colleague.name, query=query)],
			[self.colleague.name],
		)
		self.assertEqual(search_link("Course Evaluator", self.colleague.username, query=query), [])

	def test_a_system_manager_keeps_the_full_user_search(self):
		self.assertIn(self.colleague.name, [row["value"] for row in search_link("User", self.colleague.name)])

	def test_mentions_return_user_ids_matched_by_name(self):
		frappe.set_user(self.creator.name)
		mentions = get_names_for_mentions(self.colleague.first_name)
		mention = next(row for row in mentions if row["id"] == self.colleague.name)
		self.assertEqual(set(mention), {"id", "value", "link"})
		for identifier in self.identifiers():
			self.assertEqual(get_names_for_mentions(identifier), [])


class TestLearnersAreSystemUsers(IntegrationTestCase):
	def new_user(self, email: str, *roles: str):
		user = frappe.new_doc("User")
		user.update({"email": email, "first_name": "New", "send_welcome_email": False})
		for role in roles:
			user.append("roles", {"role": role})
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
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
