import json
from unittest.mock import patch

import frappe

from lms.lms.ai import api, course_plan
from lms.lms.test_helpers import BaseTestUtils
from lms.tests.test_ai import _plan

real_exists = frappe.db.exists


class TestDraftedChecks(BaseTestUtils):
	"""A course AI built takes its drafted check when deleted, unless something else holds it."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.course = course_plan.create(goal="Leave the building safely")
		self.addCleanup(self._remove_course)

	def _remove_course(self):
		frappe.set_user("Administrator")
		course = course_plan.current_name(self.course)
		if frappe.db.exists("LMS Course", course):
			course_plan.clear_outline(course)
			frappe.delete_doc("LMS Course", course, force=True)

	# Guards deleting a course AI built: its drafted check linked back to it, and the delete was refused.
	def test_deleting_the_course_takes_its_drafted_check(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		quiz = frappe.db.get_value("LMS Quiz", {"drafted_for_course": self.course})
		self.assertTrue(quiz)
		frappe.delete_doc("LMS Course", self.course)
		self.assertFalse(frappe.db.exists("LMS Quiz", quiz))

	def test_a_drafted_check_a_batch_uses_outlives_the_course(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		quiz = frappe.db.get_value("LMS Quiz", {"drafted_for_course": self.course})
		with patch.object(
			frappe.db,
			"exists",
			side_effect=lambda doctype, *a, **k: doctype == "LMS Assessment"
			or (doctype not in ("LMS Quiz Submission",) and real_exists(doctype, *a, **k)),
		):
			self.assertEqual(course_plan.drafted_quizzes(self.course), [])
		self.assertTrue(quiz)

	def test_a_started_course_refuses_material_changes(self):
		from lms.lms.ai import api

		with patch.object(course_plan, "has_started", return_value=True):
			for call in (
				lambda: api.add_url(self.course, "https://example.com/policy"),
				lambda: api.remove_source(self.course, "Policy"),
			):
				with self.assertRaises(frappe.ValidationError):
					call()

	def test_a_drafted_check_in_another_lesson_or_a_timetable_outlives_the_course(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		quiz = frappe.db.get_value("LMS Quiz", {"drafted_for_course": self.course})
		for used in ("LMS Batch Timetable", "Course Lesson"):
			with patch.object(
				frappe.db,
				"exists",
				side_effect=lambda doctype, *a, used=used, **k: doctype == used
				or (
					doctype != "LMS Quiz Submission"
					and doctype not in ("LMS Assessment", "LMS Batch Timetable", "Course Lesson")
					and real_exists(doctype, *a, **k)
				),
			):
				self.assertEqual(course_plan.drafted_quizzes(self.course), [], used)
		self.assertTrue(quiz)

	def test_a_drafted_check_somebody_took_outlives_the_course(self):
		self.course = course_plan.apply_plan(self.course, _plan())
		quiz = frappe.db.get_value("LMS Quiz", {"drafted_for_course": self.course})
		with patch.object(course_plan, "drafted_quizzes", return_value=[]):
			frappe.delete_doc("LMS Course", self.course)
		self.assertTrue(frappe.db.exists("LMS Quiz", quiz))
		self.assertFalse(frappe.db.get_value("LMS Quiz", quiz, "drafted_for_course"))

	# Guards goals drawn from the first file alone when the author added two.
	def test_the_goal_writer_hears_of_every_document(self):
		from lms.lms.ai import outcome, prompts

		frappe.db.set_value(
			"LMS Course",
			self.course,
			"source_files",
			json.dumps(
				{
					"Data Breach Procedure": "/private/files/a.pdf",
					"Data Protection Policy": "/private/files/b.pdf",
				}
			),
		)
		said = []
		session = frappe._dict(name="S1", chat=said.append)
		with (
			patch("frappe.flow.lib.session.new_session", return_value=session),
			patch("lms.lms.ai.setup.ensure_agents"),
			patch("lms.lms.ai.material.course_sources", return_value=[{"title": "x"}]),
			patch("lms.lms.ai.material.is_reading", return_value=False),
			patch.object(course_plan, "material_for", return_value=""),
		):
			outcome.suggest(self.course)
		self.assertIn("Documents: Data Breach Procedure; Data Protection Policy", said[0])
		self.assertIn("every option draws on\nall of them", prompts.OUTCOME_WRITER)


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
