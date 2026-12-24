import unittest

import frappe

from lms.lms import payments as payments_module
from lms.lms.payments import record_payment
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_order_summary


class FakeRazorpayController:
	"""Stands in for the payments app's RazorpaySettings.

	Mirrors the real controller: `get_payment_url` creates the order itself when
	the caller hasn't supplied an `order_id`, `create_order` converts rupees to
	paise, and both write an Integration Request. `direct_create_order_calls`
	records the calls that did *not* come from inside `get_payment_url`, i.e.
	the ones LMS made on its own.
	"""

	def __init__(self):
		self.create_order_calls = []
		self.direct_create_order_calls = []
		self.get_payment_url_calls = []
		self.integration_requests = []
		self._inside_get_payment_url = False

	def create_order(self, **kwargs):
		self.create_order_calls.append(kwargs)
		if not self._inside_get_payment_url:
			self.direct_create_order_calls.append(kwargs)
		paise = dict(kwargs, amount=int(kwargs["amount"] * 100))
		self.integration_requests.append(paise)
		return {"id": "order_TEST123"}

	def get_payment_url(self, **kwargs):
		self.get_payment_url_calls.append(dict(kwargs))
		self._inside_get_payment_url = True
		try:
			if not kwargs.get("order_id"):
				order = self.create_order(**kwargs)
				kwargs.update({"order_id": order.get("id")})
		finally:
			self._inside_get_payment_url = False
		self.integration_requests.append(kwargs)
		return "https://example.test/razorpay_checkout?token=IR-TEST"


class TestPaymentLink(BaseTestUtils):
	"""LMS used to pre-create the Razorpay order and hand the resulting
	`order_id` to `get_payment_url`, which creates the order itself whenever one
	is missing. That put gateway-specific order logic (and a hard-coded
	`if payment_gateway != "Razorpay"`) in LMS, duplicating what the payments app
	owns, while omitting the `receipt` / `payment_capture` fields the controller's
	order payload expects. Ordering the call through `get_payment_url` alone keeps
	LMS gateway-agnostic.
	"""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.instructor = cls._create_user(
			f"payinstr-{hash}@example.com", "Ina", "Instructor", ["Course Creator"]
		)
		cls.course = cls._create_course(title=f"Paid Payments Course {hash}", instructor=cls.instructor.email)
		cls.course.db_set({"paid_course": 1, "course_price": 500, "currency": "INR"}, update_modified=False)

	def setUp(self):
		super().setUp()
		self.controller = FakeRazorpayController()
		self.original_get_controller = payments_module.get_controller
		payments_module.get_controller = lambda gateway: self.controller

		self.original_gateway = frappe.db.get_single_value("LMS Settings", "payment_gateway")
		frappe.db.set_single_value("LMS Settings", "payment_gateway", "Razorpay")

	def tearDown(self):
		payments_module.get_controller = self.original_get_controller
		frappe.db.set_single_value("LMS Settings", "payment_gateway", self.original_gateway)
		super().tearDown()

	def _buy_course(self):
		return payments_module.get_payment_link(
			doctype="LMS Course",
			docname=self.course.name,
			address={
				"billing_name": "Test Buyer",
				"address_line1": "1 Test Street",
				"city": "Test City",
				"country": "India",
				"pincode": "560001",
				"source": "Website",
				"member_consent": 1,
			},
			payment_for_certificate=0,
		)

	def test_lms_never_calls_create_order_itself(self):
		"""The regression guard: order creation belongs to the gateway
		controller. Before the fix LMS called `create_order` directly whenever
		the gateway happened to be named Razorpay."""
		self._buy_course()

		self.assertEqual(self.controller.direct_create_order_calls, [])
		self.assertEqual(len(self.controller.get_payment_url_calls), 1)

	def test_controller_still_gets_an_order_created(self):
		"""Delegating must not lose the order. `get_payment_url` creates one
		because LMS no longer supplies an `order_id`."""
		self._buy_course()

		self.assertEqual(len(self.controller.create_order_calls), 1)
		self.assertIsNone(self.controller.get_payment_url_calls[0].get("order_id"))

	def test_payment_url_receives_the_amount_in_rupees(self):
		"""LMS passes the order total untouched; converting to paise is the
		controller's job."""
		self._buy_course()

		self.assertEqual(self.controller.get_payment_url_calls[0]["amount"], 500)

	def test_order_receipt_names_the_lms_payment(self):
		"""The payment callback accepts a Razorpay payment only when its order's
		receipt is the LMS Payment being credited."""
		self._buy_course()

		receipt = self.controller.create_order_calls[0]["receipt"]
		self.assertEqual(
			frappe.db.get_value("LMS Payment", receipt, "payment_for_document"), self.course.name
		)

	def _buy_course_billed_to(self, billing_country, country):
		original = frappe.db.get_single_value("LMS Settings", "apply_gst")
		frappe.db.set_single_value("LMS Settings", "apply_gst", 1)
		self.addCleanup(frappe.db.set_single_value, "LMS Settings", "apply_gst", original)

		frappe.call(
			payments_module.get_payment_link,
			doctype="LMS Course",
			docname=self.course.name,
			address={
				"billing_name": "Test Buyer",
				"address_line1": "1 Test Street",
				"city": "Test City",
				"country": billing_country,
				"source": "Website",
				"member_consent": 1,
			},
			payment_for_certificate=0,
			country=country,
		)
		return frappe.get_last_doc("LMS Payment", filters={"member": frappe.session.user})

	def test_gst_follows_the_billing_address_not_the_country_argument(self):
		payment = self._buy_course_billed_to("India", country="Nepal")

		self.assertEqual(self.controller.get_payment_url_calls[0]["amount"], 590)
		self.assertEqual(payment.amount_with_gst, 590)

	def test_no_gst_for_a_billing_address_outside_india(self):
		payment = self._buy_course_billed_to("Nepal", country="India")

		self.assertEqual(self.controller.get_payment_url_calls[0]["amount"], 500)
		self.assertEqual(payment.amount_with_gst, 0)

	def test_a_checkout_without_a_billing_country_is_refused(self):
		"""Without one the price would follow an older address and the GST the
		profile, which can disagree."""
		with self.assertRaises(frappe.ValidationError):
			payments_module.get_payment_link(
				doctype="LMS Course",
				docname=self.course.name,
				address={"billing_name": "Test Buyer", "address_line1": "1 Test Street", "city": "Test City"},
				payment_for_certificate=0,
			)
		self.assertEqual(self.controller.get_payment_url_calls, [])

	def test_the_summary_takes_currency_and_gst_from_one_country(self):
		"""A buyer billed in India whose profile says Nepal is charged INR, so GST
		applies too. GST used to read the profile while the currency read the address."""
		original = frappe.db.get_single_value("LMS Settings", "apply_gst")
		frappe.db.set_single_value("LMS Settings", "apply_gst", 1)
		self.addCleanup(frappe.db.set_single_value, "LMS Settings", "apply_gst", original)
		buyer = self._create_user(
			f"gst-buyer-{frappe.generate_hash(length=6)}@example.com", "Gst", "Buyer", ["LMS Student"]
		)
		frappe.db.set_value("User", buyer.name, "country", "Nepal")
		frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "Gst Buyer",
				"address_type": "Billing",
				"address_line1": "1 Test Street",
				"city": "Test City",
				"country": "India",
				"email_id": buyer.name,
			}
		).insert(ignore_permissions=True)
		frappe.set_user(buyer.name)
		self.addCleanup(frappe.set_user, "Administrator")

		summary = get_order_summary("LMS Course", self.course.name)

		self.assertEqual(summary.currency, "INR")
		self.assertEqual(summary.gst_applied, 90)

	def test_the_request_carrying_the_order_id_is_written_last(self):
		"""The controller writes two Integration Requests per attempt: the paise
		order payload, then the checkout payload with the `order_id`.
		`update_payment_record` resolves the payment with
		`order_by="creation desc" limit 1`, so it depends on the second one being
		the newer row. This documents that contract; the duplication itself lives
		in the payments app and is unchanged by this fix."""
		self._buy_course()

		self.assertEqual(len(self.controller.integration_requests), 2)
		self.assertNotIn("order_id", self.controller.integration_requests[0])
		self.assertEqual(self.controller.integration_requests[-1]["order_id"], "order_TEST123")


class TestPaymentsModuleShape(unittest.TestCase):
	def test_no_create_order_helper_remains(self):
		"""`create_order` in lms.lms.payments was a stale copy of logic that has
		since moved into the payments app."""
		self.assertFalse(
			hasattr(payments_module, "create_order"),
			"lms.lms.payments.create_order duplicates the payments app controller",
		)


class TestRecordPaymentAddress(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.hash = frappe.generate_hash(length=6).lower()
		cls.student = cls._create_user(
			f"pay-addr-{cls.hash}@example.com", "Pay", "Student", ["LMS Student"]
		).name
		instructor = cls._create_user(
			f"pay-addr-ins-{cls.hash}@example.com", "Pay", "Instructor", ["Course Creator"]
		).name
		cls.course = cls._create_course(f"Pay Addr Course {cls.hash}", instructor=instructor).name
		frappe.db.set_value(
			"LMS Course",
			cls.course,
			{"paid_course": 1, "course_price": 100, "currency": "INR"},
		)
		cls.source = (
			frappe.get_doc({"doctype": "LMS Source", "source": f"Test Source {cls.hash}"}).insert().name
		)

	def _as(self, user):
		frappe.set_user(user)
		self.addCleanup(frappe.set_user, "Administrator")

	def _address(self):
		return {
			"billing_name": "Bulk Student",
			"address_line1": "1 Main St",
			"city": "Pune",
			"country": "India",
			"phone": "9999999999",
			"source": self.source,
		}

	def test_the_doctype_no_longer_requires_an_address(self):
		self.assertFalse(frappe.get_meta("LMS Payment").get_field("address").reqd)

	def test_an_admin_payment_saves_without_an_address(self):
		payment = frappe.get_doc(
			{
				"doctype": "LMS Payment",
				"member": self.student,
				"billing_name": "Bulk Student",
				"amount": 100,
				"currency": "INR",
				"source": self.source,
				"payment_for_document_type": "LMS Course",
				"payment_for_document": self.course,
				"payment_received": 1,
			}
		).insert()
		self.assertFalse(payment.address)

	def test_checkout_still_saves_and_links_the_address(self):
		self._as(self.student)
		payment = record_payment(self._address(), "LMS Course", self.course, 100, 100, "INR")
		self.assertTrue(payment.address)
		self.assertEqual(frappe.db.get_value("Address", payment.address, "email_id"), self.student)

	# Regression guard from the bulk-enroll PR (feat/bulk-enroll): LMS Payment.address
	# lost reqd, so checkout must still refuse a payment without one on its own.
	def test_checkout_refuses_a_blank_address(self):
		self._as(self.student)
		with self.assertRaises(frappe.MandatoryError):
			record_payment({"billing_name": "Student"}, "LMS Course", self.course, 100, 100, "INR")
		self.assertFalse(
			frappe.db.exists("LMS Payment", {"member": self.student, "payment_for_document": self.course})
		)


class TestRecordPaymentReusesPending(BaseTestUtils):
	"""A member who drops off on the billing page, or whose gateway attempt fails, keeps an
	unpaid LMS Payment. Retrying the payment used to create a second row for the same
	document, so the list filled with duplicates (issue #2517)."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.hash = frappe.generate_hash(length=6).lower()
		cls.student = cls._create_user(
			f"pay-reuse-{cls.hash}@example.com", "Pay", "Student", ["LMS Student"]
		).name
		instructor = cls._create_user(
			f"pay-reuse-ins-{cls.hash}@example.com", "Pay", "Instructor", ["Course Creator"]
		).name
		cls.course = cls._create_course(f"Pay Reuse Course {cls.hash}", instructor=instructor).name
		frappe.db.set_value(
			"LMS Course",
			cls.course,
			{"paid_course": 1, "course_price": 100, "currency": "INR"},
		)
		cls.source = (
			frappe.get_doc({"doctype": "LMS Source", "source": f"Reuse Source {cls.hash}"}).insert().name
		)

	def setUp(self):
		frappe.set_user(self.student)
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(
			frappe.db.delete, "LMS Payment", {"member": self.student, "payment_for_document": self.course}
		)

	def _address(self):
		return {
			"billing_name": "Reuse Student",
			"address_line1": "1 Main St",
			"city": "Pune",
			"country": "India",
			"phone": "9999999999",
			"source": self.source,
		}

	def _pending_rows(self):
		return frappe.get_all(
			"LMS Payment",
			filters={"member": self.student, "payment_for_document": self.course},
			fields=["name", "amount", "order_id", "payment_id", "payment_received"],
			order_by="creation asc",
		)

	def test_a_retry_reuses_the_pending_payment(self):
		first = record_payment(self._address(), "LMS Course", self.course, 100, 100, "INR")
		second = record_payment(self._address(), "LMS Course", self.course, 100, 100, "INR")

		self.assertEqual(first.name, second.name)
		self.assertEqual(len(self._pending_rows()), 1)

	def test_a_retry_clears_the_previous_gateway_ids(self):
		first = record_payment(self._address(), "LMS Course", self.course, 100, 100, "INR")
		frappe.db.set_value(
			"LMS Payment",
			first.name,
			{"order_id": "order_OLD", "payment_id": "pay_OLD"},
			update_modified=False,
		)

		second = record_payment(self._address(), "LMS Course", self.course, 100, 100, "INR")

		self.assertEqual(second.name, first.name)
		self.assertFalse(second.order_id)
		self.assertFalse(second.payment_id)

	def test_a_retry_updates_the_amount_on_the_pending_row(self):
		record_payment(self._address(), "LMS Course", self.course, 100, 100, "INR")
		second = record_payment(self._address(), "LMS Course", self.course, 250, 250, "INR")

		self.assertEqual(second.amount, 250)
		self.assertEqual(len(self._pending_rows()), 1)

	def test_a_completed_payment_is_never_reused(self):
		first = record_payment(self._address(), "LMS Course", self.course, 100, 100, "INR")
		frappe.db.set_value(
			"LMS Payment", first.name, "payment_received", 1, update_modified=False
		)

		second = record_payment(self._address(), "LMS Course", self.course, 100, 100, "INR")

		self.assertNotEqual(second.name, first.name)
		self.assertEqual(len(self._pending_rows()), 2)

	def test_a_pending_payment_for_another_document_is_left_alone(self):
		other_course = self._create_course(f"Pay Reuse Other {self.hash}").name
		other = frappe.get_doc(
			{
				"doctype": "LMS Payment",
				"member": self.student,
				"billing_name": "Reuse Student",
				"amount": 100,
				"currency": "INR",
				"source": self.source,
				"payment_for_document_type": "LMS Course",
				"payment_for_document": other_course,
			}
		).insert(ignore_permissions=True)

		payment = record_payment(self._address(), "LMS Course", self.course, 100, 100, "INR")

		self.assertNotEqual(payment.name, other.name)
		self.assertTrue(frappe.db.exists("LMS Payment", other.name))
