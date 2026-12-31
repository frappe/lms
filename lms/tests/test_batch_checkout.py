from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import add_days, nowdate

from lms.lms.payments import get_payment_link
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import complete_enrollment

CHECKOUT_URL = "https://pay.example.com/checkout"
ADDRESS = {
	"billing_name": "Batch Buyer",
	"address_line1": "1 Test Street",
	"city": "Mumbai",
	"country": "India",
	"source": "Website",
	"member_consent": 1,
}


class TestBatchCheckout(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self.hash = frappe.generate_hash(length=6)
		instructor = self._user("Author", "Course Creator")
		self._create_evaluator(instructor)
		course = self._create_course(f"Batch Checkout Course {self.hash}", instructor=instructor)
		self.batch = self._create_batch(
			course.name, instructor=instructor, title=f"Batch Checkout {self.hash}", evaluator=instructor
		)
		self.batch.db_set(
			{
				"paid_batch": 1,
				"amount": 100,
				"currency": "INR",
				"seat_count": 1,
				"start_date": add_days(nowdate(), 3),
			}
		)
		self.buyer, self.other = self._user("Buyer", "LMS Student"), self._user("Other", "LMS Student")
		# nosemgrep: lms-exists-then-insert - test fixture; a duplicate fails on the primary key
		if not frappe.db.exists("LMS Source", "Website"):
			frappe.get_doc({"doctype": "LMS Source", "source": "Website"}).insert()

		gateway = MagicMock()
		gateway.get_payment_url.return_value = CHECKOUT_URL
		patcher = patch("lms.lms.payments.get_controller", return_value=gateway)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.addCleanup(frappe.set_user, "Administrator")

	def _user(self, name, role):
		return self._create_user(
			f"batch-checkout-{name.lower()}-{self.hash}@example.com", "Batch", name, [role]
		).name

	def _checkout_as(self, user):
		frappe.set_user(user)
		try:
			return get_payment_link("LMS Batch", self.batch.name, ADDRESS, 0)
		finally:
			frappe.set_user("Administrator")

	def _payments(self):
		return frappe.get_all("LMS Payment", {"payment_for_document": self.batch.name}, pluck="name")

	def test_a_full_batch_takes_no_payment(self):
		self.assertEqual(self._checkout_as(self.buyer), CHECKOUT_URL)
		complete_enrollment(self._payments()[0], "LMS Batch", self.batch.name)

		with self.assertRaisesRegex(frappe.ValidationError, "sold out"):
			self._checkout_as(self.other)
		self.assertEqual(len(self._payments()), 1)

	def test_a_closed_batch_takes_no_payment(self):
		self.batch.db_set("start_date", add_days(nowdate(), -2))
		with self.assertRaisesRegex(frappe.ValidationError, "already started"):
			self._checkout_as(self.buyer)
		self.assertEqual(self._payments(), [])

	def test_a_learner_who_paid_is_enrolled_after_the_window_closed(self):
		self._checkout_as(self.buyer)
		self.batch.db_set("start_date", add_days(nowdate(), -2))

		complete_enrollment(self._payments()[0], "LMS Batch", self.batch.name)

		self.assertTrue(
			frappe.db.exists("LMS Batch Enrollment", {"batch": self.batch.name, "member": self.buyer})
		)

	def test_an_enrolled_learner_of_a_full_batch_goes_to_the_batch(self):
		self._checkout_as(self.buyer)
		complete_enrollment(self._payments()[0], "LMS Batch", self.batch.name)

		self.assertIn(self.batch.name, self._checkout_as(self.buyer))
