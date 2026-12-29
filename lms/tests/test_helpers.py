import json
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.cache_manager import user_cache_keys
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate, nowdate
from frappe.utils.html_utils import sanitize_html

from lms.lms.ai.course_plan import delete_quiz, drafted_quizzes
from lms.lms.certificates.issuing import get_default_certificate_template
from lms.lms.course_transfer.archive import get_assessment_map
from lms.lms.doctype.lms_quiz.lms_quiz import submit_quiz
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import start_quiz_attempt
from lms.lms.lessons.assessments import ASSESSMENT_BLOCK_KEYS
from lms.lms.roles import Member, Role
from lms.lms.users.signup import on_login

# frappe keys cached documents as f"document_cache::{doctype}::{name}"
# (frappe/model/document.py, get_document_cache_key).
DOCUMENT_CACHE_PREFIX = "document_cache::"

# Inverted from the two maps the lesson reader itself uses, so a new assessment type is
# placeable by these helpers as soon as the app can place it.
ASSESSMENT_BLOCK_TYPES = {
	doctype: (block_type, ASSESSMENT_BLOCK_KEYS[block_type])
	for block_type, doctype in get_assessment_map().items()
}


def clear_outline(course: str) -> None:
	"""Remove the drafted chapters, their lessons, and the quizzes the plan made for them."""
	quizzes = drafted_quizzes(course)
	for chapter in frappe.get_all("Course Chapter", filters={"course": course}, pluck="name"):
		frappe.delete_doc("Course Chapter", chapter, force=True)
	for quiz in quizzes:
		delete_quiz(quiz)


def submit_quiz_attempt(quiz: str, results: str | None = None, **kwargs):
	"""Start the caller's attempt at `quiz`, then submit `results` for it."""
	start_quiz_attempt(quiz)
	return submit_quiz(quiz, results, **kwargs)


def released_sanitize_html(html, *args, always_sanitize=False, **kwargs):
	"""frappe v15/v16 return any JSON-parseable string untouched unless always_sanitize is set."""
	if not always_sanitize and isinstance(html, str):
		try:
			json.loads(html)
			return html
		except ValueError:
			pass
	return sanitize_html(html, *args, always_sanitize=always_sanitize, **kwargs)


@contextmanager
def released_frappe_sanitizer():
	with (
		patch("frappe.model.base_document.sanitize_html", released_sanitize_html),
		patch("lms.lms.html_sanitizer.sanitize_html", released_sanitize_html),
	):
		yield


def delete_error_logs_on_cleanup(test):
	"""Error Log sits outside the test transaction, so no rollback removes the rows a test logs."""
	created = []
	log_error = frappe.log_error

	def record(*args, **kwargs):
		error_log = log_error(*args, **kwargs)
		if error_log and error_log.name:
			created.append(error_log.name)
		return error_log

	def delete_created():
		# frappe.db cannot reach Error Log once it is virtual; delete_doc goes through its controller.
		for name in created:
			# nosemgrep: lms-unjustified-ignore-permissions - removing a row this test just made
			frappe.delete_doc("Error Log", name, force=True, ignore_permissions=True)

	stub = patch.object(frappe, "log_error", record)
	stub.start()
	test.addCleanup(delete_created)
	test.addCleanup(stub.stop)


class BaseTestUtils(IntegrationTestCase):
	"""
	Base class with helper methods for creating test data.
	Subclasses should call super().setUp() and super().tearDown().

	Fixture helpers are classmethods so they can build shared fixtures in
	setUpClass as well as per-test state in setUp. Each test runs inside a
	savepoint that undoes everything it did; nothing needs to be registered
	for cleanup.
	"""

	@classmethod
	def setUpClass(cls):
		# Tests run and place exercises; the pause has its own tests, which turn it on.
		cls.enterClassContext(patch("lms.lms.code_runner.RUNS_PAUSED", False))
		super().setUpClass()

	def set_request_ip(self, ip: str) -> None:
		"""A request's IP, removed after the test: a leftover one makes later tests look up a country online."""
		patcher = patch.object(frappe.local, "request_ip", ip)
		patcher.start()
		self.addCleanup(patcher.stop)

	def setUp(self):
		super().setUp()
		frappe.db.savepoint("lms_test")
		delete_error_logs_on_cleanup(self)

	def tearDown(self):
		frappe.db.rollback(save_point="lms_test")
		# A savepoint rollback runs no rollback observers, so three caches still hold
		# what this test wrote: the redis document cache, the redis user hashes
		# ("roles"), and frappe.local's perms, which only set_user clears.
		frappe.cache.delete_keys(DOCUMENT_CACHE_PREFIX)
		frappe.cache.delete_key(user_cache_keys)
		frappe.set_user("Administrator")
		super().tearDown()

	@classmethod
	def _require(cls, holds: bool, message: str):
		"""A setUpClass precondition: raising there errors every test in the class."""
		if not holds:
			raise AssertionError(message)

	@classmethod
	def _require_no_moderators(cls, *users):
		"""A fixed-key fixture returns the existing row untouched, so declared roles are
		decoration until read. A Moderator's refusal would prove nothing."""
		for user in users:
			cls._require(
				"Moderator" not in frappe.get_roles(user),
				f"{user} holds Moderator, so a refusal for it proves nothing",
			)

	@classmethod
	def _create_user(cls, email, first_name, last_name, roles, user_type="Website User"):
		if frappe.db.exists("User", email):
			return frappe.get_doc("User", email)

		user = frappe.new_doc("User")
		user.update(
			{
				"email": email,
				"first_name": first_name,
				"last_name": last_name,
				"user_type": user_type,
				"send_welcome_email": False,
			}
		)
		for role in roles:
			user.append("roles", {"role": role})
		# A test may call this while acting as a learner; only Administrator may add users.
		acting_user = frappe.session.user
		frappe.set_user("Administrator")
		try:
			user.save()
		finally:
			frappe.set_user(acting_user)
		return user

	@classmethod
	def _create_user_with_other_email(cls, first_name, roles):
		"""A user whose email is not their ID, as for users created on Frappe v17.
		Set in the database: older Frappe's User.validate copies the ID into `email`."""
		suffix = frappe.generate_hash(length=8)
		user = cls._create_user(f"uid-{suffix}@example.com", first_name, "Tester", roles)
		user.db_set("email", f"mail-{suffix}@example.com", update_modified=False)
		return user

	@classmethod
	def _user(cls, label: str, *roles: str) -> str:
		"""A new user holding `roles`, and LMS Student as every user does. Its ID is not its email."""
		return cls._create_user_with_other_email(label, list(roles)).name

	def _log_in(self, typed: str) -> None:
		"""Make the user who typed `typed` at login the session user, through the login hook."""
		login_manager = frappe._dict(user=typed)
		on_login(login_manager)
		frappe.set_user(login_manager.user)

	@classmethod
	def _course_with_lessons(cls, instructor: str, lessons: int = 1, **values) -> frappe._dict:
		"""A published course with one chapter of `lessons` lessons, filed in its outline."""
		from lms.lms.lessons.editing import add_lesson

		course = cls._create_course(f"Course {frappe.generate_hash(length=8)}", instructor).name
		if values:
			frappe.db.set_value("LMS Course", course, values)
		chapter = cls._create_chapter(None, course).name
		position = frappe.db.count("Chapter Reference", {"parent": course}) + 1
		cls._create_chapter_reference(course, chapter, idx=position)
		names = [add_lesson(f"Lesson {idx}", chapter, course, idx) for idx in range(1, lessons + 1)]
		return frappe._dict(name=course, chapter=chapter, lessons=names, lesson=names[0] if names else None)

	@classmethod
	def _create_course(cls, title="Utility Course", instructor="frappe@example.com"):
		existing = frappe.db.exists("LMS Course", {"title": title})
		if existing:
			return frappe.get_doc("LMS Course", existing)

		# LMS Category autonames from `category`, so the name is the category itself and a
		# duplicate insert fails on the primary key -- the unique constraint already exists.
		# nosemgrep: lms-exists-then-insert - name is the category, duplicate insert fails on the PK
		if not frappe.db.exists("LMS Category", "Business"):
			frappe.get_doc({"doctype": "LMS Category", "category": "Business"}).insert(
				ignore_permissions=True
			)

		course = frappe.new_doc("LMS Course")
		course.update(
			{
				"title": title,
				"short_introduction": "A course to test utilities of Frappe Learning",
				"description": "This is a detailed description of the Utility Course.",
				"tags": "Frappe,Learning,Utility",
				"category": "Business",
				"published": 1,
				"instructors": [{"instructor": instructor}],
			}
		)
		course.save()
		return course

	@classmethod
	def _create_chapter(cls, title, course):
		if not title:
			title = f"Course Chapter {frappe.generate_hash()}"

		existing = frappe.db.exists("Course Chapter", {"course": course, "title": title})
		if existing:
			return frappe.get_doc("Course Chapter", existing)

		chapter = frappe.new_doc("Course Chapter")
		chapter.update(
			{
				"course": course,
				"title": title,
			}
		)
		chapter.save()
		return chapter

	@classmethod
	def _create_lesson(cls, title, chapter, course, content=None):
		existing = frappe.db.exists("Course Lesson", {"course": course, "title": title})
		if existing:
			return frappe.get_doc("Course Lesson", existing)

		if not content:
			content = '{"time":1765194986690,"blocks":[{"id":"dkLzbW14ds","type":"markdown","data":{"text":"This is a simple content for the current lesson."}},{"id":"KBwuWPc8rV","type":"markdown","data":{"text":""}}],"version":"2.29.0"}'

		lesson = frappe.new_doc("Course Lesson")
		lesson.update(
			{
				"course": course,
				"chapter": chapter,
				"title": title,
				"content": content,
			}
		)
		lesson.save()
		return lesson

	@classmethod
	def _create_lesson_reference(cls, chapter, lesson):
		lesson_ref = frappe.get_doc(
			{
				"doctype": "Lesson Reference",
				"lesson": lesson,
				"parent": chapter,
				"parenttype": "Course Chapter",
				"parentfield": "lessons",
				"idx": 1,
			}
		)
		lesson_ref.insert()
		return lesson_ref

	@classmethod
	def _create_chapter_reference(cls, course, chapter, idx=1):
		chapter_ref = frappe.get_doc(
			{
				"doctype": "Chapter Reference",
				"chapter": chapter,
				"parent": course,
				"parenttype": "LMS Course",
				"parentfield": "chapters",
				"idx": idx,
			}
		)
		chapter_ref.insert()
		return chapter_ref

	@classmethod
	def _create_enrollment(cls, member, course):
		existing = frappe.db.exists("LMS Enrollment", {"course": course, "member": member})
		if existing:
			return frappe.get_doc("LMS Enrollment", existing)

		enrollment = frappe.new_doc("LMS Enrollment")
		enrollment.update({"member": member, "course": course})
		enrollment.insert()
		return enrollment

	@classmethod
	def _create_progress(cls, member, course, lesson):
		progress = frappe.new_doc("LMS Course Progress")
		progress.update({"member": member, "course": course, "lesson": lesson})
		progress.insert()
		return progress

	@classmethod
	def _create_evaluator(cls, evaluator_email="frappe@example.com"):
		# Granting the role makes the schedule (sync_evaluator_schedule); this fills it in.
		Member(evaluator_email).grant(Role.EVALUATOR)
		evaluator = frappe.get_doc("Evaluator Schedule", evaluator_email)
		if not evaluator.schedule:
			evaluator.set(
				"schedule",
				[
					{"day": "Monday", "start_time": "10:00", "end_time": "12:00"},
					{"day": "Wednesday", "start_time": "14:00", "end_time": "16:00"},
				],
			)
		# The window is relative to the day it was written, and this doc
		# outlives the run that made it. Left stale, it swallows the dates
		# callers compute from today and the failure looks like a date bug.
		evaluator.unavailable_from = add_days(nowdate(), 5)
		evaluator.unavailable_to = add_days(nowdate(), 12)
		evaluator.save()
		return evaluator

	@classmethod
	def _evaluator_slot(cls, variant: int = 0) -> tuple:
		"""(date, start_time, end_time) of the `variant`th future slot in _create_evaluator's
		schedule, outside its time off: what get_schedule offers a learner."""
		schedule = {"Monday": ("10:00:00", "12:00:00"), "Wednesday": ("14:00:00", "16:00:00")}
		date, slots = getdate(), []
		while len(slots) <= variant:
			date = add_days(date, 1)
			time_off = add_days(nowdate(), 5) <= str(date) <= add_days(nowdate(), 12)
			if not time_off and date.strftime("%A") in schedule:
				slots.append((str(date), *schedule[date.strftime("%A")]))
		return slots[variant]

	@classmethod
	def _set_evaluator(cls, course: str, evaluator: str):
		"""Makes `evaluator` the course's Grader without saving
		the course, so a fixture skips the paid-certificate validation."""
		from lms.lms.people import GRADER, add_missing_rows

		add_missing_rows("LMS Course", course, [(evaluator, GRADER)])

	@classmethod
	def _create_batch(
		cls,
		course,
		instructor="frappe@example.com",
		title="Utility Training",
		evaluator="frappe@example.com",
	):
		existing = frappe.db.exists("LMS Batch", {"title": title})
		if existing:
			return frappe.get_doc("LMS Batch", existing)

		if evaluator:
			Member(evaluator).grant(Role.EVALUATOR)
		batch = frappe.new_doc("LMS Batch")
		batch.update(
			{
				"title": title,
				"start_date": nowdate(),
				"end_date": add_days(nowdate(), 10),
				"start_time": "09:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"published": 1,
				"description": "Batch for Utility Course Training",
				"batch_details": "This batch is created to test utility functions.",
				"evaluation_end_date": add_days(nowdate(), 120),
				"instructors": [{"instructor": instructor}],
				"courses": [{"course": course}],
				"people": [{"member": evaluator, "role": "Grader"}] if evaluator else [],
			}
		)
		batch.save()
		return batch

	@classmethod
	def _create_batch_enrollment(cls, member, batch):
		existing = frappe.db.exists("LMS Batch Enrollment", {"batch": batch, "member": member})
		if existing:
			return frappe.get_doc("LMS Batch Enrollment", existing)

		batch_enrollment = frappe.new_doc("LMS Batch Enrollment")
		batch_enrollment.update({"member": member, "batch": batch})
		batch_enrollment.insert()
		return batch_enrollment

	@classmethod
	def _add_rating(cls, course, member, rating, review_text):
		existing = frappe.db.exists("LMS Course Review", {"course": course, "owner": member})
		if existing:
			return frappe.get_doc("LMS Course Review", existing)

		from lms.lms.doctype.lms_course_review.lms_course_review import save_review

		original_user = frappe.session.user
		frappe.session.user = member
		try:
			name = save_review(course, rating, review_text)
		finally:
			frappe.session.user = original_user
		return frappe.get_doc("LMS Course Review", name)

	@classmethod
	def _create_certificate(cls, course, member):
		existing = frappe.db.exists("LMS Certificate", {"course": course, "member": member})
		if existing:
			return frappe.get_doc("LMS Certificate", existing)

		certificate = frappe.new_doc("LMS Certificate")
		certificate.update(
			{
				"course": course,
				"member": member,
				"issue_date": frappe.utils.nowdate(),
				"template": get_default_certificate_template(),
				"published": 1,
			}
		)
		certificate.save()
		return certificate

	@classmethod
	def _create_quiz_questions(cls):
		questions = []
		for index in range(1, 4):
			question = frappe.new_doc("LMS Question")
			question.update(
				{
					"question": f"Utility Question {index}?",
					"type": "Choices",
					"option_1": "Option 1",
					"is_correct_1": 1,
					"option_2": "Option 2",
					"is_correct_2": 0,
				}
			)
			question.save()
			questions.append(question)
		return questions

	@classmethod
	def _create_quiz(cls, questions, title="Utility Quiz"):
		existing = frappe.db.exists("LMS Quiz", {"title": title})
		if existing:
			return frappe.get_doc("LMS Quiz", existing)

		quiz = frappe.new_doc("LMS Quiz")
		quiz.update(
			{
				"title": title,
				"passing_percentage": 70,
				"total_marks": 15,
			}
		)

		for question in questions:
			quiz.append(
				"questions",
				{
					"question": question.name,
					"marks": 5,
				},
			)
		quiz.save()
		return quiz

	@classmethod
	def _set_authors(cls, doctype: str, name: str, users: list[str]):
		"""Replace the stored `authors` rows outright, leaving `owner` untouched."""
		doc = frappe.get_doc(doctype, name)
		doc.set("authors", [{"author": user} for user in users])
		# nosemgrep: lms-unjustified-ignore-permissions - fixture seeding, not the permission under test
		doc.save(ignore_permissions=True)

	@classmethod
	def _place_in_lesson(
		cls,
		course: str,
		assessment_type: str,
		assessment_name: str,
		instructor_only: bool = False,
		title: str | None = None,
	):
		"""Embed an assessment in a lesson of `course`, the way a real save places it.
		A distinct default title per call: _create_lesson is a get-or-create keyed on
		(course, title), so a shared one collapses every placement onto one lesson."""
		block_type, data_key = ASSESSMENT_BLOCK_TYPES[assessment_type]
		blob = frappe.as_json({"blocks": [{"type": block_type, "data": {data_key: assessment_name}}]})
		chapter = cls._create_chapter(f"Placement Chapter for {course}", course)
		title = title or f"Placement Lesson {frappe.generate_hash(length=8)}"
		lesson = cls._create_lesson(title, chapter.name, course, None if instructor_only else blob)
		if instructor_only:
			lesson.instructor_content = blob
			lesson.save()
		return lesson

	@classmethod
	def _create_assignment(cls, title="Utility Assignment"):
		existing = frappe.db.exists("LMS Assignment", {"title": title})
		if existing:
			return frappe.get_doc("LMS Assignment", existing)

		assignment = frappe.new_doc("LMS Assignment")
		assignment.update(
			{
				"title": title,
				"question": "This is a utility assignment to test the assignment creation helper method.",
				"type": "Text",
				"grade_assignment": 1,
			}
		)
		assignment.save()
		return assignment

	@classmethod
	def _create_lesson_progress(cls, member, course, lesson):
		existing = frappe.db.exists(
			"LMS Course Progress", {"member": member, "course": course, "lesson": lesson}
		)
		if existing:
			return frappe.get_doc("LMS Course Progress", existing)

		progress = frappe.new_doc("LMS Course Progress")
		progress.update({"member": member, "course": course, "lesson": lesson, "status": "Complete"})
		progress.insert()
		return progress

	@classmethod
	def _create_programming_exercise(cls, title="Utility Programming Exercise"):
		existing = frappe.db.exists("LMS Programming Exercise", {"title": title})
		if existing:
			return frappe.get_doc("LMS Programming Exercise", existing)

		programming_exercise = frappe.new_doc("LMS Programming Exercise")
		programming_exercise.update(
			{
				"title": title,
				"language": "Python",
				"problem_statement": "Write a function to return the sum of two numbers.",
				"test_cases": [
					{"input": "2", "expected_output": "3"},
					{"input": "11", "expected_output": "12"},
				],
			}
		)
		programming_exercise.save()
		return programming_exercise
