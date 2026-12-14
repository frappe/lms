import threading

import frappe
from frappe.utils import add_days, nowdate

from lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment import enroll_in_batch
from lms.lms.doctype.lms_batch_feedback.lms_batch_feedback import submit_feedback
from lms.lms.doctype.lms_certificate_request.lms_certificate_request import request_evaluation
from lms.lms.doctype.lms_course_review.lms_course_review import save_review
from lms.lms.lessons.completion import save_progress, save_scorm_progress
from lms.lms.payments.enrollment import enroll_in_course
from lms.lms.test_helpers import BaseTestUtils

THREAD_TIMEOUT = 60


MEMBER_TABLES = (
	"LMS Course Progress",
	"LMS Quiz Submission",
	"LMS Certificate Request",
	"LMS Batch Feedback",
	"LMS Batch Enrollment",
	"LMS Enrollment",
)


class TestLockedReadsConcurrency(BaseTestUtils):
	def setUp(self):
		super(BaseTestUtils, self).setUp()
		self.hash = frappe.generate_hash(length=6)
		self.created = []
		self.members = []
		self.instructor = self._user("instr", ["LMS Instructor", "Moderator"])

	def tearDown(self):
		frappe.db.rollback()
		for doctype in MEMBER_TABLES:
			frappe.db.delete(doctype, {"member": ("in", self.members)})
		for doctype, name in reversed(self.created):
			# nosemgrep: lms-unjustified-ignore-permissions - test teardown of fixtures this test committed
			frappe.delete_doc(doctype, name, force=True, ignore_permissions=True, ignore_on_trash=True)
		frappe.db.commit()  # nosemgrep
		super(BaseTestUtils, self).tearDown()

	def test_seat_limit_holds_under_concurrent_enrolments(self):
		batch = self._batch(self._course(), seat_count=1)
		members = [self._member(), self._member()]

		errors = self._in_parallel(lambda member: enroll_in_batch(batch.name), members)

		self.assertEqual(frappe.db.count("LMS Batch Enrollment", {"batch": batch.name}), 1)
		self.assertEqual(len(errors), 1, errors)
		self.assertIn("no seats available", str(errors[0][1]))

	def test_a_repeated_payment_callback_is_a_no_op(self):
		self.assertEqual(self._parallel_payment_callbacks(), (1, []))

	def test_an_evaluation_slot_cannot_be_double_booked(self):
		course = self._course()
		evaluator = self._evaluator()
		frappe.db.set_value("LMS Course", course.name, {"enable_certification": 1, "evaluation": 1})
		self._set_evaluator(course.name, evaluator)
		members = [self._member(), self._member()]
		for member in members:
			self._create_enrollment(member, course.name)
		slot_date, self.slot_start, self.slot_end = self._evaluator_slot(4)

		errors = self._in_parallel(lambda _: self._book(course.name, slot_date), members)

		booked = frappe.db.count(
			"LMS Certificate Request", {"evaluator": evaluator, "date": slot_date, "status": "Upcoming"}
		)
		self.assertEqual(booked, 1)
		self.assertEqual(len(errors), 1, errors)
		self.assertIn("already booked", str(errors[0][1]))

	def test_a_learner_books_one_evaluation_of_a_course_at_a_time(self):
		course = self._course()
		evaluator = self._evaluator()
		frappe.db.set_value("LMS Course", course.name, {"enable_certification": 1, "evaluation": 1})
		self._set_evaluator(course.name, evaluator)
		member = self._member()
		self._create_enrollment(member, course.name)
		slots = [self._evaluator_slot(variant) for variant in (4, 5)]

		self._in_parallel(lambda slot: request_evaluation(course.name, *slot), slots, member)

		self.assertEqual(frappe.db.count("LMS Certificate Request", {"member": member}), 1)

	def test_a_learner_reviews_a_course_once(self):
		course = self._course()
		member = self._member()
		self._enrol_committed(course.name, member)

		self._in_parallel(lambda rating: save_review(course.name, rating), [0.2, 0.4, 0.6], member)

		filters = {"course": course.name, "owner": member}
		self.assertEqual(frappe.db.count("LMS Course Review", filters), 1)
		frappe.db.delete("LMS Course Review", filters)

	def test_a_learner_gives_feedback_on_a_batch_once(self):
		batch = self._batch(self._course())
		member = self._member()
		self._create_batch_enrollment(member, batch.name)

		self._in_parallel(lambda r: submit_feedback(batch.name, r, r, r, "Fine"), [0.2, 0.4, 0.6], member)

		self.assertEqual(frappe.db.count("LMS Batch Feedback", {"member": member}), 1)

	def test_concurrent_lesson_completions_count_every_lesson(self):
		course, lessons = self._course_with_lessons(2)
		member = self._member()
		self._enrol_committed(course.name, member)

		errors = self._in_parallel(lambda lesson: save_progress(lesson, course.name), lessons, member)

		self.assertEqual(errors, [])
		progress = frappe.db.get_value(
			"LMS Enrollment", {"course": course.name, "member": member}, "progress"
		)
		self.assertEqual(progress, 100)

	def test_parallel_scorm_reports_keep_the_lesson_complete(self):
		course, (lesson,) = self._course_with_lessons(1)
		chapter = frappe.db.get_value("Course Lesson", lesson, "chapter")
		frappe.db.set_value("Course Chapter", chapter, "is_scorm_package", 1)
		member = self._member()
		self._enrol_committed(course.name, member)
		for _round in range(3):
			frappe.db.delete("LMS Course Progress", {"lesson": lesson})
			frappe.set_user(member)
			save_scorm_progress(lesson, {"cmi.location": "1"})
			frappe.set_user("Administrator")
			reports = [{"cmi.completion_status": "completed"}, {"cmi.score.raw": "90"}]
			errors = self._in_parallel(lambda values: save_scorm_progress(lesson, values), reports, member)
			self.assertEqual(errors, [])
			status = frappe.db.get_value(
				"LMS Course Progress", {"lesson": lesson, "member": member}, "status"
			)
			self.assertEqual(status, "Complete")

	def _in_parallel(self, work, items, user=None) -> list:
		site = frappe.local.site
		frappe.db.commit()  # nosemgrep
		barrier = threading.Barrier(len(items))
		errors = []

		def run(item):
			try:
				frappe.init(site=site)
				frappe.connect()
				try:
					frappe.set_user(user or item)
					frappe.db.sql("select name from `tabLMS Enrollment` limit 1")
					barrier.wait(timeout=THREAD_TIMEOUT)
					work(item)
					frappe.db.commit()  # nosemgrep
				except Exception as e:
					frappe.db.rollback()
					errors.append((item, e))
				finally:
					frappe.destroy()
			except Exception as e:
				errors.append((item, e))
				barrier.abort()

		threads = [threading.Thread(target=run, args=(item,)) for item in items]
		for thread in threads:
			thread.start()
		for thread in threads:
			thread.join(timeout=THREAD_TIMEOUT)
			self.assertFalse(thread.is_alive(), "a worker did not finish")
		frappe.db.rollback()
		return errors

	def _user(self, prefix, roles):
		user = self._create_user(f"lr-{prefix}-{self.hash}@example.com", "Locked", prefix.title(), roles)
		self.created.append(("User", user.name))
		return user.name

	def _member(self):
		member = self._user(f"m{len(self.members)}", ["LMS Student"])
		self.members.append(member)
		return member

	def _course(self):
		course = self._create_course(
			title=f"Locked Reads {self.hash} {frappe.generate_hash(length=4)}", instructor=self.instructor
		)
		self.created.append(("LMS Course", course.name))
		return course

	def _course_with_lessons(self, count):
		course = self._course()
		chapter = self._create_chapter(f"Chapter {self.hash}", course.name)
		self.created.append(("Course Chapter", chapter.name))
		course.reload()
		course.append("chapters", {"chapter": chapter.name})
		course.save()
		lessons = []
		for index in range(count):
			lesson = self._create_lesson(f"Lesson {index} {self.hash}", chapter.name, course.name)
			self.created.append(("Course Lesson", lesson.name))
			chapter.reload()
			chapter.append("lessons", {"lesson": lesson.name})
			chapter.save()
			lessons.append(lesson.name)
		return course, lessons

	def _batch(self, courses, seat_count=0):
		courses = courses if isinstance(courses, list) else [courses]
		batch = frappe.get_doc(
			{
				"doctype": "LMS Batch",
				"title": f"Locked Reads {self.hash} {frappe.generate_hash(length=4)}",
				"start_date": nowdate(),
				"end_date": add_days(nowdate(), 10),
				"start_time": "09:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"published": 1,
				"allow_self_enrollment": 1,
				"seat_count": seat_count,
				"description": "Locked reads batch",
				"batch_details": "Locked reads batch",
				"instructors": [{"instructor": self.instructor}],
				"courses": [{"course": course.name} for course in courses],
			}
		).insert()
		self.created.append(("LMS Batch", batch.name))
		return batch

	def _evaluator(self):
		evaluator = self._user("eval", ["LMS Evaluator"])
		self._create_evaluator(evaluator)
		self.created.append(("Evaluator Schedule", evaluator))
		return evaluator

	def _book(self, course, slot_date):
		request_evaluation(course, slot_date, self.slot_start, self.slot_end)

	def _parallel_payment_callbacks(self):
		"""Two callbacks for one paid enrolment at once: (enrolments made, errors)."""
		course = self._course()
		member = self._member()
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture seeding, not the permission under test
		payment = frappe.get_doc(
			{
				"doctype": "LMS Payment",
				"member": member,
				"billing_name": "Locked Reads",
				"amount": 100,
				"currency": "INR",
				"payment_for_document_type": "LMS Course",
				"payment_for_document": course.name,
				"payment_received": 1,
			}
		).insert(ignore_permissions=True, ignore_mandatory=True)
		self.created.append(("LMS Payment", payment.name))

		errors = self._in_parallel(
			_quietly(lambda m: enroll_in_course(course.name, payment.name, m)), [member, member]
		)
		return frappe.db.count("LMS Enrollment", {"course": course.name, "member": member}), errors

	def _enrol_committed(self, course, member):
		self._create_enrollment(member, course)
		frappe.db.commit()  # nosemgrep


def _quietly(work):
	"""work, failing if it left a message for the user: a no-op must not warn."""

	def run(item):
		work(item)
		if frappe.local.message_log:
			raise AssertionError(frappe.local.message_log)

	return run
