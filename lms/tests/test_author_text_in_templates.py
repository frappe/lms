import json

import frappe
from frappe.utils import escape_html

from lms.lms.test_helpers import BaseTestUtils
from lms.widgets import Widgets

# Frappe stores a value that parses as JSON as it was sent.
JSON_SHAPED = json.dumps({"a": "<b data-from-author>x</b>"})


class TestAuthorTextInTemplates(BaseTestUtils):
	"""The course card and the certificate print an author's text as text."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		key = frappe.generate_hash(length=8)
		cls.teacher = cls._create_user(f"card-{key}@example.com", "Card", "Teacher", ["Course Creator"])
		cls.student = cls._create_user(f"card-s-{key}@example.com", "Card", "Student", ["LMS Student"])
		cls.course = cls._create_course(title=f"Card {key}", instructor=cls.teacher.name)
		cls._create_enrollment(cls.student.name, cls.course.name)
		cls.certificate = cls._create_certificate(cls.course.name, cls.student.name)

	def _name_everyone(self, full_name):
		for user in (self.teacher.name, self.student.name):
			frappe.db.set_value("User", user, "full_name", full_name)

	def _pages(self):
		course = frappe.db.get_value("LMS Course", self.course.name, "*", as_dict=True)
		certificate = frappe.get_print("LMS Certificate", self.certificate.name, "Certificate")
		with self.set_user("Guest"):
			card = Widgets().CourseCard(course=course, read_only=False)
		return {"card": card, "certificate": certificate}

	def test_author_text_is_escaped(self):
		for field in ("title", "tags", "short_introduction"):
			with self.subTest(field=field):
				frappe.db.set_value("LMS Course", self.course.name, field, JSON_SHAPED)
				for page, html in self._pages().items():
					self.assertNotIn("<b data-from-author", html, page)

	def test_the_title_is_still_printed(self):
		frappe.db.set_value("LMS Course", self.course.name, "title", "Cats & Dogs")
		for page, html in self._pages().items():
			self.assertIn("Cats &amp; Dogs", html, page)

	def test_a_full_name_is_escaped_once(self):
		for stored in ("Pat O'Brien", escape_html("Pat O'Brien")):
			self._name_everyone(stored)
			for page, html in self._pages().items():
				with self.subTest(page=page, stored=stored):
					self.assertNotIn("&amp;", html.split("course-card-footer")[-1])
					self.assertRegex(html, r">\s*Pat O(&#39;|&#x27;|')Brien\s*<")

	def test_markup_in_a_full_name_is_not_rendered(self):
		self._name_everyone(JSON_SHAPED)
		self.assertNotIn("<b data-from-author", self._pages()["certificate"])
