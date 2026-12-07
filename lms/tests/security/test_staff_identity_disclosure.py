# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""Staff name each other by username. A Course Creator or Batch Evaluator never gets
another user's user ID, which is their email on sites older than Frappe v17, from the
staff picker, and sets instructors by username. REST reads of the instructor rows are
in test_permission_matrix.test_instructor_rows_reach_only_moderators."""

import frappe
import frappe.client

from lms.lms.api import search_users_by_role
from lms.lms.test_helpers import BaseTestUtils

STAFF = ["Course Creator", "Batch Evaluator", "Moderator"]


class TestStaffIdentityDisclosure(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.author = cls._create_user_with_other_email("Ada", ["Course Creator"])
		cls.co_author = cls._create_user_with_other_email("Cora", ["Course Creator"])
		cls.other_creator = cls._create_user_with_other_email("Otto", ["Course Creator"])
		cls.course = cls._create_course(
			f"Staff Identity {frappe.generate_hash(length=6)}", instructor=cls.author.name
		).name
		frappe.db.set_value("LMS Course", cls.course, "published", 1)
		cls.batch = cls._create_batch(
			cls.course, instructor=cls.author.name, title=f"Staff Identity {cls.course}", evaluator=None
		).name

	def identifiers(self, user) -> set[str]:
		return {user.name, frappe.db.get_value("User", user.name, "email")}

	def test_the_staff_picker_names_people_by_username(self):
		frappe.set_user(self.other_creator.name)
		rows = search_users_by_role(txt=self.co_author.first_name, roles=STAFF, page_length=50)
		row = next(row for row in rows if row["value"] == self.co_author.username)
		self.assertEqual(set(row), {"value", "label", "description", "user_image"})
		self.assertEqual(row["label"], self.co_author.full_name)
		for row in rows:
			self.assertNotIn("@", row["value"])

	def test_the_staff_picker_matches_no_email_or_user_id(self):
		frappe.set_user(self.other_creator.name)
		for identifier in self.identifiers(self.co_author):
			with self.subTest(identifier=identifier):
				self.assertEqual(search_users_by_role(txt=identifier, roles=STAFF), [])
				self.assertEqual(search_users_by_role(roles=STAFF, names=[identifier]), [])
		picked = search_users_by_role(roles=STAFF, names=[self.co_author.username])
		self.assertEqual([row["value"] for row in picked], [self.co_author.username])

	def test_an_author_sets_instructors_by_username(self):
		frappe.set_user(self.author.name)
		usernames = [self.author.username, self.co_author.username]
		frappe.client.set_value("LMS Course", self.course, {"instructor_usernames": usernames})
		frappe.set_user("Administrator")
		self.assertEqual(
			self.stored_instructors("LMS Course", self.course), [self.author.name, self.co_author.name]
		)

	def test_a_new_course_takes_its_instructors_by_username(self):
		frappe.set_user(self.author.name)
		course = frappe.client.insert(
			{
				"doctype": "LMS Course",
				"title": f"By Username {frappe.generate_hash(length=6)}",
				"short_introduction": "Intro",
				"description": "Description",
				"instructor_usernames": [self.co_author.username, self.author.username],
			}
		)
		frappe.set_user("Administrator")
		self.assertEqual(
			self.stored_instructors("LMS Course", course["name"]), [self.co_author.name, self.author.name]
		)

	def test_a_batch_instructor_sets_instructors_by_username(self):
		frappe.set_user(self.author.name)
		usernames = [self.co_author.username, self.author.username]
		frappe.client.set_value("LMS Batch", self.batch, {"instructor_usernames": usernames})
		frappe.set_user("Administrator")
		self.assertEqual(
			self.stored_instructors("LMS Batch", self.batch), [self.co_author.name, self.author.name]
		)

	def test_instructors_take_usernames_only(self):
		frappe.set_user(self.author.name)
		for usernames in ([self.co_author.name], ["no-such-username"], self.co_author.username):
			with self.subTest(usernames=usernames), self.assertRaises(frappe.ValidationError):
				frappe.client.set_value("LMS Course", self.course, {"instructor_usernames": usernames})

	def stored_instructors(self, doctype: str, name: str) -> list[str]:
		return frappe.get_all(
			"Course Instructor",
			{"parent": name, "parenttype": doctype},
			pluck="instructor",
			order_by="idx asc",
		)
