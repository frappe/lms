# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
import frappe.client
from frappe.permissions import add_permission

from lms.lms.api import get_announcements
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_batch_details, get_batches, get_program_details, get_programs
from lms.patches.v2_0.revoke_learner_document_read import revoke


class TestBatchAndProgramRead(BaseTestUtils):
	"""Staff read the documents; learners get the same pages through LMS methods."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.student, cls.visitor = (
			cls._create_user(f"bpr-{n}-{hash}@example.com", "Bea", "Read", ["LMS Student"]).name for n in "ab"
		)
		cls.instructor = cls._create_user(
			f"bpr-instr-{hash}@example.com", "Ivy", "Instr", ["Course Creator", "Batch Evaluator"]
		).name
		cls._create_evaluator(cls.instructor)
		cls.title = f"Batch Read {hash}"
		cls.course = cls._create_course(f"Batch Read {hash}", instructor=cls.instructor).name
		cls.batch = cls._create_batch(
			cls.course, instructor=cls.instructor, title=cls.title, evaluator=cls.instructor
		).name
		cls._create_batch_enrollment(cls.student, cls.batch)
		cls.program = (
			frappe.get_doc(
				{
					"doctype": "LMS Program",
					"title": f"Program Read {hash}",
					"published": 1,
					"program_courses": [{"course": cls.course}],
					"program_members": [{"member": cls.student}],
				}
			)
			.insert()
			.name
		)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_learners_do_not_read_the_documents(self):
		for user in (self.student, self.visitor):
			frappe.set_user(user)
			for doctype, name in (("LMS Batch", self.batch), ("LMS Program", self.program)):
				with self.subTest(user=user, doctype=doctype):
					self.assertRaises(frappe.PermissionError, frappe.client.get, doctype, name)
					self.assertRaises(frappe.PermissionError, frappe.client.get_list, doctype)

	def test_a_site_that_gives_learners_read_back_still_hides_them(self):
		for doctype, name in (("LMS Batch", self.batch), ("LMS Program", self.program)):
			add_permission(doctype, "LMS Student", 0)
			for user in (self.student, self.visitor):
				frappe.set_user(user)
				with self.subTest(user=user, doctype=doctype):
					self.assertRaises(frappe.PermissionError, frappe.client.get, doctype, name)
					self.assertEqual(frappe.client.get_list(doctype), [])
			frappe.set_user("Administrator")
			frappe.clear_cache(doctype=doctype)

	def test_the_learner_pages_still_answer(self):
		for user in (self.student, self.visitor):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertEqual(get_batch_details(self.batch).name, self.batch)
				self.assertIn(self.batch, [row.name for row in get_batches({"title": self.title})])
				self.assertEqual(get_program_details(self.program).name, self.program)
				self.assertTrue(any(get_programs().values()))
		frappe.set_user(self.student)
		self.assertEqual(get_announcements(self.batch), [])

	def test_the_patch_removes_a_sites_own_learner_row(self):
		rows = {"parent": "LMS Batch", "role": "LMS Student", "permlevel": 0}
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		frappe.get_doc(
			{"doctype": "Custom DocPerm", "parenttype": "DocType", "parentfield": "permissions", "read": 1}
			| rows
		).insert(ignore_permissions=True)
		revoke(["LMS Batch", "LMS Program"])
		self.assertFalse(frappe.db.exists("Custom DocPerm", rows))
