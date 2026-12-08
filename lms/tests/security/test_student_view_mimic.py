import json

import frappe

from lms.lms.doctype.course_chapter.course_chapter import get_course_outline
from lms.lms.doctype.course_lesson.course_lesson import get_lesson
from lms.lms.doctype.lms_batch.lms_batch import get_batch_courses, get_batch_details
from lms.lms.doctype.lms_course.lms_course import get_course_details
from lms.lms.doctype.lms_quiz.lms_quiz import get_quiz_with_questions
from lms.lms.test_helpers import BaseTestUtils

NOTES = json.dumps({"blocks": [{"type": "paragraph", "data": {"text": "a"}}] * 2})


class TestStudentViewMimicsAStudent(BaseTestUtils):
	"""In student view an author gets exactly what a plain LMS Student in the same
	enrollment state gets; the flag never gives anyone more."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		suffix = frappe.generate_hash(length=6)
		user = cls._create_user
		cls.moderator = user(f"svm-mod-{suffix}@example.com", "Mod", suffix, ["Moderator"]).name
		cls.instructor = user(f"svm-ins-{suffix}@example.com", "Ins", suffix, ["Course Creator"]).name
		cls.student = user(f"svm-stu-{suffix}@example.com", "Stu", suffix, ["LMS Student"]).name
		cls.visitor = user(f"svm-vis-{suffix}@example.com", "Vis", suffix, ["LMS Student"]).name
		cls._require_no_moderators(cls.instructor, cls.student, cls.visitor)

		cls.course, cls.lessons = cls.gated_course(f"SVM course {suffix}")

		# Every previewer and the student are enrolled with the first lesson done.
		for member in (cls.moderator, cls.instructor, cls.student):
			cls._create_enrollment(member, cls.course)
			cls._create_lesson_progress(member, cls.course, cls.lessons[0])

		cls.quiz = cls._create_quiz(cls._create_quiz_questions(), f"SVM quiz {suffix}").name
		frappe.db.set_value("LMS Quiz", cls.quiz, "show_answers", 0)
		quiz_course = cls._create_course(f"SVM quiz course {suffix}", cls.instructor).name
		cls._place_in_lesson(quiz_course, "LMS Quiz", cls.quiz)

	@classmethod
	def gated_course(cls, title):
		course = cls._create_course(title, cls.instructor).name
		frappe.db.set_value("LMS Course", course, "enforce_lesson_completion", 1)
		chapter = cls._create_chapter(f"{title} chapter", course).name
		cls._create_chapter_reference(course, chapter)
		lessons = []
		for idx in range(1, 4):
			lesson = cls._create_lesson(f"{title} lesson {idx}", chapter, course).name
			frappe.get_doc(
				{
					"doctype": "Lesson Reference",
					"lesson": lesson,
					"parent": chapter,
					"parenttype": "Course Chapter",
					"parentfield": "lessons",
					"idx": idx,
				}
			).insert()
			lessons.append(lesson)
		frappe.db.set_value("Course Lesson", lessons[0], "include_in_preview", 1)
		for lesson in lessons:
			frappe.db.set_value("Course Lesson", lesson, "instructor_content", NOTES)
		return course, lessons

	def call_as(self, user, fn, *args, **kwargs):
		frappe.set_user(user)
		try:
			return normalise(fn(*args, **kwargs))
		finally:
			frappe.set_user("Administrator")

	def test_a_student_passing_the_flag_gets_nothing_extra(self):
		for user in (self.student, self.visitor):
			for mode in ("enrolled", "not-enrolled", "1"):
				for fn, args in (
					(get_lesson, (self.course, 1, 2)),
					(get_lesson, (self.course, 1, 3)),
					(get_course_outline, (self.course, True)),
					(get_course_details, (self.course,)),
				):
					with self.subTest(user=user, mode=mode, endpoint=fn.__name__, args=args):
						self.assertEqual(
							self.call_as(user, fn, *args, student_view=mode), self.call_as(user, fn, *args)
						)

	def test_an_unknown_mode_is_ignored(self):
		real = self.call_as(self.moderator, get_lesson, self.course, 1, 3)
		self.assertEqual(self.call_as(self.moderator, get_lesson, self.course, 1, 3, student_view="x"), real)
		self.assertNotIn("locked", real)

	def test_the_flag_does_not_leak_past_the_request(self):
		self.call_as(self.moderator, get_lesson, self.course, 1, 2, student_view="enrolled")
		self.assertFalse(frappe.flags.student_view)
		self.assertNotIn("locked", self.call_as(self.moderator, get_lesson, self.course, 1, 3))

	def test_quiz_answers_are_withheld_in_student_view(self):
		def explanations(user, **kwargs):
			questions = self.call_as(user, get_quiz_with_questions, self.quiz, **kwargs)["questions_by_name"]
			return [key for row in questions.values() for key in row if key.startswith("explanation")]

		self.assertTrue(explanations(self.moderator))
		self.assertEqual(explanations(self.moderator, student_view="enrolled"), [])


def normalise(response):
	"""The response with the caller's own identity taken out, so two callers compare:
	their enrollment's name, and their own email, which instructor rows keep."""
	response = json.loads(frappe.as_json(response))
	for item in response if isinstance(response, list) else [response]:
		if not isinstance(item, dict):
			continue
		for key in ("name", "member"):
			(item.get("membership") or {}).pop(key, None)
		for instructor in item.get("instructors") or []:
			if instructor.get("name") == frappe.session.user:
				instructor.pop("name")
	return response
