# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import json

import frappe

from lms.lms.doctype.course_lesson.course_lesson import save_scorm_progress
from lms.lms.doctype.lms_enrollment import lms_enrollment
from lms.lms.scorm.tracking import is_complete
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.scorm_helpers import ScormPackageMixin


class TestScormCompletionRule(BaseTestUtils):
	def test_the_rule(self):
		cases = [
			({"cmi.core.lesson_status": "passed"}, 0, True),
			({"cmi.core.lesson_status": "completed"}, 0, True),
			({"cmi.completion_status": "completed"}, 0, True),
			({"cmi.success_status": "passed"}, 0, True),
			({"cmi.core.lesson_status": "incomplete"}, 0, False),
			({"cmi.core.lesson_status": "failed"}, 0, False),
			({"cmi.completion_status": "completed", "cmi.success_status": "failed"}, 0, False),
			({"cmi.core.lesson_status": "passed", "cmi.core.score.raw": "70"}, 80, False),
			({"cmi.core.lesson_status": "passed", "cmi.core.score.raw": "85"}, 80, True),
			({"cmi.completion_status": "completed", "cmi.score.scaled": "0.9"}, 80, True),
			({"cmi.completion_status": "completed"}, 80, False),
			({}, 0, False),
		]
		for state, mastery, expected in cases:
			with self.subTest(state=state, mastery=mastery):
				self.assertEqual(is_complete(state, mastery), expected)


class TestScormProgress(ScormPackageMixin, BaseTestUtils):
	"""The learner's browser reports CMI values; the server decides completion from them."""

	def setUp(self):
		super().setUp()
		hash = frappe.generate_hash(length=6)
		self.learner = self._create_user(f"st-l-{hash}@example.com", "Lee", "Learner", []).name
		instructor = self._create_user(f"st-i-{hash}@example.com", "Ina", "Instr", ["LMS Instructor"]).name
		self.course = self._create_course(title=f"SCORM Tracking {hash}", instructor=instructor).name
		self.package = self._make_package(self.course, mastery_score=80)
		self.chapter, self.lesson = self._scorm_chapter(self.course, f"Tracked {hash}", self.package.name)
		self._create_enrollment(self.learner, self.course)
		original_capture = lms_enrollment.capture
		lms_enrollment.capture = lambda *a, **k: None
		self.addCleanup(setattr, lms_enrollment, "capture", original_capture)
		frappe.set_user(self.learner)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _progress(self):
		return frappe.db.get_value(
			"LMS Course Progress",
			{"member": self.learner, "lesson": self.lesson},
			["status", "scorm_content", "scorm_state"],
			as_dict=True,
		)

	def test_a_bare_is_complete_never_completes(self):
		save_scorm_progress(self.lesson, is_complete=True)
		self.assertEqual(self._progress().status, "Partially Complete")

	def test_a_player_tab_from_before_the_update_saves_its_place_quietly(self):
		"""What the old SCORMChapter.vue posted: no error, no message to show, its place kept."""
		frappe.local.message_log = []
		save_scorm_progress(self.lesson, is_complete=False, scorm_content="slide-9")
		save_scorm_progress(self.lesson, is_complete=True, scorm_content="")
		self.assertEqual(frappe.local.message_log, [])
		progress = self._progress()
		self.assertEqual(progress.status, "Partially Complete")
		self.assertEqual(progress.scorm_content, "slide-9")

	def test_a_score_below_mastery_does_not_complete_and_one_above_does(self):
		save_scorm_progress(
			self.lesson, values={"cmi.core.lesson_status": "passed", "cmi.core.score.raw": "60"}
		)
		self.assertEqual(self._progress().status, "Partially Complete")
		save_scorm_progress(self.lesson, values={"cmi.core.score.raw": "90"})
		self.assertEqual(self._progress().status, "Complete")

	def test_state_accumulates_and_suspend_data_resumes(self):
		save_scorm_progress(
			self.lesson,
			values={
				"cmi.suspend_data": "slide-7",
				"cmi.core.lesson_location": "7",
				"cmi.core.student_id": "x",
			},
		)
		progress = self._progress()
		self.assertEqual(progress.scorm_content, "slide-7")
		state = json.loads(progress.scorm_state)
		self.assertEqual(state, {"cmi.core.lesson_location": "7"}, "an untracked key was stored")

	def test_a_failed_attempt_does_not_complete(self):
		save_scorm_progress(
			self.lesson, values={"cmi.core.lesson_status": "failed", "cmi.core.score.raw": "95"}
		)
		self.assertEqual(self._progress().status, "Partially Complete")

	def test_a_locked_lesson_is_refused(self):
		frappe.set_user("Administrator")
		intro = self._create_chapter("Intro", self.course)
		self._create_chapter_reference(self.course, intro.name, idx=0)
		frappe.db.set_value(
			"Chapter Reference", {"parent": self.course, "chapter": self.chapter.name}, "idx", 2
		)
		intro_lesson = self._create_lesson("Intro lesson", intro.name, self.course)
		self._create_lesson_reference(intro.name, intro_lesson.name)
		frappe.db.set_value("LMS Course", self.course, "enforce_lesson_completion", 1)
		frappe.set_user(self.learner)
		with self.assertRaises(frappe.PermissionError):
			save_scorm_progress(
				self.lesson, values={"cmi.core.lesson_status": "passed", "cmi.core.score.raw": "99"}
			)
