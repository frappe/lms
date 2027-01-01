import json

import frappe
from frappe.utils import escape_html

from lms.lms.test_helpers import BaseTestUtils

# Frappe stores a value that parses as JSON as it was sent.
JSON_SHAPED = json.dumps({"a": "<b data-from-author>x</b>"})


class TestAuthorTextInTemplates(BaseTestUtils):
	"""The certificate prints an author's text as text."""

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

	def _certificate_html(self):
		return frappe.get_print("LMS Certificate", self.certificate.name, "Certificate")

	def test_the_course_title_is_escaped(self):
		frappe.db.set_value("LMS Course", self.course.name, "title", JSON_SHAPED)
		self.assertNotIn("<b data-from-author", self._certificate_html())

	def test_the_title_is_still_printed(self):
		frappe.db.set_value("LMS Course", self.course.name, "title", "Cats & Dogs")
		self.assertIn("Cats &amp; Dogs", self._certificate_html())

	def test_a_full_name_is_escaped_once(self):
		for stored in ("Pat O'Brien", escape_html("Pat O'Brien")):
			with self.subTest(stored=stored):
				self._name_everyone(stored)
				self.assertRegex(self._certificate_html(), r">\s*Pat O(&#39;|&#x27;|')Brien\s*<")

	def test_markup_in_a_full_name_is_not_rendered(self):
		self._name_everyone(JSON_SHAPED)
		self.assertNotIn("<b data-from-author", self._certificate_html())
