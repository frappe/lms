# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
from frappe.utils import now_datetime, nowdate

from lms.lms.api import get_live_class_start_url
from lms.lms.dashboard.batch import get_batch_students
from lms.lms.doctype.lms_batch.lms_batch import get_batch_timetable
from lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment import send_confirmation_email
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_batch_chart_data, validate_batch_access


class TestBatchStaffScope(BaseTestUtils):
	"""A Batch Evaluator reaches only the batches they instruct or evaluate."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)

		def user(prefix, role):
			return cls._create_user(f"bss-{prefix}-{hash}@example.com", prefix, "Test", [role]).name

		cls.student, cls.other_student = user("s1", "LMS Student"), user("s2", "LMS Student")
		cls.instructor = user("instr", "Batch Evaluator")
		cls.evaluator = user("eval", "Batch Evaluator")
		cls.other_evaluator = user("eval2", "Batch Evaluator")
		cls._create_evaluator(cls.evaluator)
		cls._create_user("frappe@example.com", "Frappe", "Admin", ["Moderator", "Course Creator"])
		course = cls._create_course(f"Batch Staff {hash}").name
		cls.batch = cls._create_batch(
			course, instructor=cls.instructor, title=f"Batch Staff {hash}", evaluator=cls.evaluator
		).name
		cls.enrollment = cls._create_batch_enrollment(cls.student, cls.batch).name
		cls.feedback = cls._feedback(cls.student).insert().name
		cls.live_class = cls._insert_raw(
			"LMS Live Class",
			title="Class",
			batch_name=cls.batch,
			date=nowdate(),
			start_url="https://x.test/s",
		)
		cls.attendance = cls._insert_raw(
			"LMS Live Class Participant",
			live_class=cls.live_class,
			member=cls.student,
			joined_at=now_datetime(),
			left_at=now_datetime(),
			duration=5,
		)

	@classmethod
	def _insert_raw(cls, doctype, **fields):
		doc = frappe.new_doc(doctype)
		doc.update(fields)
		doc.set_new_name()
		doc.db_insert()
		return doc.name

	@classmethod
	def _feedback(cls, member):
		doc = frappe.new_doc("LMS Batch Feedback")
		return doc.update(
			{
				"batch": cls.batch,
				"member": member,
				"feedback": "Good",
				"content": 0.8,
				"instructors": 0.8,
				"value": 0.8,
			}
		)

	def _reach(self, user):
		"""doctype -> the ptypes `user` has on this batch's record, and whether it is listed."""
		frappe.set_user(user)
		reach = {}
		for doctype, name in (
			("LMS Batch Enrollment", self.enrollment),
			("LMS Batch Feedback", self.feedback),
			("LMS Live Class", self.live_class),
			("LMS Live Class Participant", self.attendance),
		):
			doc = frappe.get_doc(doctype, name)
			allowed = {ptype for ptype in ("read", "write", "delete") if doc.has_permission(ptype)}
			if frappe.get_list(doctype, {"name": name}):
				allowed.add("list")
			reach[doctype] = allowed
		return reach

	def test_batch_staff_reach_the_records(self):
		for user in (self.instructor, self.evaluator):
			with self.subTest(user=user):
				reach = self._reach(user)
				self.assertEqual(reach["LMS Batch Enrollment"], {"read", "write", "delete", "list"})
				self.assertEqual(reach["LMS Batch Feedback"], {"read", "list"})
				self.assertEqual(reach["LMS Live Class Participant"], {"read", "list"})
				self.assertLessEqual({"read", "list"}, reach["LMS Live Class"])

	def test_an_evaluator_of_another_batch_reaches_none(self):
		self.assertEqual(set().union(*self._reach(self.other_evaluator).values()), set())

	def test_staff_views_open_for_batch_staff_only(self):
		views = (
			lambda: get_batch_students(self.batch),
			lambda: get_batch_chart_data(self.batch),
			lambda: get_batch_timetable(self.batch),
			lambda: get_live_class_start_url(self.live_class),
			lambda: validate_batch_access(self.batch),
			lambda: send_confirmation_email(self.enrollment),
		)
		for i, view in enumerate(views):
			with self.subTest(view=i):
				frappe.set_user(self.evaluator)
				view()
				frappe.set_user(self.other_evaluator)
				with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
					view()

	def test_feedback_is_written_only_by_the_learner(self):
		self._create_batch_enrollment(self.other_student, self.batch)
		for user in (self.instructor, self.other_evaluator):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				self._feedback(self.other_student).insert()
		frappe.set_user(self.other_student)
		doc = self._feedback(self.other_student).insert()
		doc.feedback = "Great"
		doc.save()
		self.assertEqual(frappe.get_list("LMS Batch Feedback", pluck="name"), [doc.name])
