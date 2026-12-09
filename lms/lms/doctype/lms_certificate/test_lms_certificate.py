# Copyright (c) 2021, FOSS United and Contributors
# See license.txt

import frappe
import frappe.client
from frappe.exceptions import FrappeTypeError
from frappe.utils import add_days, nowdate

from lms.lms.doctype.lms_certificate.lms_certificate import (
	get_default_certificate_template,
	get_default_template,
	get_latest_certificate,
	issue_certificate,
)
from lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation import grade_evaluation
from lms.lms.people import GRADER, add_missing_rows
from lms.lms.roles import Member, Role
from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0 import set_certificate_evaluator_from_evaluation


class TestLMSCertificate(BaseTestUtils):
	"""The LMS Evaluator DocPerm grants CRUD on the whole doctype, so these pin
	one evaluator out of another batch's certificates and evaluations."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# Lowercase: User names are the lowercased email, and a mixed-case session
		# user compares unequal to its own row and fakes a denial.
		hash = frappe.generate_hash(length=6).lower()
		cls.evaluator_a = cls._create_user(
			f"cert-eval-a-{hash}@example.com", "Eval", "Ay", ["LMS Evaluator"]
		).name
		cls.evaluator_b = cls._create_user(
			f"cert-eval-b-{hash}@example.com", "Eval", "Bee", ["LMS Evaluator"]
		).name
		cls.member_a = cls._create_user(
			f"cert-member-a-{hash}@example.com", "Member", "Ay", ["LMS Student"]
		).name
		cls.member_b = cls._create_user(
			f"cert-member-b-{hash}@example.com", "Member", "Bee", ["LMS Student"]
		).name
		cls.instructor = cls._create_user(
			f"cert-instructor-{hash}@example.com", "Cert", "Instructor", ["LMS Instructor"]
		).name
		cls._create_evaluator(cls.evaluator_a)
		cls._create_evaluator(cls.evaluator_b)

		# One course in two batches: the batch, not the course, is what separates
		# the two evaluators.
		cls.course = cls._create_course(title=f"Cert Scope Course {hash}", instructor=cls.instructor)
		cls.batch_a = cls._create_batch(
			cls.course.name,
			title=f"Cert Scope Batch A {hash}",
			instructor=cls.instructor,
			evaluator=cls.evaluator_a,
		).name
		cls.batch_b = cls._create_batch(
			cls.course.name,
			title=f"Cert Scope Batch B {hash}",
			instructor=cls.instructor,
			evaluator=cls.evaluator_b,
		).name
		for member in (cls.member_a, cls.member_b):
			for batch in (cls.batch_a, cls.batch_b):
				cls._create_batch_enrollment(member, batch)

	def setUp(self):
		super().setUp()
		self.certificate_a = self._certificate(self.member_a, self.batch_a, self.evaluator_a)
		self.certificate_b = self._certificate(self.member_b, self.batch_b, self.evaluator_b)

	def _certificate(self, member, batch, evaluator):
		# nosemgrep: lms-unjustified-ignore-permissions - seeding the rows the rules under test are measured against
		return frappe.get_doc(self._certificate_payload(member, batch, evaluator)).insert(
			ignore_permissions=True
		)

	def _certificate_payload(self, member, batch, evaluator):
		return {
			"doctype": "LMS Certificate",
			"member": member,
			"course": self.course.name,
			"batch_name": batch,
			"evaluator": evaluator,
			"issue_date": nowdate(),
			"template": get_default_certificate_template(),
			"published": 0,
		}

	def _request(self, member, batch, evaluator, variant=0):
		date, start_time, end_time = self._evaluator_slot(variant)
		# nosemgrep: lms-unjustified-ignore-permissions - seeding the request the endpoints are measured against
		return frappe.get_doc(
			{
				"doctype": "LMS Certificate Request",
				"member": member,
				"course": self.course.name,
				"batch_name": batch,
				"evaluator": evaluator,
				"date": date,
				"start_time": start_time,
				"end_time": end_time,
			}
		).insert(ignore_permissions=True)

	def _passed(self, member, batch, evaluator):
		"""A request whose evaluation passed, ready for its certificate."""
		request = self._request(member, batch, evaluator)
		frappe.set_user(evaluator)
		grade_evaluation(request.name, "Pass", 5)
		frappe.set_user("Administrator")
		return request

	def _issue(self, request, **fields):
		values = {"issue_date": nowdate(), "template": get_default_certificate_template(), **fields}
		return issue_certificate(request.name, **values)

	def test_an_evaluator_cannot_write_another_batchs_certificate(self):
		frappe.set_user(self.evaluator_a)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.set_value("LMS Certificate", self.certificate_b.name, "published", 1)

	def test_an_evaluator_cannot_delete_another_batchs_certificate(self):
		frappe.set_user(self.evaluator_a)
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("LMS Certificate", self.certificate_b.name)

	def test_an_evaluator_cannot_create_a_certificate_in_another_batch(self):
		"""The caller picks `evaluator` on a new row, so naming themselves must not help."""
		frappe.db.delete("LMS Certificate", {"name": self.certificate_b.name})
		frappe.set_user(self.evaluator_a)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.insert(self._certificate_payload(self.member_b, self.batch_b, self.evaluator_a))

	def test_an_evaluator_cannot_claim_another_batchs_certificate(self):
		"""The write check sees the caller's in-memory row, so it reads scope from the stored one."""
		frappe.set_user(self.evaluator_a)
		certificate = frappe.get_doc("LMS Certificate", self.certificate_b.name)
		certificate.evaluator = self.evaluator_a
		with self.assertRaises(frappe.PermissionError):
			certificate.save()

	def test_an_evaluator_cannot_move_their_certificate_into_another_batch(self):
		frappe.set_user(self.evaluator_a)
		certificate = frappe.get_doc("LMS Certificate", self.certificate_a.name)
		certificate.batch_name = self.batch_b
		with self.assertRaises((frappe.PermissionError, frappe.CannotChangeConstantError)):
			certificate.save()
		self.assertEqual(
			frappe.db.get_value("LMS Certificate", self.certificate_a.name, "batch_name"), self.batch_a
		)

	def test_an_evaluator_cannot_issue_on_another_batchs_request(self):
		request = self._passed(self.member_b, self.batch_b, self.evaluator_b)
		frappe.set_user(self.evaluator_a)
		with self.assertRaises(frappe.PermissionError):
			self._issue(request, published=True)
		self.assertEqual(frappe.db.get_value("LMS Certificate", self.certificate_b.name, "published"), 0)

	def test_a_certificate_needs_a_passed_evaluation(self):
		request = self._request(self.member_a, self.batch_a, self.evaluator_a)
		frappe.set_user(self.evaluator_a)
		with self.assertRaisesRegex(frappe.ValidationError, "passed"):
			self._issue(request)

	def _retake(self, request, status):
		"""A later evaluation of the same member, course and batch, as Desk or an old site keeps."""
		first = frappe.get_last_doc(
			"LMS Certificate Evaluation", {"member": request.member, "batch_name": request.batch_name}
		)
		frappe.db.set_value(
			"LMS Certificate Evaluation",
			first.name,
			"creation",
			frappe.utils.add_to_date(None, hours=-1),
			update_modified=False,
		)
		retake = frappe.copy_doc(first)
		retake.status = status
		# nosemgrep: lms-unjustified-ignore-permissions - seeding the evaluation history under test
		retake.insert(ignore_permissions=True)

	def test_a_later_failed_evaluation_refuses_the_certificate(self):
		frappe.db.delete("LMS Certificate", {"name": self.certificate_b.name})
		request = self._passed(self.member_b, self.batch_b, self.evaluator_b)
		self._retake(request, "Fail")
		frappe.set_user(self.evaluator_b)
		with self.assertRaisesRegex(frappe.ValidationError, "passed"):
			self._issue(request)

	def test_a_retake_that_passed_issues_the_certificate(self):
		frappe.db.delete("LMS Certificate", {"name": self.certificate_b.name})
		request = self._request(self.member_b, self.batch_b, self.evaluator_b)
		frappe.set_user(self.evaluator_b)
		grade_evaluation(request.name, "Fail", 1)
		frappe.set_user("Administrator")
		self._retake(request, "Pass")
		frappe.set_user(self.evaluator_b)
		name = self._issue(request)
		self.assertEqual(frappe.db.get_value("LMS Certificate", name, "member"), self.member_b)

	def test_a_member_certified_in_two_batches_of_a_course_holds_both(self):
		request = self._passed(self.member_a, self.batch_b, self.evaluator_b)
		frappe.set_user(self.evaluator_b)
		self._issue(request)

		batches = frappe.get_all(
			"LMS Certificate",
			filters={"member": self.member_a, "course": self.course.name},
			pluck="batch_name",
		)
		self.assertCountEqual(batches, [self.batch_a, self.batch_b])

	def test_a_certificates_stored_evaluator_grants_nothing(self):
		# D2-9, D2-16: a former evaluator, or one a batch's staff named, kept write and delete.
		frappe.db.set_value("LMS Certificate", self.certificate_a.name, "evaluator", self.evaluator_b)
		frappe.set_user(self.evaluator_b)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.set_value("LMS Certificate", self.certificate_a.name, "published", 1)

	def test_a_moderator_issues_on_a_course_without_an_evaluator(self):
		# D2-15: the session user went into the evaluator Link. It names who passed the learner.
		request = self._passed(self.member_b, self.batch_a, self.evaluator_a)
		self._reassign_evaluator(self.batch_a, None)
		moderator = self._create_user_with_other_email("Cert Mod", ["Moderator"]).name
		frappe.set_user(moderator)
		name = self._issue(request)
		self.assertEqual(frappe.db.get_value("LMS Certificate", name, "evaluator"), self.evaluator_a)

	def _batch_certificate_payload(self, member, batch):
		payload = self._certificate_payload(member, batch, self.evaluator_a)
		payload["course"] = None
		return payload

	def test_a_batch_evaluator_issues_a_batch_certificate_to_its_student(self):
		frappe.set_user(self.evaluator_a)
		certificate = frappe.client.insert(self._batch_certificate_payload(self.member_b, self.batch_a))
		self.assertEqual(certificate["batch_name"], self.batch_a)

	def test_a_batch_certificate_is_refused_in_another_batch(self):
		frappe.set_user(self.evaluator_a)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.insert(self._batch_certificate_payload(self.member_a, self.batch_b))

	def test_a_batch_certificate_is_refused_for_a_user_outside_the_batch(self):
		frappe.set_user(self.evaluator_a)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.insert(self._batch_certificate_payload(self.instructor, self.batch_a))

	def test_the_endpoints_reject_a_filter_in_place_of_a_name(self):
		frappe.set_user(self.evaluator_a)
		with self.assertRaises(FrappeTypeError):
			issue_certificate(request={"like": "%"}, issue_date=nowdate(), template="x")
		with self.assertRaises(FrappeTypeError):
			grade_evaluation(request={"like": "%"}, status="Pass")

	def test_a_second_certificate_in_the_same_batch_is_still_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self._certificate(self.member_a, self.batch_a, self.evaluator_a)

	def test_the_assigned_evaluator_still_works_their_own_batch(self):
		frappe.set_user(self.evaluator_a)
		frappe.client.set_value("LMS Certificate", self.certificate_a.name, "published", 1)
		self.assertEqual(frappe.db.get_value("LMS Certificate", self.certificate_a.name, "published"), 1)

		# Another batch's unpublished certificate is not theirs to read.
		self.assertFalse(frappe.has_permission("LMS Certificate", "read", self.certificate_b.name))

		frappe.delete_doc("LMS Certificate", self.certificate_a.name)
		self.assertFalse(frappe.db.exists("LMS Certificate", self.certificate_a.name))

		created = frappe.client.insert(
			self._certificate_payload(self.member_a, self.batch_a, self.evaluator_a)
		)
		self.assertEqual(created["batch_name"], self.batch_a)

	def test_issuing_updates_the_own_batch_row(self):
		request = self._passed(self.member_a, self.batch_a, self.evaluator_a)
		frappe.set_user(self.evaluator_a)
		name = self._issue(request, published=True)
		self.assertEqual(name, self.certificate_a.name)
		self.assertEqual(frappe.db.get_value("LMS Certificate", name, "published"), 1)

	def test_a_moderator_is_unrestricted(self):
		moderator = self._create_user(
			f"cert-mod-{frappe.generate_hash(length=6).lower()}@example.com",
			"Cert",
			"Mod",
			["Moderator", "LMS Evaluator"],
		).name
		frappe.set_user(moderator)
		frappe.client.set_value("LMS Certificate", self.certificate_b.name, "published", 1)
		frappe.delete_doc("LMS Certificate", self.certificate_b.name)
		self.assertFalse(frappe.db.exists("LMS Certificate", self.certificate_b.name))

	def test_a_student_cannot_write_someone_elses_certificate(self):
		frappe.set_user(self.member_a)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.set_value("LMS Certificate", self.certificate_b.name, "published", 1)

	def test_a_system_manager_keeps_docperm_access(self):
		"""has_permission can only subtract from DocPerm roles, never grant one back."""
		manager = self._create_user(
			f"cert-sysman-{frappe.generate_hash(length=6).lower()}@example.com",
			"Cert",
			"Sysman",
			["System Manager"],
		).name
		frappe.set_user(manager)
		frappe.client.set_value("LMS Certificate", self.certificate_b.name, "published", 1)
		frappe.delete_doc("LMS Certificate", self.certificate_b.name)
		self.assertFalse(frappe.db.exists("LMS Certificate", self.certificate_b.name))

	def test_the_latest_certificate_is_the_most_recently_issued_batch_certificate(self):
		newer = self._certificate(self.member_a, self.batch_b, self.evaluator_b)
		frappe.db.set_value("LMS Certificate", newer.name, "issue_date", add_days(nowdate(), 1))

		frappe.set_user(self.member_a)
		self.assertEqual(get_latest_certificate(self.member_a, self.course.name).name, newer.name)

	def test_the_latest_certificate_prefers_the_course_level_one_over_any_batch(self):
		newer = self._certificate(self.member_a, self.batch_b, self.evaluator_b)
		frappe.db.set_value("LMS Certificate", newer.name, "issue_date", add_days(nowdate(), 1))
		course_level = self._certificate(self.member_a, None, self.evaluator_a)

		frappe.set_user(self.member_a)
		self.assertEqual(get_latest_certificate(self.member_a, self.course.name).name, course_level.name)

	def _grade(self, status, rating):
		if not getattr(self, "request_a", None):
			user = frappe.session.user
			frappe.set_user("Administrator")
			self.request_a = self._request(self.member_a, self.batch_a, self.evaluator_a, variant=1)
			frappe.set_user(user)
		return grade_evaluation(self.request_a.name, status, rating, "graded")

	def test_regrading_an_evaluation_validates_the_rating(self):
		"""Regression: updates went through db.set_value (#1010), so a Pass could carry rating 0.
		Added for audit finding #61."""
		frappe.set_user(self.evaluator_a)
		name = self._grade("Pending", 0)

		with self.assertRaises(frappe.ValidationError):
			self._grade("Pass", 0)

		self.assertEqual(frappe.db.get_value("LMS Certificate Evaluation", name, "status"), "Pending")

	def test_updating_a_certificate_validates_its_links(self):
		"""Regression: certificate updates skipped validation too (#1010).
		Added for audit finding #61."""
		frappe.set_user(self.evaluator_a)

		request = self._passed(self.member_a, self.batch_a, self.evaluator_a)
		frappe.set_user(self.evaluator_a)
		with self.assertRaises(frappe.LinkValidationError):
			self._issue(request, template=f"No Such Format {frappe.generate_hash(length=6)}")

		self.assertEqual(
			frappe.db.get_value("LMS Certificate", self.certificate_a.name, "template"),
			get_default_certificate_template(),
		)

	def test_the_certificate_names_who_passed_the_learner(self):
		"""Not the batch's first Grader."""
		add_missing_rows("LMS Batch", self.batch_a, [(self.evaluator_b, GRADER)])
		self.addCleanup(self._reassign_evaluator, self.batch_a, self.evaluator_a)
		request = self._passed(self.member_a, self.batch_a, self.evaluator_b)

		frappe.set_user(self.evaluator_b)
		certificate = self._issue(request)

		self.assertEqual(frappe.db.get_value("LMS Certificate", certificate, "evaluator"), self.evaluator_b)
		self.assertEqual(frappe.get_meta("LMS Certificate").get_field("evaluator").options, "User")

	def test_a_retake_pass_issues_after_an_earlier_fail(self):
		"""The latest Pass counts, whatever other evaluations the learner has."""
		request = self._request(self.member_b, self.batch_a, self.evaluator_a)
		frappe.set_user(self.evaluator_a)
		failed = grade_evaluation(request.name, "Fail", 1)
		frappe.set_user("Administrator")
		retake = frappe.copy_doc(frappe.get_doc("LMS Certificate Evaluation", failed))
		retake.update({"status": "Pass", "rating": 1})
		# nosemgrep: lms-unjustified-ignore-permissions - seeding a second evaluation, as Desk would
		retake.insert(ignore_permissions=True)

		frappe.set_user(self.evaluator_a)
		certificate = self._issue(request)

		self.assertEqual(frappe.db.get_value("LMS Certificate", certificate, "evaluator"), self.evaluator_a)

	def test_a_certificate_names_an_evaluator_who_lost_the_role_since(self):
		request = self._passed(self.member_b, self.batch_a, self.evaluator_a)
		Member(self.evaluator_a).revoke(Role.EVALUATOR)
		self.addCleanup(Member(self.evaluator_a).grant, Role.EVALUATOR)

		name = self._issue(request)

		self.assertEqual(frappe.db.get_value("LMS Certificate", name, "evaluator"), self.evaluator_a)

	def test_a_certificate_names_the_moderator_who_graded(self):
		moderator = self._create_user_with_other_email("Grading Mod", ["Moderator"]).name
		request = self._passed(self.member_b, self.batch_a, self.evaluator_a)
		frappe.db.set_value(
			"LMS Certificate Evaluation",
			{"member": self.member_b, "batch_name": self.batch_a},
			"evaluator",
			moderator,
		)

		name = self._issue(request)

		self.assertEqual(frappe.db.get_value("LMS Certificate", name, "evaluator"), moderator)

	def test_a_hand_set_evaluator_must_grade(self):
		moderator = self._create_user_with_other_email("Hand Mod", ["Moderator"]).name
		self.certificate_a.evaluator = moderator
		with self.assertRaisesRegex(frappe.ValidationError, "not an evaluator"):
			self.certificate_a.save()

	def test_the_patch_names_who_passed_the_learner_on_old_certificates(self):
		self._passed(self.member_a, self.batch_a, self.evaluator_a)
		frappe.db.set_value("LMS Certificate", self.certificate_a.name, "evaluator", self.evaluator_b)
		set_certificate_evaluator_from_evaluation.execute()
		self.assertEqual(
			frappe.db.get_value("LMS Certificate", self.certificate_a.name, "evaluator"), self.evaluator_a
		)

	def test_an_evaluator_reads_the_default_template_a_learner_does_not(self):
		frappe.set_user(self.evaluator_a)
		self.assertEqual(get_default_template(), get_default_certificate_template())
		self.assertFalse(frappe.has_permission("Property Setter", "read"))
		frappe.set_user(self.member_a)
		self.assertRaises(frappe.PermissionError, get_default_template)

	def _reassign_evaluator(self, batch, evaluator):
		"""The batch's Graders are who evaluates its courses."""
		doc = frappe.get_doc("LMS Batch", batch)
		doc.set("people", [row for row in doc.people if row.role != "Grader"])
		if evaluator:
			doc.append("people", {"member": evaluator, "role": "Grader"})
		doc.save()

	def test_a_reassigned_evaluator_regrades_their_predecessors_evaluation(self):
		"""Moving the request to another evaluator moves its open evaluation with it."""
		frappe.set_user(self.evaluator_a)
		name = self._grade("Pending", 0)

		frappe.set_user("Administrator")
		self.request_a.reload()
		self.request_a.evaluator = self.evaluator_b
		self.request_a.save()

		frappe.set_user(self.evaluator_b)
		self.assertEqual(self._grade("Pass", 5), name)
		stored = frappe.db.get_value(
			"LMS Certificate Evaluation", name, ["status", "evaluator"], as_dict=True
		)
		self.assertEqual(stored, {"status": "Pass", "evaluator": self.evaluator_b})

		# The previous grader no longer evaluates the request and is out.
		frappe.set_user(self.evaluator_a)
		with self.assertRaises(frappe.PermissionError):
			self._grade("Fail", 1)

	def test_a_moderator_correction_keeps_the_grader(self):
		"""With no evaluator assigned, a Moderator's regrade must not take the row
		from the evaluator who graded it."""
		frappe.set_user(self.evaluator_a)
		name = self._grade("Pending", 0)

		frappe.set_user("Administrator")
		self._reassign_evaluator(self.batch_a, None)
		moderator = self._create_user(
			f"eval-mod-{frappe.generate_hash(length=6).lower()}@example.com",
			"Eval",
			"Mod",
			["Moderator", "LMS Evaluator"],
		).name

		frappe.set_user(moderator)
		self.assertEqual(self._grade("Pass", 5), name)
		self.assertEqual(
			frappe.db.get_value("LMS Certificate Evaluation", name, "evaluator"), self.evaluator_a
		)

	def test_a_reassigned_evaluator_cannot_move_the_evaluation_off_their_batch(self):
		frappe.set_user(self.evaluator_a)
		name = self._grade("Pending", 0)

		frappe.set_user("Administrator")
		self._reassign_evaluator(self.batch_a, self.evaluator_b)
		self._reassign_evaluator(self.batch_b, self.evaluator_a)

		frappe.set_user(self.evaluator_b)
		evaluation = frappe.get_doc("LMS Certificate Evaluation", name)
		evaluation.evaluator = self.evaluator_b
		evaluation.batch_name = self.batch_b
		with self.assertRaises(frappe.PermissionError):
			evaluation.save()

	def test_editing_an_issued_certificate_skips_the_eligibility_checks(self):
		"""Progress or enrolment may change after issue; that must not lock the certificate."""
		request = self._passed(self.member_a, self.batch_a, self.evaluator_a)
		frappe.db.delete("LMS Batch Enrollment", {"batch": self.batch_a, "member": self.member_a})

		frappe.set_user(self.evaluator_a)
		expiry = add_days(nowdate(), 30)
		name = self._issue(request, expiry_date=expiry, published=True)
		self.assertEqual(name, self.certificate_a.name)
		self.assertEqual(str(frappe.db.get_value("LMS Certificate", name, "expiry_date")), expiry)

		# Re-homing the certificate still checks the new holder.
		frappe.set_user("Administrator")
		certificate = frappe.get_doc("LMS Certificate", name)
		certificate.member = self.instructor
		with self.assertRaises(frappe.ValidationError):
			certificate.save()

	def test_send_mail_includes_batch_details_in_args(self):
		from unittest.mock import patch

		cert = self.certificate_a
		with patch("frappe.sendmail") as mock_sendmail:
			cert.send_mail()
			self.assertTrue(mock_sendmail.called)
			args = mock_sendmail.call_args[1].get("args")
			self.assertEqual(args.get("batch_name"), cert.batch_name)
			self.assertEqual(args.get("batch_title"), cert.batch_title)
			self.assertEqual(args.get("doc"), cert)

	def test_send_mail_batch_only_falls_back_course_title_to_batch_title(self):
		from unittest.mock import patch

		cert = self.certificate_a
		original_course = cert.course
		cert.course = None
		try:
			with patch("frappe.sendmail") as mock_sendmail:
				cert.send_mail()
				self.assertTrue(mock_sendmail.called)
				args = mock_sendmail.call_args[1].get("args")
				self.assertIsNone(args.get("course_name"))
				self.assertEqual(args.get("batch_title"), cert.batch_title)
				self.assertEqual(args.get("course_title"), cert.batch_title)
		finally:
			cert.course = original_course

	def test_send_mail_fetches_batch_title_from_db_when_cleared(self):
		from unittest.mock import patch

		cert = self.certificate_a
		original_batch_title = cert.batch_title
		cert.batch_title = None
		expected_title = frappe.db.get_value("LMS Batch", self.batch_a, "title")
		self.assertTrue(expected_title)

		try:
			with patch("frappe.sendmail") as mock_sendmail:
				cert.send_mail()
				self.assertTrue(mock_sendmail.called)
				args = mock_sendmail.call_args[1].get("args")
				self.assertEqual(args.get("batch_title"), expected_title)
		finally:
			cert.batch_title = original_batch_title
