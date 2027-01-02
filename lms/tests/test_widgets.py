# Copyright (c) 2021, FOSS United and Contributors
# See license.txt
import unittest

import frappe

from lms.lms.test_helpers import BaseTestUtils
from lms.widgets import Widgets


class TestWidgets(unittest.TestCase):
	def test_Widgets(self):
		widgets = Widgets()
		assert widgets.Foo.name == "Foo"
		assert widgets.Bar.name == "Bar"


class TestCourseCard(BaseTestUtils):
	def test_the_authors_text_is_shown_as_text(self):
		name = frappe.generate_hash(length=6)
		author = self._create_user(f"card-{name}@example.com", "Card", "Author", ["Course Creator"]).name
		course = self._create_course(title=f"Card {name}", instructor=author)
		frappe.db.set_value("LMS Course", course.name, "tags", "<i>tag</i>")
		card = frappe._dict(course.as_dict(), title="<i>title</i>", short_introduction="<i>intro</i>")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("Guest")
		html = Widgets().CourseCard(course=card)
		self.assertNotIn("<i>", html)
		for text in ("tag", "title", "intro"):
			self.assertIn(f"&lt;i&gt;{text}&lt;/i&gt;", html)
