import json

import frappe

from lms.lms.api import track_video_watch_duration
from lms.lms.doctype.lms_video_watch_duration.lms_video_watch_duration import MAX_VIDEOS
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import rewrite_private_media

BUNNY = "https://player.mediadelivery.net/embed/12345/aaaa-bbbb-cccc"
STREAM = "https://media.example.com/v.mp4?token=abc&part=1"
CONTENT = {
	"blocks": [
		{"type": "embed", "data": {"service": "youtube", "embed": "dQw4w9WgXcQ"}},
		{
			"type": "embed",
			"data": {"service": "vimeo", "embed": "https://player.vimeo.com/video/76979871?h=8272"},
		},
		{"type": "embed", "data": {"service": "bunnyStream", "embed": BUNNY}},
		{"type": "upload", "data": {"file_url": "/files/My clip é.mp4", "file_type": "mp4"}},
		{"type": "upload", "data": {"file_url": "/private/files/Clip é.mp4", "file_type": "mp4"}},
		{"type": "upload", "data": {"file_url": STREAM, "file_type": "mp4"}},
		{"type": "paragraph", "data": {"text": "plain words"}},
	]
}


class TestVideoWatchSources(BaseTestUtils):
	"""Watch time is recorded for the videos of the lesson, a bounded list at a time."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		key = frappe.generate_hash(length=8)
		cls.author = cls._create_user(f"vs-a-{key}@example.com", "Vid", "Author", ["Course Creator"])
		cls.student = cls._create_user(f"vs-s-{key}@example.com", "Vid", "Student", ["LMS Student"])
		course = cls._create_course(title=f"Video Sources {key}", instructor=cls.author.name)
		chapter = cls._create_chapter(f"Video Chapter {key}", course.name)
		cls.lesson = cls._create_lesson(f"Video Lesson {key}", chapter.name, course.name)
		# json.dumps escapes the é, as a lesson saved by the server does.
		cls.lesson.db_set({"content": json.dumps(CONTENT), "body": '{{ Video("/files/old.mp4") }}'})
		cls._create_enrollment(cls.student.name, course.name)

	def _track(self, sources):
		with self.set_user(self.student.name):
			track_video_watch_duration(self.lesson.name, [{"source": s, "watch_time": 5} for s in sources])
		return set(
			frappe.get_all(
				"LMS Video Watch Duration",
				{"lesson": self.lesson.name, "member": self.student.name},
				pluck="source",
			)
		)

	def test_each_kind_of_lesson_video_is_recorded(self):
		site = frappe.utils.get_url()
		hosted = rewrite_private_media('"/private/files/Clip é.mp4"').strip('"')
		sources = {
			"https://www.youtube.com/watch?v=dQw4w9WgXcQ",
			"https://vimeo.com/76979871",
			BUNNY,
			STREAM,
			f"{site}/files/My%20clip%20%C3%A9.mp4",
			hosted,
			f"{site}/files/old.mp4",
		}
		self.assertEqual(self._track(sources), sources)

	def test_a_source_the_lesson_does_not_hold_is_skipped(self):
		site = frappe.utils.get_url()
		sources = [
			"",
			None,
			{"like": "%"},
			"words",
			"/files/other.mp4",
			f"{site}/files/old.mp4?n=1",
			f"{site}/files/old",
			"https://elsewhere.example.com/files/old.mp4",
			"https://www.youtube.com/watch?v=aaaaaaaaaaa",
			"https://www.youtube.com/watch?v=dQw4w9WgXcQ&n=1",
			"https://media.example.com/v.mp4",
			f"{BUNNY}?n=1",
		]
		self.assertEqual(self._track(sources), set())

	def test_a_list_longer_than_the_limit_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self._track(["/files/old.mp4"] * (MAX_VIDEOS + 1))
