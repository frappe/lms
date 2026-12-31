# Copyright (c) 2026, FOSS United and Contributors
# See license.txt
"""The /lms shell renders for every visitor, Guest included, before the SPA has
asked anything. What it puts into the page is readable without any permission."""

import frappe

from lms.lms.api import get_meta_info, update_meta_info
from lms.lms.test_helpers import BaseTestUtils
from lms.www._lms import get_boot, get_meta, get_meta_from_document


class TestShellMetaScope(BaseTestUtils):
	"""An unpublished course or batch is authoring-only, so its title, description
	and image stay out of the meta tags for anyone who cannot author or attend it."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.author = cls._create_user(f"meta-author-{hash}@example.com", "Meta", "Author", ["Course Creator"])
		cls.other_author = cls._create_user(
			f"meta-other-{hash}@example.com", "Other", "Author", ["Course Creator"]
		)
		cls.moderator = cls._create_user(f"meta-mod-{hash}@example.com", "Meta", "Mod", ["Moderator"])
		cls.student = cls._create_user(f"meta-stud-{hash}@example.com", "Meta", "Stud", ["LMS Student"])
		cls.enrolled = cls._create_user(f"meta-enr-{hash}@example.com", "Meta", "Enr", ["LMS Student"])

		cls.draft = cls._create_course(f"Meta Draft {hash}", instructor=cls.author.name)
		frappe.db.set_value("LMS Course", cls.draft.name, "published", 0)
		cls.live = cls._create_course(f"Meta Live {hash}", instructor=cls.author.name)
		cls._create_enrollment(cls.enrolled.name, cls.draft.name)

		cls.draft_batch = cls._make_batch(f"Meta Draft Batch {hash}", 0)
		cls.live_batch = cls._make_batch(f"Meta Live Batch {hash}", 1)
		cls._create_batch_enrollment(cls.enrolled.name, cls.draft_batch.name)

	@classmethod
	def _make_batch(cls, title, published):
		batch = frappe.new_doc("LMS Batch")
		batch.update(
			{
				"title": title,
				"published": published,
				"start_date": "2026-01-01",
				"end_date": "2026-12-31",
				"start_time": "10:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"description": "description",
				"batch_details": f"{title} details",
				"instructors": [{"instructor": cls.author.name}],
			}
		)
		batch.save()
		return batch

	def meta_as(self, user, app_path):
		frappe.set_user(user)
		try:
			return get_meta_from_document(app_path) or {}
		finally:
			frappe.set_user("Administrator")

	def draft_paths(self):
		return {
			f"courses/{self.draft.name}": self.draft.title,
			f"batches/{self.draft_batch.name}": self.draft_batch.title,
			f"batches/details/{self.draft_batch.name}": self.draft_batch.title,
		}

	def test_a_draft_renders_no_meta_for_guest_or_an_unrelated_user(self):
		"""Draft titles reached the meta tags since #1414.
		Added for audit finding #78 on branch fix/draft-and-guest-disclosure."""
		for user in ("Guest", self.student.name, self.other_author.name):
			for path, title in self.draft_paths().items():
				with self.subTest(user=user, path=path):
					meta = self.meta_as(user, path)
					self.assertNotIn(title, str(meta))
					self.assertFalse(meta.get("description"))

	def test_a_draft_still_renders_for_its_author_moderator_and_learner(self):
		for user in (self.author.name, self.moderator.name, self.enrolled.name):
			for path, title in self.draft_paths().items():
				with self.subTest(user=user, path=path):
					self.assertEqual(self.meta_as(user, path).get("title"), title)

	def test_a_published_course_and_batch_still_render_for_guest(self):
		self.assertEqual(self.meta_as("Guest", f"courses/{self.live.name}").get("title"), self.live.title)
		for path in (f"batches/{self.live_batch.name}", f"batches/details/{self.live_batch.name}"):
			with self.subTest(path=path):
				self.assertEqual(self.meta_as("Guest", path).get("title"), self.live_batch.title)

	def page_meta_as(self, user, app_path):
		"""The whole meta dict the page renders, route tags and site defaults included."""
		frappe.set_user(user)
		try:
			return get_meta(app_path, "Learning", None)
		finally:
			frappe.set_user("Administrator")

	def _tag(self, route_type, name):
		tag = f"tag-{frappe.generate_hash(length=6)}"
		update_meta_info(route_type, name, [{"key": "description", "value": tag}])
		return tag

	def test_route_tags_render_only_where_the_page_does(self):
		for route_type, draft, live in (
			("courses", self.draft.name, self.live.name),
			("batches", self.draft_batch.name, self.live_batch.name),
		):
			with self.subTest(route_type=route_type):
				tag = self._tag(route_type, draft)
				for user in ("Guest", self.student.name):
					for path in (f"{route_type}/{draft}", f"{route_type.title()}/{draft}"):
						self.assertNotIn(tag, str(self.page_meta_as(user, path)))
				self.assertIn(tag, str(self.page_meta_as(self.enrolled.name, f"{route_type}/{draft}")))
				tag = self._tag(route_type, live)
				self.assertIn(tag, str(self.page_meta_as("Guest", f"{route_type}/{live}")))

	def test_a_page_without_meta_of_its_own_keeps_its_stored_tags(self):
		tag = f"tag-{frappe.generate_hash(length=6)}"
		row = {
			"doctype": "Website Meta Tag",
			"parent": "programs/a-program",
			"key": "description",
			"value": tag,
		}
		frappe.get_doc({**row, "parenttype": "Website Route Meta", "parentfield": "meta_tags"}).db_insert()
		self.assertIn(tag, str(self.page_meta_as("Guest", "programs/a-program")))

	def test_a_guest_gets_only_the_site_defaults_when_guest_access_is_off(self):
		tag = self._tag("courses", self.live.name)
		frappe.db.set_single_value("LMS Settings", "allow_guest_access", 0)
		path = f"courses/{self.live.name}"
		meta = self.page_meta_as("Guest", path)
		self.assertEqual(meta["title"], "Learning")
		self.assertNotIn(tag, str(meta))
		self.assertEqual(self.page_meta_as(self.student.name, path)["title"], self.live.title)

	def test_a_profile_renders_for_lms_users_and_only_while_enabled(self):
		path = f"user/{frappe.db.get_value('User', self.author.name, 'username')}"
		self.assertFalse(self.meta_as("Guest", path))
		self.assertEqual(self.meta_as(self.student.name, path)["title"], "Meta Author")
		frappe.db.set_value("User", self.author.name, "enabled", 0)
		self.assertFalse(self.meta_as(self.student.name, path))

	def test_a_quiz_and_an_assignment_render_for_those_who_may_open_them(self):
		quiz = self._create_quiz([], title=f"Meta Quiz {frappe.generate_hash(length=6)}")
		assignment = self._create_assignment(title=f"Meta Assignment {frappe.generate_hash(length=6)}")
		for path, title in (
			(f"quizzes/{quiz.name}", quiz.title),
			(f"assignments/edit/{assignment.name}", assignment.title),
		):
			with self.subTest(path=path):
				for user in ("Guest", self.student.name):
					self.assertFalse(self.meta_as(user, path))
				self.assertEqual(self.meta_as(self.moderator.name, path)["title"], title)

	def test_stored_tags_are_listed_only_for_the_pages_editors(self):
		for route_type, name in (("courses", self.draft.name), ("batches", self.draft_batch.name)):
			with self.subTest(route_type=route_type):
				tag = self._tag(route_type, name)
				for user in (self.student.name, self.other_author.name):
					frappe.set_user(user)
					self.assertEqual(get_meta_info(route_type, name), [])
				for user in (self.author.name, self.moderator.name):
					frappe.set_user(user)
					self.assertEqual([row.value for row in get_meta_info(route_type, name)], [tag])
				frappe.set_user("Administrator")


class TestShellBoot(BaseTestUtils):
	"""Core withholds the framework version from Guest (/api/method/version needs a
	login); the shell must not hand it out either. The SPA never reads it."""

	def test_the_boot_carries_no_framework_version(self):
		"""The boot carried frappe.__version__ to Guest since #1479.
		Added for audit finding #90 on branch fix/draft-and-guest-disclosure."""
		for user in ("Guest", "Administrator"):
			frappe.set_user(user)
			try:
				boot = get_boot()
			finally:
				frappe.set_user("Administrator")
			with self.subTest(user=user):
				self.assertNotIn("frappe_version", boot)
				self.assertNotIn(frappe.__version__, boot.values())
