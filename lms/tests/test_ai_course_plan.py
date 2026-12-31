import json
from unittest.mock import patch

import frappe

from lms.lms.ai import api, course_plan, outcome
from lms.lms.ai.lesson_authoring import plan_lessons
from lms.lms.ai.tools import _as_goal, _generic_title, _unfit_goal
from lms.lms.lessons.editing import create_lesson, upsert_chapter
from lms.tests.test_ai import _plan
from lms.tests.test_helpers import BaseTestUtils, clear_outline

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
			clear_outline(course)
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
		self.assertIn("every option draws on\nall of them", said[0])

	# Guards goals written from the first 9,000 characters of the material, which left out most
	# of a long policy and gave goals too basic to build a course from.
	def test_the_goal_writer_reads_the_whole_material(self):
		said = []
		session = frappe._dict(name="S1", chat=said.append)
		with (
			patch("frappe.flow.lib.session.new_session", return_value=session),
			patch("lms.lms.ai.setup.ensure_agents"),
			patch("lms.lms.ai.material.course_sources", return_value=[{"title": "x"}]),
			patch("lms.lms.ai.material.is_reading", return_value=False),
			patch.object(outcome, "material_for", return_value="") as material_for,
		):
			outcome.suggest(self.course)
		self.assertEqual(material_for.call_args.args[1], outcome.GOAL_MATERIAL_LIMIT)
		self.assertGreater(outcome.GOAL_MATERIAL_LIMIT, course_plan.MATERIAL_LIMIT)
		self.assertIn("Key ideas a lesson can hold: at most 12", said[0])

	# Each sentence of a goal becomes a key idea, so a goal that does not split cleanly is sent back.
	def test_a_suggested_goal_must_split_into_key_ideas(self):
		def goals(every_key_point):
			return {
				"every_key_point": every_key_point,
				"essentials": [f"Report point {n} at once." for n in range(5)],
				"refresher": [f"Tell the team about point {n}." for n in range(3)],
			}

		ten = [f"Report point {n} to the security team" for n in range(10)]
		self.assertIsNone(_unfit_goal(goals(ten)))
		self.assertEqual(_as_goal(ten[:2]), f"{ten[0]}. {ten[1]}.")
		self.assertIn("13", _unfit_goal(goals(ten + ten[:3])))
		self.assertIn("no semicolon", _unfit_goal(goals(["Report it at once; then wait."] + ten[:3])))
		self.assertIn("no semicolon", _unfit_goal(goals(["Report it. Then wait for a reply."] + ten[:3])))

	def test_an_activity_titled_only_by_its_kind_or_the_course_is_generic(self):
		course = ("POSH", "Untitled course")
		for title in ("POSH check", "Quiz", "Knowledge check", "Lesson 1", "Final POSH quiz"):
			self.assertTrue(_generic_title(title, course), title)
		for title in ("Raise a complaint the right way", "Exit check", "POSH: what it covers"):
			self.assertFalse(_generic_title(title, course), title)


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
				clear_outline(name)
				frappe.delete_doc("LMS Course", name, force=True)
		super().tearDown()

	def _untitled(self) -> str:
		name = course_plan.create()
		self.made.append(name)
		self.assertRegex(name, course_plan.UNTITLED_NAME)
		return name

	def test_a_blank_title_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			course_plan.create(title="  ")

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

	def test_a_new_course_takes_over_nothing_pending_from_a_deleted_one(self):
		from lms.lms.ai import material

		old = self._untitled()
		material.set_reading(old, "Policy", 1, 2)
		with patch("lms.lms.ai.material.is_reading", return_value=True):
			course_plan.apply_plan(old, _plan("Handle customer data safely"))
		frappe.cache.set_value(course_plan._reset_agreed_key(old), 1)
		clear_outline(old)
		frappe.delete_doc("LMS Course", old, force=True)
		material.set_reading(old, "Policy", 2, 2)
		self.assertFalse(material.is_reading(old))
		self.assertEqual(self._untitled(), old)
		self.assertFalse(course_plan.is_busy(old))
		self.assertFalse(frappe.cache.get_value(course_plan._reset_agreed_key(old)))

	def test_a_new_course_never_takes_a_left_behind_knowledge_base(self):
		from frappe.flow.knowledge.knowledge import KB_DOCTYPE

		from lms.lms.ai import material

		name = self._untitled()
		with patch.object(frappe.db, "exists", side_effect=lambda doctype, *a, **k: doctype == KB_DOCTYPE):
			self.assertNotEqual(material._new_knowledge_base_name(name), f"Course {name}")


class TestCourseRebuild(BaseTestUtils):
	"""A plan rebuilt over a course keeps the author's own lessons and asks before undoing progress."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.course = course_plan.apply_plan(course_plan.create(goal="Leave the building safely"), _plan())
		self.addCleanup(self._remove_course)

	def _remove_course(self):
		frappe.set_user("Administrator")
		frappe.db.delete("LMS Course Progress", {"course": self.course})
		clear_outline(self.course)
		frappe.delete_doc("LMS Course", self.course, force=True)

	def _chapter(self) -> str:
		return frappe.get_all("Course Chapter", {"course": self.course}, pluck="name")[0]

	def _titles(self, chapter: str) -> list[str]:
		lessons = frappe.get_all("Lesson Reference", {"parent": chapter}, pluck="lesson", order_by="idx asc")
		return [frappe.db.get_value("Course Lesson", lesson, "title") for lesson in lessons]

	def _own_lesson_after(self, chapter: str, title: str, after: int) -> str:
		"""A lesson the author adds, moved to just after lesson number `after` of the chapter."""
		lesson = create_lesson(chapter, title)
		order = frappe.get_all("Lesson Reference", {"parent": chapter}, pluck="lesson", order_by="idx asc")
		order.remove(lesson)
		order.insert(after, lesson)
		for idx, name in enumerate(order, 1):
			frappe.db.set_value("Lesson Reference", {"parent": chapter, "lesson": name}, "idx", idx)
		return lesson

	def _enroll(self, member: str) -> str:
		enrollment = frappe.get_doc({"doctype": "LMS Enrollment", "course": self.course, "member": member})
		# nosemgrep: lms-unjustified-ignore-permissions - test setup acting as the system, not a user
		return enrollment.insert(ignore_permissions=True).name

	def _progress(self, member: str) -> None:
		lesson = frappe.get_all("Course Lesson", {"course": self.course}, ["name", "chapter"])[0]
		# nosemgrep: lms-unjustified-ignore-permissions - test setup acting as the system, not a user
		frappe.get_doc(
			{
				"doctype": "LMS Course Progress",
				"course": self.course,
				"chapter": lesson.chapter,
				"lesson": lesson.name,
				"member": member,
				"status": "Complete",
			}
		).insert(ignore_permissions=True)

	def _user(self, email: str) -> str:
		return self._create_user(email, "Plan", "Learner", roles=["LMS Student"]).name

	def test_a_rebuild_keeps_the_authors_own_lessons_and_chapters(self):
		chapter = self._chapter()
		self._own_lesson_after(chapter, "Exit video", after=1)
		extras = upsert_chapter("Extras", self.course).name
		create_lesson(extras, "Floor map")
		self.assertEqual([row["own"] for row in plan_lessons(self.course) if row.get("own")], [True, True])

		plan = _plan()
		plan["activities"][0]["title"] = "Why exits matter, again"
		self.course = course_plan.apply_plan(self.course, plan)

		self.assertEqual(
			self._titles(chapter), ["Why exits matter, again", "Exit video", "Calm a visitor", "Exit check"]
		)
		self.assertEqual(self._titles(extras), ["Floor map"])
		self.assertEqual(frappe.db.count("LMS Quiz", {"drafted_for_course": self.course}), 1)

	def test_an_own_lesson_whose_plan_lesson_is_gone_goes_to_the_end_of_the_chapter(self):
		chapter = self._chapter()
		self._own_lesson_after(chapter, "Before anything", after=0)
		self._own_lesson_after(chapter, "After the role-play", after=3)
		plan = _plan()
		del plan["activities"][1]
		self.course = course_plan.apply_plan(self.course, plan)
		self.assertEqual(
			self._titles(chapter),
			["Before anything", "Why exits matter", "Exit check", "After the role-play"],
		)

	def test_a_chapter_that_loses_a_plan_lesson_to_a_rebuild_numbers_its_lessons_again(self):
		extras = upsert_chapter("Extras", self.course).name
		floor_map = create_lesson(extras, "Floor map")
		check = next(row["name"] for row in plan_lessons(self.course) if row["kind"] == "quiz")
		frappe.db.set_value("Lesson Reference", {"parent": extras, "lesson": floor_map}, "idx", 2)
		frappe.db.set_value(
			"Lesson Reference", {"lesson": check}, {"parent": extras, "idx": 1}, update_modified=False
		)
		frappe.db.set_value("Course Lesson", check, "chapter", extras)

		self.course = course_plan.apply_plan(self.course, _plan())

		self.assertEqual(
			frappe.get_all("Lesson Reference", {"parent": extras}, pluck="idx", order_by="idx asc"), [1]
		)

	def test_a_rebuild_undoes_every_learners_progress_once_the_author_agrees(self):
		learner = self._user("plan.learner@example.com")
		enrollment = self._enroll(learner)
		self._progress(learner)
		frappe.db.set_value("LMS Enrollment", enrollment, "progress", 33)
		# Left by someone no longer enrolled: it goes too, or the new plan counts it.
		self._progress(self._user("plan.gone@example.com"))

		self.assertRaises(frappe.ValidationError, course_plan.apply_plan, self.course, _plan())
		self.assertTrue(frappe.db.exists("LMS Course Progress", {"course": self.course}))

		frappe.cache.set_value(course_plan._reset_agreed_key(self.course), 1)
		self.course = course_plan.apply_plan(self.course, _plan())

		self.assertFalse(frappe.db.exists("LMS Course Progress", {"course": self.course}))
		self.assertFalse(frappe.cache.get_value(course_plan._reset_agreed_key(self.course)))
		self.assertEqual(frappe.db.get_value("LMS Enrollment", enrollment, "progress"), 0)
		self.assertFalse(course_plan.has_started(self.course))

	# Guards a rebuild clearing a sign-off given in person, before any lesson.
	def test_a_sign_off_counts_as_started_and_survives_an_unconfirmed_rebuild(self):
		enrollment = self._enroll("Administrator")
		frappe.db.set_value("LMS Enrollment", enrollment, "signed_off_by", "Administrator")

		self.assertEqual(course_plan.started_learners(self.course), ["Administrator"])
		self.assertRaises(frappe.ValidationError, course_plan.apply_plan, self.course, _plan())
		self.assertEqual(frappe.db.get_value("LMS Enrollment", enrollment, "signed_off_by"), "Administrator")

	# Guards a plan locked by no one in the learner list: progress left by someone no longer enrolled.
	def test_only_learners_enrolled_now_lock_the_plan(self):
		self._progress(self._user("plan.gone@example.com"))
		self.assertFalse(course_plan.has_started(self.course))

		learner = self._user("plan.learner3@example.com")
		enrollment = self._enroll(learner)
		self._progress(learner)
		self.assertEqual(course_plan.started_learners(self.course), [learner])

		# Removed from the course, their progress goes with them.
		# nosemgrep: lms-unjustified-ignore-permissions - test setup acting as the system, not a user
		frappe.delete_doc("LMS Enrollment", enrollment, force=True, ignore_permissions=True)
		self.assertFalse(frappe.db.exists("LMS Course Progress", {"course": self.course, "member": learner}))
		self.assertFalse(course_plan.has_started(self.course))

	def test_a_started_course_shows_a_failed_rebuild(self):
		learner = self._user("plan.learner2@example.com")
		self._enroll(learner)
		self._progress(learner)
		self.assertRaisesRegex(
			frappe.ValidationError, "Learners have started", course_plan.draft, self.course
		)
		frappe.db.set_value("LMS Course", self.course, "draft_error", "The plan did not come through.")
		shown = api.get_ai_course(self.course)
		self.assertTrue(shown["started"])
		self.assertEqual(shown["draft_error"], "The plan did not come through.")
