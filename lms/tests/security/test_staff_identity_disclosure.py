# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""Staff name each other by username. A Course Creator or Batch Evaluator never gets
another user's user ID, which is their email for users created before Frappe v17, from the
staff picker, and sets instructors by username. REST reads of the instructor rows are
in test_permission_matrix.test_instructor_rows_reach_only_moderators."""

import frappe
import frappe.client
from frappe.desk.search import search_link

from lms.lms.doctype.lms_batch.lms_batch import get_batch_details
from lms.lms.doctype.lms_course.lms_course import get_course_details
from lms.lms.people import search_users_by_role
from lms.lms.test_helpers import BaseTestUtils

EVALUATOR_QUERY = "lms.lms.doctype.course_evaluator.course_evaluator.search_evaluators"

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
		cls.other_course = cls._create_course(
			f"Staff Identity {frappe.generate_hash(length=6)}", instructor=cls.author.name
		).name
		frappe.db.set_value("LMS Course", cls.other_course, "published", 1)
		cls.evaluator = cls._create_user_with_other_email("Eve", ["Batch Evaluator"])
		cls._create_evaluator(cls.evaluator.name)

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

	def test_the_evaluator_picker_names_evaluators_by_username(self):
		frappe.set_user(self.other_creator.name)
		rows = search_link("Course Evaluator", self.evaluator.username, query=EVALUATOR_QUERY)
		self.assertEqual(
			[(row["value"], row["description"]) for row in rows],
			[(self.evaluator.username, self.evaluator.full_name)],
		)
		for identifier in self.identifiers(self.evaluator):
			with self.subTest(identifier=identifier):
				self.assertEqual(search_link("Course Evaluator", identifier, query=EVALUATOR_QUERY), [])

	def test_staff_cannot_list_evaluator_records_named_by_user_id(self):
		frappe.set_user(self.other_creator.name)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_list("Course Evaluator")

	def test_an_author_sets_the_course_evaluator_by_username(self):
		frappe.set_user(self.author.name)
		frappe.client.set_value("LMS Course", self.course, {"evaluator_username": self.evaluator.username})
		self.assertEqual(get_course_details(self.course)["evaluator"]["username"], self.evaluator.username)
		with self.assertRaises(frappe.ValidationError):
			frappe.client.set_value(
				"LMS Course", self.course, {"evaluator_username": self.co_author.username}
			)
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "evaluator"), self.evaluator.name)

	def test_a_batch_course_takes_its_evaluator_by_username(self):
		frappe.set_user(self.author.name)
		frappe.client.insert(
			{
				"doctype": "Batch Course",
				"parent": self.batch,
				"parenttype": "LMS Batch",
				"parentfield": "courses",
				"course": self.other_course,
				"evaluator_username": self.evaluator.username,
			}
		)
		courses = get_batch_details(self.batch).courses
		evaluator = next(row.evaluator for row in courses if row.course == self.other_course)
		self.assertEqual(set(evaluator), {"username", "full_name", "user_image"})
		self.assertEqual(evaluator.username, self.evaluator.username)
		frappe.set_user("Administrator")
		self.assertEqual(
			frappe.db.get_value(
				"Batch Course", {"parent": self.batch, "course": self.other_course}, "evaluator"
			),
			self.evaluator.name,
		)

	def test_a_program_takes_members_by_username(self):
		"""Only Moderators read the member's user ID; a save without it keeps the rows."""
		frappe.set_user(self.author.name)
		program = frappe.client.insert(
			{
				"doctype": "LMS Program",
				"title": f"Staff Identity {frappe.generate_hash(length=6)}",
				"program_members": [{"member_username": self.co_author.username}],
			}
		)
		program = frappe.client.get("LMS Program", program["name"])
		self.assertNotIn("member", program["program_members"][0])
		program["program_members"].append({"member_username": self.other_creator.username})
		frappe.client.save(program)
		frappe.set_user("Administrator")
		members = frappe.get_all(
			"LMS Program Member",
			{"parent": program["name"]},
			["member", "full_name"],
			order_by="idx asc",
		)
		self.assertEqual(
			members,
			[
				{"member": self.co_author.name, "full_name": self.co_author.full_name},
				{"member": self.other_creator.name, "full_name": self.other_creator.full_name},
			],
		)

	def test_a_quiz_submission_carries_the_learner_photo(self):
		frappe.db.set_value("User", self.co_author.name, "user_image", "/files/cora.png")
		submission = frappe.get_doc({"doctype": "LMS Quiz Submission", "member": self.co_author.name})
		self.assertEqual(submission.as_dict()["member_image"], "/files/cora.png")

	def stored_instructors(self, doctype: str, name: str) -> list[str]:
		return frappe.get_all(
			"Course Instructor",
			{"parent": name, "parenttype": doctype},
			pluck="instructor",
			order_by="idx asc",
		)
