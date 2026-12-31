# Copyright (c) 2027, Frappe and Contributors
# See license.txt

"""A learner gets a quiz's question text from get_quiz_with_questions, which keeps the schedule,
and not from the document."""

import frappe
import frappe.client
from frappe.utils import add_days, now_datetime

from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_quiz_with_questions


class TestQuizQuestionTextScope(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.author = cls._create_user(f"qqt-a-{hash}@example.com", "Ann", "Author", ["Course Creator"]).name
		cls.evaluator = cls._create_user(f"qqt-e-{hash}@example.com", "Eve", "Val", ["Batch Evaluator"]).name
		cls.student = cls._create_user(f"qqt-s-{hash}@example.com", "Sam", "Stud", ["LMS Student"]).name
		course = cls._create_course(title=f"Question Text {hash}", instructor=cls.author).name
		cls._create_enrollment(cls.student, course)
		cls.quiz = cls._create_quiz(cls._create_quiz_questions(), title=f"Question Text Quiz {hash}").name
		cls._place_in_lesson(course, "LMS Quiz", cls.quiz)
		cls._set_authors("LMS Quiz", cls.quiz, [cls.author, cls.evaluator])

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _texts(self, user):
		frappe.set_user(user)
		rows = frappe.client.get("LMS Quiz", self.quiz)["questions"]
		self.assertEqual(len(rows), 3)
		return [row.get("question_detail") for row in rows if row.get("question_detail")]

	def test_a_learner_reads_no_question_text_from_the_document(self):
		self.assertEqual(self._texts(self.student), [])
		rows = frappe.client.get_list(
			"LMS Quiz Question",
			fields=["name", "question_detail"],
			filters={"parent": self.quiz},
			parent="LMS Quiz",
		)
		self.assertEqual([row for row in rows if row.get("question_detail")], [])

	def test_a_learner_gets_the_text_from_the_quiz_page_once_it_opens(self):
		frappe.set_user(self.student)
		texts = [row["question_detail"] for row in get_quiz_with_questions(self.quiz)["quiz"]["questions"]]
		self.assertEqual(len([text for text in texts if text]), 3)

		opens = {"enable_scheduling": 1, "schedule_start": add_days(now_datetime(), 1)}
		frappe.db.set_value("LMS Quiz", self.quiz, opens)
		self.addCleanup(
			frappe.db.set_value, "LMS Quiz", self.quiz, {"enable_scheduling": 0, "schedule_start": None}
		)
		self.assertEqual(get_quiz_with_questions(self.quiz)["quiz"]["questions"], [])

	def test_staff_read_the_text_and_keep_it_when_they_save(self):
		for user in (self.author, self.evaluator):
			with self.subTest(user=user):
				self.assertEqual(len(self._texts(user)), 3)
				payload = frappe.client.get("LMS Quiz", self.quiz)
				payload["questions"].reverse()
				frappe.client.save(payload)
				self.assertEqual(len(self._texts(user)), 3)
