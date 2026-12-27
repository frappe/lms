from unittest.mock import patch

import frappe

from lms.lms.certificates.issuing import create_certificate
from lms.lms.course_to_continue import get_course_to_continue
from lms.lms.dashboard.analytics import export_analytics, get_analytics_preview, get_analytics_report
from lms.lms.dashboard.batch import get_batch_dashboard_stats, get_batch_students, send_batch_reminder
from lms.lms.dashboard.batch_student import get_batch_student_detail
from lms.lms.dashboard.course import (
	get_course_dashboard_stats,
	get_course_review_list,
	get_course_students,
	get_lesson_completion_stats,
)
from lms.lms.dashboard.course_student import (
	get_course_student_detail,
	issue_course_certificate,
	send_course_reminder,
)
from lms.lms.home import learner as home
from lms.lms.home.admin import admin_home
from lms.lms.people import EDITOR, GRADER, LIVE_CLASS_CONDUCTOR
from lms.lms.roles import Role
from lms.tests.test_helpers import BaseTestUtils


class TestCourseDashboardAPI(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.hash = hash
		cls.author = cls._create_user(f"cd-auth-{hash}@example.com", "Au", "Thor", ["LMS Instructor"]).name
		cls.other_creator = cls._create_user(
			f"cd-other-{hash}@example.com", "Ot", "Her", ["LMS Instructor"]
		).name
		cls._require_no_moderators(cls.author, cls.other_creator)

		cls.course = cls._create_course(title=f"Dashboard Course {hash}", instructor=cls.author).name
		frappe.db.set_value("LMS Course", cls.course, "enable_certification", 1)
		chapter = cls._create_chapter(f"Chapter {hash}", cls.course).name
		cls._create_chapter_reference(cls.course, chapter)
		cls.lessons = []
		for number in range(3):
			lesson = cls._create_lesson(f"Lesson {number} {hash}", chapter, cls.course).name
			cls._create_lesson_reference(chapter, lesson)
			cls.lessons.append(lesson)

		cls.not_started = cls._student("none")
		cls.in_progress = cls._student("part", lessons=1)
		cls.completed = cls._student("done", lessons=3)

	@classmethod
	def _student(cls, tag, lessons=0):
		student = cls._create_user(
			f"cd-{tag}-{cls.hash}@example.com", "Stu", f"{tag.title()} {cls.hash}", ["LMS Student"]
		).name
		cls._create_enrollment(student, cls.course)
		for lesson in cls.lessons[:lessons]:
			cls._create_progress(student, cls.course, lesson)
		return student

	def _enrollment(self, member):
		return frappe.db.get_value("LMS Enrollment", {"course": self.course, "member": member})

	def _clear_reminder(self, enrollment):
		key = frappe.cache.make_key(f"lms:progress_reminder:LMS Enrollment:{enrollment}")
		frappe.cache.delete(key)
		self.addCleanup(frappe.cache.delete, key)

	def test_non_staff_are_refused(self):
		enrollment = self._enrollment(self.completed)
		calls = {
			"get_course_dashboard_stats": lambda: get_course_dashboard_stats(self.course),
			"get_course_review_list": lambda: get_course_review_list(self.course),
			"get_course_students": lambda: get_course_students(self.course),
			"get_course_student_detail": lambda: get_course_student_detail(self.course, enrollment),
			"export_analytics": lambda: export_analytics("LMS Course", self.course),
			"get_analytics_report": lambda: get_analytics_report("LMS Course", self.course),
			"get_analytics_preview": lambda: get_analytics_preview("LMS Course", self.course),
			"send_course_reminder": lambda: send_course_reminder(self.course, enrollment),
			"issue_course_certificate": lambda: issue_course_certificate(self.course, enrollment),
		}
		with patch("frappe.sendmail") as sendmail:
			for user in (self.other_creator, self.not_started, "Guest"):
				for name, call in calls.items():
					with self.subTest(user=user, endpoint=name), self.assertRaises(frappe.PermissionError):
						frappe.set_user(user)
						call()
		self.assertEqual(sendmail.call_count, 0)
		frappe.set_user(self.author)
		self.assertEqual(get_course_dashboard_stats(self.course)["enrolled"], 3)
		detail = get_course_student_detail(self.course, self._enrollment(self.in_progress))
		completed = {lesson["name"] for lesson in detail["chapters"][0]["lessons"] if lesson["completed"]}
		self.assertEqual(completed, {self.lessons[0]})

	def test_issuing_refuses_a_student_who_already_claimed_the_certificate(self):
		frappe.set_user(self.completed)
		claimed = create_certificate(self.course)
		self.addCleanup(frappe.db.delete, "LMS Certificate", claimed.name)
		frappe.set_user(self.author)
		with self.assertRaises(frappe.ValidationError):
			issue_course_certificate(self.course, self._enrollment(self.completed))
		self.assertEqual(
			frappe.db.count("LMS Certificate", {"course": self.course, "member": self.completed}), 1
		)

	def test_a_reminder_frees_its_slot_when_the_email_fails_and_then_waits_a_day(self):
		enrollment = self._enrollment(self.in_progress)
		self._clear_reminder(enrollment)
		frappe.set_user(self.author)
		with (
			patch("frappe.sendmail", side_effect=frappe.OutgoingEmailError),
			self.assertRaises(frappe.OutgoingEmailError),
		):
			send_course_reminder(self.course, enrollment)
		with patch("frappe.sendmail") as sendmail:
			send_course_reminder(self.course, enrollment)
			with self.assertRaises(frappe.ValidationError):
				send_course_reminder(self.course, enrollment)
		self.assertEqual(sendmail.call_count, 1)

	def test_staff_see_students_by_username_and_moderators_by_email(self):
		student = self._create_user_with_other_email("Hidden", ["LMS Student"])
		self._create_enrollment(student.name, self.course)
		moderator = self._create_user(f"cd-mod-{self.hash}@example.com", "Mo", "Derator", ["Moderator"]).name

		frappe.set_user(self.author)
		rows = get_course_students(self.course, search=student.username)["rows"]
		self.assertEqual([(row["username"], row["email"]) for row in rows], [(student.username, None)])
		self.assertNotIn("member", rows[0])
		for identifier in (student.email, student.name):
			self.assertEqual(get_course_students(self.course, search=identifier)["total"], 0)
		sheet = get_analytics_preview("LMS Course", self.course)["sheets"][1]
		self.assertEqual(sheet["rows"][0][1], "Username")
		self.assertIn(student.username, str(sheet["rows"]))
		self.assertNotIn(student.email, str(sheet["rows"]))

		frappe.set_user(moderator)
		rows = get_course_students(self.course, search=student.email)["rows"]
		self.assertEqual([row["email"] for row in rows], [student.email])
		sheet = get_analytics_preview("LMS Course", self.course)["sheets"][1]
		self.assertEqual(sheet["rows"][0][1], "Email")
		self.assertIn(student.email, str(sheet["rows"]))


class TestBatchDashboardAPI(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.author = cls._create_user(f"bd-auth-{hash}@example.com", "Au", "Thor", ["LMS Instructor"]).name
		cls.student = cls._create_user(f"bd-stud-{hash}@example.com", "St", "Udent", ["LMS Student"]).name
		cls.course = cls._create_course(title=f"Batch Dashboard {hash}", instructor=cls.author).name
		chapter = cls._create_chapter(f"Chapter {hash}", cls.course).name
		cls._create_chapter_reference(cls.course, chapter)
		lessons = [cls._create_lesson(f"Lesson {n} {hash}", chapter, cls.course).name for n in range(2)]
		for lesson in lessons:
			cls._create_lesson_reference(chapter, lesson)
		cls.batch = cls._create_batch(cls.course, cls.author, f"Dashboard Batch {hash}", evaluator=None)
		cls.handed_in = cls._create_assignment(f"Handed In {hash}").name
		cls.missing = cls._create_assignment(f"Missing {hash}").name
		for name in (cls.handed_in, cls.missing):
			cls.batch.append("assessment", {"assessment_type": "LMS Assignment", "assessment_name": name})
		cls.batch.save()
		cls.enrollment = cls._create_batch_enrollment(cls.student, cls.batch.name).name
		cls._create_progress(cls.student, cls.course, lessons[0])
		frappe.get_doc(
			doctype="LMS Assignment Submission",
			name=frappe.generate_hash(length=10),
			assignment=cls.handed_in,
			member=cls.student,
			batch=cls.batch.name,
			status="Not Graded",
		).db_insert()

	def test_a_batchs_author_reads_every_part_of_its_dashboard(self):
		frappe.set_user(self.author)
		stats = get_batch_dashboard_stats(self.batch.name)
		self.assertEqual((stats["enrolled"], stats["timeline"]["state"]), (1, "live"))
		self.assertEqual(stats["attendance"], {"held": 0, "rate": None, "classes": []})
		self.assertEqual(
			[row["enrollment"] for row in get_batch_students(self.batch.name)["rows"]], [self.enrollment]
		)
		self.assertEqual(get_analytics_preview("LMS Batch", self.batch.name)["students"], 1)

		detail = get_batch_student_detail(self.batch.name, self.enrollment)
		self.assertEqual(
			{row["name"]: row["status"] for row in detail["assessments"]},
			{self.handed_in: "to_review", self.missing: "not_attempted"},
		)
		course = detail["courses"][0]
		self.assertEqual((course["completed"], course["lessons"]), (1, 2))

	def test_all_of_a_batchs_staff_see_what_a_student_finished(self):
		"""Finished work read "Not attempted" to a conductor, and to an Editor who does not teach the course."""
		quiz = self._create_quiz(self._create_quiz_questions(), f"Staff Quiz {self.batch.name}").name
		chapter = frappe.db.get_value("Chapter Reference", {"parent": self.course}, "chapter")
		self._create_lesson_reference(chapter, self._place_in_lesson(self.course, "LMS Quiz", quiz).name)
		frappe.get_doc(
			doctype="LMS Quiz Submission",
			name=frappe.generate_hash(length=10),
			quiz=quiz,
			member=self.student,
			course=self.course,
			percentage=90,
			passing_percentage=50,
		).db_insert()
		staff = {
			EDITOR: self._user("Batch Editor", Role.INSTRUCTOR),
			LIVE_CLASS_CONDUCTOR: self._user("Batch Conductor", Role.INSTRUCTOR),
			GRADER: self._user("Batch Grader", Role.EVALUATOR),
		}
		batch = frappe.get_doc("LMS Batch", self.batch.name)
		for role, member in staff.items():
			batch.append("people", {"member": member, "role": role})
		batch.save()
		for role, member in staff.items():
			with self.subTest(role=role):
				frappe.set_user(member)
				detail = get_batch_student_detail(self.batch.name, self.enrollment)
				own = {row["name"]: row["status"] for row in detail["assessments"]}
				self.assertEqual(own[self.handed_in], "to_review")
				lessons = {row["name"]: row["status"] for row in detail["course_assessments"]}
				self.assertEqual(lessons[quiz], "passed")

	def test_the_students_sheet_has_a_column_per_heading(self):
		frappe.set_user(self.author)
		sheet = get_analytics_preview("LMS Batch", self.batch.name)["sheets"][1]
		self.assertEqual(len(sheet["rows"][0]), len(sheet["rows"][1]))
		self.assertEqual(sheet["rows"][1][0], frappe.db.get_value("User", self.student, "full_name"))

	def test_analytics_are_only_for_a_course_or_a_batch(self):
		frappe.set_user(self.author)
		with self.assertRaises(frappe.ValidationError):
			get_analytics_preview("User", self.author)

	def test_others_are_refused(self):
		frappe.set_user(self.student)
		for call in (
			lambda: get_batch_dashboard_stats(self.batch.name),
			lambda: get_batch_students(self.batch.name),
			lambda: get_batch_student_detail(self.batch.name, self.enrollment),
			lambda: send_batch_reminder(self.batch.name, self.enrollment),
			lambda: export_analytics("LMS Batch", self.batch.name),
			lambda: get_analytics_report("LMS Batch", self.batch.name),
			lambda: get_analytics_preview("LMS Batch", self.batch.name),
		):
			with self.assertRaises(frappe.PermissionError):
				call()


class TestLessonCompletionStats(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.author = cls._create_user(f"lcs-auth-{hash}@example.com", "Au", "Thor", ["LMS Instructor"]).name
		cls.other_creator = cls._create_user(
			f"lcs-other-{hash}@example.com", "Ot", "Her", ["LMS Instructor"]
		).name
		cls.moderator = cls._create_user(f"lcs-mod-{hash}@example.com", "Mo", "Derator", ["Moderator"]).name
		cls.student = cls._create_user(f"lcs-stud-{hash}@example.com", "St", "Udent", ["LMS Student"]).name
		cls._require_no_moderators(cls.author, cls.other_creator)
		cls.course = cls._create_course(title=f"Stats Course {hash}", instructor=cls.author).name
		chapter = cls._create_chapter(f"Chapter {hash}", cls.course).name
		cls.lesson = cls._create_lesson(f"Lesson {hash}", chapter, cls.course).name
		cls._create_chapter_reference(cls.course, chapter)
		cls._create_lesson_reference(chapter, cls.lesson)

	def test_only_the_courses_authors_and_moderators_read_them(self):
		for user in (self.other_creator, self.student):
			with self.subTest(user=user):
				frappe.set_user(user)
				with self.assertRaises(frappe.PermissionError):
					get_lesson_completion_stats(self.course)
		for user in (self.author, self.moderator):
			with self.subTest(user=user):
				frappe.set_user(user)
				rows = get_lesson_completion_stats(self.course)
				self.assertEqual([row.lesson_name for row in rows], [self.lesson])

	def test_a_staff_preview_is_not_counted(self):
		from lms.lms.student_view import STAFF_MEMBER_TYPE

		for user in (self.student, self.author):
			self._create_enrollment(user, self.course)
			self._create_progress(user, self.course, self.lesson)
		frappe.db.set_value(
			"LMS Enrollment", {"course": self.course, "member": self.author}, "member_type", STAFF_MEMBER_TYPE
		)
		self.assertEqual(get_lesson_completion_stats(self.course)[0].completion_count, 1)


class TestHome(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._create_user(
			"home-instructor@example.com", "Home", "Instructor", ["LMS Instructor"]
		).name
		cls.learner = cls._create_user("home-learner@example.com", "Home", "Learner", ["LMS Student"]).name
		cls.newcomer = cls._create_user("home-newcomer@example.com", "Home", "Newcomer", ["LMS Student"]).name

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		# Saved by Administrator, taught by the instructor, as a site's demo course is.
		self.course = self._create_course("Home Test Course", instructor=self.instructor).name
		first = self._create_chapter("Home First Chapter", self.course).name
		second = self._create_chapter("Home Second Chapter", self.course).name
		self._create_chapter_reference(self.course, first, idx=1)
		self._create_chapter_reference(self.course, second, idx=2)
		self.first_lesson = self._create_lesson("Home First Lesson", first, self.course).name
		self.second_lesson = self._create_lesson("Home Second Lesson", second, self.course).name
		self._create_lesson_reference(first, self.first_lesson)
		self._create_lesson_reference(second, self.second_lesson)

	def _spot(self, route):
		return route["name"], route["params"].get("chapterNumber"), route["params"].get("lessonNumber")

	def test_continue_skips_finished_lessons(self):
		self._create_enrollment(self.learner, self.course)
		self._create_progress(self.learner, self.course, self.first_lesson)
		frappe.set_user(self.learner)
		items = {item["title"]: item for item in home.my_learning_home()}
		self.assertEqual(self._spot(items["Home Test Course"]["route"]), ("Lesson", 2, 1))

	def test_the_home_lists_the_learners_batches(self):
		batch = self._create_batch(
			self.course, instructor=self.instructor, title="Home Test Batch", evaluator=None
		)
		self._create_batch_enrollment(self.learner, batch.name)
		frappe.set_user(self.learner)
		items = {item["title"]: item for item in home.my_learning_home()}
		self.assertEqual(items["Home Test Batch"]["route"]["params"], {"batchName": batch.name})

	def test_the_authors_own_student_view_is_not_on_their_home(self):
		from lms.lms.student_view import STAFF_MEMBER_TYPE

		enrollment = self._create_enrollment(self.instructor, self.course)
		enrollment.db_set("member_type", STAFF_MEMBER_TYPE)
		frappe.set_user(self.instructor)
		self.assertNotIn("Home Test Course", [item["title"] for item in home.my_learning_home()])

	def test_the_example_course_is_shown_to_those_who_may_read_it(self):
		stranger = self._create_user("home-stranger@example.com", "Home", "Stranger", ["LMS Instructor"]).name
		frappe.db.set_value("LMS Course", self.course, "published", 0)
		frappe.db.set_default("lms_demo_course", self.course)
		for user, expected in ((stranger, None), (self.instructor, self.course)):
			frappe.set_user(user)
			example = admin_home()["example"]
			self.assertEqual(example and example["name"], expected, user)


class TestCourseToContinue(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.author = cls._create_user("continue-author@example.com", "Continue", "Author", ["LMS Instructor"])
		cls.other = cls._create_user("continue-other@example.com", "Continue", "Other", ["LMS Instructor"])

	def setUp(self):
		super().setUp()
		# The site-wide "no published course yet" rule reads every course, so each
		# test starts from an empty table. The base class's savepoint restores it.
		for doctype in ("Course Lesson", "Course Chapter", "LMS Course"):
			frappe.db.delete(doctype)
		frappe.set_user(self.author.email)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _draft(self, title, instructor=None):
		user = frappe.session.user
		frappe.set_user("Administrator")
		course = self._create_course(title=title, instructor=instructor or self.author.email)
		frappe.db.set_value("LMS Course", course.name, {"published": 0, "published_on": None})
		frappe.set_user(user)
		return course.name

	def test_someone_who_does_not_instruct_the_draft_sees_nothing(self):
		self._draft("Continue Draft")
		frappe.set_user(self.other.email)
		self.assertIsNone(get_course_to_continue())
