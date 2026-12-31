from unittest.mock import patch

import frappe
import frappe.client
from frappe.utils import add_days, nowdate

from lms.lms.batches.announcements import get_announcements, send_batch_announcement
from lms.lms.batches.assessments import add_batch_assessments, remove_batch_assessments
from lms.lms.batches.details import get_batch_courses, get_batch_details
from lms.lms.batches.management import delete_batch
from lms.lms.batches.notifications import send_notification_for_published_batch
from lms.lms.bulk_enrollment.batch import add_students_to_batch
from lms.lms.catalog.batches import get_batches
from lms.lms.dashboard.batch import get_batch_students
from lms.lms.doctype.lms_batch_enrollment import lms_batch_enrollment
from lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment import (
	enroll_in_batch,
	send_confirmation_email,
)
from lms.lms.doctype.lms_batch_feedback.lms_batch_feedback import submit_feedback
from lms.lms.payments.checkout import Checkout
from lms.lms.people import EDITOR, GRADER, LIVE_CLASS_CONDUCTOR
from lms.lms.roles import Role
from lms.tests.test_helpers import BaseTestUtils


class BatchTestCase(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR)
		cls.other_instructor = cls._user("Other Instructor", Role.INSTRUCTOR)
		cls.evaluator = cls._user("Evaluator", Role.EVALUATOR)
		cls.moderator = cls._user("Moderator", Role.MODERATOR)
		cls.student = cls._user("Student")
		cls.outsider = cls._user("Outsider")
		cls.course = cls._course_with_lessons(cls.instructor, published=0).name

	def batch(self, start_offset=3, **fields):
		return (
			frappe.get_doc(
				{
					"doctype": "LMS Batch",
					"title": f"Batch {frappe.generate_hash(length=6)}",
					"start_date": add_days(nowdate(), start_offset),
					"end_date": add_days(nowdate(), 30),
					"start_time": "00:00:01",
					"end_time": "23:59:00",
					"timezone": "Asia/Kolkata",
					"description": "Batch",
					"batch_details": "Batch",
					"published": 1,
					"allow_self_enrollment": 1,
					"instructors": [{"instructor": self.instructor}],
					"courses": [{"course": self.course}],
					**fields,
				}
			)
			.insert()
			.name
		)

	def enroll(self, user, batch):
		frappe.set_user(user)
		try:
			return enroll_in_batch(batch)
		finally:
			frappe.set_user("Administrator")


class TestBatchAuthoring(BatchTestCase):
	def test_an_editor_adds_only_courses_and_assessments_they_may_use(self):
		"""D1-4: wrapping someone else's paid course in a batch gave learners free access."""
		quiz = self._create_quiz(
			self._create_quiz_questions(), title=f"Q {frappe.generate_hash(length=6)}"
		).name
		for field, row in (
			("courses", {"course": self.course}),
			("assessment", {"assessment_type": "LMS Quiz", "assessment_name": quiz}),
		):
			batch = frappe.get_doc(
				"LMS Batch", self.batch(instructors=[{"instructor": self.other_instructor}], courses=[])
			)
			batch.append(field, row)
			frappe.set_user(self.other_instructor)
			with (
				self.subTest(field=field),
				self.assertRaisesRegex(frappe.PermissionError, "not authorized to add"),
			):
				batch.save()
			frappe.set_user("Administrator")

	def test_a_grader_adds_and_removes_only_the_assessment_rows_of_their_batch(self):
		batch = self.batch(people=[{"member": self.evaluator, "role": GRADER}])
		elsewhere = self.batch()
		frappe.set_user(self.evaluator)
		quiz = frappe.get_doc(
			{"doctype": "LMS Quiz", "title": f"Q {frappe.generate_hash(length=6)}", "passing_percentage": 70}
		).insert()
		row = {"assessment_type": "LMS Quiz", "assessment_name": quiz.name}

		add_batch_assessments(batch, [row])
		stored = frappe.get_doc("LMS Batch", batch).assessment
		self.assertEqual([r.assessment_name for r in stored], [quiz.name])
		remove_batch_assessments(batch, [stored[0].name])
		self.assertFalse(frappe.get_doc("LMS Batch", batch).assessment)

		with self.assertRaises(frappe.PermissionError):
			add_batch_assessments(elsewhere, [row])
		with self.assertRaises(frappe.PermissionError):
			frappe.client.set_value("LMS Batch", batch, "description", "Taken")
		self.assertTrue(get_batch_details(batch).can_manage_assessments)
		self.assertFalse(get_batch_details(elsewhere).can_manage_assessments)

	def test_an_assessment_row_without_a_type_is_refused_with_a_message(self):
		batch = self.batch()
		with self.assertRaisesRegex(frappe.ValidationError, "type and name"):
			add_batch_assessments(batch, [{"assessment_name": "anything"}])

	def test_removing_assessments_renumbers_the_rest_like_a_child_delete(self):
		quizzes = [
			self._create_quiz(self._create_quiz_questions(), title=f"Q {frappe.generate_hash(length=6)}").name
			for _ in range(4)
		]
		rows = [{"assessment_type": "LMS Quiz", "assessment_name": quiz} for quiz in quizzes]
		batch = self.batch(assessment=rows)
		first = frappe.get_doc("LMS Batch", batch).assessment[0].name

		remove_batch_assessments(batch, [first])

		remaining = frappe.get_doc("LMS Batch", batch).assessment
		self.assertEqual([row.idx for row in remaining], [1, 2, 3])
		self.assertEqual([row.assessment_name for row in remaining], quizzes[1:])

	def test_only_the_batchs_instructors_and_moderators_change_it(self):
		batch = self.batch()
		for user, allowed in (
			(self.instructor, True),
			(self.moderator, True),
			(self.other_instructor, False),
			(self.evaluator, False),
		):
			frappe.set_user(user)
			with self.subTest(user=user):
				if allowed:
					frappe.client.set_value("LMS Batch", batch, "description", f"By {user}")
				else:
					with self.assertRaises(frappe.PermissionError):
						frappe.client.set_value("LMS Batch", batch, "description", "Taken")

	def test_naming_yourself_an_instructor_does_not_authorise_the_save(self):
		batch = frappe.get_doc("LMS Batch", self.batch())
		batch.append("instructors", {"instructor": self.other_instructor})
		frappe.set_user(self.other_instructor)
		with self.assertRaises(frappe.PermissionError):
			batch.save()

	def test_batch_dates_are_checked_even_as_strings(self):
		for fields in (
			{"start_date": add_days(nowdate(), 40)},
			{"evaluation_end_date": add_days(nowdate(), 10), "end_date": str(add_days(nowdate(), 30))},
		):
			with self.subTest(fields=fields), self.assertRaises(frappe.ValidationError):
				self.batch(**fields)

	def test_a_batch_with_payments_is_refused_before_anything_is_deleted(self):
		batch = self.batch()
		self._create_batch_enrollment(self.student, batch)
		frappe.get_doc(
			{
				"doctype": "LMS Payment",
				"member": self.student,
				"billing_name": "Student",
				"amount": 10,
				"currency": "INR",
				"payment_for_document_type": "LMS Batch",
				"payment_for_document": batch,
			}
		).insert(ignore_mandatory=True)
		frappe.set_user(self.moderator)
		with self.assertRaises(frappe.LinkExistsError):
			delete_batch(batch)
		self.assertTrue(frappe.db.exists("LMS Batch Enrollment", {"batch": batch}))


class TestBatchEnrollment(BatchTestCase):
	def test_a_learner_enrolls_only_while_the_batch_is_open(self):
		"""D1-9: learners self-enrolled in unpublished or started batches."""
		for case, fields, offset in (
			("unpublished", {"published": 0}, 3),
			("self-enrolment off", {"allow_self_enrollment": 0}, 3),
			("started", {}, -2),
			(
				"late enrolment over",
				{"allow_late_enrollment": 1, "last_enrollment_date": add_days(nowdate(), -1)},
				-3,
			),
		):
			batch = self.batch(offset, **fields)
			with self.subTest(case=case), self.assertRaises(frappe.ValidationError):
				self.enroll(self.student, batch)
		late = self.batch(-2, allow_late_enrollment=1, last_enrollment_date=nowdate())
		self.enroll(self.student, late)
		self.assertTrue(get_batch_details(late).accept_enrollments)

	def test_only_the_batchs_staff_add_people_and_a_hidden_failure_is_logged(self):
		batch = self.batch(seat_count=1)
		self.enroll(self.student, batch)
		email = frappe.db.get_value("User", self.outsider, "email")
		for user in (self.student, self.other_instructor):
			frappe.set_user(user)
			with self.assertRaises(frappe.PermissionError):
				add_students_to_batch(batch, [email])
		frappe.set_user(self.instructor)
		with patch("lms.lms.bulk_enrollment.enroll.frappe.log_error") as log_error:
			result = add_students_to_batch(batch, [email, "nobody@example.com"])
		self.assertEqual((result["emails"], result["errors"]), ([email, "nobody@example.com"], []))
		log_error.assert_called_once()

	def test_staff_still_add_learners_after_the_window(self):
		batch = self.batch(-2)
		frappe.set_user(self.instructor)
		frappe.get_doc({"doctype": "LMS Batch Enrollment", "batch": batch, "member": self.student}).insert()
		self.assertTrue(frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": self.student}))

	def test_a_full_batch_is_sold_out_and_one_without_a_limit_never_is(self):
		"""D1-1: every paid batch with no seat limit showed "Batch is sold out"."""
		unlimited = self.batch(seat_count=0)
		full = self.batch(seat_count=1)
		self.enroll(self.outsider, full)
		frappe.set_user(self.student)
		self.assertIsNone(Checkout("batch", unlimited).batch_refusal)
		self.assertEqual(Checkout("batch", full).batch_refusal, "Batch is sold out.")
		with self.assertRaises(frappe.ValidationError):
			enroll_in_batch(full)

	def test_a_paid_batch_needs_a_payment_even_from_staff(self):
		batch = self.batch(paid_batch=1, amount=100, currency="INR")
		for user in (self.student, self.other_instructor, self.evaluator):
			with self.subTest(user=user), self.assertRaises(frappe.ValidationError):
				self.enroll(user, batch)

	def test_only_a_batchs_instructors_enroll_others_in_it(self):
		batch = self.batch(
			paid_batch=1,
			amount=100,
			currency="INR",
			people=[{"member": self.instructor, "role": EDITOR}, {"member": self.evaluator, "role": GRADER}],
		)
		enrollment = {"doctype": "LMS Batch Enrollment", "batch": batch, "member": self.student}
		frappe.set_user(self.evaluator)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(enrollment).insert()
		frappe.set_user(self.instructor)
		frappe.get_doc(enrollment).insert()

	def test_a_batchs_conductor_reads_its_enrollments_but_only_an_editor_removes_them(self):
		conductor = self._user("Conductor", Role.INSTRUCTOR)
		batch = self.batch(people=[{"member": conductor, "role": LIVE_CLASS_CONDUCTOR}])
		self.enroll(self.student, batch)
		rows = [
			(
				"LMS Enrollment",
				frappe.db.get_value("LMS Enrollment", {"course": self.course, "member": self.student}),
			),
			(
				"LMS Batch Enrollment",
				frappe.db.get_value("LMS Batch Enrollment", {"batch": batch, "member": self.student}),
			),
		]
		frappe.set_user(conductor)
		for doctype, name in rows:
			self.assertTrue(frappe.has_permission(doctype, "read", name))
			self.assertRaises(frappe.PermissionError, frappe.delete_doc, doctype, name)
		frappe.set_user(self.instructor)
		for doctype, name in rows:
			frappe.delete_doc(doctype, name)
			self.assertFalse(frappe.db.exists(doctype, name))

	def test_a_confirmation_mail_is_asked_for_by_the_enrollments_name(self):
		batch = self.batch()
		self.enroll(self.student, batch)
		enrollment = frappe.db.get_value("LMS Batch Enrollment", {"batch": batch, "member": self.student})
		frappe.set_user(self.student)
		with patch(f"{lms_batch_enrollment.__name__}.queue_confirmation_email") as queue:
			with self.assertRaises(frappe.ValidationError):
				send_confirmation_email(frappe.as_json({"name": {"member": self.student}}))
			queue.assert_not_called()
			send_confirmation_email(frappe.as_json({"name": enrollment}))
			queue.assert_called_once()

	def test_joining_a_batch_enrolls_in_its_closed_courses(self):
		batch = self.batch()
		self.enroll(self.student, batch)
		self.assertTrue(frappe.db.exists("LMS Enrollment", {"course": self.course, "member": self.student}))

	def test_a_learner_gives_one_feedback_and_only_for_a_batch_they_are_in(self):
		"""D1-12."""
		batch = self.batch()
		frappe.set_user(self.outsider)
		with self.assertRaises(frappe.PermissionError):
			submit_feedback(batch, 0.2, 0.2, 0.2, "Not mine")
		self.enroll(self.student, batch)
		frappe.set_user(self.student)
		submit_feedback(batch, 0.2, 0.2, 0.2, "First")
		with self.assertRaisesRegex(frappe.ValidationError, "already given feedback"):
			submit_feedback(batch, 0.2, 0.2, 0.2, "Again")


class TestBatchReads(BatchTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.draft = cls._create_batch(cls.course, cls.instructor, "Draft Batch", evaluator=None).name
		frappe.db.set_value("LMS Batch", cls.draft, "published", 0)
		cls._create_batch_enrollment(cls.student, cls.draft)

	def test_an_unpublished_batch_reaches_only_its_people(self):
		for user, sees in (
			("Guest", False),
			(self.outsider, False),
			(self.student, True),
			(self.instructor, True),
		):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertEqual(bool(get_batch_courses(self.draft)), sees)
				self.assertEqual(bool(get_batch_details(self.draft)), sees)

	def test_the_drafts_tab_lists_the_drafts_the_caller_edits_and_no_others(self):
		for user, sees in ((self.instructor, True), (self.other_instructor, False), (self.moderator, True)):
			frappe.set_user(user)
			with self.subTest(user=user):
				names = [row.name for row in get_batches({"published": 0})]
				self.assertEqual(self.draft in names, sees)
				self.assertTrue(all(not frappe.db.get_value("LMS Batch", n, "published") for n in names))

	def test_a_moderator_manages_any_batch_and_an_unrelated_instructor_none(self):
		batch = self.batch()
		for user, manages in ((self.moderator, True), (self.other_instructor, False)):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertEqual(bool(get_batch_details(batch).get("can_manage")), manages)

	def test_an_editor_who_is_not_the_owner_is_not_offered_delete(self):
		batch = self.batch()
		for user, offered in ((self.instructor, False), (self.evaluator, False), (self.moderator, True)):
			frappe.set_user(user)
			with self.subTest(user=user):
				self.assertEqual(bool(get_batch_details(batch).get("can_delete")), offered)

	def test_a_batch_without_the_write_docperm_is_not_offered_for_editing(self):
		batch = self.batch()
		has_permission = frappe.has_permission

		def without_batch_write(doctype, ptype=None, *args, **kwargs):
			if (doctype, ptype) == ("LMS Batch", "write"):
				return False
			return has_permission(doctype, ptype, *args, **kwargs)

		frappe.set_user(self.instructor)
		self.assertTrue(get_batch_details(batch).can_change_instructors)
		with patch("frappe.has_permission", without_batch_write):
			self.assertFalse(get_batch_details(batch).can_change_instructors)

	def test_saving_a_batch_keeps_its_instructor_rows(self):
		batch = self.batch()
		rows = frappe.get_all("Course Instructor", {"parent": batch}, pluck="name")
		frappe.get_doc("LMS Batch", batch).save()
		self.assertEqual(frappe.get_all("Course Instructor", {"parent": batch}, pluck="name"), rows)

	def test_batch_details_count_students_and_never_name_them(self):
		frappe.set_user(self.student)
		details = frappe.as_json(get_batch_details(self.draft))
		for identifier in (self.student, frappe.db.get_value("User", self.student, "email")):
			self.assertNotIn(identifier, details)

	def test_batch_details_hide_closed_courses_and_assessments_from_outsiders(self):
		other = self._course_with_lessons(self.instructor).name
		batch = self.batch(courses=[{"course": other}, {"course": self.course}])
		row = frappe.db.get_value("Batch Course", {"parent": batch, "course": other})
		frappe.db.set_value("Batch Course", row, "idx", 3)
		self.enroll(self.student, batch)
		for user, courses in ((self.outsider, [other]), (self.student, [self.course, other])):
			frappe.set_user(user)
			details = get_batch_details(batch)
			self.assertEqual([course.course for course in details.courses], courses)
			self.assertEqual(details.assessments, [])

	def test_a_batch_unpublished_before_the_job_runs_announces_nothing(self):
		batch = self.batch(published=0)
		frappe.db.set_single_value("LMS Settings", "send_notification_for_published_batches", "In-app")
		with patch("lms.lms.batches.notifications.make_notification_logs") as make_logs:
			send_notification_for_published_batch(batch)
			make_logs.assert_not_called()
			frappe.db.set_value("LMS Batch", batch, "published", 1)
			send_notification_for_published_batch(batch)
			send_notification_for_published_batch(batch)
		make_logs.assert_called_once()

	def test_the_student_list_is_for_the_batchs_staff(self):
		for user in (self.student, self.outsider, self.other_instructor):
			frappe.set_user(user)
			with self.subTest(user=user), self.assertRaises(frappe.PermissionError):
				get_batch_students(self.draft)
		frappe.set_user(self.instructor)
		self.assertTrue(get_batch_students(self.draft))

	def test_announcements_go_from_the_batchs_staff_to_its_students_in_bcc(self):
		"""D1-13: the To: was any address the caller typed."""
		frappe.set_user(self.student)
		with self.assertRaises(frappe.PermissionError):
			send_batch_announcement(self.draft, "Hi", "Body")
		frappe.set_user(self.outsider)
		with self.assertRaises(frappe.PermissionError):
			get_announcements(self.draft)
		frappe.set_user(self.instructor)
		with patch("frappe.core.doctype.communication.email._make", return_value={"name": "x"}) as make:
			send_batch_announcement(self.draft, "Hi", "Body")
		self.assertEqual(
			make.call_args.kwargs["recipients"], frappe.db.get_value("User", self.instructor, "email")
		)
		self.assertIn(frappe.db.get_value("User", self.student, "email"), make.call_args.kwargs["bcc"])

	def test_only_the_server_marks_a_mail_as_an_announcement(self):
		frappe.set_user(self._user("Mail Sender", "Inbox User"))
		mail = frappe.get_doc(
			doctype="Communication",
			subject="Hi",
			content="Body",
			reference_doctype="LMS Batch",
			reference_name=self.draft,
			user=self.instructor,
			lms_batch_announcement=1,
		).insert()
		self.assertFalse(frappe.db.get_value("Communication", mail.name, "lms_batch_announcement"))

	def test_an_evaluator_reads_no_batch_feedback(self):
		"""D1-11."""
		frappe.set_user(self.evaluator)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_list("LMS Batch Feedback")

	def test_only_a_moderator_files_feedback_for_another_member(self):
		"""validate holds even where a caller skips the DocPerm check."""
		self._create_batch_enrollment(self.student, self.draft)
		values = {"doctype": "LMS Batch Feedback", "batch": self.draft, "member": self.student}
		frappe.set_user(self.instructor)
		with self.assertRaises(frappe.PermissionError):
			# nosemgrep: lms-unjustified-ignore-permissions - the test skips the DocPerm check to reach validate
			frappe.get_doc({**values, "feedback": "x", "content": 1, "instructors": 1, "value": 1}).insert(
				ignore_permissions=True
			)

	def test_an_instructor_cannot_move_feedback_into_their_own_batch(self):
		"""The write check reads the submitted row, so the stored batch must not change."""
		theirs = self._create_batch(self.course, self.other_instructor, "Their Batch", evaluator=None).name
		for batch in (self.draft, theirs):
			self._create_batch_enrollment(self.student, batch)
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		feedback = frappe.get_doc(
			{
				"doctype": "LMS Batch Feedback",
				"batch": self.draft,
				"member": self.student,
				"content": 1,
				"instructors": 1,
				"value": 1,
				"feedback": "For the draft batch's staff",
			}
		).insert(ignore_permissions=True)
		# The batch's staff read what learners wrote about them and change none of it.
		frappe.set_user(self.instructor)
		self.assertTrue(frappe.has_permission("LMS Batch Feedback", "read", doc=feedback.name))
		for ptype in ("write", "delete"):
			self.assertFalse(frappe.has_permission("LMS Batch Feedback", ptype, doc=feedback.name))
		frappe.set_user(self.other_instructor)
		self.assertFalse(frappe.has_permission("LMS Batch Feedback", "read", doc=feedback.name))
		with self.assertRaises((frappe.PermissionError, frappe.CannotChangeConstantError)):
			frappe.client.set_value("LMS Batch Feedback", feedback.name, "batch", theirs)
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("LMS Batch Feedback", feedback.name, "batch"), self.draft)
