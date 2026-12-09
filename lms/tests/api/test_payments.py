import unittest
from unittest.mock import patch

import frappe
from frappe.utils import set_request

from lms.lms import payments as payments_module
from lms.lms.doctype.lms_payment.lms_payment import checkout, get_order_summary
from lms.lms.payments import Checkout, clean_address
from lms.lms.test_helpers import BaseTestUtils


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
			f"payinstr-{hash}@example.com", "Ina", "Instructor", ["LMS Instructor"]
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
		return checkout(
			"course",
			self.course.name,
			{
				"billing_name": "Test Buyer",
				"address_line1": "1 Test Street",
				"city": "Test City",
				"country": "India",
				"pincode": "560001",
				"source": "Website",
				"member_consent": 1,
			},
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

	def _buy_course_billed_to(self, billing_country, located_in=None):
		original = frappe.db.get_single_value("LMS Settings", "apply_gst")
		frappe.db.set_single_value("LMS Settings", "apply_gst", 1)
		self.addCleanup(frappe.db.set_single_value, "LMS Settings", "apply_gst", original)

		with patch("lms.lms.payments.get_country_code", return_value=located_in):
			checkout(
				"course",
				self.course.name,
				{
					"billing_name": "Test Buyer",
					"address_line1": "1 Test Street",
					"city": "Test City",
					"country": billing_country,
					"source": "Website",
					"member_consent": 1,
				},
			)
		return frappe.get_last_doc("LMS Payment", filters={"member": frappe.session.user})

	def test_gst_follows_the_billing_address(self):
		payment = self._buy_course_billed_to("India")

		self.assertEqual(self.controller.get_payment_url_calls[0]["amount"], 590)
		self.assertEqual(payment.amount_with_gst, 590)

	def test_no_gst_for_a_billing_address_outside_india(self):
		payment = self._buy_course_billed_to("Nepal")

		self.assertEqual(self.controller.get_payment_url_calls[0]["amount"], 500)
		self.assertEqual(payment.amount_with_gst, 0)

	def test_gst_holds_for_a_buyer_in_india_who_names_another_country(self):
		payment = self._buy_course_billed_to("Nepal", located_in="India")

		self.assertEqual(self.controller.get_payment_url_calls[0]["amount"], 590)
		self.assertEqual(payment.amount_with_gst, 590)

	def test_the_address_keeps_only_billing_fields(self):
		address = clean_address({"country": "India", "city": "Pune", "links": [{"link_doctype": "Customer"}]})
		self.assertNotIn("links", address)
		self.assertEqual(address.city, "Pune")

	def test_checkout_refuses_what_is_not_for_sale(self):
		"""A certificate of a course without a paid certificate, and an unpublished course."""
		self.assertRaises(frappe.ValidationError, Checkout("certificate", self.course.name).check_for_sale)
		self.course.db_set("published", 0)
		self.addCleanup(self.course.db_set, "published", 1)
		learner = self._create_user(
			f"draft-buyer-{frappe.generate_hash(length=6)}@example.com", "Draft", "Buyer", ["LMS Student"]
		)
		frappe.set_user(learner.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaisesRegex(frappe.ValidationError, "not for sale"):
			get_order_summary("course", self.course.name)

	def test_a_checkout_without_a_billing_country_is_refused(self):
		"""Without one the price would follow an older address and the GST the
		profile, which can disagree."""
		with self.assertRaises(frappe.ValidationError):
			checkout(
				"course",
				self.course.name,
				{"billing_name": "Test Buyer", "address_line1": "1 Test Street", "city": "Test City"},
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

		summary = get_order_summary("course", self.course.name)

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


class TestCheckoutRateLimit(BaseTestUtils):
	def test_checkout_is_rate_limited_so_coupons_cannot_be_guessed(self):
		buyer = self._create_user(
			f"rl-buyer-{frappe.generate_hash(length=6)}@example.com", "Rate", "Limited", ["LMS Student"]
		)
		set_request(method="POST", path="/api/method/lms.lms.doctype.lms_payment.lms_payment.checkout")
		frappe.local.request_ip = f"10.1.0.{frappe.generate_hash(length=4)}"
		frappe.set_user(buyer.name)
		try:
			for _attempt in range(120):
				with self.assertRaises(frappe.ValidationError):
					checkout("no-such-kind", "x", {})
			with self.assertRaises(frappe.RateLimitExceededError):
				checkout("no-such-kind", "x", {})
		finally:
			frappe.set_user("Administrator")
			del frappe.local.request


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
			f"pay-addr-ins-{cls.hash}@example.com", "Pay", "Instructor", ["LMS Instructor"]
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

	def _record_payment(self, address):
		checkout = Checkout("course", self.course)
		return checkout.record_payment(clean_address(address), checkout.get_summary(country="India"))

	def test_checkout_still_saves_and_links_the_address(self):
		self._as(self.student)
		payment = self._record_payment(self._address())
		self.assertTrue(payment.address)
		self.assertEqual(frappe.db.get_value("Address", payment.address, "email_id"), self.student)

	# Regression guard from the bulk-enroll PR (feat/bulk-enroll): LMS Payment.address
	# lost reqd, so checkout must still refuse a payment without one on its own.
	def test_checkout_refuses_a_blank_address(self):
		self._as(self.student)
		with self.assertRaises(frappe.MandatoryError):
			self._record_payment({"billing_name": "Student"})
		self.assertFalse(
			frappe.db.exists("LMS Payment", {"member": self.student, "payment_for_document": self.course})
		)
