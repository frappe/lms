from unittest.mock import patch

import frappe
import frappe.client
import frappe.share
from frappe.exceptions import FrappeTypeError
from frappe.utils import add_days, nowdate

from lms.lms.certificates.directory import (
	get_certification_categories,
	get_certified_participants,
	get_count_of_certified_members,
)
from lms.lms.certificates.issuing import get_default_certificate_template, get_latest_certificate
from lms.lms.certificates.staff import generate_batch_certificates, issue_certificate
from lms.lms.doctype.lms_certificate.lms_certificate import LMSCertificate
from lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation import grade_evaluation
from lms.lms.profile import get_user_certificates
from lms.lms.roles import Role
from lms.tests.test_helpers import BaseTestUtils


class TestLMSCertificate(BaseTestUtils):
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

	def test_an_evaluator_cannot_create_a_certificate_in_another_batch(self):
		"""The caller picks `evaluator` on a new row, so naming themselves must not help."""
		frappe.db.delete("LMS Certificate", {"name": self.certificate_b.name})
		frappe.set_user(self.evaluator_a)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.insert(self._certificate_payload(self.member_b, self.batch_b, self.evaluator_a))

	def test_a_certificate_inserted_by_an_evaluator_names_them_on_every_door(self):
		frappe.db.delete("LMS Certificate", {"name": self.certificate_a.name})
		payload = self._certificate_payload(self.member_a, self.batch_a, None)
		frappe.set_user(self.evaluator_a)
		name = frappe.client.insert(payload).get("name")
		self.assertEqual(frappe.db.get_value("LMS Certificate", name, "evaluator"), self.evaluator_a)

	def test_a_rating_outside_zero_to_five_is_refused(self):
		request = self._request(self.member_a, self.batch_a, self.evaluator_a)
		frappe.set_user(self.evaluator_a)
		for rating in (9, -1):
			with (
				self.subTest(rating=rating),
				self.assertRaisesRegex(frappe.ValidationError, "between 0 and 5"),
			):
				grade_evaluation(request.name, "Pass", rating)

	def test_nobody_grades_or_certifies_themselves(self):
		self._create_batch_enrollment(self.evaluator_a, self.batch_a)
		request = self._request(self.evaluator_a, self.batch_a, self.evaluator_a)
		frappe.set_user(self.evaluator_a)
		with self.assertRaisesRegex(frappe.PermissionError, "your own evaluation"):
			grade_evaluation(request.name, "Pass", 5)
		with self.assertRaisesRegex(frappe.PermissionError, "your own certificate"):
			frappe.get_doc(
				self._certificate_payload(self.evaluator_a, self.batch_a, self.evaluator_a)
			).insert()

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

	def test_a_broken_email_template_does_not_stop_the_certificate(self):
		with (
			patch.object(LMSCertificate, "send_certification_email", side_effect=frappe.ValidationError),
			patch("frappe.log_error") as log_error,
		):
			self._certificate(self.member_a, self.batch_b, self.evaluator_b)
		log_error.assert_called_once()

	def _batch_certificate_payload(self, member, batch):
		payload = self._certificate_payload(member, batch, self.evaluator_a)
		payload["course"] = None
		return payload

	def test_a_batch_certificate_is_refused_in_another_batch(self):
		frappe.set_user(self.evaluator_a)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.insert(self._batch_certificate_payload(self.member_a, self.batch_b))

	def test_a_course_certificate_is_refused_in_a_batch_without_the_course(self):
		editor = self._user("Cert Editor", "LMS Instructor")
		course = self._course_with_lessons(editor).name
		payload = {**self._certificate_payload(self.member_a, self.batch_a, None), "course": course}
		frappe.set_user(editor)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.insert(payload)
		frappe.set_user("Administrator")
		batch = frappe.get_doc("LMS Batch", self.batch_a)
		batch.append("courses", {"course": course})
		batch.save()
		frappe.set_user(editor)
		self.assertTrue(frappe.client.insert(payload).get("name"))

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
		self._reassign_evaluator(self.batch_a, self.evaluator_b)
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


class TestCertificateReaders(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.learner = cls._user("Certified Learner")
		cls.other = cls._user("Other Learner")
		cls.moderator = cls._user("Moderator", Role.MODERATOR)
		instructor = cls._user("Instructor", Role.INSTRUCTOR)
		cls.course = cls._course_with_lessons(instructor).name
		cls.other_course = cls._course_with_lessons(instructor).name
		cls._create_enrollment(cls.learner, cls.course)
		cls.batch = cls._create_batch(cls.course, instructor, f"Certified {cls.course}", None).name
		for member in (cls.learner, cls.other):
			cls._create_batch_enrollment(member, cls.batch)

	def setUp(self):
		super().setUp()
		self.certificate = self._create_certificate(self.course, self.learner)

	def test_the_learner_reads_and_prints_it_but_cannot_change_or_share_it(self):
		frappe.db.set_value("LMS Certificate", self.certificate.name, "published", 0)
		frappe.set_user(self.learner)
		username = frappe.db.get_value("User", self.learner, "username")
		self.assertEqual([row.name for row in get_user_certificates(username)], [self.certificate.name])
		self.assertTrue(
			frappe.has_website_permission(frappe.get_doc("LMS Certificate", self.certificate.name), "print")
		)
		with self.assertRaises(frappe.PermissionError):
			frappe.client.get("LMS Certificate", self.certificate.name)
		certificate = frappe.get_doc("LMS Certificate", self.certificate.name)
		certificate.course = self.other_course
		with self.assertRaises(frappe.PermissionError):
			certificate.save()
		with self.assertRaises(frappe.PermissionError):
			frappe.share.add_docshare("LMS Certificate", self.certificate.name, "Guest", read=1)

	def test_staff_without_the_read_docperm_list_no_unpublished_certificate(self):
		frappe.db.set_value("LMS Certificate", self.certificate.name, "published", 0)
		username = frappe.db.get_value("User", self.learner, "username")
		frappe.set_user(self.moderator)
		with patch("frappe.has_permission", return_value=False):
			self.assertEqual(get_user_certificates(username), [])

	def test_a_user_with_no_lms_role_lists_nobody_elses_certificates(self):
		username = frappe.db.get_value("User", self.learner, "username")
		bystander = frappe.get_doc("User", self._user("Bystander"))
		bystander.remove_roles(Role.STUDENT)
		frappe.set_user(bystander.name)
		for read in (
			lambda: get_user_certificates(username),
			get_certified_participants,
			get_count_of_certified_members,
		):
			with self.assertRaises(frappe.PermissionError):
				read()
		frappe.set_user(self.other)
		self.assertEqual([row.name for row in get_user_certificates(username)], [self.certificate.name])
		# A System Manager from before LMS was installed holds no role of its own.
		frappe.set_user("Administrator")
		bystander.add_roles("System Manager")
		frappe.set_user(bystander.name)
		self.assertTrue(get_count_of_certified_members())

	def test_only_a_published_certificate_is_anyone_elses_to_print(self):
		frappe.db.set_value("LMS Certificate", self.certificate.name, "published", 0)
		frappe.set_user(self.other)
		unpublished = frappe.get_doc("LMS Certificate", self.certificate.name)
		self.assertFalse(frappe.has_website_permission(unpublished, "print"))
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Certificate", self.certificate.name, "published", 1)
		frappe.set_user("Guest")
		html = frappe.get_print("LMS Certificate", self.certificate.name, self.certificate.template)
		self.assertIn(frappe.db.get_value("User", self.learner, "full_name"), html)

	def test_the_holders_directory_lists_published_certificates_without_emails(self):
		frappe.db.set_value("LMS Certificate", self.certificate.name, "published", 1)
		frappe.set_user(self.other)
		rows = get_certified_participants(limit_page_length=100000)
		self.assertLessEqual(len(rows), 100)
		mine = [
			row
			for row in rows
			if row.get("full_name") == frappe.db.get_value("User", self.learner, "full_name")
		]
		self.assertEqual(len(mine), 1)
		self.assertNotIn("creation", mine[0])
		for identifier in (self.learner, frappe.db.get_value("User", self.learner, "email")):
			self.assertNotIn(identifier, frappe.as_json(rows))

	def test_the_categories_list_only_published_titles_and_the_filters_must_be_an_object(self):
		frappe.db.set_value("LMS Certificate", self.certificate.name, "published", 1)
		title = frappe.db.get_value("LMS Course", self.course, "title")
		frappe.set_user(self.other)
		self.assertIn(title, [row["value"] for row in get_certification_categories()])
		frappe.db.set_value("LMS Course", self.course, "published", 0)
		self.assertNotIn(title, [row["value"] for row in get_certification_categories()])
		with self.assertRaises(frappe.ValidationError):
			get_certified_participants("member_name")
		with self.assertRaises(frappe.ValidationError):
			get_count_of_certified_members(["category"])

	def test_the_category_filter_cannot_probe_the_title_of_an_unpublished_course(self):
		frappe.db.set_value("LMS Certificate", self.certificate.name, "published", 1)
		title = frappe.db.get_value("LMS Course", self.course, "title")
		frappe.set_user(self.other)
		filters = {"category": title}
		self.assertTrue(get_count_of_certified_members(filters))
		frappe.db.set_value("LMS Course", self.course, "published", 0)
		self.assertEqual(get_count_of_certified_members(filters), 0)
		self.assertEqual(get_certified_participants(filters), [])

	def test_the_holder_count_counts_each_holder_once(self):
		frappe.db.set_value("LMS Certificate", self.certificate.name, "published", 1)
		name = frappe.db.get_value("User", self.learner, "full_name")
		filters = {"member_name": name}
		before = get_count_of_certified_members(filters)
		second = frappe.copy_doc(frappe.get_doc("LMS Certificate", self.certificate.name))
		second.name = frappe.generate_hash(length=10)
		second.db_insert()
		self.assertEqual(get_count_of_certified_members(filters), before)
		self.assertEqual(before, len(get_certified_participants(filters, limit_page_length=100)))

	def test_the_holders_directory_lists_the_latest_certified_first(self):
		self.certificate.db_set({"published": 1, "issue_date": add_days(nowdate(), 1000)})
		older = frappe.copy_doc(frappe.get_doc("LMS Certificate", self.certificate.name))
		older.name = frappe.generate_hash(length=10)
		older.issue_date = add_days(nowdate(), -1000)
		older.db_insert()
		frappe.set_user(self.other)
		first = get_certified_participants(limit_page_length=1)[0]
		self.assertEqual(first["full_name"], frappe.db.get_value("User", self.learner, "full_name"))
		self.assertEqual(first["certificate_count"], 2)

	def test_bulk_issue_covers_every_student_and_reports_failures_without_emails(self):
		details = {"issue_date": nowdate(), "template": get_default_certificate_template(), "published": 1}
		frappe.set_user(self.other)
		with self.assertRaises(frappe.PermissionError):
			generate_batch_certificates(self.batch, details)
		frappe.set_user(self.moderator)
		self.assertEqual(generate_batch_certificates(self.batch, details), {"created": 2, "errors": []})
		again = generate_batch_certificates(self.batch, details)
		self.assertEqual((again["created"], len(again["errors"])), (0, 2))
		self.assertNotIn("@example.com", frappe.as_json(again["errors"]))

	def test_bulk_issue_is_for_the_batchs_own_staff_and_courses(self):
		details = {"issue_date": nowdate(), "template": get_default_certificate_template()}
		for user, course in (
			(self._user("Outsider", Role.INSTRUCTOR), None),
			(self.moderator, self.other_course),
		):
			frappe.set_user(user)
			with self.assertRaises(frappe.PermissionError):
				generate_batch_certificates(self.batch, {**details, "course": course})

	def test_bulk_issue_skips_students_who_have_not_passed_the_evaluation(self):
		frappe.db.set_value("LMS Course", self.course, "evaluation", 1)
		details = {
			"issue_date": nowdate(),
			"template": get_default_certificate_template(),
			"course": self.course,
		}
		frappe.set_user(self.moderator)
		result = generate_batch_certificates(self.batch, details)
		self.assertEqual((result["created"], len(result["errors"])), (0, 2))
		self.assertIn("not passed", result["errors"][0])

	def test_a_batch_certificate_prints_the_batch(self):
		certificate = frappe.get_doc(
			{
				"doctype": "LMS Certificate",
				"member": self.other,
				"batch_name": self.batch,
				"issue_date": nowdate(),
				"template": "Certificate",
			}
		).insert()
		html = frappe.get_print("LMS Certificate", certificate.name, "Certificate")
		self.assertIn(frappe.db.get_value("LMS Batch", self.batch, "title"), html)
		self.assertNotIn("no such element", html)
