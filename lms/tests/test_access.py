from unittest.mock import patch

import frappe
import frappe.client
import frappe.share
from frappe.core.doctype.communication.email import make
from frappe.database.query import Engine
from frappe.desk import search
from frappe.desk.form import assign_to
from frappe.desk.form.save import savedocs
from frappe.desk.form.utils import add_comment
from frappe.desk.search import search_link

from lms import hooks
from lms.lms.access.assessment import (
	can_access_assessment,
	can_administer_assessment,
	get_assessment_access,
	set_assessment_access,
)
from lms.lms.access.authored import stored_authors
from lms.lms.access.batch import can_edit_batch, is_batch_staff, taught_by
from lms.lms.access.course import can_edit_course, courses_authored_by_each
from lms.lms.access.site import get_site_conditions
from lms.lms.access.submission import can_review_submission
from lms.lms.ai.course_learning import lesson_state
from lms.lms.bulk_enrollment.batch import add_students_to_batch
from lms.lms.bulk_enrollment.course import enroll_students_in_course
from lms.lms.bulk_enrollment.preview import get_bulk_enrollment_preview, search_users_to_enroll
from lms.lms.catalog.batches import get_batches
from lms.lms.catalog.courses import get_courses
from lms.lms.certificates.issuing import create_certificate, get_certification_details
from lms.lms.course_to_continue import last_edited_draft
from lms.lms.dashboard.results import get_quiz_attempts, quiz_results
from lms.lms.discussions.threads import can_join_room
from lms.lms.doctype.course_chapter.course_chapter import get_scorm_playback
from lms.lms.doctype.course_lesson.course_lesson import (
	get_permission_query_conditions as lesson_query_conditions,
)
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import save_own_submission
from lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment import enroll_in_batch
from lms.lms.doctype.lms_course_review.lms_course_review import save_review
from lms.lms.doctype.lms_program.lms_program import enroll_in_program
from lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission import (
	get_exercise,
)
from lms.lms.doctype.lms_quiz_submission.lms_quiz_submission import delete_attempts, get_filing_course
from lms.lms.home.admin import admin_home
from lms.lms.home.lists import get_admin_live_classes, get_created_courses
from lms.lms.learner_access import (
	HIDDEN_FROM_LEARNERS,
	get_names_for_mentions,
	get_readable_list,
	get_recipient_avatars,
	get_user_info_for_viewers,
)
from lms.lms.lessons.editing import add_lesson, create_lesson, delete_chapter
from lms.lms.page_meta import batch_meta
from lms.lms.people import EDITOR, GRADER, get_active_graders
from lms.lms.roles import LMS_ROLES, Member, Role, moderators_among
from lms.lms.users.members import delete_member, set_member_roles, update_member
from lms.lms.users.people_search import change_owner
from lms.patches.v2_0.remove_course_and_batch_shares import execute as remove_course_and_batch_shares
from lms.tests.test_helpers import BaseTestUtils

GATE = "lms.lms.access.authored.refuse_moved_child_rows"
ROW_GATE = "lms.lms.access.authored.refuse_row_saved_without_its_parent"
GATED_PARENTS = ("LMS Quiz", "LMS Programming Exercise", "LMS Assignment", "LMS Question", "LMS Program")
# Assessments are gated by placement, not by a has_permission/query-condition pair.
PAIR_EXEMPT = {
	"File",
	"LMS Quiz",
	"LMS Programming Exercise",
	"LMS Assignment",
	"LMS Question",
	# Its hook only refuses writes, so list reads need no twin.
	"Flow Session",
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

	def test_every_new_user_is_a_learner_and_only_staff_open_desk(self):
		for user, user_type in ((self.learner, "Website User"), (self.moderator, "System User")):
			with self.subTest(user=user):
				self.assertIn(Role.STUDENT, frappe.get_roles(user))
				self.assertEqual(frappe.db.get_value("User", user, "user_type"), user_type)
		frappe.set_user(self.moderator)
		for role in (Role.INSTRUCTOR, Role.EVALUATOR):
			set_member_roles(self.learner, [Role.STUDENT, role])
			self.assertEqual(frappe.db.get_value("User", self.learner, "user_type"), "System User")
		set_member_roles(self.learner, [Role.STUDENT])
		self.assertEqual(frappe.db.get_value("User", self.learner, "user_type"), "Website User")


class TestLearnerAccess(BaseTestUtils):
	"""What a learner, a Website User, reaches of Frappe itself."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.learner = cls._user("Desk Learner")
		cls.moderator = cls._user("Desk Moderator", Role.MODERATOR)
		cls.instructor = cls._create_user_with_other_email("Cass", [Role.INSTRUCTOR])
		cls.colleague = cls._create_user_with_other_email("Quill", [Role.INSTRUCTOR])

	def test_a_learner_cannot_mail_post_events_or_share(self):
		"""A-3, A-19."""
		note = frappe.get_doc({"doctype": "Note", "title": "shared"}).insert()
		frappe.share.add("Note", note.name, self.learner, read=1, notify=0)
		frappe.set_user(self.learner)
		with self.assertRaises(frappe.PermissionError):
			make(doctype="Note", name=note.name, recipients="someone@example.org", content="x", send_email=1)
		event = {"doctype": "Event", "subject": "x", "starts_on": frappe.utils.now(), "event_type": "Public"}
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(event).insert()
		for doctype in frappe.get_all(
			"DocType", {"module": ("in", frappe.get_module_list("lms"))}, pluck="name"
		):
			with self.subTest(doctype=doctype):
				self.assertFalse(frappe.has_permission(doctype, "share"))
				self.assertFalse(frappe.has_permission(doctype, "email"))

	def test_a_learner_assigns_nothing_to_others_and_lists_only_their_own_files(self):
		"""An assignment notifies its user with the assigner's own HTML; a File row names its owner."""
		file = frappe.get_doc({"doctype": "File", "file_name": "probe.txt", "content": "x"}).insert()
		frappe.set_user(self.learner)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "mine"}).insert()
		assignment = {"doctype": "ToDo", "name": todo.name, "description": "<b>Buy now</b>"}
		with self.assertRaises(frappe.PermissionError):
			assign_to.add({**assignment, "assign_to": [self.moderator]})
		self.assertTrue(assign_to.add({**assignment, "assign_to": [self.learner]}))
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({"doctype": "ToDo", "description": "x", "allocated_to": self.moderator}).insert()
		todo.reload()
		todo.allocated_to = self.moderator
		with self.assertRaises(frappe.PermissionError):
			todo.save()
		self.assertNotIn(file.name, frappe.get_list("File", pluck="name"))
		self.assertEqual(frappe.get_list("File", {"owner": "Administrator"}, pluck="name"), [])

	def test_a_learner_notifies_nobody_by_share_or_mention(self):
		"""Frappe enqueues a notification, with the learner's HTML in it, for a shared document and for a mention."""
		frappe.set_user(self.learner)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "<b>Buy now</b>"}).insert()
		mention = (
			f'<span class="mention" data-id="{self.moderator}">x</span> <a href="http://example.com">go</a>'
		)
		with patch("frappe.enqueue") as enqueue:
			with self.assertRaises(frappe.PermissionError):
				frappe.share.add("ToDo", todo.name, self.moderator, notify=1)
			with self.assertRaises(frappe.PermissionError):
				add_comment("ToDo", todo.name, mention, "x@example.com", "x")
			add_comment("ToDo", todo.name, "plain note", "x@example.com", "x")
		enqueue.assert_not_called()
		frappe.set_user(self.moderator)
		own = frappe.get_doc({"doctype": "ToDo", "description": "staff"}).insert()
		self.assertTrue(add_comment("ToDo", own.name, mention, "x@example.com", "x"))

	def test_a_learner_uploads_nothing_a_browser_runs_but_staff_may(self):
		"""A public /files/x.html runs script on the site's own domain when a staff member opens it."""

		def upload(file_name, content, is_private):
			return frappe.get_doc(
				{"doctype": "File", "file_name": file_name, "content": content, "is_private": is_private}
			).insert()

		frappe.set_user(self.learner)
		for file_name, content in (
			("x.html", b"<script>1</script>"),
			("x.SVG", b"<svg onload=alert(1)/>"),
			("x.xhtml", b"<html/>"),
			("x.txt", b"  <svg onload=alert(1)/>"),
		):
			for is_private in (0, 1):
				with self.subTest(file_name=file_name, is_private=is_private):
					with self.assertRaises(frappe.PermissionError):
						upload(file_name, content, is_private)
		# Which extensions are XML depends on the server's own table of types.
		with patch("mimetypes.guess_type", return_value=("application/atom+xml", None)):
			with self.assertRaisesRegex(frappe.PermissionError, "browser runs"):
				upload("feed.atom", b"<feed/>", 1)
		upload("notes.txt", b"plain", 0).delete()
		frappe.set_user(self.moderator)
		upload("page.html", b"<p>staff</p>", 1).delete()

	def test_a_learner_assigns_in_nobody_elses_name_and_comments_on_nothing_they_cannot_read(self):
		note = frappe.get_doc({"doctype": "Note", "title": "team note", "public": 1}).insert()
		frappe.set_user(self.learner)
		for values in (
			{"assigned_by": self.moderator},
			{"reference_type": "Note", "reference_name": note.name},
		):
			with self.subTest(values=values), self.assertRaises(frappe.PermissionError):
				frappe.get_doc({"doctype": "ToDo", "description": "x", **values}).insert()
		own = frappe.get_doc({"doctype": "ToDo", "description": "mine", "assigned_by": self.learner}).insert()
		frappe.get_doc(
			{"doctype": "ToDo", "description": "x", "reference_type": "ToDo", "reference_name": own.name}
		).insert()

	def test_a_learner_reads_no_event_tag_report_or_name_of_another_user(self):
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "Open day",
				"starts_on": frappe.utils.now(),
				"event_type": "Public",
			}
		).insert()
		frappe.get_doc({"doctype": "Tag", "name": "team-tag"}).insert()
		frappe.set_user(self.learner)
		for doctype, name in (("Event", event.name), ("Tag", "team-tag")):
			with self.subTest(doctype=doctype):
				self.assertEqual(frappe.get_list(doctype, pluck="name"), [])
				self.assertFalse(frappe.has_permission(doctype, "read", name))
		with self.assertRaises(frappe.PermissionError):
			frappe.get_list("Report")
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({"doctype": "Tag", "name": "learner-tag"}).insert()
		self.assertEqual(search.get_link_title("User", self.moderator), self.moderator)
		if frappe.get_meta("User").show_title_field_in_link:  # Frappe v16 titles no User link
			self.assertNotEqual(search.get_link_title("User", self.learner), self.learner)

	def test_site_conditions_use_engine_methods(self):
		"""get_site_conditions drives frappe's query Engine, which has no public counterpart."""
		for name in ("get_permission_query_conditions", "get_user_permission_conditions"):
			self.assertTrue(
				callable(getattr(Engine, name, None)),
				f"frappe.database.query.Engine.{name} changed: update lms.lms.access.site.get_site_conditions",
			)
		frappe.set_user(self.learner)
		self.assertTrue(get_site_conditions("User", frappe.get_all("User", run=False)))

	def test_a_learner_reads_no_other_users_email_or_name(self):
		email = frappe.db.get_value("User", self.instructor.name, "email")
		frappe.set_user(self.learner)
		self.assertEqual(get_user_info_for_viewers([self.instructor.name]), {})
		self.assertEqual(get_recipient_avatars([email]), {"user_info": {}, "contact_images": {}})
		frappe.set_user(self.colleague.name)
		self.assertIn(self.instructor.name, get_user_info_for_viewers([self.instructor.name]))

	def test_no_lms_role_holds_email_on_an_lms_doctype(self):
		doctypes = frappe.get_all("DocType", {"module": ("in", frappe.get_module_list("lms"))}, pluck="name")
		for table in ("DocPerm", "Custom DocPerm"):
			filters = {"parent": ("in", doctypes), "role": ("in", list(LMS_ROLES)), "email": 1}
			self.assertEqual(frappe.get_all(table, filters, ["parent", "role"]), [], table)

	def test_a_learner_finds_only_themselves_and_joins_no_doctype_room(self):
		"""A-4: a doctype room's list_update names whoever saved each row."""
		frappe.set_user(self.learner)
		self.assertEqual(frappe.get_list("User", pluck="name"), [self.learner])
		for refused in (lambda: frappe.get_list("User Group"), lambda: can_join_room("Event", "")):
			with self.assertRaises(frappe.PermissionError):
				refused()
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
				with self.assertRaises(frappe.PermissionError):
					frappe.get_list("Email Template")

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
		author, reader = self._user("Query Author", Role.INSTRUCTOR), self._user("Reader", Role.EVALUATOR)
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

	def make_as(self, user, values):
		frappe.set_user(user)
		try:
			return frappe.get_doc(values).insert().name
		finally:
			frappe.set_user("Administrator")

	def test_an_evaluator_makes_and_edits_their_own_assessments_only(self):
		fields = {
			"LMS Quiz": {"passing_percentage": 70},
			"LMS Assignment": {"question": "Explain", "type": "Text"},
			"LMS Programming Exercise": {
				"language": "Python",
				"problem_statement": "Add",
				"test_cases": [{"input": "2", "expected_output": "3"}],
			},
		}
		for doctype, extra in fields.items():
			with self.subTest(doctype=doctype):
				mine, theirs = (
					self.make_as(
						user,
						{"doctype": doctype, "title": f"{user} {frappe.generate_hash(length=6)}", **extra},
					)
					for user in (self.evaluator, self.author)
				)
				frappe.set_user(self.evaluator)
				frappe.get_doc(doctype, mine).save()
				self.assertFalse(frappe.has_permission(doctype, "write", doc=theirs))
				with self.assertRaises(frappe.PermissionError):
					frappe.get_doc(doctype, theirs).save()
				frappe.set_user("Administrator")

	def test_an_evaluator_uses_the_quiz_editor_and_deletes_only_their_own(self):
		from lms.lms.quizzes.questions import get_question_bank, get_question_meta

		tag = frappe.generate_hash(length=8)
		question = {
			"doctype": "LMS Question",
			"type": "Choices",
			"option_1": "A",
			"is_correct_1": 1,
			"option_2": "B",
		}
		mine = self.make_as(self.evaluator, {**question, "question": f"Mine {tag}?"})
		theirs = self.make_as(self.author, {**question, "question": f"Theirs {tag}?"})
		quiz = self.make_as(
			self.evaluator, {"doctype": "LMS Quiz", "title": "Mine", "passing_percentage": 70}
		)
		frappe.set_user(self.evaluator)
		self.assertEqual(set(get_question_meta([mine, theirs])), {mine})
		self.assertEqual({row["name"] for row in get_question_bank(search=tag)}, {mine})
		frappe.delete_doc("LMS Question", mine)
		frappe.delete_doc("LMS Quiz", quiz)
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("LMS Question", theirs)
		frappe.set_user("Administrator")

	def test_an_evaluator_cannot_place_an_assessment_in_a_course_lesson(self):
		course = self._course_with_lessons(self.author)
		doc = frappe.get_doc("LMS Course", course.name)
		doc.append("people", {"member": self.evaluator, "role": GRADER})
		doc.save()
		frappe.set_user(self.evaluator)
		quiz = frappe.get_doc(
			{
				"doctype": "LMS Quiz",
				"title": f"Quiz {frappe.generate_hash(length=6)}",
				"passing_percentage": 70,
			}
		).insert()
		lesson = frappe.get_doc("Course Lesson", course.lesson)
		lesson.append("assessments", {"assessment_type": "LMS Quiz", "assessment_name": quiz.name})
		with self.assertRaises(frappe.PermissionError):
			lesson.save()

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
		with self.assertRaises(frappe.PermissionError):
			frappe.client.save(dict(moved_alone))
		# Frappe 17 saves a foreign named row as a new one instead of raising; older Frappe is refused.
		try:
			frappe.client.save(dict(own_quiz))
		except frappe.PermissionError:
			pass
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

	def test_an_instructor_cannot_move_a_row_out_of_another_course(self):
		instructor = self._user("Mover", Role.INSTRUCTOR)
		own = self._course_with_lessons(instructor).name
		foreign = frappe.get_doc(
			"LMS Course", self._course_with_lessons(self._user("Victim", Role.INSTRUCTOR)).name
		)
		foreign.append("related_courses", {"course": own})
		foreign.save()
		row = foreign.related_courses[0]
		frappe.set_user(instructor)
		moved = {**row.as_dict(convert_dates_to_str=True), "parent": own}
		with self.assertRaisesRegex(frappe.PermissionError, "Change this through"):
			savedocs(frappe.as_json(moved), "Save")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Related Courses", row.name, "parent"), foreign.name)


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


class TestStaffScope(BaseTestUtils):
	"""What staff reach ends with their site role, their place in People, and their own course."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.author, cls.other = (
			cls._user("Scope Author", Role.INSTRUCTOR),
			cls._user("Other", Role.INSTRUCTOR),
		)
		cls.learner = cls._user("Scope Learner", Role.STUDENT)
		cls.course = cls._course_with_lessons(cls.author, owner=cls.author, published=0)
		cls.other_course = cls._course_with_lessons(cls.other)
		cls.batch = cls._create_batch(cls.course.name, cls.author, "Scope Batch", evaluator=None)
		frappe.db.set_value("LMS Batch", cls.batch.name, {"owner": cls.author, "published": 1})
		frappe.clear_document_cache("LMS Batch", cls.batch.name)
		for course in (cls.course, cls.other_course):
			cls._create_enrollment(cls.learner, course.name)

	def listed(self, doctype):
		return frappe.get_list(doctype, pluck="name", limit=0)

	def test_a_revoked_instructor_edits_and_lists_nothing_they_ran(self):
		frappe.set_user("Administrator")
		frappe.get_doc("User", self.author).remove_roles(Role.INSTRUCTOR)
		self.assertFalse(can_edit_course(self.course.name, user=self.author))
		self.assertFalse(can_edit_batch(self.batch.name, user=self.author))
		self.assertFalse(is_batch_staff(self.batch.name, user=self.author))
		self.assertEqual(courses_authored_by_each([self.author], [self.course.name]), {})
		self.assertEqual(taught_by("LMS Course", self.author).run(), ())
		frappe.set_user(self.author)
		self.assertNotIn(self.course.name, get_readable_list("LMS Course", pluck="name", limit=0))
		self.assertNotIn(self.course.lesson, get_readable_list("Course Lesson", pluck="name", limit=0))
		self.assertEqual((get_created_courses(), get_admin_live_classes()), ([], []))
		self.assertEqual((get_courses({"created": 1}), get_batches({"created": 1})), ([], []))
		self.assertIsNone(last_edited_draft(self.author))
		self.assertEqual(admin_home()["items"], [])

	def test_a_revoked_author_reads_no_submission_to_their_assignment(self):
		assignment = self._create_assignment(f"Revoked {self.course.name}").name
		self._set_authors("LMS Assignment", assignment, [self.author])
		values = {"assignment": assignment, "member": self.learner}
		for is_staff in (True, False):
			with self.subTest(is_staff=is_staff):
				self.assertEqual(
					can_review_submission("LMS Assignment Submission", values, user=self.author), is_staff
				)
				self.assertEqual(
					can_administer_assessment("LMS Assignment", assignment, user=self.author), is_staff
				)
			frappe.get_doc("User", self.author).remove_roles(Role.INSTRUCTOR)

	def test_a_batch_record_reaches_only_its_staff(self):
		frappe.set_user(self.author)
		self.assertIn(self.batch.name, self.listed("LMS Batch"))
		frappe.set_user(self.other)
		self.assertNotIn(self.batch.name, self.listed("LMS Batch"))
		self.assertFalse(frappe.has_permission("LMS Batch", "read", self.batch.name))
		self.assertEqual(batch_meta(self.batch.name, "batches")["title"], self.batch.title)

	def test_courses_and_batches_are_not_shared_past_people(self):
		for doctype, name in (
			("LMS Course", self.course.name),
			("Course Chapter", self.course.chapter),
			("Course Lesson", self.course.lesson),
			("LMS Batch", self.batch.name),
			("LMS Enrollment", frappe.db.get_value("LMS Enrollment", {"course": self.course.name})),
		):
			with self.subTest(doctype=doctype), self.assertRaisesRegex(frappe.PermissionError, "People"):
				frappe.share.add(doctype, name, self.other)
		stale = frappe.get_doc(
			doctype="DocShare",
			user=self.other,
			share_doctype="LMS Course",
			share_name=self.course.name,
			read=1,
		)
		stale.name = frappe.generate_hash(length=10)
		stale.db_insert()
		remove_course_and_batch_shares()
		self.assertFalse(frappe.db.exists("DocShare", stale.name))

	def test_only_a_moderator_follows_every_record_of_a_limited_doctype(self):
		frappe.set_user(self.author)
		with self.assertRaises(frappe.PermissionError):
			can_join_room("LMS Enrollment", "")
		frappe.set_user(self._user("Room Moderator", Role.MODERATOR))
		self.assertTrue(can_join_room("LMS Enrollment", ""))
		# LMS limits no list of someone who works in another app.
		frappe.set_user(self._user("Room Colleague", "Website Manager"))
		self.assertTrue(can_join_room("Event", ""))

	def test_a_refusal_does_not_tell_a_hidden_record_from_a_missing_one(self):
		batch = self._create_batch(self.course.name, self.author, "Hidden Batch", evaluator=None).name
		frappe.db.set_value("LMS Batch", batch, {"published": 0, "paid_batch": 1})
		program = frappe.get_doc(doctype="LMS Program", title=f"Hidden {batch}", published=0).insert().name
		assignment = self._create_assignment(f"Hidden {batch}").name
		exercise = self._create_programming_exercise(f"Hidden {batch}").name
		outsider = self._user("Outsider")
		calls = (
			(self.course.name, lambda name: change_owner("LMS Course", name, self.other)),
			(self.course.name, lambda name: enroll_students_in_course(name, ["x"])),
			(self.course.name, lambda name: search_users_to_enroll("LMS Course", name)),
			(self.course.name, lambda name: get_bulk_enrollment_preview("LMS Course", name, ["x"])),
			(self.course.name, lambda name: save_review(name, 0)),
			(self.course.name, create_certificate),
			(self.course.name, get_certification_details),
			(batch, lambda name: add_students_to_batch(name, ["x"])),
			(batch, enroll_in_batch),
			(program, enroll_in_program),
			(self.course.chapter, delete_chapter),
			(self.course.chapter, create_lesson),
			(self.course.chapter, get_scorm_playback),
			(self.course.lesson, lesson_state),
			(assignment, lambda name: save_own_submission(name, "x")),
			(exercise, get_exercise),
		)
		frappe.set_user(outsider)
		for index, (hidden, call) in enumerate(calls):
			with self.subTest(call=index):
				self.assertEqual(self.refusal(call, hidden), self.refusal(call, "missing-record"))

	def refusal(self, call, name):
		with self.assertRaises(Exception) as caught:
			call(name)
		return type(caught.exception), str(caught.exception).replace(name, "<name>")

	def test_a_shared_quiz_shows_each_course_only_its_own_attempts(self):
		quiz = self._create_quiz(self._create_quiz_questions(), "Scope Quiz").name
		self._set_authors("LMS Quiz", quiz, ["Administrator"])
		filed = self.file_quiz(quiz, self.course.name)
		for staff, attempts in ((self.author, 1), (self.other, 0), (self.learner, 1)):
			with self.subTest(staff=staff):
				frappe.set_user(staff)
				self.assertEqual(quiz_results([quiz], self.learner)["quiz", quiz]["attempts"], attempts)
				listed = get_quiz_attempts([{"name": quiz, "title": "Quiz"}], self.learner)
				self.assertEqual(len(listed), attempts)
		frappe.set_user("Administrator")
		delete_attempts([quiz], self.learner, self.other_course.name)
		self.assertTrue(frappe.db.exists("LMS Quiz Submission", filed))
		delete_attempts([quiz], self.learner, self.course.name)
		self.assertFalse(frappe.db.exists("LMS Quiz Submission", filed))

	def file_quiz(self, quiz, course):
		doc = frappe.get_doc(
			doctype="LMS Quiz Submission",
			name=frappe.generate_hash(length=10),
			quiz=quiz,
			member=self.learner,
			course=course,
			percentage=80,
			passing_percentage=50,
		)
		doc.db_insert()
		return doc.name

	def test_a_shared_quiz_is_filed_where_the_learner_enrolled_first(self):
		quiz = self._create_quiz(self._create_quiz_questions(), title="Filed First").name
		joined = [self._course_with_lessons(author).name for author in (self.author, self.other)]
		for course in sorted(joined, reverse=True):
			self._place_in_lesson(course, "LMS Quiz", quiz)
			self._create_enrollment(self.learner, course)
		self.assertEqual(get_filing_course(quiz, self.learner), max(joined))

	def test_a_course_cannot_be_renamed_to_a_batchs_name(self):
		frappe.set_user(self.author)
		for name in (self.batch.name, f" {self.batch.name}"):
			with self.subTest(name=name), self.assertRaises(frappe.DuplicateEntryError):
				frappe.rename_doc("LMS Course", self.course.name, name)
		new_name = f"renamed-{frappe.generate_hash(length=6)}"
		self.assertEqual(frappe.rename_doc("LMS Course", self.course.name, new_name), new_name)

	def test_what_a_learner_told_the_tutor_is_in_no_staff_view(self):
		enrollment = frappe.db.get_value(
			"LMS Enrollment", {"course": self.course.name, "member": self.learner}
		)
		frappe.db.set_value("LMS Enrollment", enrollment, "learner_about", "A nurse")
		for user in (self.author, self._user("Scope Moderator", Role.MODERATOR)):
			frappe.set_user(user)
			self.assertIsNone(frappe.client.get("LMS Enrollment", enrollment).get("learner_about"))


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

	def test_only_an_author_shares_a_question_or_program_and_only_with_staff(self):
		"""A share grants read past every hook: a question's answers, an unpublished program."""
		self.share([{"username": self.colleague.username, "access": "read"}])
		frappe.set_user(self.author.name)
		program = frappe.get_doc(
			{"doctype": "LMS Program", "title": f"Shared {frappe.generate_hash(length=6)}"}
		).insert()
		for doctype, name in (("LMS Question", self.question.name), ("LMS Program", program.name)):
			with self.subTest(doctype=doctype):
				frappe.set_user(self.author.name)
				self.assertFalse(frappe.has_permission(doctype, "share", doc=name, user=self.colleague.name))
				self.assertRaises(
					frappe.PermissionError,
					frappe.share.add,
					doctype,
					name,
					self.learner.name,
					read=1,
					notify=0,
				)
				frappe.share.add(doctype, name, self.evaluator.name, read=1, notify=0)
				shared = {"share_doctype": doctype, "share_name": name, "user": self.evaluator.name}
				self.assertTrue(frappe.db.exists("DocShare", shared))
		Member(self.evaluator.name).revoke(Role.EVALUATOR)
		kept = {"user": self.evaluator.name, "share_doctype": ("in", ("LMS Question", "LMS Program"))}
		self.assertFalse(frappe.db.exists("DocShare", kept))
		Member(self.evaluator.name).grant(Role.EVALUATOR)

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
