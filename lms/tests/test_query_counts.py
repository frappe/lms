import json
import os
import time
from collections.abc import Callable
from typing import Any

import frappe

from lms.lms.batches.announcements import get_announcements
from lms.lms.batches.assessments import get_assessments
from lms.lms.batches.details import get_batch_courses
from lms.lms.certificates.directory import get_certified_participants
from lms.lms.course_details import build_course_details
from lms.lms.dashboard.batch import get_batch_students
from lms.lms.dashboard.course import get_course_students
from lms.lms.doctype.course_chapter.course_chapter import get_course_outline
from lms.lms.doctype.lms_course.lms_course import get_course_details, get_related_courses
from lms.lms.doctype.lms_course_review.lms_course_review import get_reviews
from lms.lms.doctype.lms_live_class.lms_live_class import get_batch_live_classes
from lms.lms.doctype.lms_payment.lms_payment import get_order_summary
from lms.lms.doctype.lms_quiz.lms_quiz import get_quiz_with_questions, submit_quiz
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import start_quiz_attempt
from lms.lms.home.admin import admin_home
from lms.lms.home.learner import discover_home, my_learning_home
from lms.lms.home.lists import get_my_live_classes
from lms.lms.lessons.page import get_lesson
from lms.lms.roles import Role
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.users.members import get_members

# Ceilings on the SQL each endpoint runs with warm caches, so a regression shows up here.
QUERY_LIMITS = {
	"get_course_details": 8,
	"get_course_outline": 4,
	"get_related_courses": 10,
	"get_batch_courses": 9,
	"get_reviews": 3,
	"get_lesson": 11,
	"get_quiz_with_questions": 9,
	"start_and_submit_quiz": 67,
	"admin_home": 23,
	"get_certified_participants": 1,
	"get_order_summary": 7,
	"get_certificate_order_summary": 5,
	"my_learning_home": 9,
	"discover_home": 13,
	"get_my_live_classes": 2,
	"get_announcements": 2,
	"get_assessments": 2,
	"get_batch_live_classes": 1,
	"get_batch_students": 9,
	"get_course_students": 5,
	"get_courses": 3,
	"get_batches": 4,
	"get_batch_details": 13,
	"get_members": 1,
}


class TestQueryCounts(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR, Role.EVALUATOR)
		cls.student = cls._user("Student")
		cls.courses = [cls._course_with_lessons(cls.instructor, lessons=3) for _ in range(5)]
		cls.course = cls.courses[0].name
		course = frappe.get_doc("LMS Course", cls.course)
		for related in cls.courses[1:4]:
			course.append("related_courses", {"course": related.name})
		course.save()
		for course in cls.courses[:3]:
			cls._create_enrollment(cls.student, course.name)
		cls.questions = cls._create_quiz_questions()
		cls.quiz = cls._create_quiz(cls.questions, f"Quiz {frappe.generate_hash(length=6)}").name
		cls._place_in_lesson(cls.course, "LMS Quiz", cls.quiz)
		cls.batch = cls._create_batch(
			cls.course, instructor=cls.instructor, title="Query Count Batch", evaluator=cls.instructor
		)
		for extra in cls.courses[1:4]:
			cls.batch.append("courses", {"course": extra.name})
		cls.batch.save()
		for course in cls.courses[:3]:
			cls._create_certificate(course.name, cls.student)

	def count_queries(self, label: str, call: Callable[[], Any]) -> int:
		"""Queries `call` runs once caches are warm, asserted under QUERY_LIMITS[label]."""
		call()
		# A new request starts with these empty; only Redis and the document cache stay warm.
		frappe.db.value_cache.clear()
		frappe.local.request_cache.clear()
		started = time.perf_counter()
		queries: list[str] = []
		original = frappe.db.__class__.sql

		def counting_sql(db, *args, **kwargs):
			result = original(db, *args, **kwargs)
			queries.append(str(db.last_query))
			return result

		frappe.db.__class__.sql = counting_sql
		try:
			call()
		finally:
			frappe.db.__class__.sql = original
		if os.environ.get("LMS_PRINT_QUERY_COUNTS"):
			print(f"QUERYCOUNT {label} {len(queries)} {(time.perf_counter() - started) * 1000:.1f}ms")
		if os.environ.get("LMS_PRINT_QUERIES") == label:
			print("\n".join(f"Q| {query[:300]}" for query in queries))
		self.assertLessEqual(len(queries), QUERY_LIMITS[label], "\n\n".join(queries))
		return len(queries)

	def test_course_page(self):
		frappe.set_user(self.student)
		self.assertTrue(self.count_queries("get_course_details", lambda: get_course_details(self.course)))
		self.count_queries("get_course_outline", lambda: get_course_outline(self.course, progress=True))
		self.count_queries("get_related_courses", lambda: get_related_courses(self.course))
		frappe.db.set_value("LMS Course", self.courses[3].name, "published", 0)
		related = [card["name"] for card in get_related_courses(self.course)]
		self.assertEqual(related, [course.name for course in self.courses[1:3]])
		self.count_queries("get_reviews", lambda: get_reviews(self.course))
		self.count_queries("get_lesson", lambda: get_lesson(self.course, 1, 1))

	def test_outline_reads_drafted_quizzes_once(self):
		def place_quiz(lesson: str, quiz: str) -> None:
			content = json.dumps({"blocks": [{"type": "quiz", "data": {"quiz": quiz}}]})
			frappe.db.set_value("Course Lesson", lesson, "content", content)

		lessons = self.courses[0].lessons
		drafted = self._create_quiz(self.questions, f"Quiz {frappe.generate_hash(length=6)}")
		drafted.db_set("drafted_for_course", self.course)
		place_quiz(lessons[0], self.quiz)
		frappe.set_user(self.student)
		single = self.count_queries("get_course_outline", lambda: get_course_outline(self.course))
		place_quiz(lessons[1], drafted.name)
		place_quiz(lessons[2], self.quiz)
		self.assertEqual(
			self.count_queries("get_course_outline", lambda: get_course_outline(self.course)), single
		)
		icons = [lesson.icon for lesson in get_course_outline(self.course)[0].lessons]
		self.assertEqual(icons, ["icon-quiz", "icon-check", "icon-quiz"])

	def test_batch_courses(self):
		self._create_batch_enrollment(self.student, self.batch.name)
		frappe.set_user(self.student)
		self.assertEqual(len(get_batch_courses(self.batch.name)), 4)
		self.count_queries("get_batch_courses", lambda: get_batch_courses(self.batch.name))

	def test_quiz(self):
		frappe.set_user(self.student)
		self.count_queries("get_quiz_with_questions", lambda: get_quiz_with_questions(self.quiz))
		answers = json.dumps([{"question_name": self.questions[0].name, "answer": ["Option 1"]}])

		def take_quiz() -> None:
			start_quiz_attempt(self.quiz)
			submit_quiz(self.quiz, answers)
			frappe.db.delete("LMS Quiz Submission", {"quiz": self.quiz, "member": self.student})

		self.count_queries("start_and_submit_quiz", take_quiz)

	def test_quiz_shows_an_edited_question(self):
		frappe.set_user(self.instructor)
		get_quiz_with_questions(self.quiz)
		frappe.set_user("Administrator")
		question = frappe.get_doc("LMS Question", self.questions[0].name)
		question.question = "Edited prompt"
		question.save()
		frappe.set_user(self.instructor)
		rows = get_quiz_with_questions(self.quiz)["quiz"]["questions"]
		self.assertIn("Edited prompt", [row["question_detail"] for row in rows])

	def test_admin_home(self):
		frappe.set_user(self.instructor)
		self.assertEqual(len([item for item in admin_home()["items"] if item["type"] == "Course"]), 5)
		self.count_queries("admin_home", admin_home)
		item = next(item for item in admin_home()["items"] if item["name"] == self.course)
		self.assertEqual(item["meta"], "1 enrolled")
		self.assertEqual(item["card"], build_course_details(self.course) | {"membership": None})
		draft = self.courses[4].name
		frappe.db.set_value("LMS Course", draft, "published", 0)
		item = next(item for item in admin_home()["items"] if item["name"] == draft)
		self.assertTrue(item["meta"].startswith("1 chapters"))
		frappe.db.set_value("LMS Course", draft, "published", 1)

	def test_certified_participants(self):
		frappe.set_user(self.student)
		self.assertTrue(get_certified_participants())
		self.count_queries("get_certified_participants", get_certified_participants)

	def test_order_summary(self):
		frappe.db.set_value(
			"LMS Course", self.courses[4].name, {"paid_course": 1, "course_price": 500, "currency": "INR"}
		)
		frappe.set_user(self.student)
		self.count_queries(
			"get_order_summary", lambda: get_order_summary("course", self.courses[4].name, country="India")
		)
		frappe.db.set_value(
			"LMS Course", self.course, {"paid_certificate": 1, "course_price": 500, "currency": "INR"}
		)
		self.count_queries(
			"get_certificate_order_summary",
			lambda: get_order_summary("certificate", self.course, country="India"),
		)

	def test_learner_home(self):
		self._create_batch_enrollment(self.student, self.batch.name)
		frappe.set_user(self.student)
		self.assertTrue(my_learning_home())
		self.count_queries("my_learning_home", my_learning_home)
		self.count_queries("discover_home", discover_home)
		self.count_queries("get_my_live_classes", get_my_live_classes)

	def test_batch_page(self):
		self._create_batch_enrollment(self.student, self.batch.name)
		frappe.set_user(self.student)
		self.count_queries("get_announcements", lambda: get_announcements(self.batch.name))
		self.count_queries("get_assessments", lambda: get_assessments(self.batch.name))
		self.count_queries(
			"get_batch_live_classes", lambda: get_batch_live_classes({"batch_name": self.batch.name})
		)

	def test_people_lists(self):
		self._create_batch_enrollment(self.student, self.batch.name)
		moderator = self._user("Moderator", Role.MODERATOR)
		frappe.set_user(self.instructor)
		self.count_queries("get_batch_students", lambda: get_batch_students(self.batch.name))
		self.count_queries("get_course_students", lambda: get_course_students(self.course))
		frappe.set_user(moderator)
		self.assertTrue(get_members())
		self.count_queries("get_members", get_members)

	def test_catalogs(self):
		from lms.lms.batches.details import get_batch_details
		from lms.lms.catalog.batches import get_batches
		from lms.lms.catalog.courses import get_courses

		self._create_batch_enrollment(self.student, self.batch.name)
		frappe.db.set_value("LMS Batch", self.batch.name, "published", 1)
		frappe.set_user(self.student)
		self.assertGreaterEqual(len(get_courses()), 5)
		self.count_queries("get_courses", get_courses)
		self.assertTrue(get_batches())
		self.count_queries("get_batches", get_batches)
		self.count_queries("get_batch_details", lambda: get_batch_details(self.batch.name))
