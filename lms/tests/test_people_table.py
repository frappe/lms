# Copyright (c) 2026, Frappe and Contributors
# See license.txt
"""People is the one structure Desk and the LMS edit. The hidden instructor and evaluator
fields follow it, and the default evaluator is the first Grader who can still grade."""

import frappe

from lms.lms.people import EDITOR, GRADER
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.user import set_course_evaluator
from lms.patches.v2_0 import derive_default_evaluators


class TestPeopleTable(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.suffix = suffix = frappe.generate_hash(length=6)
		cls.editor = cls._create_user(f"pt-editor-{suffix}@example.com", "Pt", "Editor", ["Course Creator"])
		cls.first = cls._create_user(f"pt-first-{suffix}@example.com", "Pt", "First", ["Batch Evaluator"])
		cls.second = cls._create_user(f"pt-second-{suffix}@example.com", "Pt", "Second", ["Batch Evaluator"])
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

	def test_desk_shows_people_and_hides_the_derived_fields(self):
		for doctype, derived in (
			("LMS Course", ("instructors", "evaluator")),
			("LMS Batch", ("instructors",)),
		):
			meta = frappe.get_meta(doctype)
			self.assertFalse(meta.get_field("people").hidden, doctype)
			for fieldname in derived:
				field = meta.get_field(fieldname)
				self.assertTrue(field.hidden and not field.reqd, (doctype, fieldname))
		self.assertTrue(frappe.get_meta("Batch Course").get_field("evaluator").hidden)

	def test_the_first_grader_is_the_default_evaluator(self):
		for doc in (self.course, self.batch):
			with self.subTest(doctype=doc.doctype):
				people = [(self.editor.name, EDITOR), (self.first.name, GRADER), (self.second.name, GRADER)]
				doc = self.set_people(doc, people)
				self.assertEqual([row.instructor for row in doc.instructors], [self.editor.name])
				self.assertEqual(default_evaluators(doc), {self.first.name})

				doc = self.set_people(doc, [people[0], people[2], people[1]])
				self.assertEqual(default_evaluators(doc), {self.second.name})

	def test_a_course_or_batch_needs_an_editor(self):
		for doc in (self.course, self.batch):
			with self.subTest(doctype=doc.doctype), self.assertRaises(frappe.MandatoryError):
				self.set_people(doc, [(self.first.name, GRADER)])

	def test_ignore_mandatory_still_skips_the_editor_check(self):
		doc = self.set_people(self.course, [(self.first.name, GRADER)], ignore_mandatory=True)
		self.assertEqual(doc.instructors, [])
		self.set_people(self.course, [(self.editor.name, EDITOR)])

	def test_a_writer_setting_the_batch_course_evaluator_makes_them_the_first_grader(self):
		batch = self.set_people(self.batch, [(self.editor.name, EDITOR), (self.first.name, GRADER)])
		self._create_evaluator(self.second.name)
		batch.courses[0].evaluator = self.second.name
		batch.save()
		graders = [row.member for row in batch.people if row.role == GRADER]
		self.assertEqual(graders, [self.second.name, self.first.name])
		self.assertEqual(default_evaluators(batch), {self.second.name})

	def test_adding_a_course_brings_its_graders_and_the_batch_can_remove_them(self):
		self.set_people(self.course, [(self.editor.name, EDITOR), (self.first.name, GRADER)])
		batch = self._create_batch(
			self.course.name, instructor=self.editor.name, title=f"Brings {self.suffix}", evaluator=None
		)
		self.assertIn((self.first.name, GRADER), [(row.member, row.role) for row in batch.people])

		batch = self.set_people(batch, [(self.editor.name, EDITOR), (self.second.name, GRADER)])
		graders = [row.member for row in batch.people if row.role == GRADER]
		self.assertEqual(graders, [self.second.name])

	def test_a_revoked_grader_is_skipped_and_not_given_the_role_back(self):
		revoked = self._create_user(
			f"pt-revoked-{self.suffix}@example.com", "Pt", "Revoked", ["Batch Evaluator"]
		)
		people = [(self.editor.name, EDITOR), (revoked.name, GRADER), (self.first.name, GRADER)]
		docs = [self.set_people(doc, people) for doc in (self.course, self.batch)]
		self.assertEqual(default_evaluators(docs[0]), {revoked.name})

		set_course_evaluator(revoked.name, False)
		for doc in docs:
			doc.reload()
			self.assertEqual(default_evaluators(doc), {self.first.name}, doc.doctype)

		self.set_people(self.course, people)
		self.assertEqual(frappe.db.get_value("LMS Course", self.course.name, "evaluator"), self.first.name)
		self.assertFalse(frappe.db.exists("Has Role", {"parent": revoked.name, "role": "Batch Evaluator"}))

	def test_deleting_the_default_evaluator_moves_to_the_next_grader(self):
		people = [(self.editor.name, EDITOR), (self.second.name, GRADER), (self.first.name, GRADER)]
		docs = [self.set_people(doc, people) for doc in (self.course, self.batch)]
		frappe.delete_doc("Course Evaluator", self.second.name)
		for doc in docs:
			doc.reload()
			self.assertEqual(default_evaluators(doc), {self.first.name}, doc.doctype)

	def test_a_moderator_grades_only_with_the_batch_evaluator_role(self):
		moderator = self._create_user(f"pt-moderator-{self.suffix}@example.com", "Pt", "Mod", ["Moderator"])
		people = [(self.editor.name, EDITOR), (moderator.name, GRADER)]
		with self.assertRaises(frappe.ValidationError):
			self.set_people(self.course, people)

		frappe.get_doc("User", moderator.name).add_roles("Batch Evaluator")
		self.assertEqual(self.set_people(self.course, people).evaluator, moderator.name)

	def test_the_patch_sets_the_first_grader_on_records_not_saved_since(self):
		people = [(self.editor.name, EDITOR), (self.first.name, GRADER), (self.second.name, GRADER)]
		self.set_people(self.course, people)
		self.set_people(self.batch, people)
		self._create_evaluator(self.second.name)
		frappe.db.set_value("LMS Course", self.course.name, "evaluator", self.second.name)
		frappe.db.set_value("Batch Course", {"parent": self.batch.name}, "evaluator", self.second.name)

		derive_default_evaluators.execute()

		for doc in (self.course, self.batch):
			doc.reload()
			self.assertEqual(default_evaluators(doc), {self.first.name}, doc.doctype)


def default_evaluators(doc) -> set:
	if doc.doctype == "LMS Course":
		return {doc.evaluator}
	return {row.evaluator for row in doc.courses}
