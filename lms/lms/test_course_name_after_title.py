import frappe

from lms.lms.ai import api, course_plan
from lms.lms.test_course_plan import _plan
from lms.lms.test_helpers import BaseTestUtils


class TestCourseNamedAfterTitle(BaseTestUtils):
	"""A course made without a title was named untitled-course-3 for good, and its address said so
	after Lumi had given it a title. It now takes a name from its title before it is published."""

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

	def test_the_plans_title_names_the_course(self):
		old = self._untitled()
		course_plan.apply_plan(old, _plan("Handle customer data safely"))

		new = course_plan.current_name(old)
		self.assertTrue(new.startswith("handle-customer-data-safely"))
		self.assertFalse(frappe.db.exists("LMS Course", old))
		self.assertEqual(frappe.db.count("Course Chapter", {"course": new}), 1)
		# A page still open on the old name finds the course and learns its new name.
		self.assertEqual(api.get_ai_course(old)["name"], new)

	def test_a_title_the_author_types_names_the_course_when_the_plan_lands(self):
		# Not at once: a page drafting the plan holds the old name until the plan is in.
		old = self._untitled()
		saved = api.save_ai_course(old, {"title": "Report a security incident"})
		self.assertEqual(saved["name"], old)
		new = course_plan.apply_plan(old, _plan("A title the plan suggests"))
		self.assertTrue(new.startswith("report-a-security-incident"))

	def test_a_title_with_no_latin_letters_keeps_the_name(self):
		old = self._untitled()
		frappe.db.set_value("LMS Course", old, "title", "सुरक्षा प्रशिक्षण")
		self.assertEqual(course_plan.name_after_title(old), old)

	def test_every_course_method_follows_the_old_name(self):
		# A Settings tab or the Make it mine panel still holds the old name when the plan lands.
		old = self._untitled()
		new = course_plan.apply_plan(old, _plan("Lock your screen"))
		self.assertEqual(api.current_course_name(old), new)
		saved = api.save_ai_course(old, {"short_introduction": "Saved through the old name."})
		self.assertEqual(saved["name"], new)
		self.assertEqual(
			frappe.db.get_value("LMS Course", new, "short_introduction"), "Saved through the old name."
		)

	def test_a_new_untitled_course_never_shares_a_renamed_courses_material(self):
		from lms.lms.ai import material

		old = self._untitled()
		new = course_plan.apply_plan(old, _plan("Lock your screen"))
		# Its knowledge base kept the name it was made with.
		frappe.db.set_value("LMS Course", new, "knowledge_base", f"Course {old}")
		# The next course made without a title gets the freed name.
		reused = self._untitled()
		self.assertEqual(reused, old)
		self.assertNotEqual(material._new_knowledge_base_name(reused), f"Course {old}")

	def test_a_published_course_keeps_its_address(self):
		old = self._untitled()
		frappe.db.set_value("LMS Course", old, {"published": 1, "title": "ISMS refresher"})
		self.assertEqual(course_plan.name_after_title(old), old)

	def test_a_course_with_a_title_from_the_start_keeps_its_name(self):
		name = course_plan.create(title="Fire exits")
		self.made.append(name)
		course_plan.apply_plan(name, _plan("Leave the building safely"))
		self.assertTrue(frappe.db.exists("LMS Course", name))
