from unittest.mock import patch

import frappe

from lms.lms.ai import api, course_plan
from lms.lms.test_course_plan import _plan
from lms.lms.test_helpers import BaseTestUtils


class TestCourseNamedAfterTitle(BaseTestUtils):
	"""A course made without a title was named untitled-course-3 for good, and its address said so
	after Lumi had given it a title. It now takes a name from its title as it is first published."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.made = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self.made:
			name = course_plan.current_name(name)
			if frappe.db.exists("LMS Course", name):
				course_plan.clear_outline(name)
				frappe.delete_doc("LMS Course", name, force=True)
		super().tearDown()

	def _untitled(self) -> str:
		name = course_plan.create()
		self.made.append(name)
		self.assertRegex(name, course_plan.UNTITLED_NAME)
		return name

	def test_publishing_names_the_course_after_its_title(self):
		old = self._untitled()
		# The plan keeps the name: pages open while it drafts hold it.
		self.assertEqual(course_plan.apply_plan(old, _plan("Handle customer data safely")), old)

		new = api.publish_ai_course(old)
		self.assertTrue(new.startswith("handle-customer-data-safely"))
		self.assertFalse(frappe.db.exists("LMS Course", old))
		self.assertTrue(frappe.db.get_value("LMS Course", new, "published"))
		self.assertEqual(frappe.db.count("Course Chapter", {"course": new}), 1)
		# A tab still open on the old name finds the course, and every course method follows it.
		self.assertEqual(api.get_ai_course(old)["name"], new)
		saved = api.save_ai_course(old, {"short_introduction": "Saved through the old name."})
		self.assertEqual(saved["name"], new)

	def test_a_title_the_author_typed_names_the_course(self):
		old = self._untitled()
		self.assertEqual(api.save_ai_course(old, {"title": "Report a security incident"})["name"], old)
		course_plan.apply_plan(old, _plan("A title the plan suggests"))
		self.assertTrue(api.publish_ai_course(old).startswith("report-a-security-incident"))

	def test_a_title_with_no_latin_letters_keeps_the_name(self):
		old = self._untitled()
		frappe.db.set_value("LMS Course", old, "title", "सुरक्षा प्रशिक्षण")
		self.assertEqual(course_plan.name_after_title(old), old)

	def test_a_published_course_keeps_its_address(self):
		old = self._untitled()
		frappe.db.set_value("LMS Course", old, {"published": 1, "title": "ISMS refresher"})
		self.assertEqual(course_plan.name_after_title(old), old)

	def test_a_course_with_a_title_from_the_start_keeps_its_name(self):
		name = course_plan.create(title="Fire exits")
		self.made.append(name)
		course_plan.apply_plan(name, _plan("Leave the building safely"))
		self.assertEqual(api.publish_ai_course(name), name)

	def test_the_freed_name_goes_to_the_next_untitled_course(self):
		old = self._untitled()
		course_plan.apply_plan(old, _plan("Lock your screen"))
		api.publish_ai_course(old)
		self.assertEqual(self._untitled(), old)

	def test_a_new_course_never_takes_a_left_behind_knowledge_base(self):
		from frappe.flow.knowledge.knowledge import KB_DOCTYPE

		from lms.lms.ai import material

		name = self._untitled()
		with patch.object(frappe.db, "exists", side_effect=lambda doctype, *a, **k: doctype == KB_DOCTYPE):
			self.assertNotEqual(material._new_knowledge_base_name(name), f"Course {name}")
