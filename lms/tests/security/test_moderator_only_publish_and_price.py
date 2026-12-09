import frappe
import frappe.client

from lms.lms.roles import Role
from lms.lms.test_helpers import BaseTestUtils


class TestModeratorOnlyPublishAndPrice(BaseTestUtils):
	"""Only a Moderator publishes or prices a course or batch, even its own instructor and
	even through REST."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		suffix = frappe.generate_hash(length=6)
		cls.instructor = cls._create_user_with_other_email("Price Instructor", [Role.INSTRUCTOR]).name
		cls.moderator = cls._create_user_with_other_email("Price Moderator", [Role.MODERATOR]).name
		cls._require_no_moderators(cls.instructor)
		cls.course = cls._create_course(title=f"Price Course {suffix}", instructor=cls.instructor).name
		frappe.db.set_value("LMS Course", cls.course, "published", 0)
		cls.batch = cls._create_batch(
			cls.course, instructor=cls.instructor, title=f"Price Batch {suffix}", evaluator=None
		).name
		frappe.db.set_value("LMS Batch", cls.batch, {"published": 0, "owner": cls.instructor})

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_an_instructor_cannot_publish_or_price_their_course(self):
		frappe.set_user(self.instructor)
		for values in (
			{"published": 1},
			{"paid_course": 1},
			{"paid_certificate": 1},
			{"course_price": 100},
			{"currency": "EUR"},
			{"enable_country_prices": 1},
		):
			with self.subTest(values=values), self.assertRaisesRegex(frappe.PermissionError, "Moderator"):
				frappe.client.set_value("LMS Course", self.course, values)
		frappe.client.set_value("LMS Course", self.course, "short_introduction", "Still editable")

	def _sell_certificate(self):
		frappe.db.set_value(
			"LMS Course",
			self.course,
			{"enable_certification": 1, "paid_certificate": 1, "course_price": 100, "currency": "INR"},
		)

	def test_an_instructor_cannot_turn_a_paid_certificate_off(self):
		self._sell_certificate()
		frappe.set_user(self.instructor)
		for values in (
			{"enable_certification": 0, "paid_certificate": 0},
			{"enable_certification": 0},
			{"paid_certificate": 0},
		):
			with self.subTest(values=values), self.assertRaisesRegex(frappe.PermissionError, "Moderator"):
				frappe.client.set_value("LMS Course", self.course, values)
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "paid_certificate"), 1)

	def test_an_instructor_cannot_turn_a_paid_certificate_back_on(self):
		# Only a site that ran the unreleased dormant-price change stores this.
		self._sell_certificate()
		frappe.db.set_value("LMS Course", self.course, "enable_certification", 0)
		frappe.set_user(self.instructor)
		with self.assertRaisesRegex(frappe.PermissionError, "paid certificate"):
			frappe.client.set_value("LMS Course", self.course, "enable_certification", 1)

	def test_an_instructor_cannot_make_a_paid_certificate_free_in_two_saves(self):
		self._sell_certificate()
		frappe.set_user(self.instructor)
		with self.assertRaisesRegex(frappe.PermissionError, "paid certificate"):
			frappe.client.set_value(
				"LMS Course", self.course, {"enable_certification": 0, "paid_certificate": 0}
			)
		with self.assertRaisesRegex(frappe.PermissionError, "paid certificate"):
			frappe.client.set_value("LMS Course", self.course, "enable_certification", 0)
		self.assertEqual(
			frappe.db.get_value("LMS Course", self.course, ["enable_certification", "paid_certificate"]),
			(1, 1),
		)

	def test_a_moderator_turning_a_paid_certificate_off_clears_its_price(self):
		self._sell_certificate()
		frappe.set_user(self.moderator)
		with self.assertRaisesRegex(frappe.ValidationError, "Turn on the certificate"):
			frappe.client.set_value("LMS Course", self.course, "enable_certification", 0)
		frappe.client.set_value("LMS Course", self.course, {"enable_certification": 0, "paid_certificate": 0})
		self.assertEqual(
			frappe.db.get_value("LMS Course", self.course, ["enable_certification", "paid_certificate"]),
			(0, 0),
		)
		frappe.client.set_value("LMS Course", self.course, {"enable_certification": 1, "paid_certificate": 1})
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "paid_certificate"), 1)

	def test_an_instructor_toggles_a_free_certificate(self):
		frappe.db.set_value("LMS Course", self.course, {"enable_certification": 1, "paid_certificate": 0})
		frappe.set_user(self.instructor)
		frappe.client.set_value("LMS Course", self.course, "enable_certification", 0)
		frappe.client.set_value("LMS Course", self.course, "enable_certification", 1)
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "enable_certification"), 1)

	def test_an_instructor_cannot_add_a_country_price(self):
		frappe.set_user(self.instructor)
		course = frappe.get_doc("LMS Course", self.course)
		course.append("prices", {"country": "India", "price_type": "Fixed", "amount": 10, "currency": "INR"})
		with self.assertRaises(frappe.PermissionError):
			course.save()

	def test_a_new_course_cannot_start_published(self):
		frappe.set_user(self.instructor)
		course = frappe.get_doc(
			{
				"doctype": "LMS Course",
				"title": f"Born Published {frappe.generate_hash(length=6)}",
				"short_introduction": "x",
				"description": "x",
				"published": 1,
				"instructors": [{"instructor": self.instructor}],
			}
		)
		with self.assertRaises(frappe.PermissionError):
			course.insert()

	def test_an_instructor_cannot_publish_or_price_their_batch(self):
		frappe.set_user(self.instructor)
		for values in ({"published": 1}, {"paid_batch": 1}, {"amount": 50}, {"currency": "EUR"}):
			with self.subTest(values=values), self.assertRaisesRegex(frappe.PermissionError, "Moderator"):
				frappe.client.set_value("LMS Batch", self.batch, values)
		frappe.client.set_value("LMS Batch", self.batch, "description", "Still editable")

	def test_a_moderator_publishes_and_prices(self):
		frappe.set_user(self.moderator)
		frappe.client.set_value("LMS Course", self.course, {"published": 1, "course_price": 10})
		frappe.client.set_value("LMS Batch", self.batch, {"published": 1, "amount": 10})
		self.assertEqual(frappe.db.get_value("LMS Course", self.course, "published"), 1)
		self.assertEqual(frappe.db.get_value("LMS Batch", self.batch, "published"), 1)
