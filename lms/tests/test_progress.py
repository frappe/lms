import json
from unittest.mock import patch

import frappe

from lms.lms.doctype.course_chapter.course_chapter import get_course_outline
from lms.lms.doctype.lms_assignment.lms_assignment import get_assignment
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import save_own_submission
from lms.lms.doctype.lms_lesson_note.lms_lesson_note import delete_note, get_notes, save_note
from lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission import (
	get_exercise,
	submit_exercise,
)
from lms.lms.doctype.lms_quiz.lms_quiz import get_quiz_with_questions
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import start_quiz_attempt
from lms.lms.doctype.lms_video_watch_duration.lms_video_watch_duration import (
	is_in_lesson,
	track_video_watch_duration,
)
from lms.lms.lessons.completion import save_progress
from lms.lms.lessons.page import get_lesson
from lms.lms.lessons.progress import get_course_progress
from lms.lms.report.course_progress_summary.course_progress_summary import get_data
from lms.lms.roles import Role
from lms.lms.student_view import reset_own_progress
from lms.tests.test_helpers import BaseTestUtils, submit_quiz_attempt

RUNNER = (
	"lms.lms.doctype.lms_programming_exercise_submission.lms_programming_exercise_submission.run_test_cases"
)
COMPLETION_SETTINGS = (
	"enforce_quiz_completion",
	"enforce_quiz_passing",
	"enforce_open_ended_quiz_passing",
	"enforce_assignment_completion",
	"enforce_assignment_passing",
	"enforce_video_completion",
	"track_video_watch_time",
)


class ProgressTestCase(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR)
		cls.student = cls._user("Student")
		cls.outsider = cls._user("Outsider")
		cls.course = cls._course_with_lessons(cls.instructor, lessons=3)
		cls._create_enrollment(cls.student, cls.course.name)

	def setUp(self):
		super().setUp()
		self.settings(**dict.fromkeys(COMPLETION_SETTINGS, 0))

	def settings(self, **values):
		for field, value in values.items():
			frappe.db.set_single_value("LMS Settings", field, value)
		frappe.clear_document_cache("LMS Settings", "LMS Settings")

	def status(self, lesson, member=None):
		filters = {"member": member or self.student, "lesson": lesson}
		return frappe.db.get_value("LMS Course Progress", filters, "status")

	def age(self, seconds):
		"""Move the student's enrollment and watch rows back, as if that long had passed."""
		for doctype, field in (("LMS Enrollment", "creation"), ("LMS Video Watch Duration", "modified")):
			frappe.db.sql(
				f"update `tab{doctype}` set {field} = {field} - interval %s second where member = %s",
				(seconds, self.student),
			)

	def lesson_with(self, *blocks):
		lesson = frappe.get_doc("Course Lesson", self.course.lessons[-1])
		lesson.content = json.dumps({"blocks": list(blocks)})
		lesson.save()
		return lesson.name


class TestSaveProgress(ProgressTestCase):
	def test_only_an_enrolled_learner_completes_a_lesson(self):
		frappe.set_user(self.outsider)
		self.assertEqual(save_progress(self.course.lesson), 0)
		self.assertIsNone(self.status(self.course.lesson, self.outsider))
		frappe.set_user(self.student)
		self.assertAlmostEqual(save_progress(self.course.lesson), 33.3, delta=0.1)
		self.assertEqual(self.status(self.course.lesson), "Complete")

	def test_an_instructor_cannot_complete_a_lesson_of_another_course_by_naming_their_own(self):
		other = self._user("Other Instructor", Role.INSTRUCTOR)
		own_course = self._course_with_lessons(other).name
		frappe.set_user(other)
		progress = {"doctype": "LMS Course Progress", "member": self.student, "status": "Complete"}
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({**progress, "lesson": self.course.lesson, "course": own_course}).insert()
		frappe.set_user("Administrator")
		self.assertIsNone(self.status(self.course.lesson))

	def test_a_session_user_in_another_case_completes_their_lesson(self):
		"""#3424: a session user typed as Jane.Doe@... for the stored jane.doe@... got a 403."""
		frappe.set_user(self.student.capitalize())
		self.assertAlmostEqual(save_progress(self.course.lesson), 33.3, delta=0.1)
		self.assertEqual(self.status(self.course.lesson), "Complete")

	def test_the_course_comes_from_the_lesson_not_the_caller(self):
		other = self._course_with_lessons(self.instructor)
		self._create_enrollment(self.student, other.name)
		frappe.set_user(self.student)
		with self.assertRaises(frappe.ValidationError):
			save_progress(self.course.lesson, other.name)
		self.assertIsNone(self.status(self.course.lesson))

	def test_progress_counts_only_the_lessons_the_course_has_now(self):
		"""#3006: orphan and duplicate rows pushed progress past 100%."""
		removed = self._create_lesson("Removed", self.course.chapter, self.course.name).name
		for lesson in (*self.course.lessons, removed):
			self._create_lesson_progress(self.student, self.course.name, lesson)
		self.assertEqual(get_course_progress(self.course.name, self.student), 100)
		frappe.db.delete("LMS Course Progress", {"lesson": self.course.lessons[0], "member": self.student})
		self.assertAlmostEqual(get_course_progress(self.course.name, self.student), 66.7, delta=0.1)

	def test_a_completion_is_published_to_the_learner_alone(self):
		frappe.set_user(self.student)
		with patch("frappe.publish_realtime") as publish:
			save_progress(self.course.lesson)
		events = [c for c in publish.call_args_list if c.kwargs.get("event") == "update_lesson_progress"]
		self.assertEqual(len(events), 1)
		self.assertEqual((events[0].kwargs.get("user"), events[0].kwargs.get("room")), (self.student, None))

	def test_an_author_in_student_view_resets_only_their_own_progress(self):
		self._create_enrollment(self.instructor, self.course.name)
		for member in (self.student, self.instructor):
			self._create_lesson_progress(member, self.course.name, self.course.lesson)
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			reset_own_progress("LMS Course", self.course.name)
		frappe.set_user(self.instructor)
		reset_own_progress("LMS Course", self.course.name)
		self.assertIsNone(self.status(self.course.lesson, self.instructor))
		self.assertEqual(self.status(self.course.lesson), "Complete")


class TestCompletionRules(ProgressTestCase):
	"""A lesson completes once the assessments and video it holds are done, as the settings ask."""

	def test_a_quiz_lesson_completes_once_the_quiz_is_passed(self):
		self.settings(enforce_quiz_completion=1, enforce_quiz_passing=1)
		questions = self._create_quiz_questions()
		quiz = self._create_quiz(questions, title=f"Gate {frappe.generate_hash(length=6)}").name
		lesson = self.lesson_with({"type": "quiz", "data": {"quiz": quiz}})
		frappe.set_user(self.student)
		save_progress(lesson)
		self.assertIsNone(self.status(lesson))

		wrong = [{"question_name": q.name, "answer": [q.option_2]} for q in questions]
		submit_quiz_attempt(quiz, json.dumps(wrong))
		save_progress(lesson)
		self.assertIsNone(self.status(lesson))

		right = [{"question_name": q.name, "answer": [q.option_1]} for q in questions]
		submit_quiz_attempt(quiz, json.dumps(right))
		self.assertEqual(self.status(lesson), "Complete")

	def test_a_quiz_without_questions_does_not_hold_its_lesson(self):
		self.settings(enforce_quiz_completion=1, enforce_quiz_passing=1)
		quiz = frappe.get_doc(
			{"doctype": "LMS Quiz", "title": "Empty Quiz", "passing_percentage": 70}
		).insert()
		lesson = self.lesson_with({"type": "quiz", "data": {"quiz": quiz.name}})
		frappe.set_user(self.student)
		save_progress(lesson)
		self.assertEqual(self.status(lesson), "Complete")

	def test_grading_completes_an_assignment_lesson_and_moves_the_resume_point(self):
		self.settings(enforce_assignment_completion=1, enforce_assignment_passing=1)
		assignment = self._create_assignment(f"Gate {frappe.generate_hash(length=6)}").name
		lesson = frappe.get_doc("Course Lesson", self.course.lessons[1])
		lesson.content = json.dumps({"blocks": [{"type": "assignment", "data": {"assignment": assignment}}]})
		lesson.save()
		enrollment = frappe.db.get_value(
			"LMS Enrollment", {"course": self.course.name, "member": self.student}
		)
		frappe.db.set_value("LMS Enrollment", enrollment, "current_lesson", lesson.name)
		submission = frappe.get_doc(
			{
				"doctype": "LMS Assignment Submission",
				"assignment": assignment,
				"member": self.student,
				"answer": "x",
			}
		).insert()
		for status, complete in (("Fail", False), ("Pass", True)):
			submission.status = status
			submission.save()
			self.assertEqual(self.status(lesson.name) == "Complete", complete, status)
		self.assertEqual(
			frappe.db.get_value("LMS Enrollment", enrollment, "current_lesson"), self.course.lessons[2]
		)

	def test_grading_an_open_ended_answer_to_a_pass_completes_its_lesson(self):
		self.settings(enforce_quiz_completion=1, enforce_quiz_passing=1, enforce_open_ended_quiz_passing=1)
		question = frappe.get_doc(
			{"doctype": "LMS Question", "question": "Why?", "type": "Open Ended"}
		).insert()
		quiz = frappe.get_doc({"doctype": "LMS Quiz", "title": "Open Gate", "passing_percentage": 50})
		quiz.append("questions", {"question": question.name, "marks": 5})
		quiz.insert()
		lesson = self.lesson_with({"type": "quiz", "data": {"quiz": quiz.name}})
		submission = frappe.get_doc(
			{
				"doctype": "LMS Quiz Submission",
				"quiz": quiz.name,
				"member": self.student,
				"score_out_of": 5,
				"passing_percentage": 50,
				"result": [
					{
						"question_name": question.name,
						"question_type": "Open Ended",
						"answer": "Because.",
						"marks": 0,
						"marks_out_of": 5,
					}
				],
			}
		).insert()
		self.assertIsNone(self.status(lesson))
		submission.result[0].marks = 5
		submission.save()
		self.assertEqual(self.status(lesson), "Complete")

	def test_an_exercise_lesson_completes_once_the_exercise_passes(self):
		self.settings(enforce_programming_exercise_completion=1, enforce_programming_exercise_passing=1)
		exercise = self._create_programming_exercise(f"Gate {frappe.generate_hash(length=6)}").name
		lesson = self.lesson_with({"type": "program", "data": {"exercise": exercise}})
		frappe.set_user(self.student)
		for outputs, status in ((None, None), (["3", "0"], None), (["3", "12"], "Complete")):
			if outputs:
				with patch(RUNNER, return_value=outputs):
					submit_exercise(exercise, "print(1)")
			save_progress(lesson)
			self.assertEqual(self.status(lesson), status, outputs)

	def test_an_enforced_video_holds_completion_until_watched_to_the_end(self):
		"""B-2: the server completed the lesson without the video being played."""
		self.settings(enforce_video_completion=1, track_video_watch_time=1)
		lesson = self.lesson_with(
			{"type": "upload", "data": {"file_url": "/files/intro.mp4", "file_type": "mp4"}}
		)
		frappe.set_user(self.student)
		for watched, status in ((0, None), (40, None), (100, "Complete")):
			self.age(3600)
			if watched:
				track_video_watch_duration(
					lesson, [{"source": "/files/intro.mp4", "watch_time": watched, "duration": 100}]
				)
			save_progress(lesson)
			self.assertEqual(self.status(lesson), status, watched)


class TestVideoWatch(ProgressTestCase):
	VIDEO = "/files/intro.mp4"

	def setUp(self):
		super().setUp()
		self.settings(track_video_watch_time=1)
		self.lesson = self.lesson_with(
			{"type": "upload", "data": {"file_url": self.VIDEO, "file_type": "mp4"}}
		)

	def watched(self, member, source=VIDEO):
		filters = {"lesson": self.lesson, "member": member, "source": source}
		return frappe.db.get_value("LMS Video Watch Duration", filters, "watch_time")

	def test_only_an_enrolled_learner_records_watch_time_and_it_only_grows(self):
		self.age(3600)
		frappe.set_user(self.outsider)
		with self.assertRaises(frappe.PermissionError):
			track_video_watch_duration(self.lesson, [{"source": self.VIDEO, "watch_time": 5}])
		frappe.set_user(self.student)
		for seconds in (30, 10):
			track_video_watch_duration(
				self.lesson, [{"source": self.VIDEO, "watch_time": seconds, "duration": 60}]
			)
		self.assertEqual(float(self.watched(self.student)), 30)
		with self.assertRaises(frappe.ValidationError):
			track_video_watch_duration(self.lesson, [{"source": self.VIDEO, "watch_time": "99999999x"}])

	def test_watch_time_is_bounded_by_the_video_and_the_clock(self):
		"""Enforced completion reads it, and the browser sends it."""
		self.age(100)
		frappe.set_user(self.student)
		track_video_watch_duration(self.lesson, [{"source": self.VIDEO, "watch_time": 5000}])
		first = float(self.watched(self.student))
		self.assertLess(first, 100 * 4 + 30)
		track_video_watch_duration(self.lesson, [{"source": self.VIDEO, "watch_time": 5000}])
		self.assertLess(float(self.watched(self.student)), first + 30)
		self.age(3600)
		track_video_watch_duration(self.lesson, [{"source": self.VIDEO, "watch_time": 5000, "duration": 60}])
		self.assertEqual(float(self.watched(self.student)), 60)

	def test_only_the_lessons_own_videos_are_recorded(self):
		self.age(3600)
		frappe.set_user(self.student)
		absolute = frappe.utils.get_url(self.VIDEO)
		track_video_watch_duration(
			self.lesson,
			[{"source": absolute, "watch_time": 5}, {"source": "/files/other.mp4", "watch_time": 5}],
		)
		self.assertEqual(float(self.watched(self.student, absolute)), 5)
		self.assertIsNone(self.watched(self.student, "/files/other.mp4"))
		with self.assertRaises(frappe.FrappeTypeError):
			track_video_watch_duration(self.lesson, ["not a dict"])
		with self.assertRaises(frappe.ValidationError):
			track_video_watch_duration(self.lesson, [{"source": self.VIDEO, "watch_time": 1}] * 21)

	def test_a_youtube_player_matches_the_lessons_video_id(self):
		self.assertTrue(is_in_lesson("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"))
		self.assertTrue(
			is_in_lesson("https://www.youtube.com/embed/dQw4w9WgXcQ", '{"youtube": "dQw4w9WgXcQ"}')
		)
		self.assertFalse(is_in_lesson("https://www.youtube.com/watch?v=other", "dQw4w9WgXcQ"))

	def test_only_an_exact_source_matches(self):
		text = '{"youtube": "dQw4w9WgXcQ"} /files/lecture.mp4'
		for source in (
			"https://evil.example/watch?v=dQw4w9WgXcQ",
			"https://www.youtube.com/watch?v=dQw4w9WgXcQ&n=1",
			"https://evil.example/files/lecture.mp4",
			frappe.utils.get_url("/files/lecture.mp4?n=1"),
			frappe.utils.get_url("/files/"),
			frappe.utils.get_url("/files/lecture.mp"),
		):
			self.assertFalse(is_in_lesson(source, text), source)
		self.assertTrue(is_in_lesson(frappe.utils.get_url("/files/lecture.mp4"), text))
		self.assertTrue(is_in_lesson("https://youtu.be/dQw4w9WgXcQ", text))

	def test_nothing_is_recorded_while_tracking_is_off(self):
		self.settings(track_video_watch_time=0)
		frappe.set_user(self.student)
		track_video_watch_duration(self.lesson, [{"source": self.VIDEO, "watch_time": 5}])
		self.assertIsNone(self.watched(self.student))


class TestSequentialLessons(ProgressTestCase):
	"""A course with enforce_lesson_completion opens one lesson at a time, on the server."""

	def setUp(self):
		super().setUp()
		frappe.db.set_value("LMS Course", self.course.name, "enforce_lesson_completion", 1)

	def test_a_learner_opens_only_the_next_lesson(self):
		frappe.set_user(self.student)
		locked = get_lesson(self.course.name, 1, 2)
		self.assertEqual((locked.get("locked"), locked.get("redirect_to")), (1, "1-1"))
		self.assertNotIn("content", locked)
		for lesson in self.course.lessons[1:]:
			with self.assertRaises(frappe.PermissionError):
				save_progress(lesson)
		self.assertIsNone(self.status(self.course.lessons[2]))

		save_progress(self.course.lesson)
		self.assertEqual(get_lesson(self.course.name, 1, 2).get("name"), self.course.lessons[1])

	def test_the_courses_author_is_never_locked(self):
		frappe.set_user(self.instructor)
		self.assertEqual(get_lesson(self.course.name, 1, 3).get("name"), self.course.lessons[2])

	def test_the_outline_marks_the_locked_lessons_and_carries_no_lesson_content(self):
		secret = f"secret-{frappe.generate_hash(length=8)}"
		self.lesson_with({"type": "markdown", "data": {"text": secret}})
		frappe.set_user(self.student)
		outline = get_course_outline(self.course.name, progress=True)
		self.assertEqual([lesson.locked for lesson in outline[0].lessons], [0, 1, 1])
		self.assertNotIn(secret, frappe.as_json(outline))

	def test_an_assessment_on_a_locked_lesson_opens_once_the_lesson_does(self):
		quiz = self._create_quiz(
			self._create_quiz_questions(), f"Gated {frappe.generate_hash(length=6)}"
		).name
		assignment = self._create_assignment(f"Gated {frappe.generate_hash(length=6)}").name
		exercise = self._create_programming_exercise(f"Gated {frappe.generate_hash(length=6)}").name
		self.lesson_with(
			{"type": "quiz", "data": {"quiz": quiz}},
			{"type": "assignment", "data": {"assignment": assignment}},
			{"type": "program", "data": {"exercise": exercise}},
		)
		calls = {
			"read quiz": lambda: get_quiz_with_questions(quiz),
			"start quiz": lambda: start_quiz_attempt(quiz),
			"read assignment": lambda: get_assignment(assignment),
			"submit assignment": lambda: save_own_submission(assignment, "Early."),
			"read exercise": lambda: get_exercise(exercise),
		}
		frappe.set_user(self.student)
		for name, call in calls.items():
			with self.subTest(call=name), self.assertRaises(frappe.PermissionError):
				call()
		for lesson in self.course.lessons[:2]:
			save_progress(lesson)
		for name, call in calls.items():
			with self.subTest(call=name):
				self.assertTrue(call())


class TestLessonNotes(ProgressTestCase):
	def test_notes_are_the_learners_own(self):
		frappe.set_user(self.student)
		note = save_note(self.course.lesson, note="Mine")["name"]
		frappe.set_user(self.outsider)
		self.assertEqual(get_notes(self.course.lesson), [])
		with self.assertRaises(frappe.PermissionError):
			save_note(self.course.lesson, name=note, note="Taken")
		with self.assertRaises(frappe.PermissionError):
			delete_note(note)
		self.assertEqual(frappe.db.get_value("LMS Lesson Note", note, "note"), "Mine")


class TestCourseProgressSummaryReport(BaseTestUtils):
	def test_report_runs_without_filters_and_filters_by_course(self):
		learner = self._create_user("summary-learner@example.com", "Summary", "Learner", [Role.STUDENT])
		instructor = self._create_user("summary-teacher@example.com", "Summary", "Teacher", [Role.INSTRUCTOR])
		course = self._create_course(
			title=f"Summary {frappe.generate_hash(length=6)}", instructor=instructor.name
		)
		self._create_enrollment(learner.name, course.name)

		rows = {(row.course, row.member): row for row in get_data(None)}
		self.assertEqual(rows[(course.name, learner.name)].course_name, course.title)
		self.assertEqual({row.course for row in get_data({"course": course.name})}, {course.name})
