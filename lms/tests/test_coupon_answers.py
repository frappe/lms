from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate, set_request

from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_order_summary

REFUSAL = "This coupon code is not valid for this purchase."


class TestCouponAnswers(BaseTestUtils):
	def setUp(self):
		super().setUp()
		# A learner without a country is looked up on ip-api.com.
		country = patch("lms.lms.utils.get_country_code", return_value=None)
		country.start()
		self.addCleanup(country.stop)
		self.hash = frappe.generate_hash(length=6)
		instructor = self._user("Author", "Course Creator")
		self.course, self.other_course = (
			self._create_course(f"Coupon Answers {kind} {self.hash}", instructor=instructor)
			for kind in ("One", "Two")
		)
		self.course.db_set({"paid_course": 1, "course_price": 100, "currency": "INR"})
		self.student = self._user("Student", "LMS Student")
		self.addCleanup(frappe.set_user, "Administrator")

	def _user(self, name, role):
		return self._create_user(
			f"coupon-answers-{name.lower()}-{self.hash}@example.com", "Coupon", name, [role]
		).name

	def _code(self, course=None, **values):
		coupon = frappe.get_doc(
			{
				"doctype": "LMS Coupon",
				"code": f"ANS{frappe.generate_hash(length=8)}".upper(),
				"discount_type": "Percentage",
				"percentage_discount": 10,
				"enabled": 1,
				"applicable_items": [
					{"reference_doctype": "LMS Course", "reference_name": (course or self.course).name}
				],
			}
		).insert()
		# Set past the form's own checks, as time and redemptions do.
		if values:
			coupon.db_set(values)
		return coupon.code

	def _answer(self, code):
		with self.assertRaises(frappe.ValidationError) as caught:
			get_order_summary("LMS Course", self.course.name, coupon=code)
		return str(caught.exception)

	def test_every_unusable_code_gets_the_same_answer(self):
		codes = {
			"unknown": "NO-SUCH-CODE",
			"disabled": self._code(enabled=0),
			"expired": self._code(expires_on=add_days(nowdate(), -1)),
			"used up": self._code(usage_limit=1, redemption_count=1),
			"another course": self._code(self.other_course),
		}
		frappe.set_user(self.student)
		for case, code in codes.items():
			with self.subTest(case=case):
				self.assertEqual(self._answer(code), REFUSAL)

	def test_a_fixed_amount_comes_off_the_regular_price_only(self):
		code = self._code(discount_type="Fixed Amount", fixed_amount_discount=50)
		self.course.db_set("amount_usd", 60)
		frappe.db.set_single_value("LMS Settings", "show_usd_equivalent", 1)
		frappe.db.delete("Payment Country", {"parent": "LMS Settings"})
		frappe.get_doc("LMS Settings").append("exception_country", {"country": "India"}).insert()
		frappe.clear_document_cache("LMS Settings", "LMS Settings")
		frappe.set_user(self.student)

		order = get_order_summary("LMS Course", self.course.name, coupon=code, country="India")
		self.assertEqual((order.currency, order.discount_amount), ("INR", 50))
		order = get_order_summary("LMS Course", self.course.name, country="United States")
		self.assertEqual((order.currency, order.total_amount), ("USD", 60))
		with self.assertRaisesRegex(frappe.ValidationError, REFUSAL):
			get_order_summary("LMS Course", self.course.name, coupon=code, country="United States")

	def test_each_user_has_an_hourly_limit(self):
		set_request(method="POST", path="/api/method/lms.lms.utils.get_order_summary")
		self.addCleanup(delattr, frappe.local, "request")
		frappe.set_user(self.student)
		for _attempt in range(120):
			self._answer("NO-SUCH-CODE")
		with self.assertRaises(frappe.RateLimitExceededError):
			get_order_summary("LMS Course", self.course.name, coupon="NO-SUCH-CODE")
