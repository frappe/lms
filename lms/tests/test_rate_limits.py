# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import inspect
from unittest.mock import patch

import frappe

from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import start_quiz_attempt
from lms.lms.doctype.lms_settings.lms_settings import send_contact_us_email
from lms.tests.test_helpers import BaseTestUtils

HOUR, DAY = 60 * 60, 24 * 60 * 60

PAGES = (
	"lms.lms.catalog.courses.get_courses",
	"lms.lms.catalog.course.get_course_details",
	"lms.lms.catalog.batches.get_batches",
	"lms.lms.lessons.page.get_lesson",
)

# (method, calls, in how long): what writes, sends mail or costs money.
RARE_ACTIONS = (
	("lms.job.doctype.lms_job_application.lms_job_application.count_job_application", 30, HOUR),
	("lms.job.doctype.job_opportunity.job_opportunity.count_job_post", 3, HOUR),
	("lms.lms.doctype.lms_settings.lms_settings.count_contact_message", 5, DAY),
	("lms.lms.enrollments.courses.enroll_in_course", 30, HOUR),
	("lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment.enroll_in_batch", 30, HOUR),
	("lms.lms.doctype.lms_program.lms_program.enroll_in_program", 30, HOUR),
	("lms.lms.doctype.lms_payment.lms_payment.checkout", 120, HOUR),
)


class TestRateLimits(BaseTestUtils):
	"""A signed-in user is counted alone, so people behind one address do not use up each other's calls."""

	def setUp(self) -> None:
		super().setUp()
		self.user, self.neighbour = self._user("Limited"), self._user("Limited")
		for patcher in (
			patch("frappe.request", object()),
			patch.object(frappe.local, "request_ip", f"10.3.0.{frappe.generate_hash(length=6)}"),
		):
			patcher.start()
			self.addCleanup(patcher.stop)

	def is_refused(self, method: str, user: str, **form: str) -> bool:
		"""Whether the limiter stops the call; the method itself may refuse the made-up arguments."""
		fn = frappe.get_attr(method)
		args = ["x" for p in inspect.signature(fn).parameters.values() if p.default is p.empty]
		frappe.set_user(user)
		frappe.local.form_dict = frappe._dict(form)
		try:
			fn(*args)
		except frappe.RateLimitExceededError:
			return True
		except Exception:
			return False
		finally:
			frappe.set_user("Administrator")
		return False

	def use_up(self, method: str, identity: str, calls: int, seconds: int) -> None:
		key = frappe.cache.make_key(f"rl:{method}:{identity}:{seconds}")
		frappe.cache.incrby(key, calls)
		self.addCleanup(frappe.cache.delete, key)

	def assert_limit(self, method: str, calls: int, seconds: int) -> None:
		with self.subTest(method=method):
			self.use_up(method, self.user, calls - 1, seconds)
			self.assertFalse(self.is_refused(method, self.user))
			self.assertTrue(self.is_refused(method, self.user))
			self.assertFalse(self.is_refused(method, self.neighbour))

	def test_a_user_opens_2000_pages_an_hour(self) -> None:
		for method in PAGES:
			self.assert_limit(method, 2000, HOUR)

	def test_rare_actions_are_limited_for_each_user(self) -> None:
		for method, calls, seconds in RARE_ACTIONS:
			self.assert_limit(method, calls, seconds)

	def test_visitors_are_counted_by_address(self) -> None:
		self.use_up(PAGES[0], frappe.local.request_ip, 2000, HOUR)
		self.assertTrue(self.is_refused(PAGES[0], "Guest"))
		self.assertFalse(self.is_refused(PAGES[0], self.user))

	def test_a_user_takes_one_quiz_30_times_an_hour_and_others_still(self) -> None:
		method = "lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt.count_quiz_attempt"
		self.use_up(method, f"{self.user}:first", 30, HOUR)
		self.assertTrue(self.is_refused(method, self.user, quiz="first"))
		self.assertFalse(self.is_refused(method, self.user, quiz="second"))

	def test_a_quiz_is_counted_under_its_stored_name(self) -> None:
		"""The database finds a quiz by its name in any case, which must not start another count."""
		quiz = self._create_quiz(self._create_quiz_questions(), f"Quiz {frappe.generate_hash(length=6)}").name
		self.use_up(
			"lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt.count_quiz_attempt",
			f"Administrator:{quiz}",
			30,
			HOUR,
		)
		for name in (quiz, quiz.upper()):
			with self.subTest(name=name), self.assertRaises(frappe.RateLimitExceededError):
				start_quiz_attempt(name)

	def test_only_a_complete_contact_message_is_counted(self) -> None:
		frappe.db.set_single_value("LMS Settings", "contact_us_email", "contact@example.com")
		self.use_up("lms.lms.doctype.lms_settings.lms_settings.count_contact_message", self.user, 5, DAY)
		frappe.set_user(self.user)
		with self.assertRaisesRegex(frappe.ValidationError, "write a message"):
			send_contact_us_email("Hello", "")
		with self.assertRaises(frappe.RateLimitExceededError):
			send_contact_us_email("Hello", "<p>Hi</p>")
