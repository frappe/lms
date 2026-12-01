<<<<<<< HEAD
# Copyright (c) 2023, Frappe and Contributors
# See license.txt

# import frappe
from frappe.tests.utils import FrappeTestCase


class TestLMSPayment(FrappeTestCase):
	pass
=======
# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import frappe
from frappe.tests import change_settings
from frappe.utils import add_days, now_datetime, nowdate

from lms.lms.doctype.lms_payment.lms_payment import is_batch_sold_out, send_payment_reminder
from lms.lms.test_helpers import BaseTestUtils


class TestBatchSoldOut(BaseTestUtils):
	"""A batch with a seat count of zero has no seat limit, so it is never sold out
	and its pending payments still get reminders."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		suffix = frappe.generate_hash(length=6)
		cls.instructor = cls._create_user(
			f"seat-ins-{suffix}@example.com", "In", "Structor", ["Course Creator"]
		).name
		cls.course = cls._create_course(title=f"Seat Course {suffix}", instructor=cls.instructor).name

	def make_batch(self, seat_count):
		batch = frappe.new_doc("LMS Batch")
		batch.update(
			{
				"title": f"Seat Batch {frappe.generate_hash(length=6)}",
				"start_date": add_days(nowdate(), 3),
				"end_date": add_days(nowdate(), 30),
				"start_time": "09:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"description": "Seats",
				"batch_details": "Seats",
				"published": 1,
				"seat_count": seat_count,
				"instructors": [{"instructor": self.instructor}],
				"courses": [{"course": self.course}],
			}
		)
		batch.insert()
		return batch.name

	def enroll_learner(self, batch):
		member = self._create_user(
			f"seat-stu-{frappe.generate_hash(length=6)}@example.com", "Stu", "Dent", ["LMS Student"]
		).name
		self._create_batch_enrollment(member, batch)

	def pending_payment(self, batch):
		member = self._create_user(
			f"seat-buyer-{frappe.generate_hash(length=6)}@example.com", "Buy", "Er", ["LMS Student"]
		).name
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		return frappe.get_doc(
			{
				"doctype": "LMS Payment",
				"member": member,
				"billing_name": "Seat Buyer",
				"amount": 100,
				"currency": "INR",
				"payment_for_document_type": "LMS Batch",
				"payment_for_document": batch,
				"payment_received": 0,
			}
		).insert(ignore_permissions=True, ignore_mandatory=True)

	def reminders_to(self, member):
		return frappe.db.count(
			"Email Queue Recipient",
			{"recipient": member, "creation": [">=", self.started_at]},
		)

	def run_reminders(self):
		self.started_at = now_datetime()
		frappe.get_doc(
			{
				"doctype": "Email Account",
				"email_account_name": f"Seat Outgoing {frappe.generate_hash(length=6)}",
				"email_id": "seat-outgoing@example.com",
				"enable_outgoing": 1,
				"default_outgoing": 1,
				"smtp_server": "smtp.example.com",
				"password": "password",
			}
		).insert()
		with change_settings("LMS Settings", send_payment_reminders_for_batch=1):
			send_payment_reminder()

	def test_zero_seats_is_never_sold_out(self):
		batch = self.make_batch(0)
		self.enroll_learner(batch)
		self.assertFalse(is_batch_sold_out(self.pending_payment(batch)))

	def test_batch_with_free_seats_is_not_sold_out(self):
		batch = self.make_batch(2)
		self.enroll_learner(batch)
		self.assertFalse(is_batch_sold_out(self.pending_payment(batch)))

	def test_batch_at_its_seat_limit_is_sold_out(self):
		batch = self.make_batch(1)
		self.enroll_learner(batch)
		self.assertTrue(is_batch_sold_out(self.pending_payment(batch)))

	def test_unlimited_batch_still_gets_reminders(self):
		batch = self.make_batch(0)
		self.enroll_learner(batch)
		payment = self.pending_payment(batch)
		self.run_reminders()
		self.assertEqual(self.reminders_to(payment.member), 1)

	def test_full_batch_gets_no_reminders(self):
		batch = self.make_batch(1)
		self.enroll_learner(batch)
		payment = self.pending_payment(batch)
		self.run_reminders()
		self.assertEqual(self.reminders_to(payment.member), 0)
>>>>>>> a522cc0 (test: cover seat limits in payment reminders)
