# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

from unittest.mock import MagicMock, patch

import frappe

from lms.lms import payments
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_order_summary
from lms.patches.v2_0.move_usd_amounts_to_country_prices import execute


class TestCountryPrices(BaseTestUtils):
	"""Checkout charges the buyer's country price, worked out on the server."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		suffix = frappe.generate_hash(length=6)
		instructor = cls._create_user(f"price-{suffix}@example.com", "Price", "Author", ["Course Creator"])
		cls.course = cls._create_course(f"Priced Course {suffix}", instructor.name)
		cls.course.db_set({"paid_course": 1, "course_price": 100, "currency": "USD"}, update_modified=False)

	def set_prices(self, *rows, enabled=1):
		course = frappe.get_doc("LMS Course", self.course.name)
		course.enable_country_prices = enabled
		course.set("prices", list(rows))
		return course.save()

	def charged(self, country, ip_country):
		with patch("lms.lms.utils.get_country_code", return_value=ip_country):
			summary = get_order_summary("LMS Course", self.course.name, country=country)
		return summary.amount, summary.currency

	def make_coupon(self, discount_type, **values):
		return frappe.get_doc(
			{
				"doctype": "LMS Coupon",
				"code": f"PRICE{frappe.generate_hash(length=6)}".upper(),
				"discount_type": discount_type,
				"enabled": 1,
				"applicable_items": [{"reference_doctype": "LMS Course", "reference_name": self.course.name}],
				**values,
			}
		).insert()

	def pay(self, coupon):
		gateway = MagicMock()
		with (
			patch.object(payments, "get_controller", return_value=gateway),
			patch("lms.lms.utils.get_country_code", return_value="India"),
		):
			payments.get_payment_link(
				"LMS Course",
				self.course.name,
				{
					"billing_name": "Buyer",
					"address_line1": "1 Street",
					"city": "Pune",
					"country": "India",
					"source": "Website",
					"member_consent": 1,
				},
				0,
				coupon.code,
			)
			summary = get_order_summary("LMS Course", self.course.name, coupon.code, "India")
		return gateway.get_payment_url.call_args.kwargs, summary

	def test_the_buyers_country_price_is_charged(self):
		self.set_prices(
			{"country": "India", "price_type": "Fixed", "amount": 4999, "currency": "INR"},
			{"country": "Brazil", "price_type": "Percent Off", "percent_off": 33.5},
		)
		self.assertEqual(self.charged("India", "India"), (4999, "INR"))
		# 33.5% off 100 USD is 66.5, rounded half up to whole dollars as the Settings preview does.
		self.assertEqual(self.charged("Brazil", "Brazil"), (67, "USD"))
		self.assertEqual(self.charged("Pakistan", "Pakistan"), (100, "USD"))

	def test_a_declared_country_needs_the_ip_there_too(self):
		self.set_prices({"country": "India", "price_type": "Fixed", "amount": 4999, "currency": "INR"})
		self.assertEqual(self.charged("India", "United States"), (100, "USD"))
		self.assertEqual(self.charged("India", None), (100, "USD"))

	def test_with_the_switch_off_everyone_pays_the_regular_price(self):
		self.set_prices(
			{"country": "India", "price_type": "Fixed", "amount": 4999, "currency": "INR"}, enabled=0
		)
		self.assertEqual(self.charged("India", "India"), (100, "USD"))

	def test_a_price_must_be_unique_positive_and_below_the_regular_one(self):
		india = {"country": "India", "price_type": "Fixed", "amount": 10, "currency": "INR"}
		with self.assertRaises(frappe.ValidationError):
			self.set_prices(india, india)
		with self.assertRaises(frappe.ValidationError):
			self.set_prices({**india, "amount": 0})
		with self.assertRaises(frappe.ValidationError):
			self.set_prices({**india, "amount": 100, "currency": "USD"})
		with self.assertRaises(frappe.ValidationError):
			self.set_prices({"country": "India", "price_type": "Percent Off", "percent_off": 100})

	def test_a_percent_off_must_leave_something_to_pay(self):
		# 99.6% off 100 is 0.4, which rounds to a free checkout.
		with self.assertRaisesRegex(frappe.ValidationError, "rounds to zero"):
			self.set_prices({"country": "India", "price_type": "Percent Off", "percent_off": 99.6})
		course = self.set_prices({"country": "India", "price_type": "Percent Off", "percent_off": 90})
		course.course_price = 4
		with self.assertRaisesRegex(frappe.ValidationError, "rounds to zero"):
			course.save()

	def test_checkout_charges_the_shown_country_price_and_refuses_a_fixed_coupon(self):
		self.set_prices({"country": "India", "price_type": "Fixed", "amount": 4999, "currency": "INR"})

		with self.assertRaisesRegex(frappe.ValidationError, "price for your country"):
			self.pay(self.make_coupon("Fixed Amount", fixed_amount_discount=50))

		charged, shown = self.pay(self.make_coupon("Percentage", percentage_discount=10))
		self.assertEqual((charged["amount"], charged["currency"]), (shown.total_amount, "INR"))
		self.assertEqual(shown.discount_amount, 499.9)

	def test_the_patch_makes_the_usd_amount_regular_and_the_local_price_subsidized(self):
		frappe.db.delete("Singles", {"doctype": "LMS Settings", "field": "show_usd_equivalent"})
		frappe.db.sql(
			"insert into tabSingles (doctype, field, value) values ('LMS Settings', 'show_usd_equivalent', '1')"
		)
		upgraded = frappe.db.has_column("LMS Course", "amount_usd") and frappe.db.table_exists(
			"Payment Country"
		)
		if upgraded:
			self.set_prices(enabled=0)
			self.course.db_set({"course_price": 5000, "currency": "INR"}, update_modified=False)
			frappe.db.set_value("LMS Course", self.course.name, "amount_usd", 100, update_modified=False)
			frappe.db.delete("Payment Country", {"parenttype": "LMS Settings"})
			frappe.db.sql(
				"""insert into `tabPayment Country` (name, parent, parenttype, parentfield, idx, country)
				values (%s, 'LMS Settings', 'LMS Settings', 'exception_country', 1, 'India')""",
				frappe.generate_hash(length=10),
			)

		execute()
		execute()

		self.assertFalse(
			frappe.db.exists("Singles", {"doctype": "LMS Settings", "field": "show_usd_equivalent"})
		)
		if not upgraded:
			return
		course = frappe.db.get_value(
			"LMS Course",
			self.course.name,
			["course_price", "currency", "enable_country_prices"],
			as_dict=True,
		)
		self.assertEqual(
			(course.course_price, course.currency, course.enable_country_prices), (100, "USD", 1)
		)
		prices = frappe.get_all("LMS Price", {"parent": self.course.name}, ["country", "amount", "currency"])
		self.assertEqual(prices, [frappe._dict(country="India", amount=5000, currency="INR")])
		self.assertEqual(self.charged("India", "India"), (5000, "INR"))
		self.assertEqual(self.charged("Germany", "Germany"), (100, "USD"))
