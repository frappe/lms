# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
import frappe.client

from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import enroll_in_batch


class TestUnpublishedBatchEnrollment(BaseTestUtils):
	"""A learner enrolls themselves only in a batch they can see."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.student = cls._create_user(f"ube-{hash}@example.com", "Una", "Listed", ["LMS Student"]).name
		cls.instructor = cls._create_user(
			f"ube-instr-{hash}@example.com", "Ivy", "Instr", ["Course Creator", "Batch Evaluator"]
		).name
		cls._create_evaluator(cls.instructor)
		cls.course = cls._create_course(f"Unpublished Batch {hash}", instructor=cls.instructor).name
		cls.batch = cls._create_batch(
			cls.course, instructor=cls.instructor, title=f"Unpublished {hash}", evaluator=cls.instructor
		).name
		frappe.db.set_value("LMS Batch", cls.batch, {"published": 0, "allow_self_enrollment": 1})

	def _is_enrolled(self):
		return frappe.db.exists("LMS Batch Enrollment", {"batch": self.batch, "member": self.student})

	def _insert(self):
		frappe.client.insert({"doctype": "LMS Batch Enrollment", "batch": self.batch, "member": self.student})

	def test_a_learner_cannot_join_an_unpublished_batch(self):
		frappe.set_user(self.student)
		for paid in (0, 1):
			frappe.db.set_value("LMS Batch", self.batch, "paid_batch", paid)
			for enroll in (lambda: enroll_in_batch(self.batch), self._insert):
				with (
					self.subTest(paid=paid),
					self.assertRaisesRegex(frappe.ValidationError, "specified batch does not exist"),
				):
					enroll()
		self.assertFalse(self._is_enrolled())

	def test_staff_enroll_a_learner_before_it_is_published(self):
		frappe.set_user(self.instructor)
		self._insert()
		self.assertTrue(self._is_enrolled())
