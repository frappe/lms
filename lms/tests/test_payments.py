from unittest.mock import MagicMock, patch

import frappe
import frappe.client
import requests
from frappe.utils import add_to_date, set_request

from lms.lms.doctype.lms_payment.lms_payment import checkout, get_order_summary
from lms.lms.payments import checkout as payments_module
from lms.lms.payments.callbacks import PAYMENT_RECHECKS, recheck_payment, update_payment_record
from lms.lms.payments.checkout import Checkout, get_billing_address
from lms.lms.payments.coupons import apply_coupon, hold_coupon
from lms.lms.payments.enrollment import complete_enrollment
from lms.lms.pricing import get_billing_country, get_country_code
from lms.lms.roles import Role
from lms.tests.fixtures.gateway import record_gateway_request
from lms.tests.fixtures.razorpay import mock_razorpay
from lms.tests.test_helpers import BaseTestUtils

PRICE = 500
BILLING = {
	"billing_name": "Buyer",
	"address_line1": "1 Test Street",
	"city": "Mumbai",
	"country": "India",
	"state": "Gujarat",
	"source": "Website",
	"member_consent": 1,
}


class FakeController:
	"""The payments app's gateway controller: it makes the order and the checkout page."""

	def __init__(self):
		self.orders, self.payment_urls = [], []

	def get_payment_url(self, **kwargs):
		self.payment_urls.append(kwargs)
		self.orders.append({"receipt": kwargs.get("receipt"), "amount": kwargs["amount"]})
		return "https://example.test/checkout"


class PaymentTestCase(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Instructor", Role.INSTRUCTOR)
		cls.buyer = cls._user("Buyer")
		cls.other = cls._user("Other Buyer")
		cls.course = cls._course_with_lessons(
			cls.instructor, paid_course=1, course_price=PRICE, currency="INR"
		).name
		# nosemgrep: lms-exists-then-insert - test fixture; a duplicate fails on the primary key
		if not frappe.db.exists("LMS Source", "Website"):
			frappe.get_doc({"doctype": "LMS Source", "source": "Website"}).insert()

	def setUp(self):
		super().setUp()
		self.controller = FakeController()
		patcher = patch.object(payments_module, "get_controller", return_value=self.controller)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.razorpay = self.enter(mock_razorpay())

	def enter(self, context):
		value = context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		return value

	def payment(self, member=None, amount=PRICE, currency="INR", **values):
		payment = frappe.new_doc("LMS Payment")
		payment.update(
			{
				"member": member or self.buyer,
				"billing_name": "Buyer",
				"amount": amount,
				"currency": currency,
				"payment_for_document_type": "LMS Course",
				"payment_for_document": self.course,
				**values,
			}
		)
		payment.flags.ignore_mandatory = True
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		return payment.insert(ignore_permissions=True)

	def batch(self, course=None, instructor=None):
		title = f"Batch {frappe.generate_hash(length=8)}"
		return self._create_batch(course or self.course, instructor or self.instructor, title, None).name

	def callback(self, payment, target=None, **data):
		frappe.flags.data = {
			"payment": payment.name,
			"payment_gateway": "Razorpay",
			"razorpay_payment_id": "pay_x",
			**data,
		}
		try:
			update_payment_record(*(target or ("LMS Course", self.course)))
		finally:
			frappe.flags.data = None

	def paid(self, payment):
		return frappe.db.get_value("LMS Payment", payment.name, "payment_received")

	def enrolled(self, member=None):
		return bool(
			frappe.db.exists("LMS Enrollment", {"course": self.course, "member": member or self.buyer})
		)


class TestCheckout(PaymentTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("LMS Settings", "payment_gateway", "Razorpay")

	def buy(self, country="India", located_in=None, **billing):
		frappe.db.set_single_value("LMS Settings", "apply_gst", 1)
		frappe.set_user(self.buyer)
		with patch("lms.lms.payments.coupons.get_country_code", return_value=located_in):
			checkout("course", self.course, {**BILLING, "country": country, **billing})
		frappe.set_user("Administrator")
		return frappe.get_last_doc("LMS Payment", filters={"member": self.buyer}, order_by="modified desc")

	def test_the_gateway_makes_the_order_with_the_payment_as_its_receipt(self):
		"""The callback accepts a gateway payment only for the order of the LMS Payment credited."""
		payment = self.buy()
		self.assertEqual(len(self.controller.payment_urls), 1)
		self.assertIsNone(self.controller.payment_urls[0].get("order_id"))
		self.assertEqual(self.controller.payment_urls[0]["payment_capture"], 1)
		self.assertEqual(
			frappe.db.get_value("LMS Payment", payment.name, "payment_for_document"), self.course
		)

	def test_an_address_another_user_saved_with_the_buyers_email_is_not_billed(self):
		email = frappe.db.get_value("User", self.buyer, "email")
		frappe.set_user(self.other)
		planted = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": frappe.generate_hash(length=8),
				"address_type": "Billing",
				"address_line1": "Elsewhere",
				"city": "Oslo",
				"country": "Norway",
				"email_id": email,
			}
		).insert()
		frappe.set_user(self.buyer)
		self.assertIsNone(get_billing_address())
		self.assertNotEqual(get_billing_country(), "Norway")
		payment = self.buy()
		self.assertEqual(frappe.db.get_value("Address", planted.name, "city"), "Oslo")
		self.assertEqual(frappe.db.get_value("Address", payment.address, "owner"), self.buyer)
		frappe.set_user(self.buyer)
		self.assertEqual(get_billing_address()["name"], payment.address)

	def test_a_retry_at_the_same_price_reuses_the_unpaid_payment(self):
		"""#2517: every checkout attempt added another unpaid LMS Payment."""
		first = self.buy()
		self.assertEqual(self.buy().name, first.name)
		self.assertNotEqual(self.buy("Nepal").name, first.name)
		self.assertEqual(frappe.db.count("LMS Payment", {"member": self.buyer, "payment_received": 0}), 2)
		frappe.db.set_value("LMS Payment", first.name, "payment_received", 1)
		frappe.db.delete("LMS Enrollment", {"course": self.course, "member": self.buyer})
		self.assertNotEqual(self.buy().name, first.name)

	def test_checkout_refuses_a_total_the_buyer_did_not_see(self):
		frappe.db.set_value("LMS Course", self.course, "course_price", PRICE + 100)
		self.addCleanup(frappe.db.set_value, "LMS Course", self.course, "course_price", PRICE)
		frappe.set_user(self.buyer)
		with self.assertRaises(frappe.ValidationError):
			checkout("course", self.course, BILLING, expected_total=PRICE)
		frappe.set_user("Administrator")
		self.assertEqual(self.controller.payment_urls, [])

	def test_checkout_validates_consent_state_and_tax_ids_whatever_the_form_does(self):
		frappe.set_user(self.buyer)
		bad = [
			{"member_consent": 0},
			{"state": ""},
			{"gstin": "27AAAAA0000A1Z5"},
			{"gstin": "abc", "pan": "AAAAA0000A", "state": "Gujarat"},
			{"pan": "x", "state": "Gujarat"},
		]
		for change in bad:
			with self.assertRaises(frappe.ValidationError, msg=str(change)):
				checkout("course", self.course, {**BILLING, "state": "Gujarat", **change})
		frappe.set_user("Administrator")
		self.assertEqual(self.controller.payment_urls, [])

	def test_gst_and_pan_are_dropped_from_an_address_outside_india(self):
		payment = self.buy("United States", gstin="27AAAAA0000A1Z5", pan="AAAAA0000A")
		self.assertEqual((payment.gstin, payment.pan), (None, None))

	def test_a_retry_saves_the_billing_details_the_buyer_corrected(self):
		"""The reused payment is what the invoice is made from."""
		first = self.buy()
		retry = self.buy(billing_name="Buyer Ltd", gstin="27AAAAA0000A1Z5", pan="AAAAA0000A", city="Pune")
		self.assertEqual(retry.name, first.name)
		self.assertEqual((retry.billing_name, retry.gstin), ("Buyer Ltd", "27AAAAA0000A1Z5"))
		self.assertEqual(frappe.db.get_value("Address", retry.address, "city"), "Pune")

	def test_a_row_paid_while_a_retry_waited_for_it_is_not_reused(self):
		first = self.buy()
		frappe.db.set_value("LMS Payment", first.name, "payment_received", 1)
		get_all = frappe.get_all

		def stale_read(doctype, *args, **kwargs):
			# The retry's unlocked read, taken before the callback committed the payment.
			filters = args[0] if args else kwargs.get("filters")
			if (
				doctype == "LMS Payment"
				and isinstance(filters, dict)
				and filters.get("payment_received") == 0
			):
				return [first.name]
			return get_all(doctype, *args, **kwargs)

		with patch.object(payments_module.frappe, "get_all", stale_read):
			retry = self.buy()
		self.assertNotEqual(retry.name, first.name)
		self.assertEqual(frappe.db.get_value("LMS Payment", first.name, "payment_received"), 1)

	def test_gst_follows_the_billing_country_or_where_the_buyer_is(self):
		"""D1-6: the price and GST followed a country the learner typed."""
		for country, located_in, charged in (
			("India", None, 590),
			("Nepal", None, 500),
			("Nepal", "India", 590),
		):
			with self.subTest(country=country, located_in=located_in):
				self.controller.payment_urls.clear()
				payment = self.buy(country, located_in)
				self.assertEqual(self.controller.payment_urls[0]["amount"], charged)
				self.assertEqual(payment.amount_with_gst or PRICE, charged)

	def test_a_total_is_whole_cents(self):
		"""Razorpay truncates a total such as 588.8199999999999 and then refuses the payment."""
		frappe.db.set_value("LMS Course", self.course, "course_price", 499)
		frappe.db.set_single_value("LMS Settings", "apply_gst", 1)
		frappe.set_user(self.buyer)
		summary = get_order_summary("course", self.course, country="India")
		self.assertEqual(summary["total_amount"], 588.82)
		self.assertIn("588.82", summary["total_amount_formatted"])

	def test_checkout_refuses_what_is_not_for_sale(self):
		"""D1-7: unpublished, started or sold-out items, and the wrong purchase kind."""
		frappe.set_user(self.buyer)
		self.assertRaises(frappe.ValidationError, Checkout("certificate", self.course).check_for_sale)
		frappe.db.set_value("LMS Course", self.course, "published", 0)
		with self.assertRaisesRegex(frappe.ValidationError, "not for sale|does not exist"):
			get_order_summary("course", self.course)
		with self.assertRaises(frappe.ValidationError):
			checkout("course", self.course, {**BILLING, "country": None})
		self.assertEqual(self.controller.payment_urls, [])

	def test_a_course_closed_to_self_enrollment_is_not_sold_but_a_payment_made_still_enrolls(self):
		payment = self.payment()
		frappe.db.set_value("LMS Course", self.course, "disable_self_learning", 1)
		frappe.set_user(self.buyer)
		with self.assertRaisesRegex(frappe.ValidationError, "Contact the Administrator"):
			checkout("course", self.course, BILLING)
		frappe.set_user("Administrator")
		frappe.db.set_value("LMS Payment", payment.name, "payment_received", 1)
		complete_enrollment(payment.name, "LMS Course", self.course)
		self.assertTrue(self.enrolled())

	def test_checkout_is_rate_limited_so_coupons_cannot_be_guessed(self):
		"""D1-15: the order summary and checkout were a coupon-code oracle."""
		set_request(method="POST", path="/api/method/lms.lms.doctype.lms_payment.lms_payment.checkout")
		self.addCleanup(delattr, frappe.local, "request")
		self.set_request_ip(f"10.1.0.{frappe.generate_hash(length=4)}")
		frappe.set_user(self.buyer)
		for _attempt in range(120):
			with self.assertRaises(frappe.ValidationError):
				checkout("no-such-kind", "x", {})
		with self.assertRaises(frappe.RateLimitExceededError):
			checkout("no-such-kind", "x", {})


class TestVisitorCountry(BaseTestUtils):
	def test_each_visitor_is_looked_up_once_whether_or_not_it_succeeds(self):
		found = MagicMock()
		found.json.return_value = {"status": "success", "countryCode": "IN"}
		for answer, country in (([found], "India"), (requests.ConnectionError, None)):
			self.set_request_ip(f"10.2.0.{frappe.generate_hash(length=8)}")
			with (
				self.subTest(country=country),
				patch("lms.lms.pricing.requests.get", side_effect=answer) as get,
				patch("lms.lms.pricing.frappe.log_error") as log_error,
			):
				for _request in range(2):
					frappe.local.request_cache.clear()
					self.assertEqual(get_country_code(), country)
				get.assert_called_once()
				self.assertEqual(log_error.call_count, 0 if country else 1)


class TestPaymentCallback(PaymentTestCase):
	def test_a_second_gateway_payment_for_a_paid_row_is_reported_for_a_refund(self):
		payment = self.payment()
		self.razorpay.add_payment("pay_first", receipt=payment.name, amount=PRICE * 100)
		self.callback(payment, razorpay_payment_id="pay_first")
		self.razorpay.add_payment("pay_second", receipt=payment.name, amount=PRICE * 100)
		with patch("lms.lms.payments.records.frappe.log_error") as log_error:
			self.callback(payment, razorpay_payment_id="pay_second")
		self.assertEqual(log_error.call_args.kwargs["title"], "A learner may have paid twice")
		self.assertEqual(frappe.db.get_value("LMS Payment", payment.name, "payment_id"), "pay_first")

	def test_a_second_paid_checkout_for_the_same_course_is_reported_for_a_refund(self):
		first, second = self.payment(), self.payment(amount=PRICE - 50)
		frappe.db.set_value("LMS Payment", first.name, "payment_received", 1)
		complete_enrollment(first.name, "LMS Course", self.course)
		frappe.db.set_value("LMS Payment", second.name, "payment_received", 1)
		with patch("lms.lms.payments.enrollment.frappe.log_error") as log_error:
			complete_enrollment(second.name, "LMS Course", self.course)
		self.assertEqual(log_error.call_args.kwargs["title"], "A learner may have paid twice")
		self.assertIn(first.name, log_error.call_args.kwargs["message"])

	def test_a_matching_gateway_payment_enrolls_the_member_who_paid(self):
		payment = self.payment()
		self.razorpay.add_payment("pay_x", receipt=payment.name, amount=PRICE * 100)
		frappe.set_user("Guest")
		self.callback(payment, order_id="order_forged")
		frappe.set_user("Administrator")
		self.assertEqual(self.paid(payment), 1)
		self.assertTrue(self.enrolled())
		self.assertFalse(self.enrolled("Guest"))
		self.assertEqual(frappe.db.get_value("LMS Payment", payment.name, "order_id"), "order_pay_x")

	def test_a_gateway_payment_that_does_not_match_is_refused(self):
		for case, receipt_of_other, gateway in (
			("another checkout", True, {}),
			("lower amount", False, {"amount": 10 * 100}),
			("other currency", False, {"currency": "USD"}),
			("not captured", False, {"status": "failed"}),
		):
			with self.subTest(case=case):
				payment, other = self.payment(), self.payment(amount=10)
				gateway_id = f"pay_{frappe.generate_hash(length=6)}"
				receipt = other.name if receipt_of_other else payment.name
				self.razorpay.add_payment(gateway_id, receipt=receipt, **{"amount": PRICE * 100, **gateway})
				self.callback(payment, razorpay_payment_id=gateway_id)
				self.assertEqual(self.paid(payment), 0)
		self.callback(self.payment(), razorpay_payment_id="pay_unknown")
		self.assertFalse(self.enrolled())

	def test_an_unreachable_gateway_is_checked_again_later(self):
		payment = self.payment()

		def unreachable(_payment_id):
			from razorpay.errors import ServerError

			raise ServerError("down")

		self.razorpay.payment.fetch = unreachable
		with patch("time.sleep"), patch("frappe.enqueue") as enqueue:
			self.callback(payment)
		self.assertEqual(self.paid(payment), 0)
		self.assertEqual(enqueue.call_args.args, ("lms.lms.payments.callbacks.recheck_payment",))

	def test_a_lookup_razorpay_cannot_answer_is_rechecked_three_times_and_a_rejected_one_never(self):
		from razorpay.errors import BadRequestError, ServerError

		for error, lookups, recheck, queued in (
			(ServerError, 3, 1, 2),
			(ServerError, 3, PAYMENT_RECHECKS, None),
			(BadRequestError, 1, 0, None),
		):
			with self.subTest(error=error.__name__, recheck=recheck):
				payment, asked = self.payment(), []

				def fail(payment_id, error=error, asked=asked):
					asked.append(payment_id)
					raise error("no answer")

				self.razorpay.payment.fetch = fail
				data = {
					"payment": payment.name,
					"payment_gateway": "Razorpay",
					"razorpay_payment_id": "pay_x",
				}
				with (
					patch("time.sleep"),
					patch("frappe.enqueue") as enqueue,
					patch("lms.lms.payments.records.frappe.log_error") as log_error,
				):
					recheck_payment(data, "LMS Course", self.course, recheck)
				self.assertEqual(len(asked), lookups)
				self.assertEqual(self.paid(payment), 0)
				if queued:
					self.assertEqual(enqueue.call_args.kwargs["recheck"], queued)
				else:
					enqueue.assert_not_called()
					self.assertEqual(log_error.call_args.kwargs["title"], "Payment callback refused")

	def test_a_payment_for_another_course_cannot_complete_this_course_or_a_batch(self):
		"""The callback names the document, so a cheap course's payment was sent for a dear one."""
		cheap = self._course_with_lessons(
			self.instructor, paid_course=1, course_price=10, currency="INR"
		).name
		batch = self.batch()
		payment = self.payment(amount=10, payment_for_document=cheap)
		self.razorpay.add_payment("pay_cheap", receipt=payment.name, amount=10 * 100)
		for target in (("LMS Course", self.course), ("LMS Batch", batch)):
			with self.subTest(target=target):
				self.callback(payment, target=target, razorpay_payment_id="pay_cheap")
				self.assertEqual(self.paid(payment), 0)
		self.assertFalse(self.enrolled())
		self.assertFalse(frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": self.buyer}))

	def test_razorpay_must_have_charged_the_total_with_gst_to_the_paisa(self):
		for paise, paid in ((58882, 1), (58881, 0), (49900, 0)):
			with self.subTest(paise=paise):
				payment = self.payment(amount=499, amount_with_gst=588.82)
				gateway_id = f"pay_{frappe.generate_hash(length=6)}"
				self.razorpay.add_payment(gateway_id, receipt=payment.name, amount=paise)
				self.callback(payment, razorpay_payment_id=gateway_id)
				self.assertEqual(self.paid(payment), paid)

	def test_a_callback_relabelled_as_another_gateway_is_not_taken_at_its_word(self):
		"""The browser can amend the gateway's name, which once chose whether Razorpay was asked."""
		cheap = self.payment(amount=10)
		self.razorpay.add_payment("pay_cheap", receipt=cheap.name, amount=10 * 100)
		for razorpay_payment_id in ("pay_cheap", None):
			with self.subTest(razorpay_payment_id=razorpay_payment_id):
				frappe.set_user(self.buyer)
				payment = self.payment()
				self.callback(
					payment,
					payment_gateway="Stripe",
					stripe_token_id=f"tok_{frappe.generate_hash(length=6)}",
					razorpay_payment_id=razorpay_payment_id,
				)
				frappe.set_user("Administrator")
				self.assertEqual(self.paid(payment), 0)
		self.assertFalse(self.enrolled())

	def test_a_request_that_names_a_razorpay_payment_is_only_checked_with_razorpay(self):
		frappe.set_user(self.buyer)
		payment = self.payment()
		request = record_gateway_request(payment, gateway="Razorpay")
		data = {**frappe.parse_json(request.data), "payment_gateway": "Stripe", "razorpay_payment_id": None}
		request.db_set("data", frappe.as_json(data))
		self.callback(payment, payment_gateway="Stripe", razorpay_payment_id=None)
		for user in (self.buyer, "Guest"):
			frappe.set_user(user)
			update_payment_record("LMS Course", self.course)
		frappe.set_user("Administrator")
		self.assertEqual(self.paid(payment), 0)
		self.assertFalse(self.enrolled())

	def test_without_a_gateway_lookup_only_the_payments_own_member_completes_it(self):
		payment = self.payment(member=self.other)
		frappe.set_user(self.buyer)
		self.callback(payment, payment_gateway="PayPal", razorpay_payment_id=None)
		frappe.set_user("Administrator")
		self.assertEqual(self.paid(payment), 0)

	def test_a_return_without_a_session_still_enrolls_the_buyer(self):
		frappe.set_user(self.buyer)
		payment = self.payment()
		record_gateway_request(payment, gateway="Paytm")
		frappe.set_user("Guest")
		frappe.flags.data = None
		update_payment_record("LMS Course", self.course)
		frappe.set_user("Administrator")
		self.assertEqual(self.paid(payment), 1)
		self.assertTrue(frappe.db.exists("LMS Enrollment", {"member": self.buyer, "course": self.course}))

	def test_a_gateways_answer_does_not_change_the_charge_that_was_requested(self):
		frappe.set_user(self.buyer)
		payment = self.payment()
		name = record_gateway_request(payment, amount=1).name
		request = frappe.get_doc("Integration Request", name)
		with patch.object(frappe.db, "commit"):  # it would end the test's savepoint
			request.update_status({"amount": PRICE, "payment": "another", "token": "t"}, "Completed")
		data = frappe.parse_json(frappe.db.get_value("Integration Request", name, "data"))
		self.assertEqual((data["amount"], data["payment"], data["token"]), (1, payment.name, "t"))
		self.callback(payment, payment_gateway="Paytm", razorpay_payment_id=None)
		frappe.set_user("Administrator")
		self.assertEqual(self.paid(payment), 0)

	def test_a_request_without_a_charge_gains_none_later_but_razorpay_keeps_its_paise(self):
		payment = self.payment()
		for gateway, stored in (("Stripe", {}), ("Razorpay", {"amount": PRICE * 100})):
			request = record_gateway_request(payment, gateway=gateway)
			request.db_set("data", "{}")
			with self.subTest(gateway=gateway), patch.object(frappe.db, "commit"):
				request.reload()
				request.update_status({"amount": PRICE * 100}, "Queued")
				self.assertEqual(frappe.parse_json(request.data), stored)

	def test_a_checkout_page_charge_must_cover_the_price(self):
		"""The page posts the amount the gateway charges, so a buyer could pay a fraction."""
		for amount, paid in ((PRICE, 1), (1, 0), (f"{PRICE - 0.001:.3f}", 0)):
			with self.subTest(amount=amount):
				frappe.set_user(self.buyer)
				payment = self.payment()
				record_gateway_request(payment, amount=amount)
				self.callback(
					payment, payment_gateway="Stripe", razorpay_payment_id=None, stripe_token_id="tok"
				)
				frappe.set_user("Administrator")
				self.assertEqual(self.paid(payment), paid)


class TestCoupons(PaymentTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.moderator = cls._user("Coupon Moderator", Role.MODERATOR)

	def coupon(self, **values):
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		return frappe.get_doc(
			{
				"doctype": "LMS Coupon",
				"code": f"C{frappe.generate_hash(length=8)}".upper(),
				"discount_type": "Percentage",
				"percentage_discount": 10,
				"enabled": 1,
				"applicable_items": [{"reference_doctype": "LMS Course", "reference_name": self.course}],
				**values,
			}
		).insert(ignore_permissions=True)

	def redemptions(self, coupon):
		return frappe.db.get_value("LMS Coupon", coupon.name, "redemption_count")

	def test_a_discount_stays_between_nothing_and_the_price(self):
		for values in (
			{"discount_type": "Fixed Amount", "fixed_amount_discount": -200},
			{"percentage_discount": 150},
		):
			with self.subTest(values=values), self.assertRaises(frappe.ValidationError):
				self.coupon(**values)
		coupon = self.coupon(discount_type="Fixed Amount", fixed_amount_discount=1500, currency="INR")
		self.assertEqual(
			apply_coupon("LMS Course", self.course, coupon.code, PRICE, "INR", "INR")[:2], (PRICE, 0)
		)

	def test_a_free_checkout_enrolls_and_counts_one_redemption_however_often_it_is_sent(self):
		coupon = self.coupon(percentage_discount=100)
		frappe.set_user(self.buyer)
		for _ in range(3):
			checkout("course", self.course, BILLING, coupon=coupon.code)
		frappe.set_user("Administrator")
		self.assertTrue(self.enrolled())
		self.assertEqual(self.redemptions(coupon), 1)
		self.assertEqual(frappe.db.count("LMS Payment", {"coupon": coupon.name}), 1)

	def test_a_free_redemption_past_the_usage_limit_is_refused(self):
		coupon = self.coupon(percentage_discount=100, usage_limit=1)
		frappe.db.set_value("LMS Coupon", coupon.name, "redemption_count", 1)
		frappe.set_user(self.buyer)
		with self.assertRaises(frappe.ValidationError):
			checkout("course", self.course, BILLING, coupon=coupon.code)
		self.assertFalse(self.enrolled())

	def test_a_replayed_callback_credits_one_payment_and_one_redemption(self):
		coupon = self.coupon()
		paid = self.payment(coupon=coupon.name, amount=450)
		self.razorpay.add_payment("pay_first", receipt=paid.name, amount=450 * 100)
		self.callback(paid, razorpay_payment_id="pay_first")
		open_checkout = self.payment(coupon=coupon.name, amount=450)
		self.callback(open_checkout, razorpay_payment_id="pay_first")
		self.assertEqual((self.paid(paid), self.paid(open_checkout)), (1, 0))
		self.assertEqual(self.redemptions(coupon), 1)

	def test_a_paid_redemption_past_the_usage_limit_still_enrolls_and_is_reported(self):
		"""The limit is checked before payment; a buyer who paid meanwhile keeps what they bought."""
		coupon = self.coupon(usage_limit=1)
		frappe.db.set_value("LMS Coupon", coupon.name, "redemption_count", 1)
		payment = self.payment(coupon=coupon.name, amount=450)
		self.razorpay.add_payment("pay_over", receipt=payment.name, amount=450 * 100)
		with patch("lms.lms.payments.enrollment.frappe.log_error") as log_error:
			self.callback(payment, razorpay_payment_id="pay_over")
		self.assertEqual(log_error.call_args.kwargs["title"], "Coupon redeemed beyond its usage limit")
		self.assertTrue(self.enrolled())
		self.assertEqual(self.redemptions(coupon), 2)

	def test_an_open_order_holds_its_coupon_against_the_usage_limit(self):
		second = self._course_with_lessons(
			self.instructor, paid_course=1, course_price=PRICE, currency="INR"
		).name
		items = [
			{"reference_doctype": "LMS Course", "reference_name": name} for name in (self.course, second)
		]
		coupon = self.coupon(usage_limit=1, applicable_items=items)
		order = {"address": BILLING, "coupon": coupon.code}
		frappe.set_user(self.buyer)
		for _ in range(2):
			checkout("course", self.course, **order)
		self.assertEqual(frappe.db.count("LMS Payment", {"coupon": coupon.name}), 1)
		with self.assertRaisesRegex(frappe.ValidationError, "Pay for that order"):
			checkout("course", second, **order)
		frappe.set_user(self.other)
		with self.assertRaisesRegex(frappe.ValidationError, "another purchase"):
			checkout("course", self.course, **order)
		# A payment callback holds the row, so the locked read passes over it.
		with (
			patch("lms.lms.payments.coupons.locked_get_all", return_value=[]),
			self.assertRaisesRegex(frappe.ValidationError, "another purchase"),
		):
			checkout("course", self.course, **order)

		hours_ago = add_to_date(None, hours=-2)
		frappe.db.set_value(
			"LMS Payment", {"coupon": coupon.name}, "modified", hours_ago, update_modified=False
		)
		frappe.set_user(self.buyer)
		checkout("course", second, **order)

	def test_a_free_order_does_not_take_the_use_an_open_order_holds(self):
		cheap = self._course_with_lessons(
			self.instructor, paid_course=1, course_price=100, currency="INR"
		).name
		items = [{"reference_doctype": "LMS Course", "reference_name": name} for name in (self.course, cheap)]
		coupon = self.coupon(
			usage_limit=1,
			applicable_items=items,
			discount_type="Fixed Amount",
			fixed_amount_discount=100,
			currency="INR",
		)
		frappe.set_user(self.buyer)
		checkout("course", self.course, address=BILLING, coupon=coupon.code)
		with self.assertRaisesRegex(frappe.ValidationError, "Pay for that order"):
			checkout("course", cheap, address=BILLING, coupon=coupon.code)

	def test_a_coupon_without_a_limit_is_never_locked(self):
		order = {"member": self.buyer}
		limited, unlimited = self.coupon(usage_limit=1).name, self.coupon().name
		with patch("lms.lms.payments.coupons.locked_get_all", return_value=[]) as lock:
			self.assertFalse(hold_coupon(unlimited, order))
			lock.assert_not_called()
			self.assertTrue(hold_coupon(limited, order))

	def test_a_quote_in_a_coupon_code_stays_data(self):
		self.coupon()
		frappe.set_user(self.buyer)
		for code in ("' OR '1'='1", "x' OR enabled = 1 -- "):
			with self.subTest(code=code), self.assertRaisesRegex(frappe.ValidationError, "not valid"):
				get_order_summary("course", self.course, coupon=code)

	def test_coupons_are_for_moderators_only(self):
		"""Not even the instructor of the course a coupon discounts reads or makes one."""
		coupon = self.coupon()
		for user in (self.instructor, self.buyer, "Guest"):
			frappe.set_user(user)
			with self.subTest(user=user):
				with self.assertRaises(frappe.PermissionError):
					frappe.client.get("LMS Coupon", coupon.name)
				with self.assertRaises(frappe.PermissionError):
					frappe.client.get("LMS Coupon Item", coupon.applicable_items[0].name)
				with self.assertRaises(frappe.PermissionError):
					frappe.client.insert(
						{
							"doctype": "LMS Coupon",
							"code": f"M{frappe.generate_hash(length=6)}".upper(),
							"discount_type": "Percentage",
							"percentage_discount": 100,
							"applicable_items": [
								{"reference_doctype": "LMS Course", "reference_name": self.course}
							],
						}
					)
		frappe.set_user(self.moderator)
		self.assertEqual(frappe.client.get("LMS Coupon", coupon.name)["name"], coupon.name)


class TestSourceSearch(BaseTestUtils):
	def test_the_page_length_is_capped_and_zero_lists_no_more_than_one(self):
		from lms.lms.doctype.lms_source.lms_source import MAX_SEARCH_RESULTS, search_sources

		for i in range(MAX_SEARCH_RESULTS + 1):
			frappe.get_doc({"doctype": "LMS Source", "source": f"page-src-{i}"}).insert(
				ignore_if_duplicate=True
			)
		self.assertEqual(
			len(search_sources("LMS Source", "page-src-", "name", 0, 1000, {})), MAX_SEARCH_RESULTS
		)
		self.assertEqual(len(search_sources("LMS Source", "page-src-", "name", 0, 0, {})), 1)
