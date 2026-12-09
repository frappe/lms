import frappe

from lms.lms.people import EDITOR, add_missing_rows
from lms.lms.roles import Member, Role
from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0.grant_instructor_to_batch_evaluators import (
	CREATED_DOCTYPES,
	execute,
	get_batch_workers,
)


class TestGrantInstructorPatch(BaseTestUtils):
	"""Evaluators who ran batch work keep it as instructors; graders only stay evaluators."""

	def test_only_evaluators_with_batch_work_become_instructors(self):
		self._create_user("frappe@example.com", "Frappe", "Admin", ["Moderator", Role.INSTRUCTOR])
		course = self._create_course(title=f"Grant Course {frappe.generate_hash(length=6)}")
		batch = self._create_batch(
			course.name, title=f"Grant Batch {frappe.generate_hash(length=6)}", evaluator=None
		)
		editor, quiz_owner, grader, self_enrolled = (
			self._create_user_with_other_email(name, [Role.EVALUATOR]).name
			for name in ("Batch Editor", "Quiz Owner", "Only Grader", "Self Enrolled")
		)
		self._create_batch_enrollment(self_enrolled, batch.name).db_set("owner", self_enrolled)
		add_missing_rows("LMS Batch", batch.name, [(editor, EDITOR)])
		quiz = self._create_quiz([], title=f"Grant Quiz {frappe.generate_hash(length=6)}")
		quiz.db_set("owner", quiz_owner)

		users = [editor, quiz_owner, grader, self_enrolled]
		with self.assertQueryCount(1 + len(CREATED_DOCTYPES)):
			self.assertEqual(get_batch_workers(users), {editor, quiz_owner})
		execute()
		execute()

		self.assertTrue(Member(editor).is_instructor)
		self.assertTrue(Member(quiz_owner).is_instructor)
		self.assertFalse(Member(grader).is_instructor)
		self.assertFalse(Member(self_enrolled).is_instructor)
		self.assertTrue(Member(editor).is_evaluator)
