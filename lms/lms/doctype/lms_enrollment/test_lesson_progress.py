import frappe

from lms.lms.doctype.course_lesson.course_lesson import save_progress, save_scorm_progress
from lms.lms.doctype.lms_enrollment import lms_enrollment
from lms.lms.doctype.lms_enrollment.lms_enrollment import enroll_in_course
from lms.lms.doctype.lms_video_watch_duration.lms_video_watch_duration import track_video_watch_duration
from lms.lms.test_helpers import BaseTestUtils


class TestLessonProgressGuards(BaseTestUtils):
	"""The learner's progress verbs, as a learner whose email is not their ID."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		suffix = frappe.generate_hash(length=6)
		cls.student = cls._create_user_with_other_email("Progress", ["LMS Student"]).name
		instructor = cls._create_user_with_other_email("Instructor", ["LMS Instructor"]).name
		cls.course = cls._create_course(title=f"Progress Guards {suffix}", instructor=instructor).name
		chapter = cls._create_chapter(f"Progress Chapter {suffix}", cls.course).name
		cls._create_chapter_reference(cls.course, chapter)
		cls.lesson = cls._create_lesson(f"Video Lesson {suffix}", chapter, cls.course).name
		cls._create_lesson_reference(chapter, cls.lesson)
		frappe.db.set_value("Course Lesson", cls.lesson, "youtube", "https://www.youtube.com/watch?v=x")

		scorm_chapter = cls._create_chapter(f"SCORM Chapter {suffix}", cls.course).name
		cls._create_chapter_reference(cls.course, scorm_chapter, idx=2)
		frappe.db.set_value("Course Chapter", scorm_chapter, "is_scorm_package", 1)
		cls.scorm_lesson = cls._create_lesson(f"SCORM Lesson {suffix}", scorm_chapter, cls.course).name
		cls._create_lesson_reference(scorm_chapter, cls.scorm_lesson)
		cls._create_enrollment(cls.student, cls.course)

		original_capture = lms_enrollment.capture
		lms_enrollment.capture = lambda *a, **k: None
		cls.addClassCleanup(setattr, lms_enrollment, "capture", original_capture)

	def setUp(self):
		super().setUp()
		self.set_video_enforced(0)
		frappe.set_user(self.student)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def set_video_enforced(self, value: int):
		frappe.db.set_single_value("LMS Settings", "enforce_video_completion", value)
		frappe.clear_document_cache("LMS Settings", "LMS Settings")

	def status(self, lesson: str) -> str | None:
		return frappe.db.get_value(
			"LMS Course Progress", {"member": self.student, "lesson": lesson}, "status"
		)

	def test_scorm_progress_cannot_complete_a_lesson_outside_a_scorm_chapter(self):
		# B-1: scorm_details completed any lesson, past its quizzes and assignments.
		with self.assertRaisesRegex(frappe.ValidationError, "not a SCORM package"):
			save_scorm_progress(self.lesson, is_complete=True)
		self.assertIsNone(self.status(self.lesson))

	def test_scorm_progress_keeps_the_place_then_completes(self):
		save_scorm_progress(self.scorm_lesson, scorm_content="page-3")
		self.assertEqual(self.status(self.scorm_lesson), "Partially Complete")
		save_scorm_progress(self.scorm_lesson, is_complete=True)
		self.assertEqual(
			self.status(self.scorm_lesson), "Partially Complete", "a bare is_complete completed it"
		)
		save_scorm_progress(self.scorm_lesson, values={"cmi.core.lesson_status": "completed"})
		self.assertEqual(self.status(self.scorm_lesson), "Complete")

	def test_an_enforced_video_holds_completion_until_watched_to_the_end(self):
		# B-2: the server completed the lesson without the video being played.
		self.set_video_enforced(1)
		save_progress(self.lesson)
		self.assertIsNone(self.status(self.lesson))

		track_video_watch_duration(self.lesson, [{"source": "yt", "watch_time": 40, "duration": 100}])
		save_progress(self.lesson)
		self.assertIsNone(self.status(self.lesson))

		track_video_watch_duration(self.lesson, [{"source": "yt", "watch_time": 100, "duration": 100}])
		save_progress(self.lesson)
		self.assertEqual(self.status(self.lesson), "Complete")

	def test_watch_time_must_be_seconds(self):
		with self.assertRaisesRegex(frappe.ValidationError, "number of seconds"):
			track_video_watch_duration(self.lesson, [{"source": "yt", "watch_time": "99999999x"}])


class TestEnrollmentEligibility(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user_with_other_email("Eligible", ["LMS Student"]).name
		cls.instructor = cls._create_user_with_other_email("Instructor", ["LMS Instructor"]).name

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def new_course(self, **values) -> str:
		title = f"Eligibility {frappe.generate_hash(length=6)}"
		course = self._create_course(title=title, instructor=self.instructor).name
		frappe.db.set_value("LMS Course", course, values)
		return course

	def test_an_upcoming_course_is_not_open_for_enrollment(self):
		# B-10
		course = self.new_course(upcoming=1)
		frappe.set_user(self.student)
		with self.assertRaisesRegex(frappe.ValidationError, "not open for enrollment"):
			enroll_in_course(course)

	def test_a_certificate_payment_does_not_pay_for_the_course(self):
		# B-8
		course = self.new_course(paid_course=1, course_price=100, currency="INR")
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		frappe.get_doc(
			{
				"doctype": "LMS Payment",
				"member": self.student,
				"billing_name": "Eligible",
				"amount": 10,
				"currency": "INR",
				"payment_for_document_type": "LMS Course",
				"payment_for_document": course,
				"payment_for_certificate": 1,
				"payment_received": 1,
			}
		).insert(ignore_permissions=True, ignore_mandatory=True)
		frappe.set_user(self.student)
		with self.assertRaisesRegex(frappe.ValidationError, "complete the payment"):
			enroll_in_course(course)
