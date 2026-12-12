from unittest.mock import patch

import frappe

from lms.lms.ai import api, course_plan
from lms.lms.test_course_plan import _plan
from lms.lms.test_helpers import BaseTestUtils


class TestCourseNamedAfterTitle(BaseTestUtils):
	"""A course made without a title was named untitled-course-3 for good, and its address said so
	after Lumi had given it a title. It now takes a name from its title when its plan lands."""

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

	def test_the_plan_names_the_course_after_its_title(self):
		old = self._untitled()
		new = course_plan.apply_plan(old, _plan("Handle customer data safely"))
		self.assertTrue(new.startswith("handle-customer-data-safely"))
		self.assertFalse(frappe.db.exists("LMS Course", old))
		self.assertEqual(frappe.db.count("Course Chapter", {"course": new}), 1)
		self.assertEqual(api.current_course_name(old), {"name": new, "busy": False})
		# A tab still open on the old name finds the course, and every course method follows it.
		self.assertEqual(api.get_ai_course(old)["name"], new)
		saved = api.save_ai_course(old, {"short_introduction": "Saved through the old name."})
		self.assertEqual(saved["name"], new)

	def test_a_title_the_author_typed_names_the_course(self):
		old = self._untitled()
		self.assertEqual(api.save_ai_course(old, {"title": "Report a security incident"})["name"], old)
		new = course_plan.apply_plan(old, _plan("A title the plan suggests"))
		self.assertTrue(new.startswith("report-a-security-incident"))

	def test_material_still_being_read_holds_the_name_until_it_is_read(self):
		# A reading job holds the course by its name.
		old = self._untitled()
		with patch("lms.lms.ai.material.is_reading", return_value=True):
			self.assertEqual(course_plan.apply_plan(old, _plan("Handle customer data safely")), old)
		course_plan.name_once_read(old)
		self.assertTrue(course_plan.current_name(old).startswith("handle-customer-data-safely"))

	def test_a_course_published_before_keeps_its_address(self):
		old = self._untitled()
		frappe.db.set_value("LMS Course", old, "published_on", frappe.utils.today())
		self.assertEqual(course_plan.apply_plan(old, _plan("Handle customer data safely")), old)

	def test_learning_state_outlives_the_cache_clear_a_rename_does(self):
		# rename_doc clears the site cache: a learner's place in a role-play went with it.
		frappe.cache.set_value("lms:roleplay-points:test", [1, 2])
		frappe.clear_cache()
		self.assertEqual(frappe.cache.get_value("lms:roleplay-points:test"), [1, 2])
		frappe.cache.delete_value("lms:roleplay-points:test")

	def test_meta_tags_move_with_the_course(self):
		old = self._untitled()
		# nosemgrep: lms-unjustified-ignore-permissions - test setup acting as the system, not a user
		frappe.get_doc(
			{
				"doctype": "Website Route Meta",
				"name": f"courses/{old}",
				"meta_tags": [{"key": "description", "value": "How to handle customer data."}],
			}
		).insert(ignore_permissions=True)
		new = course_plan.apply_plan(old, _plan("Handle customer data safely"))
		self.assertFalse(frappe.db.exists("Website Route Meta", f"courses/{old}"))
		self.assertEqual(
			frappe.db.get_value("Website Meta Tag", {"parent": f"courses/{new}"}, "value"),
			"How to handle customer data.",
		)

	def test_a_linked_course_read_after_the_plan_renames_the_course_when_done(self):
		from lms.lms.ai import material

		old = self._untitled()
		with patch("lms.lms.ai.material.is_reading", return_value=True):
			course_plan.apply_plan(old, _plan("Handle customer data safely"))
			self.assertTrue(api.current_course_name(old)["busy"])
		material.name_once_read(old)
		self.assertTrue(course_plan.current_name(old).startswith("handle-customer-data-safely"))

	def test_the_page_keeps_asking_while_a_rename_is_due(self):
		# Reading ended, the rename not yet run: a page that stopped asking stayed on the old name.
		old = self._untitled()
		with patch("lms.lms.ai.material.is_reading", return_value=True):
			course_plan.apply_plan(old, _plan("Handle customer data safely"))
		self.assertTrue(api.current_course_name(old)["busy"])

	def test_meta_tags_land_where_a_deleted_course_left_its_own(self):
		old = self._untitled()
		for route, text in ((old, "Ours."), ("handle-customer-data-safely", "Left behind.")):
			# nosemgrep: lms-unjustified-ignore-permissions - test setup acting as the system, not a user
			frappe.get_doc(
				{
					"doctype": "Website Route Meta",
					"name": f"courses/{route}",
					"meta_tags": [{"key": "description", "value": text}],
				}
			).insert(ignore_permissions=True)
		new = course_plan.apply_plan(old, _plan("Handle customer data safely"))
		self.assertEqual(new, "handle-customer-data-safely")
		self.assertEqual(
			frappe.get_all("Website Meta Tag", {"parent": f"courses/{new}"}, pluck="value"), ["Ours."]
		)

	def test_a_title_typed_later_brings_no_endless_asking(self):
		# The plan landed untitled; a title typed in Settings later brings no rename, so no wait.
		old = self._untitled()
		course_plan.apply_plan(old, _plan(course_plan.UNTITLED))
		frappe.db.set_value("LMS Course", old, "title", "Report a security incident")
		self.assertEqual(api.current_course_name(old), {"name": old, "busy": False})

	def test_a_page_helper_after_the_reading_ended_makes_no_knowledge_base(self):
		from lms.lms.ai import material

		with patch.object(material, "knowledge_base") as knowledge_base:
			material.read_shared_pages("untitled-course-9", "Policy", 3)
		knowledge_base.assert_not_called()

	def test_a_course_published_while_read_asks_no_longer(self):
		old = self._untitled()
		with patch("lms.lms.ai.material.is_reading", return_value=True):
			course_plan.apply_plan(old, _plan("Handle customer data safely"))
		frappe.db.set_value("LMS Course", old, "published_on", frappe.utils.today())
		course_plan.name_once_read(old)
		self.assertEqual(api.current_course_name(old), {"name": old, "busy": False})

	def test_lumis_tools_follow_the_old_name(self):
		# A goal suggestion asked for before the plan landed saves under the old name.
		from lms.lms.ai import tools

		old = self._untitled()
		new = course_plan.apply_plan(old, _plan("Handle customer data safely"))
		self.assertEqual(tools._require_builder(old, "Administrator"), new)

	def test_a_title_with_no_latin_letters_keeps_the_name(self):
		old = self._untitled()
		frappe.db.set_value("LMS Course", old, "title", "सुरक्षा प्रशिक्षण")
		self.assertEqual(course_plan.name_after_title(old), old)

	def test_a_course_with_a_title_from_the_start_keeps_its_name(self):
		name = course_plan.create(title="Fire exits")
		self.made.append(name)
		self.assertEqual(course_plan.apply_plan(name, _plan("Leave the building safely")), name)

	def test_the_old_name_stays_out_of_use_while_it_leads_to_the_new_one(self):
		# A tab still open on the old name would otherwise save into the next untitled course.
		old = self._untitled()
		course_plan.apply_plan(old, _plan("Lock your screen"))
		self.assertNotEqual(self._untitled(), old)
		frappe.cache.delete_value(f"lms:course-renamed:{old}")

	def test_a_new_course_never_takes_a_left_behind_knowledge_base(self):
		from frappe.flow.knowledge.knowledge import KB_DOCTYPE

		from lms.lms.ai import material

		name = self._untitled()
		with patch.object(frappe.db, "exists", side_effect=lambda doctype, *a, **k: doctype == KB_DOCTYPE):
			self.assertNotEqual(material._new_knowledge_base_name(name), f"Course {name}")
