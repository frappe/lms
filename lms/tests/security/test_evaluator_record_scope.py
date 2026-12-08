# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, getdate, nowdate

from lms.lms.test_helpers import BaseTestUtils


class TestEvaluatorRecordScope(BaseTestUtils):
	"""A Batch Evaluator reaches the enrolments, evaluation requests and unpublished
	certificates of the batches they evaluate, and the requests and certificates
	that name them. The role alone reaches none of them."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		suffix = frappe.generate_hash(length=6)
		instructor = cls._create_user(f"ers-instr-{suffix}@example.com", "Ivy", "Instr", ["Course Creator"])
		cls.batch_evaluator = cls._create_user(
			f"ers-batch-{suffix}@example.com", "Bea", "Batch", ["Batch Evaluator"]
		).name
		cls.request_evaluator = cls._create_user(
			f"ers-request-{suffix}@example.com", "Rae", "Request", ["Batch Evaluator"]
		).name
		cls.bystander = cls._create_user(
			f"ers-role-{suffix}@example.com", "Rob", "Role", ["Batch Evaluator"]
		).name
		cls._require_no_moderators(cls.batch_evaluator, cls.request_evaluator, cls.bystander)
		for evaluator in (cls.batch_evaluator, cls.request_evaluator):
			cls._create_evaluator(evaluator)

		cls.student = cls._create_user(f"ers-stud-{suffix}@example.com", "Sam", "Stud", ["LMS Student"]).name
		cls.course = cls._create_course(f"ERS Course {suffix}", instructor=instructor.name).name
		cls.batch = cls._create_batch(suffix, instructor.name)
		cls.enrollment = cls._create_batch_enrollment(cls.student, cls.batch).name

		cls.batch_request = cls._request(1, batch_name=cls.batch)
		frappe.db.set_value("LMS Certificate Request", cls.batch_request, "status", "Completed")
		cls.named_request = cls._request(2, evaluator=cls.request_evaluator)

		cls.named_certificate = cls._unpublished_certificate(evaluator=cls.request_evaluator)
		cls.batch_certificate = cls._unpublished_certificate(batch_name=cls.batch)

	@classmethod
	def _create_batch(cls, suffix, instructor):
		batch = frappe.get_doc(
			{
				"doctype": "LMS Batch",
				"title": f"ERS Batch {suffix}",
				"start_date": nowdate(),
				"end_date": add_days(nowdate(), 30),
				"start_time": "09:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"published": 1,
				"description": "Evaluator scope batch",
				"batch_details": "Evaluator scope batch",
				"instructors": [{"instructor": instructor}],
				"courses": [{"course": cls.course, "evaluator": cls.batch_evaluator}],
			}
		)
		batch.insert()
		return batch.name

	@classmethod
	def _request(cls, day_offset, **fields):
		# Before the evaluators' unavailable window (today + 5..12).
		date = add_days(getdate(), day_offset)
		request = frappe.get_doc(
			{
				"doctype": "LMS Certificate Request",
				"course": cls.course,
				"member": cls.student,
				"date": date,
				"day": getdate(date).strftime("%A"),
				"start_time": "10:00:00",
				"end_time": "10:30:00",
				**fields,
			}
		)
		return request.insert().name

	@classmethod
	def _unpublished_certificate(cls, **values):
		certificate = frappe.get_doc(
			{
				"doctype": "LMS Certificate",
				"course": cls.course,
				"member": cls.student,
				"issue_date": nowdate(),
				"template": cls._create_certificate(cls.course, cls.student).template,
			}
		)
		certificate.name = frappe.generate_hash(length=10)
		certificate.db_insert()
		frappe.db.set_value("LMS Certificate", certificate.name, {"published": 0, **values})
		return certificate.name

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def reaches(self, user, doctype, name, ptype="read"):
		listed = set(frappe.get_list(doctype, pluck="name", limit=0, user=user))
		return frappe.has_permission(doctype, ptype, name, user=user), name in listed

	def test_the_batch_evaluator_reaches_its_enrollments(self):
		self.assertEqual(
			self.reaches(self.batch_evaluator, "LMS Batch Enrollment", self.enrollment), (True, True)
		)
		self.assertTrue(
			frappe.has_permission(
				"LMS Batch Enrollment", "delete", self.enrollment, user=self.batch_evaluator
			)
		)

	def test_the_batch_evaluator_reaches_its_requests_and_certificates(self):
		for doctype, name in (
			("LMS Certificate Request", self.batch_request),
			("LMS Certificate", self.batch_certificate),
		):
			self.assertEqual(self.reaches(self.batch_evaluator, doctype, name), (True, True), doctype)

	def test_the_evaluator_a_request_names_reaches_it(self):
		request = ("LMS Certificate Request", self.named_request)
		self.assertEqual(self.reaches(self.request_evaluator, *request), (True, True))
		# A certificate's `evaluator` is a label: it outlives a reassignment and batch staff pick it.
		certificate = ("LMS Certificate", self.named_certificate)
		self.assertEqual(self.reaches(self.request_evaluator, *certificate), (False, False))

	def test_the_requests_evaluator_updates_its_status(self):
		frappe.set_user(self.request_evaluator)
		request = frappe.get_doc("LMS Certificate Request", self.named_request)
		request.status = "Cancelled"
		request.save()
		frappe.set_user("Administrator")
		self.assertEqual(
			frappe.db.get_value("LMS Certificate Request", self.named_request, "status"), "Cancelled"
		)

	def test_the_role_alone_reaches_none_of_them(self):
		for doctype, name in (
			("LMS Batch Enrollment", self.enrollment),
			("LMS Certificate Request", self.batch_request),
			("LMS Certificate Request", self.named_request),
			("LMS Certificate", self.named_certificate),
			("LMS Certificate", self.batch_certificate),
		):
			self.assertEqual(self.reaches(self.bystander, doctype, name), (False, False), doctype)

	def test_another_evaluator_cannot_book_for_the_learner(self):
		frappe.set_user(self.bystander)
		with self.assertRaises(frappe.PermissionError):
			self._request(3, evaluator=self.bystander)

	def test_a_published_certificate_stays_public(self):
		frappe.db.set_value("LMS Certificate", self.named_certificate, "published", 1)
		self.assertEqual(
			self.reaches(self.bystander, "LMS Certificate", self.named_certificate), (True, True)
		)
