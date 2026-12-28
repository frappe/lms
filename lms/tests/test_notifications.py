from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.cache_manager import clear_defaults_cache
from frappe.tests import change_settings
from frappe.utils import add_days, now_datetime, nowdate

from lms.lms.batches.notifications import send_batch_start_reminder, send_evaluation_deadline_reminder
from lms.lms.course_notifications import send_notification_for_published_course
from lms.lms.day1_email import SENT_KEY, Day1Email, first_admin, send_day1_email
from lms.lms.doctype.lms_batch_enrollment import lms_batch_enrollment
from lms.lms.doctype.lms_payment import lms_payment
from lms.lms.doctype.lms_payment.lms_payment import send_payment_reminder
from lms.tests.test_helpers import BaseTestUtils

MODULE = "lms.lms.day1_email"
PROVIDERS = "frappe.integrations.frappe_providers"
SELF_HOSTED = {"fc_communication_secret": None, "pilot_endpoint": None, "pilot_auth_token": None}
ON_FC = {**SELF_HOSTED, "fc_communication_secret": "secret"}
ON_V2 = {**SELF_HOSTED, "pilot_endpoint": "https://bench.example.test", "pilot_auth_token": "token"}


def admin_row(hours_old=24, quiet_hours=None, email="day1-admin@example.com"):
	last_active = None if quiet_hours is None else now_datetime() - timedelta(hours=quiet_hours)
	# An ID that isn't the email, as Frappe v17 gives new users: mail must go to `email`.
	return frappe._dict(
		name="day1adm1n",
		email=email,
		first_name="Asha",
		creation=now_datetime() - timedelta(hours=hours_old),
		last_active=last_active,
	)


def trial(is_trial=True):
	return {"plan": {"is_trial_plan": is_trial}}


def v2_billing(state="Active"):
	"""What a v2 site gets for its billing: the trial until the site pays, then none."""
	return {"plan": {"name": "Starter"}, "trial": {"state": state, "days_left": 6} if state else None}


class TestSendDay1Email(BaseTestUtils):
	def setUp(self):
		super().setUp()
		frappe.db.set_default(SENT_KEY, None)
		# A test rolled back leaves its value in the defaults cache, and unsetting a key that is
		# not stored no longer clears that cache, so the next test would read it.
		clear_defaults_cache("__default")

	def run_job(self, admin=None, site_info=None, conf=ON_FC, step=None, billing=None):
		"""Each Frappe Cloud answers "on trial" unless told otherwise, so asking the wrong one sends."""
		admin = admin or admin_row()
		step = step or {"key": "create_course", "subject": "s", "message": "m", "action": "a", "link": "l"}
		with (
			patch.dict(frappe.conf, conf),
			patch(f"{MODULE}.first_admin", return_value=admin),
			patch(
				f"{PROVIDERS}.frappecloud_billing.current_site_info",
				return_value=site_info if site_info is not None else trial(),
			),
			patch(
				f"{PROVIDERS}.cloud_settings.get_billing",
				return_value=billing if billing is not None else v2_billing(),
			),
			patch.object(Day1Email, "next_step", return_value=step),
			patch("frappe.sendmail") as sendmail,
		):
			send_day1_email()
		return sendmail

	def test_new_trial_admin_gets_the_email_once(self):
		sendmail = self.run_job()
		sendmail.assert_called_once()
		self.assertEqual(sendmail.call_args.kwargs["reply_to"], "jannat@frappe.io")
		self.assertEqual(sendmail.call_args.kwargs["recipients"], "day1-admin@example.com")
		self.run_job().assert_not_called()

	def test_self_hosted_site_is_skipped(self):
		self.run_job(conf=SELF_HOSTED).assert_not_called()

	def test_admin_active_in_the_last_12_hours_is_left_alone(self):
		self.run_job(admin=admin_row(quiet_hours=2)).assert_not_called()

	def test_after_two_days_it_stops_checking(self):
		self.run_job(admin=admin_row(hours_old=60)).assert_not_called()
		self.assertEqual(frappe.db.get_default(SENT_KEY), "skipped")

	def test_site_with_learners_gets_no_email_and_is_marked_done(self):
		with (
			patch.dict(frappe.conf, ON_FC),
			patch(f"{MODULE}.first_admin", return_value=admin_row()),
			patch(f"{MODULE}.on_trial", return_value=True),
			patch.object(Day1Email, "next_step", return_value=None),
			patch("frappe.sendmail") as sendmail,
		):
			send_day1_email()
		sendmail.assert_not_called()
		self.assertTrue(frappe.db.get_default(SENT_KEY))


class TestNextStep(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._create_user(
			"day1-instructor@example.com", "Day", "One", ["LMS Instructor"], "System User"
		)

	def email_for(self, *courses):
		email = Day1Email.__new__(Day1Email)
		email.admin = admin_row()
		email.courses = [
			frappe._dict(
				name=c.name, title=c.title, published=frappe.db.get_value("LMS Course", c.name, "published")
			)
			for c in courses
		]
		return email.next_step()

	def new_course(self, title, published=0):
		course = self._create_course(title, self.instructor.name)
		frappe.db.set_value("LMS Course", course.name, "published", published)
		return course

	def test_course_without_lessons_means_add_a_lesson(self):
		course = self.new_course("Day1 Empty Course")
		step = self.email_for(course)
		self.assertEqual(step["key"], "add_lesson")
		self.assertTrue(step["link"].endswith(f"/courses/{course.name}#editor"))


class TestFirstAdmin(BaseTestUtils):
	def test_administrator_is_never_picked(self):
		self._create_user("day1-real-admin@example.com", "Real", "Admin", ["System Manager"], "System User")
		admin = first_admin()
		self.assertIsNotNone(admin)
		self.assertNotEqual(admin.name, "Administrator")


class TestReminders(BaseTestUtils):
	"""Scheduled mail reaches each learner once, at their email, and never names other people."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Instructor", "LMS Instructor")
		cls.learner = cls._user("Learner")
		cls.course = cls._course_with_lessons(cls.instructor).name

	def batch(self, **fields):
		return (
			frappe.get_doc(
				{
					"doctype": "LMS Batch",
					"title": f"Reminded {frappe.generate_hash(length=6)}",
					"start_date": add_days(nowdate(), 1),
					"end_date": add_days(nowdate(), 30),
					"start_time": "09:00:00",
					"end_time": "11:00:00",
					"timezone": "Asia/Kolkata",
					"description": "Reminders",
					"batch_details": "Reminders",
					"published": 1,
					"instructors": [{"instructor": self.instructor}],
					"courses": [{"course": self.course}],
					**fields,
				}
			)
			.insert()
			.name
		)

	def pending_payment(self, batch, member=None):
		return frappe.get_doc(
			{
				"doctype": "LMS Payment",
				"member": member or self.learner,
				"billing_name": "Buyer",
				"amount": 100,
				"currency": "INR",
				"payment_for_document_type": "LMS Batch",
				"payment_for_document": batch,
			}
		).insert(ignore_mandatory=True)

	def reminded(self):
		with (
			change_settings("LMS Settings", send_payment_reminders_for_batch=1),
			patch.dict(frappe.conf, {"mail_login": "dummy@example.com"}),
			patch.object(lms_payment, "send_mail") as send_mail,
		):
			send_payment_reminder()
			send_payment_reminder()
		return [call.args[0].member for call in send_mail.call_args_list]

	def test_a_payment_reminder_reaches_a_learner_once_and_not_for_a_full_batch(self):
		"""D1-1: a batch with no seat limit counted as sold out and got no reminders."""
		unlimited, full = self.batch(seat_count=0), self.batch(seat_count=1)
		self._create_batch_enrollment(self._user("Seat Taker"), full)
		payment = self.pending_payment(unlimited)
		frappe.copy_doc(payment).insert(ignore_mandatory=True)
		other = self._user("Other Buyer")
		self.pending_payment(full, other)
		reminded = self.reminded()
		self.assertEqual(reminded.count(self.learner), 1)
		self.assertNotIn(other, reminded)

	def test_a_payment_reminder_goes_to_the_learners_email_with_instructors_in_bcc(self):
		"""D1-14: instructors' emails were in CC to learners."""
		payment = frappe._dict(
			member=self.learner,
			billing_name="Learner",
			payment_for_document_type="LMS Course",
			payment_for_document=self.course,
		)
		with patch("frappe.sendmail") as sendmail:
			lms_payment.send_mail(payment)
		mail = sendmail.call_args.kwargs
		self.assertEqual(mail["recipients"], frappe.db.get_value("User", self.learner, "email"))
		self.assertEqual(mail["bcc"], [frappe.db.get_value("User", self.instructor, "email")])
		self.assertFalse(mail.get("cc"))

	def test_a_batch_start_reminder_reaches_each_learner_once(self):
		batch = self.batch()
		self._create_batch_enrollment(self.learner, batch)
		with patch("lms.lms.batches.notifications.send_mail") as send_mail:
			send_batch_start_reminder()
			send_batch_start_reminder()
		self.assertEqual([call.args[1].member for call in send_mail.call_args_list].count(self.learner), 1)

	def evaluation_reminded(self):
		with patch("lms.lms.batches.notifications.send_evaluation_deadline_mail") as send_mail:
			send_evaluation_deadline_reminder()
			send_evaluation_deadline_reminder()
		return [call.args[1].member for call in send_mail.call_args_list]

	def test_an_evaluation_deadline_reminder_reaches_an_uncertified_learner_once(self):
		batch = self.batch(
			end_date=add_days(nowdate(), 5), evaluation=1, evaluation_end_date=add_days(nowdate(), 10)
		)
		certified = self._user("Certified Learner")
		self._create_batch_enrollment(self.learner, batch)
		self._create_batch_enrollment(certified, batch)
		self._create_certificate(self.course, certified)
		reminded = self.evaluation_reminded()
		self.assertEqual(reminded.count(self.learner), 1)
		self.assertNotIn(certified, reminded)

	def test_a_batch_missed_on_the_tenth_day_is_reminded_later(self):
		batch = self.batch(
			end_date=add_days(nowdate(), 2), evaluation=1, evaluation_end_date=add_days(nowdate(), 4)
		)
		self._create_batch_enrollment(self.learner, batch)
		self.assertEqual(self.evaluation_reminded().count(self.learner), 1)

	def test_a_learner_who_passed_the_evaluation_is_not_reminded(self):
		batch = self.batch(
			end_date=add_days(nowdate(), 5), evaluation=1, evaluation_end_date=add_days(nowdate(), 10)
		)
		self._create_batch_enrollment(self.learner, batch)
		passed = [frappe._dict(member=self.learner, course=self.course)]
		get_all = frappe.get_all

		def with_a_pass(doctype, *args, **kwargs):
			return passed if doctype == "LMS Certificate Evaluation" else get_all(doctype, *args, **kwargs)

		with patch("lms.lms.batches.notifications.frappe.get_all", side_effect=with_a_pass):
			self.assertNotIn(self.learner, self.evaluation_reminded())

	def test_no_evaluation_deadline_reminder_before_the_ten_days_or_without_evaluation(self):
		for fields in (
			{
				"evaluation": 1,
				"evaluation_end_date": add_days(nowdate(), 11),
				"end_date": add_days(nowdate(), 5),
			},
			{
				"evaluation": 0,
				"evaluation_end_date": add_days(nowdate(), 10),
				"end_date": add_days(nowdate(), 5),
			},
		):
			self._create_batch_enrollment(self.learner, self.batch(**fields))
		self.assertNotIn(self.learner, self.evaluation_reminded())

	def test_a_new_evaluation_end_date_allows_a_new_reminder(self):
		name = self.batch(
			end_date=add_days(nowdate(), 5), evaluation=1, evaluation_end_date=add_days(nowdate(), 10)
		)
		batch = frappe.get_doc("LMS Batch", name)
		batch.db_set("evaluation_reminder_sent", 1)
		batch.reload()
		batch.evaluation_end_date = add_days(nowdate(), 20)
		batch.save()
		self.assertFalse(batch.evaluation_reminder_sent)

	def test_enrollment_survives_a_failing_confirmation_email(self):
		"""#2452: a mail that failed to render rolled back the whole enrolment."""
		batch = self.batch()
		with (
			patch.dict(frappe.conf, {"mail_login": "dummy@example.com"}),
			patch.object(lms_batch_enrollment, "send_mail", side_effect=Exception("render failed")),
		):
			enrollment = self._create_batch_enrollment(self.learner, batch)
		self.assertFalse(
			frappe.db.get_value("LMS Batch Enrollment", enrollment.name, "confirmation_email_sent")
		)
		doc = frappe._dict(batch=batch, member=self.learner, member_name="Learner")
		with patch("frappe.sendmail") as sendmail:
			lms_batch_enrollment.send_mail(doc)
		self.assertEqual(
			sendmail.call_args.kwargs["recipients"], frappe.db.get_value("User", self.learner, "email")
		)


class TestCourseLaunch(BaseTestUtils):
	"""E-7: launch mails crashed, and every launch re-mailed everyone interested."""

	def setUp(self):
		super().setUp()
		instructor = self._user("Launch Instructor", "LMS Instructor")
		self.notified, self.waiting = self._user("Notified"), self._user("Waiting")
		self.course = frappe.get_doc("LMS Course", self._course_with_lessons(instructor).name)
		self.course.db_set("upcoming", 1)
		self.course.reload()
		for user, sent in ((self.notified, 1), (self.waiting, 0)):
			frappe.get_doc(
				{
					"doctype": "LMS Course Interest",
					"course": self.course.name,
					"user": user,
					"email_sent": sent,
				}
			).insert()

	def launch(self, **sendmail):
		with patch("frappe.sendmail", **sendmail) as mail:
			self.course.upcoming = 0
			self.course.save()
		return mail

	def email_sent(self, user):
		return frappe.db.get_value(
			"LMS Course Interest", {"course": self.course.name, "user": user}, "email_sent"
		)

	def test_a_launch_mails_only_those_not_yet_told(self):
		mail = self.launch()
		recipients = [call.kwargs["recipients"] for call in mail.call_args_list]
		self.assertEqual(recipients, [frappe.db.get_value("User", self.waiting, "email")])
		self.assertEqual(self.email_sent(self.waiting), 1)

	def test_a_launch_without_an_outgoing_account_still_saves_and_retries_later(self):
		self.launch(side_effect=frappe.OutgoingEmailError)
		self.assertEqual(frappe.db.get_value("LMS Course", self.course.name, "upcoming"), 0)
		self.assertEqual(self.email_sent(self.waiting), 0)

	def test_publishing_announces_the_course_once(self):
		with (
			change_settings("LMS Settings", send_notification_for_published_courses="In-app"),
			patch("lms.lms.course_notifications.make_notification_logs") as make_logs,
		):
			send_notification_for_published_course(self.course.name)
			send_notification_for_published_course(self.course.name)
		make_logs.assert_called_once()
