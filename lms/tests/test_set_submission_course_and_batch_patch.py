import frappe

from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0.set_submission_course_and_batch import execute

ASSIGNMENT = "LMS Assignment Submission"


class TestSetSubmissionCourseAndBatchPatch(BaseTestUtils):
	"""Existing submissions get the course and batch their reviewers are found
	through; a stored value that does not resolve is kept."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		suffix = frappe.generate_hash(length=6)
		cls.member = cls._create_user(f"scb-m-{suffix}@example.com", "Mia", "Member", ["LMS Student"]).name
		cls.stranger = cls._create_user(f"scb-s-{suffix}@example.com", "Sid", "Stray", ["LMS Student"]).name
		cls.course = cls._create_course(f"SCB Course {suffix}", "Administrator").name
		cls.second_course = cls._create_course(f"SCB Second {suffix}", "Administrator").name
		cls.unplaced_course = cls._create_course(f"SCB Unplaced {suffix}", "Administrator").name
		cls.assignment = cls._create_assignment(f"SCB Assignment {suffix}").name
		cls.exercise = cls._create_programming_exercise(f"SCB Exercise {suffix}").name
		for course in (cls.course, cls.second_course):
			cls._place_in_lesson(course, "LMS Assignment", cls.assignment)
		cls._place_in_lesson(cls.course, "LMS Programming Exercise", cls.exercise)
		cls.batch = cls._create_batch(
			cls.course, instructor="Administrator", title=f"SCB Batch {suffix}", evaluator=None
		)
		cls.batch.append(
			"assessment", {"assessment_type": "LMS Assignment", "assessment_name": cls.assignment}
		)
		cls.batch.save()
		for course in (cls.course, cls.second_course, cls.unplaced_course):
			cls._create_enrollment(cls.member, course)
		cls._create_batch_enrollment(cls.member, cls.batch.name)

	def _submission(self, doctype, member, **values):
		doc = frappe.get_doc({"doctype": doctype, "member": member, **values}).insert()
		# What a row filed before the fields were stamped holds.
		frappe.db.set_value(doctype, doc.name, {"course": None, "batch": None}, update_modified=False)
		return doc.name

	def _scope(self, doctype, name):
		return frappe.db.get_value(doctype, name, ["course", "batch"])

	def test_an_old_row_gets_the_course_and_batch_its_member_reaches_it_through(self):
		name = self._submission(ASSIGNMENT, self.member, assignment=self.assignment, answer="a")
		execute()
		self.assertEqual(self._scope(ASSIGNMENT, name), (self.course, self.batch.name))

	def test_a_stored_course_that_still_resolves_is_kept(self):
		name = self._submission(ASSIGNMENT, self.member, assignment=self.assignment, answer="a")
		frappe.db.set_value(ASSIGNMENT, name, "course", self.second_course)
		execute()
		self.assertEqual(self._scope(ASSIGNMENT, name), (self.second_course, self.batch.name))

	def test_a_stamp_the_placements_do_not_back_is_replaced(self):
		name = self._submission(ASSIGNMENT, self.member, assignment=self.assignment, answer="a")
		frappe.db.set_value(ASSIGNMENT, name, "course", self.unplaced_course)
		execute()
		self.assertEqual(self._scope(ASSIGNMENT, name)[0], self.course)

	def test_a_row_that_resolves_to_nothing_keeps_what_it_stores(self):
		exercise = "LMS Programming Exercise Submission"
		name = self._submission(exercise, self.stranger, exercise=self.exercise, code="print(1)")
		frappe.db.set_value(exercise, name, {"course": self.course, "batch": self.batch.name})
		execute()
		self.assertEqual(self._scope(exercise, name), (self.course, self.batch.name))

	def test_a_programming_exercise_row_gets_its_course(self):
		exercise = "LMS Programming Exercise Submission"
		name = self._submission(exercise, self.member, exercise=self.exercise, code="print(1)")
		execute()
		self.assertEqual(self._scope(exercise, name), (self.course, None))
