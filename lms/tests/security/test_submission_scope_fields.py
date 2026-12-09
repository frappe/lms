import frappe
import frappe.client

from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import save_own_submission
from lms.lms.test_helpers import BaseTestUtils

ASSIGNMENT = "LMS Assignment Submission"


class TestSubmissionScopeFields(BaseTestUtils):
	"""The course and batch a submission is reviewed in come from the server, and a
	learner writes neither them nor the grade."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		suffix = frappe.generate_hash(length=6)
		cls.learner = cls._create_user(f"ssf-l-{suffix}@example.com", "Lea", "Learner", ["LMS Student"]).name
		cls.instructor = cls._create_user(
			f"ssf-i-{suffix}@example.com", "Ian", "Instructor", ["LMS Instructor"]
		).name
		cls.course = cls._create_course(f"SSF Course {suffix}", cls.instructor).name
		cls.other_course = cls._create_course(f"SSF Other {suffix}", "Administrator").name
		cls.other_batch = cls._create_batch(
			cls.other_course, instructor="Administrator", title=f"SSF Batch {suffix}", evaluator=None
		).name
		cls.assignment = cls._create_assignment(f"SSF Assignment {suffix}").name
		cls._place_in_lesson(cls.course, "LMS Assignment", cls.assignment)
		cls._create_enrollment(cls.learner, cls.course)
		cls._create_enrollment(cls.learner, cls.other_course)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _file(self, answer="a"):
		frappe.set_user(self.learner)
		name = save_own_submission(self.assignment, answer)
		frappe.set_user("Administrator")
		return name

	def test_a_learner_cannot_pick_the_course_batch_or_grade_on_create(self):
		"""Their REST insert is refused, and save_own_submission takes none of them."""
		frappe.set_user(self.learner)
		values = {
			"course": self.other_course,
			"batch": self.other_batch,
			"status": "Pass",
			"comments": "mine",
		}
		with self.assertRaises(frappe.PermissionError):
			frappe.client.insert(
				{"doctype": ASSIGNMENT, "assignment": self.assignment, "answer": "a", **values}
			)
		name = self._file()
		stored = frappe.db.get_value(
			ASSIGNMENT, name, ["course", "batch", "status", "comments"], as_dict=True
		)
		self.assertEqual(
			stored, {"course": self.course, "batch": None, "status": "Not Graded", "comments": None}
		)

	def test_a_learner_cannot_move_the_course_or_batch_later(self):
		name = self._file()
		frappe.set_user(self.learner)
		for field, value in (("course", self.other_course), ("batch", self.other_batch)):
			with self.subTest(field=field), self.assertRaises(frappe.PermissionError):
				frappe.client.set_value(ASSIGNMENT, name, field, value)

	def test_a_learner_cannot_grade_their_own_row(self):
		name = self._file()
		frappe.set_user(self.learner)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.set_value(ASSIGNMENT, name, {"status": "Pass", "comments": "mine", "answer": "b"})
		self._file("b")
		stored = frappe.db.get_value(ASSIGNMENT, name, ["status", "comments", "answer"], as_dict=True)
		self.assertEqual(stored, {"status": "Not Graded", "comments": None, "answer": "b"})

	def test_the_course_instructor_manages_it_but_grades_only_as_an_evaluator(self):
		name = self._file()
		frappe.set_user(self.instructor)
		with self.assertRaisesRegex(frappe.PermissionError, "Only evaluators"):
			frappe.client.set_value(ASSIGNMENT, name, "status", "Pass")
		self.assertEqual(frappe.db.get_value(ASSIGNMENT, name, "status"), "Not Graded")

	def test_a_learner_cannot_score_a_quiz_submission(self):
		quiz = self._create_quiz(self._create_quiz_questions(), title=f"SSF Quiz {self.course}").name
		frappe.set_user(self.learner)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.insert(
				{
					"doctype": "LMS Quiz Submission",
					"quiz": quiz,
					"member": self.learner,
					"course": self.course,
					"score": 15,
					"percentage": 100,
				}
			)
