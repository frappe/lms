import glob
import os
import re
import unittest
import zipfile

import frappe
from frappe.utils import flt

from lms.lms.api import (
	export_course_as_zip,
	get_certified_participants,
	get_course_assessment_progress,
	import_course_from_zip,
	track_video_watch_duration,
	update_meta_info,
)
from lms.lms.course_import_export import sanitize_string
from lms.lms.test_helpers import BaseTestUtils


class TestLMSAPI(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._setup_course_flow()

	def test_certified_participants_with_category(self):
		filters = {"category": "Utility Course"}
		certified_participants = get_certified_participants(filters=filters)
		self.assertEqual(len(certified_participants), 1)
		self.assertEqual(certified_participants[0].full_name, self.student1.full_name)
		self.assertNotIn("member", certified_participants[0])

		filters = {"category": "Nonexistent Category"}
		certified_participants_no_match = get_certified_participants(filters=filters)
		self.assertEqual(len(certified_participants_no_match), 0)

	def test_certified_participants_with_open_to_work(self):
		filters = {"open_to_work": 1}
		certified_participants_open_to_work = get_certified_participants(filters=filters)
		self.assertEqual(len(certified_participants_open_to_work), 0)

		frappe.db.set_value("User", self.student1.email, "open_to", "Work")
		certified_participants_open_to_work = get_certified_participants(filters=filters)
		self.assertEqual(len(certified_participants_open_to_work), 1)
		frappe.db.set_value("User", self.student1.email, "open_to", "")

	def test_certified_participants_with_open_to_hiring(self):
		filters = {"hiring": 1}
		certified_participants_hiring = get_certified_participants(filters=filters)
		self.assertEqual(len(certified_participants_hiring), 0)

		frappe.db.set_value("User", self.student1.email, "open_to", "Hiring")
		certified_participants_hiring = get_certified_participants(filters=filters)
		self.assertEqual(len(certified_participants_hiring), 1)
		frappe.db.set_value("User", self.student1.email, "open_to", "")

	def test_course_assessment_progress(self):
		progress = get_course_assessment_progress(self.course.name, self.student1.name)
		progress = frappe._dict(progress)

		self.assertEqual(len(progress.quizzes), 1)
		for quiz in progress.quizzes:
			self.assertEqual(quiz.quiz, self.quiz.name)
			self.assertEqual(quiz.quiz_title, self.quiz.title)
			self.assertEqual(quiz.score, 10)
			self.assertEqual(quiz.percentage, 66)

		self.assertEqual(len(progress.assignments), 1)
		for assignment in progress.assignments:
			self.assertEqual(assignment.assignment, self.assignment.name)
			self.assertEqual(assignment.assignment_title, self.assignment.title)
			self.assertEqual(assignment.status, "Pass")

		self.assertEqual(len(progress.exercises), 1)
		for exercise in progress.exercises:
			self.assertEqual(exercise.exercise, self.programming_exercise.name)
			self.assertEqual(exercise.exercise_title, self.programming_exercise.title)
			self.assertEqual(exercise.status, "Passed")

	def test_quiz_submission(self):
		submission = frappe.get_all(
			"LMS Quiz Submission", filters={"quiz": self.quiz.name, "member": self.student1.name}
		)
		self.assertEqual(len(submission), 1)
		submission = submission[0]
		submission = frappe.get_doc("LMS Quiz Submission", submission.name)

		self.assertEqual(submission.score, 10)
		self.assertEqual(submission.score_out_of, 15)
		self.assertEqual(submission.percentage, 66)
		self.assertEqual(submission.passing_percentage, 70)
		self.assertEqual(len(submission.result), 3)
		for index, result in enumerate(submission.result):
			self.assertEqual(result.question_name, self.quiz.questions[index].question)
			self.assertEqual(
				result.answer,
				self.questions[index].option_1 if index % 2 == 0 else self.questions[index].option_2,
			)
			self.assertEqual(result.is_correct, 1 if index % 2 == 0 else 0)
			self.assertEqual(result.marks, 5 if index % 2 == 0 else 0)

	def test_export_course_as_zip(self):
		latest_file = self.get_latest_zip_file()
		self.assertTrue(latest_file)
		self.assertTrue(latest_file.endswith(".zip"))
		expected_name_pattern = re.escape(self.course.name) + r"_\d{8}_\d{6}_[a-f0-9]{8}\.zip"
		self.assertRegex(latest_file, expected_name_pattern)
		with zipfile.ZipFile(latest_file, "r") as zip_ref:
			expected_files = [
				"course.json",
				"instructors.json",
			]
			for expected_file in expected_files:
				self.assertIn(expected_file, zip_ref.namelist())
			chapter_files = [
				f for f in zip_ref.namelist() if f.startswith("chapters/") and f.endswith(".json")
			]
			self.assertEqual(len(chapter_files), 3)
			lesson_files = [f for f in zip_ref.namelist() if f.startswith("lessons/") and f.endswith(".json")]
			self.assertEqual(len(lesson_files), 12)
			assessment_files = [
				f
				for f in zip_ref.namelist()
				if f.startswith("assessments/") and f.endswith(".json") and len(f.split("/")) == 2
			]
			self.assertEqual(len(assessment_files), 3)

	def get_latest_zip_file(self):
		export_course_as_zip(self.course.name)
		site_path = frappe.get_site_path("private", "files")
		zip_files = glob.glob(os.path.join(site_path, f"{self.course.name}_*.zip"))
		latest_file = max(zip_files, key=os.path.getctime) if zip_files else None
		if latest_file:
			# The app deletes it from a job enqueued after commit, which a test never reaches.
			self.addCleanup(os.remove, latest_file)
		return latest_file

	def test_import_course_from_zip(self):
		imported_course = self.get_imported_course()
		self.assertEqual(imported_course.title, self.course.title)
		self.assertEqual(imported_course.category, self.course.category)
		# self.assertEqual(imported_course.lessons, self.course.lessons)
		self.assertEqual(len(imported_course.instructors), len(self.course.instructors))
		self.assertEqual(imported_course.instructors[0].instructor, self.course.instructors[0].instructor)
		imported_first_chapter = frappe.get_doc("Course Chapter", self.course.chapters[0].chapter)
		original_first_chapter = frappe.get_doc("Course Chapter", self.course.chapters[0].chapter)
		self.assertEqual(imported_first_chapter.title, original_first_chapter.title)
		imported_first_lesson = frappe.get_doc("Course Lesson", imported_first_chapter.lessons[0].lesson)
		original_first_lesson = frappe.get_doc("Course Lesson", original_first_chapter.lessons[0].lesson)
		self.assertEqual(imported_first_lesson.title, original_first_lesson.title)
		self.assertEqual(imported_first_lesson.content, original_first_lesson.content)

	def get_imported_course(self):
		latest_file = self.get_latest_zip_file()
		self.assertTrue(latest_file)
		zip_file_path = f"/{'/'.join(latest_file.split('/')[2:])}"
		# The import form uploads the ZIP first and sends that File's url.
		upload = frappe.get_doc(
			{
				"doctype": "File",
				"file_url": zip_file_path,
				"file_name": os.path.basename(zip_file_path),
				"is_private": 1,
			}
		).insert()
		imported_course_name = import_course_from_zip(upload.file_url)
		imported_course = frappe.get_doc("LMS Course", imported_course_name)
		return imported_course


class TestSanitizeString(unittest.TestCase):
	def test_filename_behavior(self):
		result = sanitize_string(
			"my file@name!.txt", allow_spaces=False, replacement_char="_", escape_html_content=False
		)
		self.assertEqual(result, "my_file_name_.txt")

	def test_name_field_behavior(self):
		result = sanitize_string(
			"John#Doe$", allow_spaces=True, max_length=50, replacement_char=None, escape_html_content=True
		)
		self.assertEqual(result, "JohnDoe")


class TestTrackVideoWatchDuration(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._create_user(
			"frappe@example.com", "Frappe", "Admin", ["Course Creator", "Moderator"]
		)
		cls.student = cls._create_user("student1@example.com", "Ashley", "Smith", ["LMS Student"])
		cls.course = cls._create_course()
		cls.chapter = cls._create_chapter("Chapter 1", cls.course.name)
		cls.lesson = cls._create_lesson("Lesson 1", cls.chapter.name, cls.course.name)
		cls.lesson.db_set("body", '{{ Video("/files/a.mp4") }} {{ Video("/files/b.mp4") }}')
		# track_video_watch_duration now requires lesson access; the student must be enrolled.
		cls._create_enrollment(cls.student.email, cls.course.name)

	def setUp(self):
		super().setUp()
		frappe.set_user(self.student.email)

	def _watch_rows(self, source=None):
		filters = {"lesson": self.lesson.name, "member": self.student.email}
		if source:
			filters["source"] = source
		return frappe.get_all("LMS Video Watch Duration", filters=filters, fields=["name", "watch_time"])

	def test_updates_only_when_greater(self):
		track_video_watch_duration(self.lesson.name, [{"source": "/files/a.mp4", "watch_time": 12}])
		rows = self._watch_rows("/files/a.mp4")
		self.assertEqual(len(rows), 1)
		self.assertEqual(flt(rows[0].watch_time), 12)

		# A lower watch_time must not create a second row or move the value down.
		track_video_watch_duration(self.lesson.name, [{"source": "/files/a.mp4", "watch_time": 5}])
		self.assertEqual(len(self._watch_rows("/files/a.mp4")), 1)
		self.assertEqual(flt(self._watch_rows("/files/a.mp4")[0].watch_time), 12)

		track_video_watch_duration(self.lesson.name, [{"source": "/files/a.mp4", "watch_time": 20}])
		self.assertEqual(flt(self._watch_rows("/files/a.mp4")[0].watch_time), 20)

	def test_tracks_multiple_videos(self):
		track_video_watch_duration(
			self.lesson.name,
			[
				{"source": "/files/a.mp4", "watch_time": 3},
				{"source": "/files/b.mp4", "watch_time": 7},
			],
		)
		self.assertEqual(len(self._watch_rows()), 2)


from lms.lms.api import get_assessment_from_lesson  # noqa: E402


class TestGetAssessmentFromLesson(unittest.TestCase):
	"""get_assessment_from_lesson scans every lesson's content for assessment blocks.
	Before the EditorJS-JSON guard, one lesson with non-JSON content (e.g. a raw URL
	pasted into the Desk form) 500'd the whole course's assessment list. DB calls are
	monkeypatched so this stays a fixture-free unit test.
	"""

	def setUp(self):
		self._orig_get_all = frappe.get_all

	def tearDown(self):
		frappe.get_all = self._orig_get_all

	def _patch_lessons(self, lessons):
		frappe.get_all = lambda *a, **k: [frappe._dict(lesson) for lesson in lessons]

	def test_non_json_lesson_does_not_raise(self):
		self._patch_lessons(
			[
				{"name": "L1", "title": "Intro", "content": "https://youtu.be/x"},
				{"name": "L2", "title": "Empty", "content": None},
			]
		)
		self.assertEqual(get_assessment_from_lesson("c1", "quiz"), [])

	def test_quiz_blocks_collected_across_lessons(self):
		self._patch_lessons(
			[
				{"name": "L1", "title": "Bad", "content": "not json"},
				{
					"name": "L2",
					"title": "Good",
					"content": frappe.as_json({"blocks": [{"type": "quiz", "data": {"quiz": "Q1"}}]}),
				},
			]
		)
		self.assertEqual(get_assessment_from_lesson("c1", "quiz"), ["Q1"])

	def test_program_uses_exercise_data_field(self):
		self._patch_lessons(
			[
				{
					"name": "L1",
					"title": "Prog",
					"content": frappe.as_json({"blocks": [{"type": "program", "data": {"exercise": "EX1"}}]}),
				}
			]
		)
		self.assertEqual(get_assessment_from_lesson("c1", "program"), ["EX1"])


class TestUpdateMetaInfo(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.evaluator = cls._create_user(
			"meta-evaluator@example.com", "Meta", "Evaluator", ["Batch Evaluator", "Course Creator"]
		)
		cls.outsider = cls._create_user(
			"meta-outsider@example.com", "Meta", "Outsider", ["Batch Evaluator", "Course Creator"]
		)
		# _create_batch defaults the batch course's evaluator to frappe@example.com,
		# a Course Evaluator only a site with leftover fixtures has. Name one this
		# class creates, so the link validates on a fresh site too.
		cls._create_evaluator(cls.evaluator.email)
		cls.course = cls._create_course(title="Meta Course", instructor=cls.evaluator.email)
		cls.batch = cls._create_batch(
			cls.course.name,
			instructor=cls.evaluator.email,
			title="Meta Batch",
			evaluator=cls.evaluator.email,
		)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _description(self, parent):
		return frappe.db.get_value("Website Meta Tag", {"parent": parent, "key": "description"}, "value")

	def test_instructor_can_create_batch_meta_tags(self):
		frappe.set_user(self.evaluator.email)
		update_meta_info("batches", self.batch.name, [{"key": "description", "value": "A batch"}])
		self.assertEqual(self._description(f"batches/{self.batch.name}"), "A batch")

	def test_instructor_can_create_course_meta_tags(self):
		frappe.set_user(self.evaluator.email)
		update_meta_info("courses", self.course.name, [{"key": "description", "value": "A course"}])
		self.assertEqual(self._description(f"courses/{self.course.name}"), "A course")

	def test_rejects_batch_the_user_does_not_teach(self):
		frappe.set_user(self.outsider.email)
		with self.assertRaises(frappe.ValidationError):
			update_meta_info("batches", self.batch.name, [{"key": "description", "value": "x"}])
		self.assertIsNone(self._description(f"batches/{self.batch.name}"))

	def test_rejects_course_the_user_does_not_teach(self):
		frappe.set_user(self.outsider.email)
		with self.assertRaises(frappe.ValidationError):
			update_meta_info("courses", self.course.name, [{"key": "description", "value": "x"}])

	def test_rejects_unknown_meta_type(self):
		frappe.set_user(self.evaluator.email)
		with self.assertRaises(frappe.ValidationError):
			update_meta_info("about", "us", [{"key": "description", "value": "x"}])

	def test_rejects_non_string_route(self):
		frappe.set_user(self.evaluator.email)
		with self.assertRaisesRegex(frappe.ValidationError, "must be strings"):
			update_meta_info.__wrapped__(
				"batches", {"name": self.batch.name}, [{"key": "description", "value": "x"}]
			)
