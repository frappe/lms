import frappe

from lms.lms import home
from lms.lms.test_helpers import BaseTestUtils


class TestHome(BaseTestUtils):
	"""The home page's server side: where Continue goes, what an instructor made and what a new
	learner can start."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._create_user(
			"home-instructor@example.com", "Home", "Instructor", ["Course Creator"]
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

	def test_continue_starts_at_the_first_lesson(self):
		route = home._next_lesson_route(self.course, self.learner)
		self.assertEqual(self._spot(route), ("Lesson", 1, 1))

	def test_continue_skips_finished_lessons(self):
		self._create_progress(self.learner, self.course, self.first_lesson)
		route = home._next_lesson_route(self.course, self.learner)
		self.assertEqual(self._spot(route), ("Lesson", 2, 1))

	def test_continue_reopens_the_course_once_everything_is_done(self):
		self._create_progress(self.learner, self.course, self.first_lesson)
		self._create_progress(self.learner, self.course, self.second_lesson)
		route = home._next_lesson_route(self.course, self.learner)
		self.assertEqual(self._spot(route), ("Lesson", 1, 1))

	def test_continue_opens_the_course_page_when_it_has_no_lessons(self):
		empty = self._create_course("Home Empty Course", instructor=self.instructor).name
		route = home._next_lesson_route(empty, self.learner)
		self.assertEqual(route, {"name": "CourseDetail", "params": {"courseName": empty}})

	def test_learner_home_links_a_course_to_its_next_lesson(self):
		self._create_enrollment(self.learner, self.course)
		self._create_progress(self.learner, self.course, self.first_lesson)
		frappe.set_user(self.learner)
		row = next(item for item in home.my_learning_home() if item["type"] == "Course")
		self.assertEqual(self._spot(row["route"]), ("Lesson", 2, 1))

	def test_a_course_belongs_to_its_instructor_not_whoever_saved_it(self):
		# A moderator who teaches a course of their own sees their own work, not the site's.
		moderator = self._create_user("home-moderator@example.com", "Home", "Moderator", ["Moderator"]).name
		self._create_course("Home Moderator Course", instructor=moderator)
		frappe.set_user(moderator)
		state = home.admin_home()
		self.assertEqual(state["scope"], "own")
		self.assertNotIn(self.course, [item["name"] for item in state["items"]])
		frappe.set_user(self.instructor)
		made = {item["name"]: item for item in home.admin_home()["items"]}
		self.assertIn(self.course, made)
		self.assertEqual(made[self.course]["type"], "Course")
		self.assertTrue(made[self.course]["published"])

	def test_the_demo_course_is_listed_as_an_example_after_the_admins_work(self):
		from lms.lms.telemetry import DEMO_COURSE_KEY

		demo_admin = self._create_user(
			"home-demo-admin@example.com", "Home", "Demo Admin", ["Course Creator"]
		).name
		demo = self._create_course("Home Demo Course", instructor=demo_admin).name
		frappe.db.set_default(DEMO_COURSE_KEY, demo)
		own = self._create_course("Home Own Course", instructor=demo_admin).name
		frappe.db.set_value("LMS Course", own, "modified", frappe.utils.add_days(frappe.utils.now(), -3))
		frappe.set_user(demo_admin)
		result = home.admin_home()
		self.assertEqual([item["name"] for item in result["items"]], [own, demo])
		self.assertEqual([item["example"] for item in result["items"]], [False, True])
		self.assertEqual(result["example"]["name"], demo)

	def test_the_last_edited_draft_is_offered_to_continue(self):
		draft = self._create_course("Home Draft Course", instructor=self.instructor)
		draft.db_set("published", 0)
		frappe.set_user(self.instructor)
		resume = home.admin_home()["resume"]
		self.assertEqual(resume["name"], draft.name)
		self.assertFalse(resume["published"])

	def test_a_new_learner_sees_popular_courses_in_card_shape(self):
		frappe.set_user(self.newcomer)
		courses = home.discover_home()["courses"]
		card = next((course for course in courses if course["name"] == self.course), None)
		self.assertIsNotNone(card)
		# The course list card reads these.
		for key in ("title", "lessons", "enrollments", "instructors"):
			self.assertIn(key, card)

	def test_an_assigned_course_says_what_it_asks(self):
		frappe.db.set_value("LMS Course", self.course, "estimated_minutes", 17)
		enrollment = self._create_enrollment(self.learner, self.course)
		enrollment.db_set("due_date", frappe.utils.add_days(frappe.utils.nowdate(), 30))
		frappe.set_user(self.learner)
		row = next(item for item in home.my_learning_home() if item["title"] == "Home Test Course")
		self.assertRegex(row["start_line"], r"^About 17 minutes · 2 lessons · due ")
		self.assertIn("due", row["meta"])

	def test_the_authors_own_student_view_is_not_on_their_home(self):
		from lms.lms.student_view import STAFF_MEMBER_TYPE

		enrollment = self._create_enrollment(self.instructor, self.course)
		enrollment.db_set("member_type", STAFF_MEMBER_TYPE)
		frappe.set_user(self.instructor)
		self.assertNotIn("Home Test Course", [item["title"] for item in home.my_learning_home()])
