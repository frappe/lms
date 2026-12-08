# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
import frappe.share

from lms.lms.access.assessment import get_assessment_access, set_assessment_access
from lms.lms.doctype.lms_quiz.lms_quiz import get_question_bank
from lms.lms.test_helpers import BaseTestUtils

ASSESSMENTS = ("LMS Quiz", "LMS Assignment", "LMS Programming Exercise")


class TestAssessmentSharing(BaseTestUtils):
	"""C-11: an assessment and its questions reach its authors, the people it is shared
	with, and every staff user once it is "All staff". Users' IDs are not their emails."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.author = cls._create_user_with_other_email("Author", ["Course Creator"])
		cls.colleague = cls._create_user_with_other_email("Colleague", ["Course Creator"])
		cls.evaluator = cls._create_user_with_other_email("Evaluator", ["Batch Evaluator"])
		cls.learner = cls._create_user_with_other_email("Learner", ["LMS Student"])
		cls.moderator = cls._create_user_with_other_email("Moderator", ["Moderator"])

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		suffix = frappe.generate_hash(length=6)
		self.question = self._create_quiz_questions()[0]
		self.quiz = self._create_quiz([self.question], title=f"Shared Quiz {suffix}")
		self.assignment = self._create_assignment(title=f"Shared Assignment {suffix}")
		self.exercise = self._create_programming_exercise(title=f"Shared Exercise {suffix}")
		for doc in (self.quiz, self.assignment, self.exercise):
			self._set_authors(doc.doctype, doc.name, [self.author.name])
		self._set_authors("LMS Question", self.question.name, [self.author.name])

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def share(self, people, general_access="Restricted", as_user=None, doctype="LMS Quiz", name=None):
		frappe.set_user(as_user or self.author.name)
		try:
			return set_assessment_access(doctype, name or self.quiz.name, general_access, people)
		finally:
			frappe.set_user("Administrator")

	def reads(self, user, doctype="LMS Quiz", name=None):
		"""Both halves of the hook pair agree, so assert on both."""
		name = name or self.quiz.name
		allowed = frappe.has_permission(doctype, "read", doc=name, user=user)
		frappe.set_user(user)
		try:
			listed = name in frappe.get_list(doctype, pluck="name", limit_page_length=0)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(allowed, listed, f"{doctype} has_permission and get_list disagree for {user}")
		return allowed

	def test_new_assessments_are_restricted(self):
		for doc in (self.quiz, self.assignment, self.exercise):
			self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, "general_access"), "Restricted")

	def test_restricted_hides_the_assessment_and_its_questions_from_other_staff(self):
		for doc in (self.quiz, self.assignment, self.exercise):
			self.assertFalse(self.reads(self.colleague.name, doc.doctype, doc.name), doc.doctype)
		self.assertFalse(self.reads(self.colleague.name, "LMS Question", self.question.name))
		frappe.set_user(self.colleague.name)
		bank = {row["name"] for row in get_question_bank()}
		self.assertNotIn(self.question.name, bank)

	def test_a_view_share_reads_but_does_not_write(self):
		self.share([{"username": self.colleague.username, "access": "read"}])
		self.assertTrue(self.reads(self.colleague.name))
		self.assertTrue(self.reads(self.colleague.name, "LMS Question", self.question.name))
		for doctype, name in (("LMS Quiz", self.quiz.name), ("LMS Question", self.question.name)):
			self.assertFalse(frappe.has_permission(doctype, "write", doc=name, user=self.colleague.name))
		self.assertRaises(
			frappe.PermissionError,
			self.share,
			[{"username": self.evaluator.username, "access": "read"}],
			as_user=self.colleague.name,
		)

	def test_an_edit_share_writes_and_changes_sharing(self):
		self.share([{"username": self.colleague.username, "access": "write"}])
		for doctype, name in (("LMS Quiz", self.quiz.name), ("LMS Question", self.question.name)):
			self.assertTrue(frappe.has_permission(doctype, "write", doc=name, user=self.colleague.name))
		self.assertFalse(
			frappe.has_permission("LMS Quiz", "delete", doc=self.quiz.name, user=self.colleague.name)
		)

		people = [
			{"username": self.colleague.username, "access": "write"},
			{"username": self.evaluator.username, "access": "read"},
		]
		self.share(people, as_user=self.colleague.name)
		self.assertTrue(self.reads(self.evaluator.name))

	def test_an_edit_share_cannot_make_itself_an_author(self):
		"""Authors may delete; an editor who added themselves would gain it."""
		self.share([{"username": self.colleague.username, "access": "write"}])
		frappe.set_user(self.colleague.name)
		quiz = frappe.get_doc("LMS Quiz", self.quiz.name)
		quiz.append("authors", {"author": self.colleague.name})
		with self.assertRaises(frappe.PermissionError):
			quiz.save()

		quiz.reload()
		quiz.title = f"{quiz.title} edited"
		quiz.save()

	def test_all_staff_reaches_every_staff_user_and_no_learner(self):
		for doc in (self.quiz, self.assignment, self.exercise):
			self.share([], "All staff", doctype=doc.doctype, name=doc.name)
			for user in (self.colleague.name, self.evaluator.name):
				self.assertTrue(self.reads(user, doc.doctype, doc.name), f"{doc.doctype} {user}")
			self.assertFalse(
				frappe.has_permission(doc.doctype, "write", doc=doc.name, user=self.colleague.name)
			)
		self.assertTrue(self.reads(self.colleague.name, "LMS Question", self.question.name))
		frappe.set_user(self.colleague.name)
		self.assertIn(self.question.name, {row["name"] for row in get_question_bank()})
		frappe.set_user("Administrator")
		self.assertFalse(
			frappe.has_permission("LMS Quiz", "read", doc=self.quiz.name, user=self.learner.name)
		)

	def test_a_learner_or_everyone_cannot_be_shared_with(self):
		self.assertRaises(
			frappe.PermissionError, self.share, [{"username": self.learner.username, "access": "read"}]
		)
		frappe.set_user(self.author.name)
		self.assertRaises(
			frappe.PermissionError, frappe.share.add, "LMS Quiz", self.quiz.name, self.learner.name
		)
		self.assertRaises(frappe.PermissionError, frappe.share.add, "LMS Quiz", self.quiz.name, everyone=1)
		frappe.set_user("Administrator")
		self.assertFalse(
			frappe.db.exists("DocShare", {"share_doctype": "LMS Quiz", "share_name": self.quiz.name})
		)

	def test_only_authors_editors_and_moderators_change_sharing(self):
		viewer = [{"username": self.colleague.username, "access": "read"}]
		self.assertRaises(frappe.PermissionError, self.share, viewer, as_user=self.colleague.name)
		self.share(viewer, as_user=self.moderator.name)
		self.assertTrue(self.reads(self.colleague.name))
		self.share([], as_user=self.author.name)
		self.assertFalse(self.reads(self.colleague.name))

	def test_access_names_people_by_username_never_by_id(self):
		self.share([{"username": self.colleague.username, "access": "write"}], "All staff")
		frappe.set_user(self.colleague.name)
		access = get_assessment_access("LMS Quiz", self.quiz.name)
		self.assertEqual(access["general_access"], "All staff")
		self.assertTrue(access["can_share"])
		self.assertEqual(
			access["people"],
			[
				{
					"username": self.colleague.username,
					"full_name": self.colleague.full_name,
					"user_image": None,
					"access": "write",
				}
			],
		)
		self.assertNotIn(self.colleague.email, frappe.as_json(access))
		self.assertNotIn(self.colleague.name, frappe.as_json(access))

	def test_questions_follow_their_quiz(self):
		self.assertFalse(self.reads(self.colleague.name, "LMS Question", self.question.name))
		self.share([{"username": self.colleague.username, "access": "read"}])
		self.assertTrue(self.reads(self.colleague.name, "LMS Question", self.question.name))
		other = self._create_quiz_questions()[1]
		self._set_authors("LMS Question", other.name, [self.author.name])
		self.assertFalse(self.reads(self.colleague.name, "LMS Question", other.name))

	def test_losing_the_staff_role_drops_the_share(self):
		former = self._create_user_with_other_email("Former", ["Course Creator"])
		self.share([{"username": former.username, "access": "read"}])
		former.remove_roles("Course Creator")
		self.assertFalse(frappe.db.exists("DocShare", {"share_name": self.quiz.name, "user": former.name}))
		self.assertFalse(frappe.has_permission("LMS Quiz", "read", doc=self.quiz.name, user=former.name))
