# Copyright (c) 2026, Frappe and Contributors
# See license.txt

"""A lesson may newly cite only private files its editor uploaded or may already open."""

import io
import json

import frappe
from frappe.handler import upload_file
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from lms.lms.doctype.course_lesson import course_lesson
from lms.lms.doctype.course_lesson.course_lesson import serve_resource
from lms.lms.test_helpers import BaseTestUtils


class TestLessonPrivateFiles(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.hash = frappe.generate_hash(length=6)
		cls.author = cls._create_user(f"lpf-a-{cls.hash}@example.com", "Ana", "Author", ["Course Creator"])
		cls.colleague = cls._create_user(f"lpf-c-{cls.hash}@example.com", "Cal", "League", ["Course Creator"])
		cls.moderator = cls._create_user(f"lpf-m-{cls.hash}@example.com", "Mo", "Derator", ["Moderator"])
		cls.student = cls._create_user(f"lpf-s-{cls.hash}@example.com", "Stu", "Dent", ["LMS Student"])

		cls.course = cls._create_course(title=f"Lesson Files {cls.hash}", instructor=cls.author.name)
		cls.course.append("instructors", {"instructor": cls.colleague.name})
		cls.course.save()
		chapter = cls._create_chapter(f"Lesson Files Chapter {cls.hash}", cls.course.name)
		cls.lesson = cls._create_lesson(f"Lesson Files A {cls.hash}", chapter.name, cls.course.name)
		cls.second_lesson = cls._create_lesson(f"Lesson Files B {cls.hash}", chapter.name, cls.course.name)
		# A Course Creator's DocPerm covers the lessons they own.
		cls.lesson.db_set("owner", cls.author.name)
		cls.second_lesson.db_set("owner", cls.colleague.name)
		cls._create_enrollment(cls.student.name, cls.course.name)

	def setUp(self):
		super().setUp()
		self.lesson.reload()
		self.second_lesson.reload()

	def _upload(self, owner, name="notes"):
		frappe.set_user(owner.name)
		try:
			tag = frappe.generate_hash(length=8)
			return (
				# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
				frappe.get_doc(
					{"doctype": "File", "file_name": f"{name}-{tag}.txt", "is_private": 1, "content": tag}
				)
				.insert(ignore_permissions=True)
				.file_url
			)
		finally:
			frappe.set_user("Administrator")

	def _cite(self, user, url, lesson=None, field="content"):
		lesson = frappe.get_doc("Course Lesson", (lesson or self.lesson).name)
		text = f'<img src="{url}">'
		if field in ("content", "instructor_content"):
			text = json.dumps({"blocks": [{"type": "upload", "data": {"file_url": url}}]})
		lesson.set(field, text)
		frappe.set_user(user.name)
		try:
			lesson.save()
		finally:
			frappe.set_user("Administrator")

	def _is_served(self, user, url):
		original = course_lesson._serve_private_file
		course_lesson._serve_private_file = lambda relative_path, filename: True
		frappe.set_user(user.name)
		try:
			return serve_resource(url)
		except frappe.PermissionError:
			return False
		finally:
			course_lesson._serve_private_file = original
			frappe.set_user("Administrator")

	def test_an_author_cannot_newly_cite_a_moderators_file(self):
		url = self._upload(self.moderator)
		for field in ("content", "body", "instructor_content", "instructor_notes"):
			with (
				self.subTest(field=field),
				self.assertRaisesRegex(frappe.PermissionError, "Upload it yourself"),
			):
				self._cite(self.author, url, field=field)
		self.assertFalse(self._is_served(self.student, url))

	def test_the_uploader_may_cite_their_own_file(self):
		for user in (self.author, self.moderator):
			with self.subTest(user=user.name):
				url = self._upload(user)
				self._cite(user, url)
				self.assertTrue(self._is_served(self.student, url))

	def _upload_through_the_editor(self, user, content):
		builder = EnvironBuilder(method="POST", data={"file": (io.BytesIO(content), f"book-{self.hash}.txt")})
		previous = getattr(frappe.local, "request", None), frappe.local.form_dict
		frappe.local.request = Request(builder.get_environ())
		frappe.set_user(user.name)
		frappe.local.form_dict = frappe._dict(is_private=1)
		try:
			return upload_file().file_url
		finally:
			frappe.set_user("Administrator")
			frappe.local.request, frappe.local.form_dict = previous
			for key in ("uploaded_file", "uploaded_file_url", "uploaded_filename"):
				delattr(frappe.local, key)

	def test_the_same_bytes_uploaded_after_someone_else_are_the_uploaders_own(self):
		content = f"handbook {self.hash}".encode()
		theirs = self._upload_through_the_editor(self.moderator, content)
		own = self._upload_through_the_editor(self.author, content)
		self.assertNotEqual(own, theirs)
		self._cite(self.author, own)
		self.assertTrue(self._is_served(self.student, own))

	def test_instructors_may_edit_and_copy_from_a_lesson_that_cites_a_file(self):
		url = self._upload(self.moderator)
		self._cite(self.moderator, url)
		self._cite(self.author, url)
		self._cite(self.colleague, url, lesson=self.second_lesson)
		self.assertTrue(self._is_served(self.student, url))

	def test_a_url_cited_before_its_file_exists_is_not_served(self):
		name = f"later-{self.hash}.txt"
		url = f"/private/files/{name}"
		self._cite(self.author, url)
		frappe.set_user(self.moderator.name)
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		upload = frappe.get_doc(
			{"doctype": "File", "file_name": name, "is_private": 1, "content": f"later {self.hash}"}
		).insert(ignore_permissions=True)
		frappe.set_user("Administrator")
		self.assertEqual(upload.file_url, url)

		self.assertFalse(self._is_served(self.student, url))
		with self.assertRaisesRegex(frappe.PermissionError, "Upload it yourself"):
			self._cite(self.author, url)
