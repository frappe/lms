import json
from unittest.mock import patch

import frappe
import frappe.client

from lms.lms.bulk_enrollment.course import enroll_students_in_course
from lms.lms.bulk_enrollment.preview import search_users_to_enroll
from lms.lms.doctype.lms_enrollment.lms_enrollment import LMSEnrollment, enroll_in_course
from lms.lms.roles import Role
from lms.lms.test_helpers import BaseTestUtils


class EnrollmentTestCase(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR)
		cls.other_instructor = cls._user("Other Instructor", Role.INSTRUCTOR)
		cls.evaluator = cls._user("Evaluator", Role.EVALUATOR)
		cls.moderator = cls._user("Moderator", Role.MODERATOR)
		cls.student = cls._user("Student")
		cls.other_student = cls._user("Other Student")

	def course(self, **values):
		return self._course_with_lessons(self.instructor, **values).name

	def payment(self, member, course, **values):
		return frappe.get_doc(
			{
				"doctype": "LMS Payment",
				"member": member,
				"billing_name": "Payer",
				"amount": 100,
				"currency": "INR",
				"payment_for_document_type": "LMS Course",
				"payment_for_document": course,
				"payment_received": 1,
				**values,
			}
		).insert(ignore_mandatory=True)


class TestSelfEnrollment(EnrollmentTestCase):
	def test_a_learner_enrolls_only_where_the_course_is_open(self):
		refusals = {
			"unpublished": ({"published": 0}, "Course not found"),
			"self-learning off": ({"disable_self_learning": 1}, "self-learning is disabled"),
			"upcoming": ({"upcoming": 1}, "not open for enrollment"),
			"paid": ({"paid_course": 1, "course_price": 100, "currency": "INR"}, "complete the payment"),
		}
		for case, (values, refusal) in refusals.items():
			course = self.course(**values)
			frappe.set_user(self.student)
			with self.subTest(case=case), self.assertRaisesRegex(frappe.ValidationError, refusal):
				enroll_in_course(course)
			frappe.set_user("Administrator")

	def test_a_certificate_payment_does_not_pay_for_the_course(self):
		"""B-8."""
		course = self.course(paid_course=1, course_price=100, currency="INR")
		self.payment(self.student, course, payment_for_certificate=1)
		frappe.set_user(self.student)
		with self.assertRaisesRegex(frappe.ValidationError, "complete the payment"):
			enroll_in_course(course)
		frappe.set_user("Administrator")
		self.payment(self.student, course)
		frappe.set_user(self.student)
		self.assertTrue(enroll_in_course(course))

	def test_only_the_courses_own_staff_skip_the_checks(self):
		"""#1922 let any LMS Instructor or Evaluator into every paid or unpublished course."""
		course = self.course(published=0, paid_course=1, course_price=100, currency="INR")
		for user, allowed in (
			(self.instructor, True),
			(self.moderator, True),
			(self.other_instructor, False),
			(self.evaluator, False),
		):
			frappe.set_user(user)
			with self.subTest(user=user):
				if allowed:
					self.assertTrue(enroll_in_course(course))
				else:
					with self.assertRaises(frappe.ValidationError):
						enroll_in_course(course)

	def test_a_learner_enrolls_only_themselves_and_only_as_a_learner(self):
		course = self.course()
		frappe.set_user(self.student)
		for values in ({"member": self.other_student}, {"member": self.student, "member_type": "Staff"}):
			with self.subTest(values=values), self.assertRaises(frappe.PermissionError):
				frappe.client.insert({"doctype": "LMS Enrollment", "course": course, **values})
		enrollment = frappe.get_doc("LMS Enrollment", enroll_in_course(course))
		self.assertEqual((enrollment.member, enrollment.member_type), (self.student, "Student"))

	def test_an_enrollments_member_and_course_never_change(self):
		course, paid = self.course(), self.course(paid_course=1, course_price=100, currency="INR")
		enrollment = self._create_enrollment(self.student, course).name
		frappe.set_user(self.moderator)
		for field, value in (("member", self.other_student), ("course", paid)):
			with self.subTest(field=field), self.assertRaises(frappe.CannotChangeConstantError):
				frappe.client.set_value("LMS Enrollment", enrollment, field, value)
		frappe.set_user(self.student)
		for field, value in (("progress", 100), ("purchased_certificate", 1)):
			with self.subTest(field=field), self.assertRaises(frappe.PermissionError):
				frappe.client.set_value("LMS Enrollment", enrollment, field, value)

	def test_staff_taking_a_colleagues_course_cannot_write_their_own_record(self):
		"""They could sign off their own course, or mark its lessons done."""
		course = self._course_with_lessons(self._user("Colleague", Role.INSTRUCTOR))
		taker = self._user("Taker", Role.INSTRUCTOR)
		enrollment = frappe.get_doc("LMS Enrollment", self._create_enrollment(taker, course.name).name)
		frappe.set_user(taker)
		enrollment.signed_off_by = "Administrator"
		self.assertRaises(frappe.PermissionError, enrollment.save)
		progress = {"doctype": "LMS Course Progress", "lesson": course.lesson, "member": taker}
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc({**progress, "course": course.name, "status": "Complete"}).insert()

	def test_the_enrollment_count_follows_enrollments(self):
		course = self.course()
		enrollment = self._create_enrollment(self.student, course)
		self.assertEqual(frappe.db.get_value("LMS Course", course, "enrollments"), 1)
		enrollment.delete()
		self.assertEqual(frappe.db.get_value("LMS Course", course, "enrollments"), 0)

	def test_a_second_enrollment_is_refused_by_the_database_too(self):
		course = self.course()
		self._create_enrollment(self.student, course)
		with self.assertRaises(frappe.ValidationError) as caught:
			frappe.get_doc({"doctype": "LMS Enrollment", "course": course, "member": self.student}).insert()
		self.assertNotIsInstance(caught.exception, frappe.UniqueValidationError)
		with (
			patch.object(LMSEnrollment, "validate_duplicate_enrollment"),
			self.assertRaises(frappe.UniqueValidationError),
		):
			frappe.get_doc({"doctype": "LMS Enrollment", "course": course, "member": self.student}).insert()


class TestBulkEnrollment(EnrollmentTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.source = frappe.get_doc({"doctype": "LMS Source", "source": "Bulk Source"}).insert().name
		cls.usernames = [
			frappe.db.get_value("User", user, "username") for user in (cls.student, cls.other_student)
		]

	def details(self, amount=100):
		return json.dumps({"amount": amount, "currency": "INR", "source": self.source})

	def test_only_the_courses_staff_enroll_others(self):
		course = self.course()
		for user in ("Guest", self.student, self.other_instructor):
			frappe.set_user(user)
			with self.subTest(user=user):
				with self.assertRaises(frappe.PermissionError):
					enroll_students_in_course(course, "not json")
				with self.assertRaises(frappe.PermissionError):
					search_users_to_enroll("LMS Course", course, txt="Student")

	def test_a_name_lookup_takes_at_most_a_bulk_enrollments_worth(self):
		course = self.course()
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.ValidationError):
			search_users_to_enroll("LMS Course", course, names=[f"user{i}" for i in range(51)])

	def test_each_student_of_a_paid_course_gets_a_received_payment(self):
		course = self.course(paid_course=1, course_price=100, currency="INR")
		frappe.set_user(self.instructor)
		result = enroll_students_in_course(course, json.dumps(self.usernames), payment_details=self.details())
		self.assertEqual(result["added"], self.usernames)
		for member in (self.student, self.other_student):
			payment = frappe.db.get_value("LMS Enrollment", {"course": course, "member": member}, "payment")
			self.assertEqual(
				frappe.db.get_value("LMS Payment", payment, ["member", "payment_received"]), (member, 1)
			)

	def test_staff_cannot_record_a_payment_for_themselves(self):
		course = self.course(paid_course=1, course_price=100, currency="INR")
		frappe.set_user(self.instructor)
		me = frappe.db.get_value("User", self.instructor, "username")
		result = enroll_students_in_course(course, json.dumps([me]), payment_details=self.details())
		self.assertNotIn(me, result["added"])
		self.assertEqual(frappe.db.count("LMS Payment", {"member": self.instructor}), 0)

	def test_emails_answer_alike_whether_or_not_they_have_accounts(self):
		"""An instructor must not learn who has an account from the response."""
		course = self.course()
		emails = [frappe.db.get_value("User", self.student, "email"), "nobody-here@example.com"]
		frappe.set_user(self.instructor)
		self.assertEqual(
			enroll_students_in_course(course, json.dumps(emails)),
			{"added": [], "upgraded": [], "emails": emails, "errors": []},
		)

	def test_a_bulk_call_is_capped_and_checked_before_any_write(self):
		course = self.course()
		frappe.set_user(self.instructor)
		emails = [f"many{i}@example.com" for i in range(51)]
		with self.assertRaises(frappe.ValidationError):
			enroll_students_in_course(course, json.dumps(emails), payment_details=self.details())
		with self.assertRaises(frappe.ValidationError):
			enroll_students_in_course(course, json.dumps(self.usernames), payment_details=self.details())
		self.assertEqual(frappe.db.count("LMS Enrollment", {"course": course}), 0)
