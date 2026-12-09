import frappe

from lms.lms.doctype.lms_video_watch_duration.lms_video_watch_duration import track_video_watch_duration
from lms.lms.test_helpers import BaseTestUtils


class TestVideoWatchEnrollment(BaseTestUtils):
	"""track_video_watch_duration must require lesson access (VULN-2026-FRAPPE-LMS-002)."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.instructor = cls._create_user(
			f"vinstr-{hash}@example.com", "Ida", "Instr", ["LMS Instructor", "Moderator"]
		)
		cls.enrolled = cls._create_user(f"venr-{hash}@example.com", "Ed", "Enrolled", ["LMS Student"])
		cls.outsider = cls._create_user(f"vout-{hash}@example.com", "Ozzy", "Outsider", ["LMS Student"])

		cls.course = cls._create_course(title=f"Video Course {hash}", instructor=cls.instructor.email)
		cls.chapter = cls._create_chapter(f"VChapter {hash}", cls.course.name)
		cls.lesson = cls._create_lesson(f"VLesson {hash}", cls.chapter.name, cls.course.name)
		cls._create_enrollment(cls.enrolled.email, cls.course.name)
		cls.videos = [{"source": "https://example.com/v.mp4", "watch_time": 999}]

	def _watch_records(self, member):
		return frappe.db.count("LMS Video Watch Duration", {"lesson": self.lesson.name, "member": member})

	def _call(self, user):
		frappe.session.user = user
		try:
			track_video_watch_duration(self.lesson.name, self.videos)
		finally:
			frappe.session.user = "Administrator"

	def test_non_enrolled_user_cannot_track(self):
		with self.assertRaises(frappe.PermissionError):
			self._call(self.outsider.email)
		self.assertEqual(self._watch_records(self.outsider.email), 0)

	def test_enrolled_user_can_track(self):
		self._call(self.enrolled.email)
		self.assertEqual(self._watch_records(self.enrolled.email), 1)

	def test_nothing_is_recorded_while_tracking_is_off(self):
		frappe.db.delete("LMS Video Watch Duration", {"lesson": self.lesson.name})
		frappe.db.set_single_value("LMS Settings", "track_video_watch_time", 0)
		try:
			self._call(self.enrolled.email)
		finally:
			frappe.db.set_single_value("LMS Settings", "track_video_watch_time", 1)
		self.assertEqual(self._watch_records(self.enrolled.email), 0)
