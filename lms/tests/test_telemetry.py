from unittest.mock import patch

import frappe
from frappe.cache_manager import clear_defaults_cache

from lms.lms import telemetry
from lms.lms.test_helpers import BaseTestUtils


class TestTelemetry(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._create_user(
			f"telemetry-instructor-{frappe.generate_hash(length=8)}@example.com",
			"Telemetry",
			"Instructor",
			["Course Creator"],
		)
		cls.learner = cls._create_user(
			f"telemetry-learner-{frappe.generate_hash(length=8)}@example.com",
			"Telemetry",
			"Learner",
			["LMS Student"],
		)
		cls._create_evaluator(cls.instructor.name)

	def setUp(self):
		super().setUp()
		# A test rolled back leaves the sample batch's name in the defaults cache.
		clear_defaults_cache("__default")
		capture = patch("lms.lms.telemetry.capture")
		self.capture = capture.start()
		self.addCleanup(capture.stop)
		enabled = patch("lms.lms.telemetry.pulse_enabled", return_value=True)
		enabled.start()
		self.addCleanup(enabled.stop)

	def _events(self):
		return [c.args[0] for c in self.capture.call_args_list]

	def _first(self, event):
		return [
			c.kwargs["properties"].get("is_first") for c in self.capture.call_args_list if c.args[0] == event
		]

	def _demo_course(self):
		"""The example course, made the way setup makes it: nothing sent, then kept by name."""
		frappe.flags.in_lms_demo = True
		try:
			course = self._course(published=1)
		finally:
			frappe.flags.in_lms_demo = False
		frappe.db.set_default(telemetry.DEMO_COURSE_KEY, course.name)
		return course

	def _demo_batch(self, course):
		frappe.flags.in_lms_demo = True
		try:
			batch = self._create_batch(
				course.name,
				instructor=self.instructor.name,
				title=f"Telemetry Demo Batch {frappe.generate_hash(length=8)}",
				evaluator=self.instructor.name,
			)
		finally:
			frappe.flags.in_lms_demo = False
		frappe.db.set_default(telemetry.DEMO_BATCH_KEY, batch.name)
		return batch

	def _course(self, title=None, published=0):
		course = frappe.new_doc("LMS Course")
		course.update(
			{
				"title": title or f"Telemetry Course {frappe.generate_hash(length=8)}",
				"short_introduction": "A course for telemetry tests",
				"description": "A course for telemetry tests",
				"published": published,
				"instructors": [{"instructor": self.instructor.name}],
			}
		)
		return course.insert()

	def _batch(self, course, title=None):
		"""Always a new batch: the shared helper returns an existing one with the same title."""
		batch = frappe.new_doc("LMS Batch")
		batch.update(
			{
				"title": title or f"Telemetry Batch {frappe.generate_hash(length=8)}",
				"start_date": frappe.utils.add_days(frappe.utils.today(), 7),
				"end_date": frappe.utils.add_days(frappe.utils.today(), 37),
				"start_time": "10:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"published": 1,
				"description": "A batch for telemetry tests",
				"batch_details": "A batch for telemetry tests",
				"evaluation_end_date": frappe.utils.add_days(frappe.utils.today(), 120),
				"instructors": [{"instructor": self.instructor.name}],
				"courses": [{"course": course.name, "evaluator": self.instructor.name}],
			}
		)
		return batch.insert()

	def _demo_batch(self, course):
		"""The sample batch as setup leaves it: made with nothing sent, then kept by name."""
		frappe.flags.in_lms_demo = True
		try:
			batch = self._batch(course, telemetry.DEMO_BATCH_TITLE)
		finally:
			frappe.flags.in_lms_demo = False
		frappe.db.set_default(telemetry.DEMO_BATCH_KEY, batch.name)
		return batch

	def test_a_course_is_followed_from_draft_to_unpublished(self):
		course = self._course()
		self.assertEqual(self._events(), ["course_created"])

		course.published = 1
		course.save()
		# Saved again while published: not a second publish.
		course.short_introduction = "Edited"
		course.save()
		course.published = 0
		course.save()

		self.assertEqual(self._events(), ["course_created", "course_published", "course_unpublished"])

	def test_a_course_created_published_counts_as_published(self):
		self._course(published=1)
		self.assertEqual(self._events(), ["course_created", "course_published"])

	def test_course_content_and_learners_are_followed(self):
		course = self._course(published=1)
		chapter = self._create_chapter(None, course.name)
		self._create_lesson(f"Lesson {frappe.generate_hash(length=6)}", chapter.name, course.name)
		self._create_enrollment(self.learner.name, course.name)

		self.assertEqual(
			self._events(),
			["course_created", "course_published", "chapter_created", "lesson_created", "enrolled_in_course"],
		)

	def test_the_demo_course_and_its_content_are_not_sent(self):
		course = self._demo_course()
		chapter = self._create_chapter(None, course.name)
		self._create_lesson(f"Lesson {frappe.generate_hash(length=6)}", chapter.name, course.name)
		self._create_enrollment(self.learner.name, course.name)

		self.assertEqual(self._events(), [])

	def test_the_demo_batch_and_its_learners_are_not_sent(self):
		batch = self._demo_batch(self._demo_course())
		self._create_batch_enrollment(self.learner.name, batch.name)
		# Published again by its owner: still the sample.
		batch.reload()
		batch.published = 0
		batch.save()
		batch.published = 1
		batch.save()

		self.assertEqual(self._events(), [])

	def test_a_real_batch_with_the_demo_title_is_sent(self):
		"""The sample is known by its saved name, so a batch that only shares its title counts."""
		course = self._course(published=1)
		self._demo_batch(course)
		self.capture.reset_mock()

		batch = self._batch(course, telemetry.DEMO_BATCH_TITLE)
		self._create_batch_enrollment(self.learner.name, batch.name)

		batch_events = [event for event in self._events() if "batch" in event]
		self.assertEqual(batch_events, ["batch_created", "batch_published", "enrolled_in_batch"])

	def test_the_demo_batch_does_not_make_the_first_real_batch_a_second(self):
		# A site whose only batch is the demo one; the test's rollback brings the rest back.
		frappe.db.delete("LMS Batch Enrollment")
		frappe.db.delete("LMS Batch")
		course = self._course(published=1)
		demo = self._demo_batch(course)
		self._create_batch_enrollment(self.learner.name, demo.name)
		frappe.db.delete(
			"DefaultValue",
			{"defkey": ["in", [f"lms_telemetry_sent:{e}" for e in ("batch_created", "enrolled_in_batch")]]},
		)

		batch = self._batch(course)
		self._create_batch_enrollment(self.learner.name, batch.name)

		self.assertEqual(self._first("batch_created"), [True])
		self.assertEqual(self._first("enrolled_in_batch"), [True])

	def test_nothing_is_sent_while_the_demo_is_created(self):
		frappe.flags.in_lms_demo = True
		self.addCleanup(setattr, frappe.flags, "in_lms_demo", False)

		self._course(published=1)

		self.assertEqual(self._events(), [])

	def test_is_first_says_whether_the_site_has_another(self):
		frappe.db.delete("DefaultValue", {"defkey": "lms_telemetry_sent:probe"})
		course = self._course()
		other = self._course()

		telemetry.send("probe", course, {"title": course.title})
		telemetry.send("probe", course, {"title": ["in", [course.title, other.title]]})

		self.assertEqual(self._first("probe"), [True, False])

	def test_publishing_again_is_not_a_second_first(self):
		frappe.db.set_value("LMS Course", {"published_on": ["is", "set"]}, "published_on", None)
		frappe.db.delete("DefaultValue", {"defkey": "lms_telemetry_sent:course_published"})
		course = self._course()
		course.published = 1
		course.save()
		course.published = 0
		course.save()
		course.published = 1
		course.save()

		self.assertEqual(self._first("course_published"), [True, False])

	def test_nothing_is_looked_up_when_pulse_is_off(self):
		with (
			patch("lms.lms.telemetry.pulse_enabled", return_value=False),
			patch("lms.lms.telemetry.has_earlier") as has_earlier,
			patch("lms.lms.telemetry.demo_course") as demo_course,
		):
			course = self._course(published=1)
			self._create_chapter(None, course.name)
		self.assertEqual(self._events(), [])
		has_earlier.assert_not_called()
		demo_course.assert_not_called()

	def test_a_first_is_sent_once_even_when_the_flag_comes_back(self):
		frappe.db.delete("DefaultValue", {"defkey": "lms_telemetry_sent:batch_published"})
		frappe.db.set_value("LMS Batch", {"published": 1}, "published", 0)
		batch = frappe.get_doc(
			{
				"doctype": "LMS Batch",
				"title": f"Telemetry Batch {frappe.generate_hash(length=6)}",
				"start_date": frappe.utils.nowdate(),
				"end_date": frappe.utils.add_days(frappe.utils.nowdate(), 10),
				"start_time": "09:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"description": "A batch for telemetry tests",
				"batch_details": "A batch for telemetry tests",
				"published": 1,
				"instructors": [{"instructor": self.instructor.name}],
			}
		).insert()
		batch.published = 0
		batch.save()
		batch.published = 1
		batch.save()

		self.assertEqual(self._first("batch_published"), [True, False])

	def test_a_received_payment_is_sent(self):
		payment = frappe.get_doc(
			{
				"doctype": "LMS Payment",
				"member": self.learner.name,
				"billing_name": "Telemetry Learner",
				"payment_for_document_type": "LMS Course",
				"payment_for_document": self._course().name,
				"amount": 100,
				"currency": "INR",
			}
		).insert(ignore_permissions=True, ignore_mandatory=True)

		telemetry.payment_received(payment.name)

		call = self.capture.call_args_list[-1]
		self.assertEqual(call.args[0], "payment_received")
		self.assertEqual(call.kwargs["properties"]["payment_for"], "LMS Course")

	def test_changing_the_payment_gateway_is_not_a_second_setup(self):
		settings = frappe.get_single("LMS Settings")
		settings.payment_gateway = None
		settings.save(ignore_permissions=True)
		gateway = frappe.new_doc("LMS Settings")
		gateway.payment_gateway = "Razorpay"
		with patch.object(gateway, "get_doc_before_save", return_value=settings):
			telemetry.payment_gateway_saved(gateway)
		switched = frappe.new_doc("LMS Settings")
		switched.payment_gateway = "Stripe"
		with patch.object(switched, "get_doc_before_save", return_value=gateway):
			telemetry.payment_gateway_saved(switched)

		self.assertEqual(self._events().count("payment_gateway_configured"), 1)
		self.assertEqual(len(self._first("payment_gateway_configured")), 1)
		self.assertIsNotNone(self._first("payment_gateway_configured")[0])

	def test_no_title_or_name_is_sent(self):
		course = self._course(published=1)
		sent = str(self.capture.call_args_list)
		self.assertNotIn(course.title, sent)
		self.assertNotIn(course.name, sent)
