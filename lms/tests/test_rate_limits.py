# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

import inspect
from unittest.mock import patch

import frappe

from lms.lms.api import send_contact_us_email
from lms.lms.doctype.lms_quiz.lms_quiz import submit_quiz
from lms.lms.test_helpers import BaseTestUtils
from lms.lms.utils import get_discussion_topics

HOUR, DAY = 60 * 60, 24 * 60 * 60

PAGES = (
	"lms.lms.api.get_job_opportunities",
	"lms.lms.api.get_job_opportunities_count",
	"lms.lms.api.get_job_details",
	"lms.lms.api.get_chart_details",
	"lms.lms.utils.get_courses",
	"lms.lms.utils.get_course_details",
	"lms.lms.utils.get_batches",
	"lms.lms.utils.get_lesson",
)

# (method, calls, in how long): what writes, sends mail or costs money.
RARE_ACTIONS = (
	("lms.job.doctype.job_opportunity.job_opportunity.report", 5, HOUR),
	("lms.job.doctype.job_opportunity.job_opportunity.count_job_post", 3, HOUR),
	("lms.job.doctype.lms_job_application.lms_job_application.count_job_application", 30, HOUR),
	("lms.lms.api.count_contact_message", 5, DAY),
	("lms.lms.doctype.lms_enrollment.lms_enrollment.count_course_enrollment", 30, HOUR),
	("lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment.count_batch_enrollment", 30, HOUR),
	("lms.lms.utils.enroll_in_program", 30, HOUR),
	("lms.lms.utils.count_discussion_topic", 20, HOUR),
	("lms.lms.utils.count_discussion_reply", 120, HOUR),
)


class TestRateLimits(BaseTestUtils):
	"""A signed-in user is counted alone, so people behind one address do not use up each other's calls."""

	def setUp(self):
		super().setUp()
		self.user, self.neighbour = (
			self._create_user(
				f"limited-{frappe.generate_hash(length=8)}@example.com", "Limited", "User", ["LMS Student"]
			).name,
			self._create_user(
				f"limited-{frappe.generate_hash(length=8)}@example.com", "Limited", "User", ["LMS Student"]
			).name,
		)
		for patcher in (
			patch("frappe.request", object()),
			patch.object(frappe.local, "request_ip", f"10.3.0.{frappe.generate_hash(length=6)}"),
		):
			patcher.start()
			self.addCleanup(patcher.stop)

	def is_refused(self, method: str, user: str, **form: str):
		"""Whether the limiter stops the call; the method itself may refuse the made-up arguments."""
		fn = frappe.get_attr(method)
		args = ["x" for p in inspect.signature(fn).parameters.values() if p.default is p.empty]
		frappe.set_user(user)
		frappe.local.form_dict = frappe._dict(form, cmd=method)
		try:
			fn(*args)
		except frappe.RateLimitExceededError:
			return True
		except Exception:
			return False
		finally:
			frappe.set_user("Administrator")
		return False

	def use_up(self, method: str, identity: str, calls: int, seconds: int):
		key = frappe.cache.make_key(f"rl:{method}:{identity}")
		frappe.cache.incrby(key, calls)
		frappe.cache.expire(key, seconds)
		self.addCleanup(frappe.cache.delete, key)

	def assert_limit(self, method: str, calls: int, seconds: int):
		with self.subTest(method=method):
			self.use_up(method, self.user, calls - 1, seconds)
			self.assertFalse(self.is_refused(method, self.user))
			self.assertTrue(self.is_refused(method, self.user))
			self.assertFalse(self.is_refused(method, self.neighbour))

	def test_a_user_opens_2000_pages_an_hour(self):
		for method in PAGES:
			self.assert_limit(method, 2000, HOUR)

	def test_rare_actions_are_limited_for_each_user(self):
		for method, calls, seconds in RARE_ACTIONS:
			self.assert_limit(method, calls, seconds)

	def test_visitors_are_counted_by_address(self):
		self.use_up(PAGES[0], frappe.local.request_ip, 2000, HOUR)
		self.assertTrue(self.is_refused(PAGES[0], "Guest"))
		self.assertFalse(self.is_refused(PAGES[0], self.user))

	def test_a_user_takes_one_quiz_30_times_an_hour_and_others_still(self):
		method = "lms.lms.doctype.lms_quiz.lms_quiz.count_quiz_submission"
		self.use_up(method, f"{self.user}:first", 30, HOUR)
		self.assertTrue(self.is_refused(method, self.user, quiz="first"))
		self.assertFalse(self.is_refused(method, self.user, quiz="second"))

	def test_a_quiz_is_counted_under_its_stored_name(self):
		"""The database finds a quiz by its name in any case, which must not start another count."""
		quiz = self._create_quiz(self._create_quiz_questions(), f"Quiz {frappe.generate_hash(length=6)}").name
		self.use_up(
			"lms.lms.doctype.lms_quiz.lms_quiz.count_quiz_submission", f"Administrator:{quiz}", 30, HOUR
		)
		for name in (quiz, quiz.upper()):
			with self.subTest(name=name), self.assertRaises(frappe.RateLimitExceededError):
				submit_quiz(name)

	def test_only_a_complete_contact_message_is_counted(self):
		frappe.db.set_single_value("LMS Settings", "contact_us_email", "contact@example.com")
		self.use_up("lms.lms.api.count_contact_message", self.user, 5, DAY)
		frappe.set_user(self.user)
		with self.assertRaisesRegex(frappe.ValidationError, "write a message"):
			send_contact_us_email("Hello", "")
		with self.assertRaises(frappe.RateLimitExceededError):
			send_contact_us_email("Hello", "<p>Hi</p>")

	def insert(self, user, /, **values):
		frappe.set_user(user)
		try:
			return frappe.get_doc(values).insert()
		finally:
			frappe.set_user("Administrator")

	def test_the_app_and_rest_inserts_are_counted(self):
		"""The pages create these through frappe.client.insert, so the documents count."""
		course = self._create_course(f"Limits {frappe.generate_hash(length=6)}", "Administrator")
		chapter = self._create_chapter(f"Limits {course.name}", course.name)
		lesson = self._create_lesson(f"Limits {course.name}", chapter.name, course.name)
		enrollment = {"doctype": "LMS Enrollment", "course": course.name, "member": self.user}
		topic = {
			"doctype": "Discussion Topic",
			"title": "Why?",
			"reference_doctype": "Course Lesson",
			"reference_docname": lesson.name,
		}
		self.insert(self.user, **enrollment)
		other = self._create_course(f"Limits {frappe.generate_hash(length=6)}", "Administrator").name
		question = self.insert(self.user, **topic).name
		self.insert(self.user, doctype="Discussion Reply", topic=question, reply="x")
		counters = (
			(
				"lms.lms.doctype.lms_enrollment.lms_enrollment.count_course_enrollment",
				30,
				{**enrollment, "course": other},
			),
			("lms.lms.utils.count_discussion_topic", 20, topic),
			(
				"lms.lms.utils.count_discussion_reply",
				120,
				{"doctype": "Discussion Reply", "topic": question, "reply": "x"},
			),
		)
		for method, calls, values in counters:
			with self.subTest(method=method):
				self.use_up(method, self.user, calls, HOUR)
				with self.assertRaises(frappe.RateLimitExceededError):
					self.insert(self.user, **values)
		# Staff enrolling someone is not that learner's own enrollment.
		self.use_up(counters[0][0], "Administrator", 30, HOUR)
		enrollment["member"] = self.neighbour
		self.assertTrue(self.insert("Administrator", **enrollment).name)

	def test_a_refused_enrollment_is_not_counted(self):
		first, second = (
			self._create_course(f"Limits {frappe.generate_hash(length=6)}", "Administrator").name
			for _course in range(2)
		)
		enrollment = {"doctype": "LMS Enrollment", "member": self.user}
		self.use_up(
			"lms.lms.doctype.lms_enrollment.lms_enrollment.count_course_enrollment", self.user, 28, HOUR
		)
		self.insert(self.user, **enrollment, course=first)
		for _attempt in range(3):
			with self.assertRaisesRegex(frappe.ValidationError, "already enrolled"):
				self.insert(self.user, **enrollment, course=first)
		self.assertTrue(self.insert(self.user, **enrollment, course=second).name)

	def test_a_new_question_is_saved_once_the_replies_are_used_up(self):
		"""The page sends a topic and its first reply apart, so a refused reply left an empty topic."""
		course = self._create_course(f"Limits {frappe.generate_hash(length=6)}", "Administrator")
		chapter = self._create_chapter(f"Limits {course.name}", course.name)
		lesson = self._create_lesson(f"Limits {course.name}", chapter.name, course.name)
		self.insert(self.user, doctype="LMS Enrollment", course=course.name, member=self.user)
		self.use_up("lms.lms.utils.count_discussion_reply", self.user, 120, HOUR)
		topic = self.insert(
			self.user,
			doctype="Discussion Topic",
			title="Why?",
			reference_doctype="Course Lesson",
			reference_docname=lesson.name,
		).name
		self.assertTrue(self.insert(self.user, doctype="Discussion Reply", topic=topic, reply="x").name)
		with self.assertRaises(frappe.RateLimitExceededError):
			self.insert(self.user, doctype="Discussion Reply", topic=topic, reply="x")

	def test_a_batch_a_learner_joins_is_counted(self):
		course = self._create_course(f"Limits {frappe.generate_hash(length=6)}", "Administrator")
		batch = self._create_batch(course.name, "Administrator", f"Batch {course.name}", evaluator=None)
		frappe.db.set_value("LMS Batch", batch.name, "allow_self_enrollment", 1)
		self.use_up(
			"lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment.count_batch_enrollment",
			self.user,
			30,
			HOUR,
		)
		with self.assertRaises(frappe.RateLimitExceededError):
			self.insert(self.user, doctype="LMS Batch Enrollment", batch=batch.name, member=self.user)

	def test_opening_a_lesson_is_not_a_new_discussion(self):
		course = self._create_course(f"Limits {frappe.generate_hash(length=6)}", "Administrator")
		chapter = self._create_chapter(f"Limits {course.name}", course.name)
		lesson = self._create_lesson(f"Limits {course.name}", chapter.name, course.name)
		self.insert(self.user, doctype="LMS Enrollment", course=course.name, member=self.user)
		self.use_up("lms.lms.utils.count_discussion_topic", self.user, 20, HOUR)
		frappe.set_user(self.user)
		thread = get_discussion_topics("Course Lesson", lesson.name, single_thread=True).name
		self.assertTrue(thread)
		self.use_up("lms.lms.utils.count_discussion_reply", self.user, 120, HOUR)
		with self.assertRaises(frappe.RateLimitExceededError):
			self.insert(self.user, doctype="Discussion Reply", topic=thread, reply="x")

	def post_job(self, user, **values):
		job = {
			"doctype": "Job Opportunity",
			"job_title": "Limited Job",
			"location": "Mumbai",
			"country": "India",
			"company_name": "Limits",
			"company_website": "https://example.com",
			"company_email_address": "jobs@example.com",
			"description": "x",
			"company_logo": "/assets/lms/images/lms-logo.png",
		}
		return self.insert(user, **{**job, **values}).name

	def test_only_a_saved_job_post_is_counted_and_a_moderator_has_no_limit(self):
		moderator = self._create_user(
			f"limited-{frappe.generate_hash(length=8)}@example.com", "Limited", "Moderator", ["Moderator"]
		).name
		for user, calls in ((self.user, 2), (moderator, 3)):
			self.use_up("lms.job.doctype.job_opportunity.job_opportunity.count_job_post", user, calls, HOUR)
		for _attempt in range(3):
			with self.assertRaises(frappe.ValidationError):
				self.post_job(self.user, company_website="not a website")
		self.assertTrue(self.post_job(self.user))
		with self.assertRaises(frappe.RateLimitExceededError):
			self.post_job(self.user)
		self.assertTrue(self.post_job(moderator))

	def apply(self, user, job, applicant):
		content = frappe.generate_hash()
		with patch("frappe.request", None):
			resume = self.insert(
				user, doctype="File", file_name="r.txt", is_private=1, content=content
			).file_url
		return self.insert(user, doctype="LMS Job Application", job=job, user=applicant, resume=resume)

	def test_only_a_persons_own_saved_application_is_counted(self):
		first, second, third = (self.post_job("Administrator") for _job in range(3))
		counter = "lms.job.doctype.lms_job_application.lms_job_application.count_job_application"
		self.use_up(counter, self.user, 28, HOUR)
		self.apply(self.user, first, self.user)
		with self.assertRaisesRegex(frappe.ValidationError, "already applied"):
			self.apply(self.user, first, self.user)
		self.apply(self.user, second, self.user)
		with self.assertRaises(frappe.RateLimitExceededError):
			self.apply(self.user, third, self.user)
		self.use_up(counter, "Administrator", 30, HOUR)
		self.assertTrue(self.apply("Administrator", third, self.neighbour).name)
