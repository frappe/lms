import frappe
import frappe.client
import frappe.share
from frappe.desk.form.save import savedocs
from frappe.desk.search import search_link
from frappe.modules.utils import get_module_list

from lms import hooks
from lms.lms.access.assessment import (
	can_access_assessment,
	can_administer_assessment,
	get_assessment_access,
	set_assessment_access,
)
from lms.lms.access.authored import stored_authors
from lms.lms.discussions.threads import can_join_room
from lms.lms.doctype.course_lesson.course_lesson import (
	get_permission_query_conditions as lesson_query_conditions,
)
from lms.lms.learner_access import (
	HIDDEN_FROM_LEARNERS,
	get_names_for_mentions,
	get_readable_list,
	get_recipient_avatars,
	get_user_info_for_viewers,
	make_communication,
)
from lms.lms.lessons.editing import add_lesson
from lms.lms.people import EDITOR, GRADER, get_active_graders
from lms.lms.roles import LMS_ROLES, Member, Role, moderators_among
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.users.members import delete_member, set_member_roles, update_member
from lms.lms.users.people_search import change_owner

GATE = "lms.lms.access.authored.refuse_moving_child_rows_out_of_content_the_user_cannot_write"
ROW_GATE = "lms.lms.access.authored.refuse_row_saved_without_its_parent"
GATED_PARENTS = ("LMS Quiz", "LMS Programming Exercise", "LMS Assignment", "LMS Question", "LMS Program")
# Assessments are gated by placement, not by a has_permission/query-condition pair.
PAIR_EXEMPT = {
	"File",
	"*",
	"User",
	"LMS Quiz",
	"LMS Programming Exercise",
	"LMS Assignment",
	"LMS Question",
	*HIDDEN_FROM_LEARNERS,
}


def validate_hooks(doctype):
	"""Read off lms.hooks, not frappe.get_hooks, whose cache can hold another checkout's hooks."""
	registered = hooks.doc_events.get(doctype, {}).get("validate", [])
	return registered if isinstance(registered, list) else [registered]


class TestRoles(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.moderator = cls._user("Moderator", Role.MODERATOR)
		cls.other_moderator = cls._user("Other Moderator", Role.MODERATOR)
		cls.site_manager = cls._user("Site Manager", Role.SYSTEM_MANAGER)
		cls.learner = cls._user("Learner")

	def test_a_role_row_on_another_doctype_grants_nothing(self):
		"""A-1: the role helpers used to accept a Has Role row under any parent."""
		frappe.get_doc(
			{
				"doctype": "Has Role",
				"parent": self.learner,
				"parenttype": "Custom HTML Block",
				"parentfield": "roles",
				"role": Role.MODERATOR,
			}
		).db_insert()
		frappe.clear_cache(user=self.learner)
		self.assertFalse(Member(self.learner).is_moderator)
		self.assertEqual(moderators_among({self.learner, self.moderator}), {self.moderator})

	def test_a_system_manager_counts_as_a_moderator(self):
		self.assertNotIn(Role.MODERATOR, frappe.get_roles(self.site_manager))
		self.assertTrue(Member(self.site_manager).is_moderator)
		self.assertEqual(lesson_query_conditions(self.site_manager), "")
		frappe.set_user(self.site_manager)
		self.assertIn(Role.INSTRUCTOR, set_member_roles(self.learner, [Role.STUDENT, Role.INSTRUCTOR]))

	def test_a_role_change_is_seen_at_once_and_only_for_real_accounts(self):
		frappe.set_user(self.moderator)
		set_member_roles(self.learner, [Role.STUDENT, Role.INSTRUCTOR])
		self.assertIn(Role.INSTRUCTOR, frappe.get_roles(self.learner))
		set_member_roles(self.learner, [Role.STUDENT])
		self.assertNotIn(Role.INSTRUCTOR, frappe.get_roles(self.learner))
		with self.assertRaises(frappe.DoesNotExistError):
			set_member_roles("nobody-yet@example.com", [Role.MODERATOR])
		self.assertFalse(frappe.db.exists("Has Role", {"parent": "nobody-yet@example.com"}))

	def test_a_moderator_manages_moderators_but_never_a_system_manager(self):
		frappe.set_user(self.moderator)
		self.assertIn(Role.MODERATOR, set_member_roles(self.learner, [Role.STUDENT, Role.MODERATOR]))
		delete_member(self.other_moderator)
		self.assertFalse(frappe.db.exists("User", self.other_moderator))
		for action in (
			lambda: set_member_roles(self.learner, [Role.STUDENT, Role.SYSTEM_MANAGER]),
			lambda: set_member_roles(self.site_manager, [Role.STUDENT]),
			lambda: update_member(self.site_manager, {"first_name": "Renamed"}),
			lambda: delete_member(self.site_manager),
			lambda: frappe.client.set_value("User", self.site_manager, "enabled", 0),
		):
			with self.assertRaises(frappe.PermissionError):
				action()
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("User", self.site_manager, "enabled"), 1)
		self.assertNotIn(Role.SYSTEM_MANAGER, frappe.get_roles(self.learner))

	def test_a_moderator_leaves_other_apps_people_alone(self):
		staff = self._user("Website Staff", "Website Manager")
		customer = self._user("Portal Customer")
		# nosemgrep: lms-exists-then-insert - test fixture; a duplicate fails on the primary key
		if not frappe.db.exists("Role", "Test Portal Role"):
			frappe.get_doc({"doctype": "Role", "role_name": "Test Portal Role", "desk_access": 0}).insert()
		frappe.get_doc("User", customer).add_roles("Test Portal Role")
		frappe.set_user(self.moderator)
		for action in (
			lambda: set_member_roles(staff, [Role.STUDENT, Role.INSTRUCTOR]),
			lambda: update_member(staff, {"first_name": "Renamed"}),
			lambda: delete_member(staff),
			lambda: delete_member(customer),
		):
			with self.assertRaises(frappe.PermissionError):
				action()
		# A portal customer can still be given LMS roles.
		self.assertIn(Role.INSTRUCTOR, set_member_roles(customer, [Role.STUDENT, Role.INSTRUCTOR]))
		frappe.set_user("Administrator")
		self.assertNotIn(Role.INSTRUCTOR, frappe.get_roles(staff))

	def test_a_moderator_deletes_an_evaluator_and_their_schedule(self):
		"""#3406: the evaluator's schedule blocked the delete with a LinkExistsError."""
		evaluator = self._user("Evaluator")
		frappe.set_user(self.moderator)
		set_member_roles(evaluator, [Role.STUDENT, Role.EVALUATOR])
		self.assertTrue(frappe.db.exists("Evaluator Schedule", evaluator))
		delete_member(evaluator)
		self.assertFalse(frappe.db.exists("User", evaluator))
		self.assertFalse(frappe.db.exists("Evaluator Schedule", evaluator))

	def test_every_new_user_is_a_learner_who_lands_in_lms(self):
		learner = frappe.get_doc("User", self.learner)
		self.assertIn(Role.STUDENT, frappe.get_roles(learner.name))
		self.assertEqual((learner.user_type, learner.default_app), ("System User", "lms"))
		self.assertIn(Role.STUDENT, frappe.get_roles(self.moderator))


class TestLearnerDeskAccess(BaseTestUtils):
	"""Learners are System Users holding Desk User, whose grants suit staff, not anyone who signs up."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.learner = cls._user("Desk Learner")
		cls.moderator = cls._user("Desk Moderator", Role.MODERATOR)
		cls.instructor = cls._create_user_with_other_email("Cass", [Role.INSTRUCTOR])
		cls.colleague = cls._create_user_with_other_email("Quill", [Role.INSTRUCTOR])

	def test_a_learner_cannot_mail_post_events_or_share(self):
		"""A-3, A-19: a System User mails anyone from a record they hold `email` on."""
		note = frappe.get_doc({"doctype": "Note", "title": "shared"}).insert()
		frappe.share.add("Note", note.name, self.learner, read=1, notify=0)
		frappe.set_user(self.learner)
		with self.assertRaises(frappe.PermissionError):
			make_communication(
				doctype="Note", name=note.name, recipients="someone@example.org", content="x", send_email=1
			)
		event = {"doctype": "Event", "subject": "x", "starts_on": frappe.utils.now(), "event_type": "Public"}
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(event).insert()
		for doctype in frappe.get_all("DocType", {"module": ("in", get_module_list("lms"))}, pluck="name"):
			with self.subTest(doctype=doctype):
				self.assertFalse(frappe.has_permission(doctype, "share"))
				self.assertFalse(frappe.has_permission(doctype, "email"))

	def test_a_learner_cannot_mail_through_another_path_to_make(self):
		from frappe.core.doctype.communication.email import _make, make

		note = frappe.get_doc({"doctype": "Note", "title": "shared"}).insert()
		frappe.share.add("Note", note.name, self.learner, read=1, notify=0)
		frappe.set_user(self.learner)
		with self.assertRaises(frappe.PermissionError):
			make(doctype="Note", name=note.name, recipients="someone@example.org", content="x")
		# A Notification on the learner's own action records its mail through _make.
		self.assertTrue(_make(doctype="Note", name=note.name, recipients="someone@example.org", content="x"))

	def test_a_learner_reads_no_other_users_email_or_name(self):
		email = frappe.db.get_value("User", self.instructor.name, "email")
		frappe.set_user(self.learner)
		self.assertEqual(get_user_info_for_viewers([self.instructor.name]), {})
		self.assertEqual(get_recipient_avatars([email]), {"user_info": {}, "contact_images": {}})
		frappe.set_user(self.colleague.name)
		self.assertIn(self.instructor.name, get_user_info_for_viewers([self.instructor.name]))

	def test_no_lms_role_holds_email_on_an_lms_doctype(self):
		doctypes = frappe.get_all("DocType", {"module": ("in", get_module_list("lms"))}, pluck="name")
		for table in ("DocPerm", "Custom DocPerm"):
			filters = {"parent": ("in", doctypes), "role": ("in", list(LMS_ROLES)), "email": 1}
			self.assertEqual(frappe.get_all(table, filters, ["parent", "role"]), [], table)

	def test_a_learner_finds_only_themselves_and_joins_no_doctype_room(self):
		"""A-4: a doctype room's list_update names whoever saved each row."""
		frappe.set_user(self.learner)
		self.assertEqual(frappe.get_list("User", pluck="name"), [self.learner])
		self.assertEqual(frappe.get_list("User Group", pluck="name"), [])
		with self.assertRaises(frappe.PermissionError):
			can_join_room("Event", "")
		frappe.set_user(self.moderator)
		self.assertTrue(can_join_room("Event", ""))
		self.assertIn(self.learner, frappe.get_list("User", pluck="name", limit=0))

	def test_a_portal_role_lifts_no_limit_and_team_records_stay_hidden(self):
		customer = self._user("Desk Customer")
		# nosemgrep: lms-exists-then-insert - test fixture; a duplicate fails on the primary key
		if not frappe.db.exists("Role", "Test Portal Role"):
			frappe.get_doc({"doctype": "Role", "role_name": "Test Portal Role", "desk_access": 0}).insert()
		frappe.get_doc("User", customer).add_roles("Test Portal Role")
		note = frappe.get_doc({"doctype": "Note", "title": "team note", "public": 1}).insert()
		for user in (self.learner, customer):
			with self.subTest(user=user):
				frappe.set_user(user)
				self.assertTrue(Member(user).is_learner_only)
				self.assertEqual(frappe.get_list("User", pluck="name"), [user])
				self.assertFalse(frappe.has_permission("Note", "read", note.name))
				self.assertEqual(frappe.get_list("Email Template"), [])

	def test_a_learner_who_joins_the_team_lands_in_desk(self):
		user = frappe.get_doc("User", self._user("Desk Joiner"))
		self.assertEqual(user.default_app, "lms")
		user.add_roles("Website Manager")
		self.assertFalse(frappe.db.get_value("User", user.name, "default_app"))

	def test_staff_find_people_by_name_never_by_id_or_email(self):
		email = frappe.db.get_value("User", self.colleague.name, "email")
		frappe.set_user(self.instructor.name)
		rows = search_link("User", self.colleague.username)
		self.assertEqual([row["value"] for row in rows], [self.colleague.name])
		self.assertNotIn(email, rows[0]["description"])
		for identifier in (self.colleague.name, email):
			with self.subTest(identifier=identifier):
				self.assertEqual(search_link("User", identifier), [])
				self.assertEqual(get_names_for_mentions(identifier), [])
		# Desk clears a User Link that this does not confirm.
		picked = frappe.client.validate_link_and_fetch("User", self.colleague.name, None)
		self.assertEqual(picked.get("name"), self.colleague.name)
		self.assertFalse(frappe.has_permission("User", "read", self.colleague.name))
		self.assertTrue(frappe.has_permission("User", "select", self.colleague.name))


class TestPermissionHooks(BaseTestUtils):
	def test_every_permission_hook_has_its_list_twin(self):
		"""has_permission is not consulted on list reads, nor the query condition on a single read."""
		has_permission = set(hooks.has_permission) - PAIR_EXEMPT
		query_conditions = set(hooks.permission_query_conditions) - PAIR_EXEMPT
		self.assertEqual(sorted(has_permission ^ query_conditions), [])

	def test_a_lesson_name_cannot_break_out_of_the_list_query(self):
		author, reader = self._user("Query Author", Role.INSTRUCTOR), self._user("Reader", Role.INSTRUCTOR)
		course = self._course_with_lessons(author, enforce_lesson_completion=1)
		evil = "50% off\\' OR 1=1 -- -"
		self.assertIn("\\'", add_lesson(evil, course.chapter, course.name, 2))
		self._create_enrollment(reader, course.name)
		frappe.set_user(reader)
		listed = frappe.get_list("Course Lesson", {"course": course.name}, pluck="name")
		self.assertEqual(listed, [course.lesson])

	def test_every_child_table_of_authored_content_is_gated(self):
		"""A child row saved on its own, or carried by another parent's save, answers to its parent."""
		children = set()
		for parent in GATED_PARENTS:
			self.assertIn(GATE, validate_hooks(parent))
			for field in frappe.get_meta(parent).get_table_fields():
				children.add(field.options)
				with self.subTest(parent=parent, child=field.options):
					self.assertIn(ROW_GATE, validate_hooks(field.options))
		for child in children:
			filters = {"fieldtype": ("in", ("Table", "Table MultiSelect")), "options": child}
			carriers = frappe.get_all("DocField", filters, pluck="parent")
			carriers += frappe.get_all("Custom Field", filters, pluck="dt")
			self.assertEqual(set(carriers) - set(GATED_PARENTS), set(), child)


class TestAuthoredContent(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.author = cls._user("Author", Role.INSTRUCTOR)
		cls.bystander = cls._user("Bystander", Role.INSTRUCTOR)
		cls.evaluator = cls._user("Evaluator", Role.EVALUATOR)
		cls.moderator = cls._user("Moderator", Role.MODERATOR)
		cls.site_manager = cls._user("Site Manager", Role.SYSTEM_MANAGER)

	def quiz(self, owner):
		frappe.set_user(owner)
		quiz = frappe.get_doc(
			{
				"doctype": "LMS Quiz",
				"title": f"Quiz {frappe.generate_hash(length=6)}",
				"passing_percentage": 70,
			}
		).insert()
		frappe.set_user("Administrator")
		return quiz.name

	def question_row(self, quiz):
		question = self._create_quiz_questions()[0].name
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		return frappe.get_doc(
			{
				"doctype": "LMS Quiz Question",
				"parent": quiz,
				"parenttype": "LMS Quiz",
				"parentfield": "questions",
				"idx": 1,
				"question": question,
				"marks": 1,
			}
		).insert(ignore_permissions=True)

	def test_only_authors_moderators_and_site_managers_change_authored_content(self):
		quiz = self.quiz(self.author)
		for user, allowed in (
			(self.author, True),
			(self.moderator, True),
			(self.site_manager, True),
			(self.bystander, False),
			(self.evaluator, False),
		):
			for ptype in ("write", "delete"):
				with self.subTest(user=user, ptype=ptype):
					self.assertEqual(frappe.has_permission("LMS Quiz", ptype, doc=quiz, user=user), allowed)

	def test_a_bystander_cannot_name_themselves_an_author(self):
		quiz = self.quiz(self.author)
		frappe.set_user(self.bystander)
		doc = frappe.get_doc("LMS Quiz", quiz)
		doc.append("authors", {"author": self.bystander})
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		self.assertEqual(stored_authors("LMS Quiz", quiz), [self.author])

	def test_a_child_row_cannot_be_moved_out_of_another_authors_content(self):
		"""Both doors: the row saved on its own, and the row carried by a save of one's own quiz."""
		source, destination = self.quiz(self.author), self.quiz(self.bystander)
		row = self.question_row(source)
		stored = frappe.db.get_value(row.doctype, row.name, ["modified", "creation", "owner"], as_dict=True)
		own_quiz = frappe.get_doc("LMS Quiz", destination).as_dict()
		own_quiz["questions"] = [
			{"doctype": row.doctype, "name": row.name, "question": row.question, "marks": 1}
		]
		moved_alone = {
			"doctype": row.doctype,
			"name": row.name,
			"parent": destination,
			"parenttype": "LMS Quiz",
			"parentfield": "questions",
			"question": row.question,
			"marks": 1,
			"modified": str(stored.modified),
			"creation": str(stored.creation),
			"owner": stored.owner,
		}
		frappe.set_user(self.bystander)
		for door, payload in (("child save", moved_alone), ("parent save", own_quiz)):
			with self.subTest(door=door), self.assertRaises(frappe.PermissionError):
				frappe.client.save(dict(payload))
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value(row.doctype, row.name, "parent"), source)

	def test_a_question_is_not_taken_over_by_adding_it_to_ones_own_quiz(self):
		question, shared = (row.name for row in self._create_quiz_questions()[:2])
		for name in (question, shared):
			self._set_authors("LMS Question", name, [self.author])
		authors_quiz = frappe.get_doc("LMS Quiz", self.quiz(self.author))
		authors_quiz.append("questions", {"question": shared, "marks": 1})
		authors_quiz.general_access = "All staff"
		authors_quiz.save()
		own_quiz = self.quiz(self.bystander)
		frappe.set_user(self.bystander)
		doc = frappe.get_doc("LMS Quiz", own_quiz)
		doc.append("questions", {"question": question, "marks": 1})
		with self.assertRaises(frappe.PermissionError):
			doc.save()
		doc = frappe.get_doc("LMS Quiz", own_quiz)
		doc.append("questions", {"question": shared, "marks": 1})
		doc.save()
		self.assertTrue(frappe.has_permission("LMS Question", "read", doc=shared))
		self.assertFalse(frappe.has_permission("LMS Question", "write", doc=shared))

	def test_a_moderator_still_edits_child_rows_of_content_they_did_not_author(self):
		quiz = self.quiz(self.author)
		row = self.question_row(quiz)
		frappe.set_user(self.moderator)
		doc = frappe.get_doc("LMS Quiz", quiz)
		doc.questions[0].marks = 2
		doc.save()
		self.assertEqual(frappe.db.get_value(row.doctype, row.name, "marks"), 2)


class TestRowsNeedTheirParent(BaseTestUtils):
	"""A row saved alone skips its parent's validate, which holds the price and authorship rules."""

	def test_an_instructor_cannot_save_or_delete_a_row_alone(self):
		instructor = self._user("Row Instructor", Role.INSTRUCTOR)
		other = self._user("Row Other", Role.INSTRUCTOR)
		course = self._course_with_lessons(instructor).name
		foreign = self._course_with_lessons(other, paid_course=1, course_price=500, currency="INR").name
		batch = self._create_batch(course, instructor, f"Rows {frappe.generate_hash(length=6)}", None).name
		in_batch = {"parent": batch, "parenttype": "LMS Batch"}
		in_course = {"parent": course, "parenttype": "LMS Course"}
		own_lesson = frappe.db.get_value("Course Lesson", {"course": course})
		quiz = self._create_quiz(self._create_quiz_questions(), f"Rows {frappe.generate_hash(length=6)}").name
		rows = (
			{**in_batch, "doctype": "Batch Course", "parentfield": "courses", "course": foreign},
			{**in_course, "doctype": "LMS Course Source", "parentfield": "source_courses", "course": foreign},
			{
				"parent": own_lesson,
				"parenttype": "Course Lesson",
				"parentfield": "assessments",
				"doctype": "LMS Lesson Assessment",
				"assessment_type": "LMS Quiz",
				"assessment_name": quiz,
			},
			{
				**in_course,
				"doctype": "LMS Price",
				"parentfield": "prices",
				"country": "India",
				"price_type": "Fixed",
				"amount": 0,
			},
		)
		frappe.set_user(instructor)
		for row in rows:
			with (
				self.subTest(doctype=row["doctype"]),
				self.assertRaisesRegex(frappe.PermissionError, "Change this through"),
			):
				savedocs(frappe.as_json({**row, "__islocal": 1, "name": "new-row"}), "Save")
		own_row = frappe.db.get_value("Batch Course", {**in_batch, "course": course})
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("Batch Course", own_row)


class TestCourseOwner(BaseTestUtils):
	def test_an_owner_who_is_not_an_editor_lists_what_they_may_open(self):
		editor, owner = self._user("Course Editor", Role.INSTRUCTOR), self._user("New Owner", Role.INSTRUCTOR)
		course = self._course_with_lessons(editor).name
		enrollment = self._create_enrollment(self._user("Owned Learner"), course).name
		frappe.set_user(owner)
		self.assertNotIn(enrollment, frappe.get_list("LMS Enrollment", pluck="name", limit=0))
		frappe.set_user("Administrator")
		change_owner("LMS Course", course, owner)
		frappe.set_user(owner)
		self.assertTrue(frappe.has_permission("LMS Enrollment", "read", enrollment))
		self.assertIn(enrollment, frappe.get_list("LMS Enrollment", pluck="name", limit=0))


class TestAssessmentSharing(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.author = cls._create_user_with_other_email("Author", [Role.INSTRUCTOR])
		cls.colleague = cls._create_user_with_other_email("Colleague", [Role.INSTRUCTOR])
		cls.evaluator = cls._create_user_with_other_email("Evaluator", [Role.EVALUATOR])
		cls.learner = cls._create_user_with_other_email("Learner", [Role.STUDENT])

	def setUp(self):
		super().setUp()
		self.question = self._create_quiz_questions()[0]
		self.quiz = self._create_quiz([self.question], title=f"Shared {frappe.generate_hash(length=6)}").name
		self._set_authors("LMS Quiz", self.quiz, [self.author.name])
		self._set_authors("LMS Question", self.question.name, [self.author.name])

	def share(self, people, general_access="Restricted", as_user=None):
		frappe.set_user(as_user or self.author.name)
		try:
			return set_assessment_access("LMS Quiz", self.quiz, general_access, people)
		finally:
			frappe.set_user("Administrator")

	def reads(self, user, doctype="LMS Quiz", name=None):
		name = name or self.quiz
		allowed = frappe.has_permission(doctype, "read", doc=name, user=user)
		frappe.set_user(user)
		listed = name in frappe.get_list(doctype, pluck="name", limit_page_length=0)
		frappe.set_user("Administrator")
		self.assertEqual(allowed, listed, f"{doctype}: document and list reads disagree for {user}")
		return allowed

	def test_a_new_assessment_is_restricted_to_its_authors(self):
		self.assertEqual(frappe.db.get_value("LMS Quiz", self.quiz, "general_access"), "Restricted")
		self.assertTrue(self.reads(self.author.name))
		self.assertFalse(self.reads(self.colleague.name))
		self.assertFalse(self.reads(self.colleague.name, "LMS Question", self.question.name))

	def test_a_view_share_reads_and_an_edit_share_writes(self):
		self.share([{"username": self.colleague.username, "access": "read"}])
		self.assertTrue(self.reads(self.colleague.name, "LMS Question", self.question.name))
		self.assertFalse(frappe.has_permission("LMS Quiz", "write", doc=self.quiz, user=self.colleague.name))
		self.assertRaises(frappe.PermissionError, self.share, [], as_user=self.colleague.name)

		self.share([{"username": self.colleague.username, "access": "write"}])
		self.assertTrue(frappe.has_permission("LMS Quiz", "write", doc=self.quiz, user=self.colleague.name))
		self.assertFalse(frappe.has_permission("LMS Quiz", "delete", doc=self.quiz, user=self.colleague.name))

	def test_all_staff_reaches_every_staff_user_and_no_learner(self):
		self.share([], "All staff")
		for user in (self.colleague.name, self.evaluator.name):
			self.assertTrue(self.reads(user))
		self.assertFalse(frappe.has_permission("LMS Quiz", "read", doc=self.quiz, user=self.learner.name))

	def test_a_learner_or_everyone_cannot_be_shared_with(self):
		self.assertRaises(
			frappe.PermissionError, self.share, [{"username": self.learner.username, "access": "read"}]
		)
		frappe.set_user(self.author.name)
		self.assertRaises(frappe.PermissionError, frappe.share.add, "LMS Quiz", self.quiz, everyone=1)

	def test_losing_the_staff_role_drops_the_share(self):
		self.share([{"username": self.colleague.username, "access": "read"}])
		Member(self.colleague.name).revoke(Role.INSTRUCTOR)
		self.assertFalse(frappe.has_permission("LMS Quiz", "read", doc=self.quiz, user=self.colleague.name))

	def test_access_names_people_by_username_never_by_id_or_email(self):
		self.share([{"username": self.colleague.username, "access": "write"}])
		frappe.set_user(self.colleague.name)
		access = frappe.as_json(get_assessment_access("LMS Quiz", self.quiz))
		self.assertIn(self.colleague.username, access)
		self.assertNotIn(self.colleague.name, access)
		self.assertNotIn(self.colleague.email, access)


class TestAssessmentPlacement(BaseTestUtils):
	"""An assessment reaches the members of a course that places it, or of a batch that runs it."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR)
		cls.other_instructor = cls._user("Other Instructor", Role.INSTRUCTOR)
		cls.member = cls._user("Member")
		cls.outsider = cls._user("Outsider")
		cls.grader = cls._user("Grader", Role.EVALUATOR)
		cls.other_grader = cls._user("Other Grader", Role.EVALUATOR)
		cls.course = cls._course_with_lessons(cls.instructor).name
		cls._create_enrollment(cls.member, cls.course)
		cls.quiz = cls._create_quiz(cls._create_quiz_questions(), title="Placed Quiz").name
		cls.hidden_quiz = cls._create_quiz(cls._create_quiz_questions(), title="Instructor Quiz").name
		cls._place_in_lesson(cls.course, "LMS Quiz", cls.quiz)
		cls._place_in_lesson(cls.course, "LMS Quiz", cls.hidden_quiz, instructor_only=True)
		cls.exercise = cls._create_programming_exercise("Batch Exercise").name
		cls._create_batch(cls.course, cls.instructor, "Assessed Batch", cls.grader)
		frappe.get_doc(
			{
				"doctype": "LMS Assessment",
				"parent": frappe.db.get_value("LMS Batch", {"title": "Assessed Batch"}),
				"parenttype": "LMS Batch",
				"parentfield": "assessment",
				"assessment_type": "LMS Programming Exercise",
				"assessment_name": cls.exercise,
			}
		).insert()
		cls._create_batch(cls.course, cls.instructor, "Bare Batch", cls.other_grader)

	def test_a_placed_quiz_reaches_its_course_and_nobody_else(self):
		for user, allowed in (
			(self.member, True),
			(self.instructor, True),
			(self.outsider, False),
			(self.other_instructor, False),
		):
			with self.subTest(user=user):
				self.assertEqual(can_access_assessment("LMS Quiz", self.quiz, user=user), allowed)
				frappe.set_user(user)
				listed = self.quiz in get_readable_list("LMS Quiz", pluck="name", limit_page_length=0)
				frappe.set_user("Administrator")
				self.assertEqual(listed, allowed)

	def test_an_instructor_only_placement_is_hidden_from_students(self):
		self.assertFalse(can_access_assessment("LMS Quiz", self.hidden_quiz, user=self.member))
		self.assertTrue(can_access_assessment("LMS Quiz", self.hidden_quiz, user=self.instructor))

	def test_placing_or_taking_an_assessment_is_not_administering_it(self):
		self.assertFalse(can_administer_assessment("LMS Quiz", self.quiz, user=self.member))
		self.assertTrue(can_administer_assessment("LMS Quiz", self.quiz, user=self.instructor))
		self.assertFalse(frappe.has_permission("LMS Quiz", "write", doc=self.quiz, user=self.instructor))

	def test_a_grader_reaches_only_the_assessments_their_batch_runs(self):
		self.assertTrue(can_access_assessment("LMS Programming Exercise", self.exercise, user=self.grader))
		self.assertFalse(
			can_access_assessment("LMS Programming Exercise", self.exercise, user=self.other_grader)
		)


class TestPeople(BaseTestUtils):
	"""People rows are the one record of who edits and who grades a course or batch."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.editor = cls._user("Editor", Role.INSTRUCTOR)
		cls.first = cls._user("First Grader", Role.EVALUATOR)
		cls.second = cls._user("Second Grader", Role.EVALUATOR)
		cls.moderator = cls._user("Moderator", Role.MODERATOR)
		cls.course = cls._create_course(f"People {frappe.generate_hash(length=6)}", cls.editor)

	def set_people(self, rows):
		doc = frappe.get_doc("LMS Course", self.course.name)
		doc.set("people", [{"member": member, "role": role} for member, role in rows])
		doc.save()
		return doc

	def test_a_course_needs_an_editor(self):
		with self.assertRaises(frappe.MandatoryError):
			self.set_people([(self.first, GRADER)])

	def test_graders_are_booked_in_people_order_and_a_revoked_one_is_skipped(self):
		self.set_people([(self.editor, EDITOR), (self.second, GRADER), (self.first, GRADER)])
		self.assertEqual(get_active_graders(self.course.name), [self.second, self.first])
		Member(self.second).revoke(Role.EVALUATOR)
		self.set_people([(self.editor, EDITOR), (self.second, GRADER), (self.first, GRADER)])
		self.assertEqual(get_active_graders(self.course.name), [self.first])
		self.assertNotIn(Role.EVALUATOR, frappe.get_roles(self.second))

	def test_only_an_evaluator_grades_a_moderator_included(self):
		with self.assertRaises(frappe.ValidationError):
			self.set_people([(self.editor, EDITOR), (self.moderator, GRADER)])
		Member(self.moderator).grant(Role.EVALUATOR)
		self.set_people([(self.editor, EDITOR), (self.moderator, GRADER)])
		self.assertEqual(get_active_graders(self.course.name), [self.moderator])

	def test_the_hidden_instructors_table_follows_the_editors(self):
		doc = self.set_people([(self.editor, EDITOR), (self.first, GRADER)])
		self.assertEqual([row.instructor for row in doc.instructors], [self.editor])
