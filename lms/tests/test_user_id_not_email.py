from unittest.mock import patch

import frappe
import frappe.client

from lms.lms.bulk_enrollment import search_users
from lms.lms.doctype.lms_assignment_submission.lms_assignment_submission import (
	get_submission,
	save_own_submission,
)
from lms.lms.doctype.lms_batch_enrollment import lms_batch_enrollment
from lms.lms.doctype.lms_batch_feedback.lms_batch_feedback import get_own_feedback, submit_feedback
from lms.lms.doctype.lms_certificate_request.lms_certificate_request import (
	get_upcoming_evaluations,
	request_evaluation,
)
from lms.lms.doctype.lms_course_review.lms_course_review import get_own_review, save_review
from lms.lms.doctype.lms_enrollment.lms_enrollment import enroll_in_course
from lms.lms.doctype.lms_lesson_note.lms_lesson_note import delete_note, get_notes, save_note
from lms.lms.doctype.lms_payment import lms_payment
from lms.lms.roles import get_email_addresses, get_user_by_email
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.user import add_member, get_members, on_login
from lms.lms.utils import calculate_course_progress, hide_user_emails

LEARNER_RECORDS = (
	"LMS Enrollment",
	"LMS Batch Enrollment",
	"LMS Course Progress",
	"LMS Video Watch Duration",
	"LMS Quiz Submission",
	"LMS Assignment Submission",
	"LMS Programming Exercise Submission",
	"LMS Certificate Request",
	"LMS Course Review",
	"LMS Lesson Note",
	"LMS Batch Feedback",
	"LMS Badge Assignment",
	"LMS Job Application",
)


class TestUserIdNotEmail(BaseTestUtils):
	"""Frappe v17 gives new users a random ID: mail goes to `User.email`, and an email
	typed by someone is looked up by `email`, never used as the ID."""

	def setUp(self):
		super().setUp()
		self._create_user("frappe@example.com", "Frappe", "Admin", ["Moderator", "Course Creator"])
		self.learner = self._create_user_with_other_email("Learner", ["LMS Student"])
		self.instructor = self._create_user_with_other_email("Teacher", ["Course Creator"])
		self.course = self._create_course(
			title=f"UID Course {frappe.generate_hash(length=6)}", instructor=self.instructor.name
		)
		self.assertNotEqual(self.learner.name, self.learner.email)

	def sent_mail(self, send, *args):
		with patch("frappe.sendmail") as sendmail:
			send(*args)
		sendmail.assert_called_once()
		return sendmail.call_args.kwargs

	def test_helpers_map_between_ids_and_emails(self):
		self.assertEqual(get_email_addresses([self.learner.name, "Guest", None]), {self.learner.email})
		self.assertEqual(get_user_by_email(f" {self.learner.email.upper()} "), self.learner.name)
		self.assertIsNone(get_user_by_email(self.learner.name.replace("uid-", "nobody-")))

	def test_batch_confirmation_goes_to_the_learners_email(self):
		self._create_evaluator()
		batch = self._create_batch(self.course.name, title=f"UID Batch {frappe.generate_hash(length=6)}")
		doc = frappe._dict(batch=batch.name, member=self.learner.name, member_name="Learner")
		mail = self.sent_mail(lms_batch_enrollment.send_mail, doc)
		self.assertEqual(mail["recipients"], self.learner.email)

	def test_payment_reminder_goes_to_the_member_and_instructors_emails(self):
		payment = frappe._dict(
			member=self.learner.name,
			billing_name="Learner",
			payment_for_document_type="LMS Course",
			payment_for_document=self.course.name,
		)
		mail = self.sent_mail(lms_payment.send_mail, payment)
		self.assertEqual(mail["recipients"], self.learner.email)
		self.assertEqual(mail["cc"], [self.instructor.email])

	def test_add_member_refuses_an_email_an_existing_user_holds(self):
		frappe.set_user("frappe@example.com")
		with self.assertRaises(frappe.DuplicateEntryError):
			add_member(self.learner.email, first_name="Again")

	def test_login_by_email_resolves_to_the_user_id(self):
		login_manager = frappe._dict(user=self.learner.email)
		on_login(login_manager)
		self.assertEqual(login_manager.user, self.learner.name)

	def test_member_search_matches_and_shows_the_email(self):
		frappe.set_user("frappe@example.com")
		rows = get_members(search=self.learner.email)
		self.assertEqual([(row.name, row.email) for row in rows], [(self.learner.name, self.learner.email)])

	def test_a_pasted_email_finds_the_user_to_enroll(self):
		frappe.set_user("frappe@example.com")
		rows = search_users("LMS Course", self.course.name, "", False, 10, [self.learner.email])
		self.assertEqual(
			[(row["value"], row["email"]) for row in rows], [(self.learner.username, self.learner.email)]
		)

	def test_the_caller_keeps_their_own_email_in_rows(self):
		frappe.set_user(self.learner.name)
		rows = hide_user_emails([{"sender": self.learner.email}, {"sender": self.instructor.email}], "sender")
		self.assertEqual(rows, [{"sender": self.learner.email}, {}])

	def test_batch_progress_reads_enrollments_by_user_id(self):
		enrollment = self._create_enrollment(self.learner.name, self.course.name)
		enrollment.db_set("progress", 50)
		details = frappe._dict(name=self.learner.name, email=self.learner.email)
		calculate_course_progress([frappe._dict(course=self.course.name, title="UID")], details)
		self.assertEqual(details.average_course_progress, 50)

	def test_evaluation_booking_mails_the_learner_and_evaluator_emails(self):
		request = frappe.get_doc(
			{
				"doctype": "LMS Certificate Request",
				"course": self.course.name,
				"member": self.learner.name,
				"evaluator": self.instructor.name,
				"date": frappe.utils.add_days(frappe.utils.nowdate(), 1),
				"start_time": "10:00:00",
			}
		)
		with patch.dict(frappe.conf, {"mail_login": "dummy@example.com"}):
			mail = self.sent_mail(request.send_notification)
		self.assertEqual(mail["recipients"], self.learner.email)
		self.assertEqual(mail["cc"], self.instructor.email)


class TestLearnerRecordsThroughLMS(BaseTestUtils):
	"""Until Frappe v17, a user ID is an email. REST hands every reader `owner` and
	`modified_by`, so learners hold no DocPerm on their own records and keep them
	through LMS methods, which name other people but never identify them."""

	def setUp(self):
		super().setUp()
		self.learner = self._create_user_with_other_email("Learner", ["LMS Student"])
		self.evaluator = self._create_user_with_other_email("Evaluator", ["Batch Evaluator"])
		self._create_evaluator(self.evaluator.name)
		self.course = self._create_course(
			title=f"LRL Course {frappe.generate_hash(length=6)}", instructor="Administrator"
		).name
		frappe.db.set_value("LMS Course", self.course, "evaluator", self.evaluator.name)
		self.assignment = self._create_assignment(f"LRL Assignment {self.course}").name
		self.lesson = self._place_in_lesson(self.course, "LMS Assignment", self.assignment).name
		batch = self._create_batch(
			self.course, "Administrator", f"LRL Batch {self.course}", self.evaluator.name
		)
		frappe.db.set_value(
			"LMS Batch",
			batch.name,
			{"allow_self_enrollment": 1, "start_date": frappe.utils.add_days(None, 2)},
		)
		self.batch = batch.name
		frappe.set_user(self.learner.name)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_a_learner_keeps_their_records_through_lms(self):
		enroll_in_course(self.course)
		lms_batch_enrollment.enroll_in_batch(self.batch)

		submission = get_submission(save_own_submission(self.assignment, "My answer"))
		self.assertEqual((submission.member, submission.answer), (self.learner.name, "My answer"))

		note = save_note(self.lesson, note="Remember this")
		self.assertEqual([row.name for row in get_notes(self.lesson)], [note["name"]])
		delete_note(note["name"])
		self.assertEqual(get_notes(self.lesson), [])

		save_review(self.course, 0.8, "Good")
		self.assertEqual(save_review(self.course, 1, "Great"), get_own_review(self.course).name)
		self.assertEqual(get_own_review(self.course).review, "Great")

		submit_feedback(self.batch, 1, 0.8, 0.6, "Useful")
		self.assertEqual(get_own_feedback(self.batch).feedback, "Useful")

		date = frappe.utils.add_days(frappe.utils.getdate(), 1)
		request_evaluation(self.course, str(date), "10:00:00", "10:30:00", date.strftime("%A"))
		evaluation = get_upcoming_evaluations([self.course])[0]
		self.assertEqual(evaluation.evaluator_name, "Evaluator Tester")
		self.assertNotIn(self.evaluator.name, frappe.as_json(evaluation))

	def test_a_learner_gets_no_rest_read_on_their_records(self):
		enrollment = enroll_in_course(self.course)
		save_own_submission(self.assignment, "My answer")
		for doctype in LEARNER_RECORDS:
			with self.subTest(doctype=doctype), self.assertRaises(frappe.PermissionError):
				frappe.client.get_list(doctype, fields=["name", "owner", "modified_by"])
		with self.assertRaises(frappe.PermissionError):
			frappe.client.get("LMS Enrollment", enrollment)
