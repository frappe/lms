# Copyright (c) 2026, Frappe and Contributors
# See license.txt

import base64
import os
from html import escape
from unittest.mock import patch
from urllib.parse import quote

import frappe
from bs4 import BeautifulSoup

from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import (
	DISCUSSION_PRIVATE_MEDIA_ENDPOINT,
	get_discussion_replies,
	restore_private_media_links,
	serve_discussion_resource,
)

ONE_PIXEL_PNG = base64.b64decode(
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M8AAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)


class TestServeDiscussionResource(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		suffix = frappe.generate_hash(length=6)
		instructor = cls._create_user(f"dmedia-instr-{suffix}@example.com", "In", "Str", ["Course Creator"])
		cls.author = cls._create_user(
			f"dmedia-author-{suffix}@example.com", "Au", "Thor", ["LMS Student"]
		).name
		cls.classmate = cls._create_user(
			f"dmedia-mate-{suffix}@example.com", "Cl", "Assmate", ["LMS Student"]
		).name
		cls.outsider = cls._create_user(
			f"dmedia-out-{suffix}@example.com", "Out", "Sider", ["LMS Student"]
		).name
		course = cls._create_course(
			title=f"Discussion Media Course {suffix}", instructor=instructor.name
		).name
		chapter = cls._create_chapter(f"Chapter {suffix}", course).name
		lesson = cls._create_lesson(f"Lesson {suffix}", chapter, course).name
		cls._create_enrollment(cls.author, course)
		cls._create_enrollment(cls.classmate, course)
		cls.topic = (
			frappe.get_doc(
				{
					"doctype": "Discussion Topic",
					"title": f"Topic {suffix}",
					"reference_doctype": "Course Lesson",
					"reference_docname": lesson,
				}
			)
			.insert()
			.name
		)
		cls.file_url = cls.upload_as(cls.author, f"reply {suffix}.png")
		cls.reply = cls.reply_as(cls.author, f'<p>See this</p><p><img src="{cls.file_url}"></p>')

	@classmethod
	def upload_as(cls, user, file_name):
		frappe.set_user(user)
		try:
			upload = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": file_name,
					"is_private": 1,
					# Distinct bytes, so Frappe does not hand back an earlier upload's URL.
					"content": base64.b64encode(ONE_PIXEL_PNG + file_name.encode()).decode(),
					"decode": True,
				}
			).insert(ignore_permissions=True)
		finally:
			frappe.set_user("Administrator")
		return upload.file_url

	@classmethod
	def reply_as(cls, user, html):
		frappe.set_user(user)
		try:
			return frappe.get_doc({"doctype": "Discussion Reply", "topic": cls.topic, "reply": html}).insert()
		finally:
			frappe.set_user("Administrator")

	def serve_as(self, user, file_url=None):
		frappe.set_user(user)
		try:
			with patch("lms.lms.doctype.course_lesson.course_lesson._serve_private_file") as serve_file:
				serve_discussion_resource(file_url or self.file_url)
			return serve_file
		finally:
			frappe.set_user("Administrator")

	def served_reply_as(self, user, reply_name):
		frappe.set_user(user)
		try:
			return next(row.reply for row in get_discussion_replies(self.topic) if row.name == reply_name)
		finally:
			frappe.set_user("Administrator")

	def test_a_classmate_is_served_the_image_from_disk(self):
		serve_file = self.serve_as(self.classmate)
		serve_file.assert_called_once_with(
			self.file_url.removeprefix("/private"), os.path.basename(self.file_url)
		)

	def test_someone_outside_the_course_is_denied(self):
		with self.assertRaises(frappe.PermissionError):
			self.serve_as(self.outsider)

	def test_replies_point_private_images_at_the_endpoint(self):
		html = self.served_reply_as(self.classmate, self.reply.name)
		self.assertIn(f'src="{DISCUSSION_PRIVATE_MEDIA_ENDPOINT}', html)
		self.assertNotIn(f'src="{self.file_url}"', html)

	def test_a_private_url_shown_as_text_leaves_the_markup_after_it(self):
		html = f'<p><a href="{self.file_url}">{self.file_url}</a> here</p><p><img src="{self.file_url}"></p>'
		reply = self.reply_as(self.author, html)

		served = self.served_reply_as(self.classmate, reply.name)
		self.assertEqual(served.count("</a>"), 1)
		self.assertEqual(served.count("<img"), 1)
		self.assertIn(f">{self.file_url}</a> here</p>", served)

	def test_editing_the_served_reply_stores_the_private_url(self):
		served_html = self.served_reply_as(self.author, self.reply.name)
		self.assertIn("%20", served_html)
		frappe.set_user(self.author)
		try:
			reply = frappe.get_doc("Discussion Reply", self.reply.name)
			reply.reply = served_html + "<p>Edited</p>"
			reply.save()
		finally:
			frappe.set_user("Administrator")

		stored = frappe.db.get_value("Discussion Reply", self.reply.name, "reply")
		self.assertIn(f'src="{self.file_url}"', stored)
		self.assertNotIn(DISCUSSION_PRIVATE_MEDIA_ENDPOINT, stored)
		self.serve_as(self.classmate).assert_called_once()

	def test_a_crafted_endpoint_url_in_a_reply_stores_no_handler(self):
		crafted = f"{DISCUSSION_PRIVATE_MEDIA_ENDPOINT}/private/files/x.png%22%20onerror%3D%22alert(1)"
		reply = self.reply_as(self.author, f'<p><img src="{crafted}"></p>')

		stored = BeautifulSoup(frappe.db.get_value("Discussion Reply", reply.name, "reply"), "html.parser")
		self.assertEqual(list(stored.find("img").attrs), ["src"])

	def test_another_users_private_file_pasted_into_a_reply_is_denied(self):
		secret_url = self.upload_as(self.outsider, f"secret_{frappe.generate_hash(length=6)}.png")
		self.assertNotEqual(secret_url, self.file_url)
		self.reply_as(self.author, f'<p><img src="{secret_url}"></p>')

		with self.assertRaises(frappe.PermissionError):
			self.serve_as(self.classmate, secret_url)

	def test_another_users_file_differing_only_in_case_is_denied_when_pasted(self):
		suffix = frappe.generate_hash(length=6)
		own_url = self.upload_as(self.author, f"Case_{suffix}.png")
		other_url = self.upload_as(self.outsider, f"case_{suffix}.png")
		self.assertNotEqual(other_url, own_url)
		self.reply_as(self.author, f'<p><img src="{own_url}"><img src="{other_url}"></p>')

		with self.assertRaises(frappe.PermissionError):
			self.serve_as(self.classmate, other_url)

	def test_an_uncited_file_differing_only_in_case_is_denied(self):
		suffix = frappe.generate_hash(length=6)
		cited_url = self.upload_as(self.author, f"Diagram_{suffix}.png")
		self.reply_as(self.author, f'<p><img src="{cited_url}"></p>')
		uncited_url = self.upload_as(self.author, f"diagram_{suffix}.png")
		self.assertNotEqual(uncited_url, cited_url)

		with self.assertRaises(frappe.PermissionError):
			self.serve_as(self.classmate, uncited_url)

	def test_an_image_two_people_uploaded_is_served_from_the_second_ones_reply(self):
		file_name = f"shared_{frappe.generate_hash(length=6)}.png"
		first_url = self.upload_as(self.outsider, file_name)
		second_url = self.upload_as(self.author, file_name)
		self.assertEqual(second_url, first_url)
		self.reply_as(self.author, f'<p><img src="{second_url}"></p>')

		self.serve_as(self.classmate, second_url).assert_called_once()

	def test_an_image_with_an_ampersand_in_its_name_is_served(self):
		file_url = self.upload_as(self.author, f"Q&A_{frappe.generate_hash(length=6)}.png")
		self.assertIn("&", file_url)
		reply = self.reply_as(self.author, f'<p><img src="{escape(file_url)}"></p>')

		html = self.served_reply_as(self.classmate, reply.name)
		self.assertIn(f'src="{DISCUSSION_PRIVATE_MEDIA_ENDPOINT}{quote(file_url)}"', html)
		self.serve_as(self.classmate, file_url).assert_called_once()

		self.assertIn(
			f'src="{escape(file_url)}"', restore_private_media_links(html, DISCUSSION_PRIVATE_MEDIA_ENDPOINT)
		)

	def test_a_path_outside_private_files_is_refused(self):
		for file_url in (
			"/private/files/../site_config.json",
			"/private/files/%2e%2e/site_config.json",
			"/files/x.png",
			"/private/backups/x.sql.gz",
		):
			with self.subTest(file_url=file_url), self.assertRaises(frappe.ValidationError):
				self.serve_as(self.classmate, file_url)
