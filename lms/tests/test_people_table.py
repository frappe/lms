# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""People is the one structure Desk and the LMS edit, and the only record of who grades.
The hidden instructors field follows it."""

from unittest.mock import patch

import frappe

from lms.lms.people import EDITOR, GRADER, get_active_graders
from lms.lms.roles import Member, Role
from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0 import move_evaluator_fields_to_people


class TestPeopleTable(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.suffix = suffix = frappe.generate_hash(length=6)
		cls.editor = cls._create_user(f"pt-editor-{suffix}@example.com", "Pt", "Editor", ["LMS Instructor"])
		cls.first = cls._create_user(f"pt-first-{suffix}@example.com", "Pt", "First", ["LMS Evaluator"])
		cls.second = cls._create_user(f"pt-second-{suffix}@example.com", "Pt", "Second", ["LMS Evaluator"])
		cls.course = cls._create_course(f"People Table {suffix}", instructor=cls.editor.name)
		cls.batch = cls._create_batch(
			cls.course.name, instructor=cls.editor.name, title=f"People Table {suffix}", evaluator=None
		)

	def set_people(self, doc, rows, **flags):
		doc.reload()
		doc.flags.update(flags)
		doc.set("people", [{"member": member, "role": role} for member, role in rows])
		doc.save()
		return doc

	def test_desk_shows_people_and_hides_the_instructors(self):
		for doctype in ("LMS Course", "LMS Batch"):
			meta = frappe.get_meta(doctype)
			self.assertFalse(meta.get_field("people").hidden, doctype)
			field = meta.get_field("instructors")
			self.assertTrue(field.hidden and not field.reqd, doctype)
		self.assertIsNone(frappe.get_meta("LMS Course").get_field("evaluator"))
		self.assertIsNone(frappe.get_meta("Batch Course").get_field("evaluator"))

	def test_graders_are_booked_in_people_order(self):
		for doc in (self.course, self.batch):
			with self.subTest(doctype=doc.doctype):
				people = [(self.editor.name, EDITOR), (self.first.name, GRADER), (self.second.name, GRADER)]
				doc = self.set_people(doc, people)
				self.assertEqual([row.instructor for row in doc.instructors], [self.editor.name])
				self.assertEqual(self.active_graders(doc), [self.first.name, self.second.name])

				doc = self.set_people(doc, [people[0], people[2], people[1]])
				self.assertEqual(self.active_graders(doc), [self.second.name, self.first.name])

	def active_graders(self, doc):
		course, batch = (doc.name, None) if doc.doctype == "LMS Course" else (None, doc.name)
		return get_active_graders(course, batch)

	def test_a_course_or_batch_needs_an_editor(self):
		for doc in (self.course, self.batch):
			with self.subTest(doctype=doc.doctype), self.assertRaises(frappe.MandatoryError):
				self.set_people(doc, [(self.first.name, GRADER)])

	def test_ignore_mandatory_still_skips_the_editor_check(self):
		doc = self.set_people(self.course, [(self.first.name, GRADER)], ignore_mandatory=True)
		self.assertEqual(doc.instructors, [])
		self.set_people(self.course, [(self.editor.name, EDITOR)])

	def test_a_revoked_grader_is_skipped_and_not_given_the_role_back(self):
		revoked = self._create_user(
			f"pt-revoked-{self.suffix}@example.com", "Pt", "Revoked", ["LMS Evaluator"]
		)
		people = [(self.editor.name, EDITOR), (revoked.name, GRADER), (self.first.name, GRADER)]
		self.set_people(self.course, people)
		Member(revoked.name).revoke(Role.EVALUATOR)
		self.set_people(self.course, people)
		self.assertEqual(get_active_graders(self.course.name), [self.first.name])
		self.assertFalse(frappe.db.exists("Has Role", {"parent": revoked.name, "role": "LMS Evaluator"}))

	def test_a_moderator_grades_only_with_the_evaluator_role(self):
		moderator = self._create_user(f"pt-moderator-{self.suffix}@example.com", "Pt", "Mod", ["Moderator"])
		people = [(self.editor.name, EDITOR), (moderator.name, GRADER)]
		with self.assertRaises(frappe.ValidationError):
			self.set_people(self.course, people)

		frappe.get_doc("User", moderator.name).add_roles("LMS Evaluator")
		self.set_people(self.course, people)
		self.assertEqual(get_active_graders(self.course.name), [moderator.name])

	def test_the_patch_makes_a_course_evaluator_a_grader_only_of_a_paid_certificate(self):
		free = self._create_course(f"People Table Free {self.suffix}", instructor=self.editor.name).name
		rows = [(self.course.name, self.first.name, 1), (free, self.second.name, 0)]
		real_sql = frappe.db.sql

		def sql(query, *args, **kwargs):
			return rows if "from `tabLMS Course`" in query else real_sql(query, *args, **kwargs)

		with (
			patch.object(
				frappe.db, "has_column", side_effect=lambda doctype, _column: doctype == "LMS Course"
			),
			patch.object(frappe.db, "sql", side_effect=sql),
		):
			move_evaluator_fields_to_people.execute()

		self.assertIn(self.first.name, get_active_graders(self.course.name))
		self.assertEqual(get_active_graders(free), [])

	def test_the_patch_turns_old_evaluator_values_into_grader_rows(self):
		if not frappe.db.has_column("LMS Course", "evaluator"):
			self.skipTest("a site created after the fields were removed has no old column")
		self.set_people(self.course, [(self.editor.name, EDITOR), (self.first.name, GRADER)])
		self.set_people(self.batch, [(self.editor.name, EDITOR)])
		frappe.db.sql(
			"update `tabLMS Course` set evaluator = %s, paid_certificate = 1 where name = %s",
			(self.second.name, self.course.name),
		)
		frappe.db.sql(
			"update `tabBatch Course` set evaluator = %s where parent = %s",
			(self.second.name, self.batch.name),
		)

		move_evaluator_fields_to_people.execute()
		move_evaluator_fields_to_people.execute()

		self.assertEqual(get_active_graders(self.course.name), [self.first.name, self.second.name])
		self.assertEqual(get_active_graders(None, self.batch.name), [self.second.name])
