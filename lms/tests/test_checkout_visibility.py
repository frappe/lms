import frappe

from lms.lms.api import verify_billing_access
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_order_summary


class TestCheckoutVisibility(BaseTestUtils):
	"""The billing page answers a hidden course or batch as if it did not exist."""

	def setUp(self):
		super().setUp()
		self.hash = frappe.generate_hash(length=6)
		self.author = self._user("Author", "Course Creator")
		self.student = self._user("Student", "LMS Student")
		course = self._create_course(f"Hidden Course {self.hash}", instructor=self.author)
		self._create_evaluator(self.author)
		batch = self._create_batch(
			course.name, instructor=self.author, title=f"Hidden Batch {self.hash}", evaluator=self.author
		)
		course.db_set({"paid_course": 1, "course_price": 100, "currency": "INR", "published": 0})
		batch.db_set({"paid_batch": 1, "amount": 100, "currency": "INR", "published": 0})
		self.items = [("LMS Course", course.name, "course"), ("LMS Batch", batch.name, "batch")]

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _user(self, name, role):
		return self._create_user(
			f"hidden-{name.lower()}-{self.hash}@example.com", "Hidden", name, [role]
		).name

	def _refusal(self, doctype, name):
		with self.assertRaises(frappe.DoesNotExistError) as caught:
			get_order_summary(doctype, name)
		return str(caught.exception)

	def test_a_hidden_item_reads_as_missing(self):
		frappe.set_user(self.student)
		for doctype, name, billing_type in self.items:
			with self.subTest(doctype=doctype):
				self.assertEqual(self._refusal(doctype, name), self._refusal(doctype, "no-such-item"))
				self.assertEqual(
					verify_billing_access(doctype, name, billing_type),
					verify_billing_access(doctype, "no-such-item", billing_type),
				)

	def test_a_free_hidden_item_reads_as_missing(self):
		frappe.db.set_value("LMS Course", self.items[0][1], "paid_course", 0)
		frappe.db.set_value("LMS Batch", self.items[1][1], "paid_batch", 0)
		frappe.set_user(self.student)
		for doctype, name, _billing_type in self.items:
			with self.subTest(doctype=doctype):
				self.assertEqual(self._refusal(doctype, name), self._refusal(doctype, "no-such-item"))

	def test_an_author_sees_the_price_of_a_hidden_item(self):
		frappe.set_user(self.author)
		for doctype, name, _billing_type in self.items:
			with self.subTest(doctype=doctype):
				self.assertEqual(get_order_summary(doctype, name).name, name)

	def test_a_learner_sees_the_price_of_a_published_item(self):
		for doctype, name, _billing_type in self.items:
			frappe.db.set_value(doctype, name, "published", 1)
		frappe.set_user(self.student)
		for doctype, name, _billing_type in self.items:
			with self.subTest(doctype=doctype):
				self.assertEqual(get_order_summary(doctype, name).name, name)
