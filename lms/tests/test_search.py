import frappe
from frappe.permissions import add_user_permission
from frappe.tests import IntegrationTestCase
from frappe.utils import nowdate

from lms.command_palette import (
	RESULT_FIELDS,
	get_authored_drafts,
	get_grouped_results,
	get_permitted_names,
	is_visible,
	prepare_search_results,
)
from lms.lms.catalog.batches import get_batch_count, get_batches
from lms.lms.catalog.courses import get_course_count, get_courses
from lms.lms.page_meta import get_meta_from_document
from lms.lms.roles import Role
from lms.lms.statistics import get_chart_data
from lms.tests.test_helpers import BaseTestUtils
from lms.www._lms import get_boot


def row(doctype, name, **extra):
	"""An index row the way the index writes one: `id` is `<doctype>:<name>`."""
	return {"id": f"{doctype}:{name}", "doctype": doctype, "name": name, **extra}


class TestResultVisibility(IntegrationTestCase):
	def test_an_unpublished_course_is_hidden_from_a_student(self):
		# Authorship is read from the session, and Administrator authors every course.
		course = row("LMS Course", "draft-course", published=0)
		frappe.set_user("Guest")
		try:
			self.assertFalse(is_visible(course, "LMS Course", ["LMS Student"], {}))
		finally:
			frappe.set_user("Administrator")

	def test_a_closed_job_is_hidden_from_a_student(self):
		job = row("Job Opportunity", "JOB-0001", status="Closed")
		self.assertFalse(is_visible(job, "Job Opportunity", ["LMS Student"], {}))


class TestQuizAndAssignmentScope(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.student = cls._create_user("palette-student@example.com", "Pal", "Ette", ["LMS Student"])
		cls.questions = cls._create_quiz_questions()
		cls.quiz = cls._create_quiz(cls.questions, title="Palette Scope Quiz")
		cls.assignment = cls._create_assignment(title="Palette Scope Assignment")

	def test_a_student_is_given_no_quiz_or_assignment(self):
		frappe.set_user(self.student.email)
		try:
			for doctype, name in (
				("LMS Quiz", self.quiz.name),
				("LMS Assignment", self.assignment.name),
			):
				with self.subTest(doctype=doctype):
					permitted = get_permitted_names([row(doctype, name)])
					self.assertEqual(permitted[doctype], set())
		finally:
			frappe.set_user("Administrator")

	def test_a_quiz_or_assignment_is_found_only_by_its_author_and_moderators(self):
		author = self._user("Palette Author", Role.INSTRUCTOR)
		other_author = self._user("Palette Other Author", Role.INSTRUCTOR)
		moderator = self._user("Palette Moderator", Role.MODERATOR)
		title = f"Palette Own {frappe.generate_hash(length=6)}"
		rows = [
			row("LMS Quiz", self._create_quiz(self.questions, title=title).name),
			row("LMS Assignment", self._create_assignment(title=title).name),
		]
		for each in rows:
			frappe.db.delete("LMS Content Author", {"parent": each["name"]})
			frappe.db.set_value(each["doctype"], each["name"], "owner", author)
		for user, finds in ((author, True), (moderator, True), (other_author, False)):
			frappe.set_user(user)
			permitted = get_permitted_names(rows)
			for each in rows:
				with self.subTest(user=user, doctype=each["doctype"]):
					self.assertEqual(each["name"] in permitted[each["doctype"]], finds)

	def test_a_quiz_open_to_all_staff_is_found_by_other_staff_like_the_list_page(self):
		author = self._user("Palette All Staff Author", Role.INSTRUCTOR)
		reader = self._user("Palette All Staff Reader", Role.EVALUATOR)
		quiz = self._create_quiz(self.questions, title=f"Palette Staff {frappe.generate_hash(length=6)}")
		frappe.db.set_value("LMS Quiz", quiz.name, {"owner": author, "general_access": "All staff"})
		frappe.set_user(reader)
		try:
			listed = frappe.get_list("LMS Quiz", filters={"name": quiz.name}, pluck="name")
			permitted = get_permitted_names([row("LMS Quiz", quiz.name)])
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(listed, [quiz.name])
		self.assertEqual(permitted["LMS Quiz"], {quiz.name})

	def test_a_started_published_batch_is_visible_like_the_batch_list(self):
		batch = row("LMS Batch", "started", published=1, start_date="2000-01-01")
		self.assertTrue(is_visible(batch, "LMS Batch", [Role.STUDENT], {}))


class TestResultProjection(BaseTestUtils):
	def test_a_row_carries_only_what_the_palette_draws(self):
		course = self._create_course(
			"Projection Course", instructor=self._user("Projection Author", Role.INSTRUCTOR)
		)
		result = {
			"results": [
				row(
					"LMS Course",
					course.name,
					published=1,
					modified=1,
					content="the entire course description, every word of it",
					author="someone@example.com",
					score=2.5,
				)
			]
		}
		item = prepare_search_results(result)[0]["items"][0]
		self.assertEqual(set(item), set(RESULT_FIELDS))


class TestDraftScope(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.author = cls._create_user(f"pal-author-{hash}@example.com", "Pal", "Author", ["LMS Instructor"])
		cls.other_author = cls._create_user(
			f"pal-other-{hash}@example.com", "Pal", "Other", ["LMS Instructor", "LMS Evaluator"]
		)
		cls.moderator = cls._create_user(f"pal-mod-{hash}@example.com", "Pal", "Mod", ["Moderator"])
		cls.student = cls._create_user(f"pal-stud-{hash}@example.com", "Pal", "Stud", ["LMS Student"])
		cls.evaluator = cls._create_user(f"pal-eval-{hash}@example.com", "Pal", "Eval", ["LMS Evaluator"])
		cls._create_evaluator(cls.evaluator.name)

		cls.draft = cls._create_course(f"Palette Draft {hash}", instructor=cls.author.name)
		frappe.db.set_value("LMS Course", cls.draft.name, "published", 0)
		cls.draft_batch = frappe.new_doc("LMS Batch")
		cls.draft_batch.update(
			{
				"title": f"Palette Draft Batch {hash}",
				"published": 0,
				"start_date": "2099-01-01",
				"end_date": "2099-12-31",
				"start_time": "10:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"description": "description",
				"batch_details": "details",
				"instructors": [{"instructor": cls.author.name}],
				"courses": [{"course": cls.draft.name}],
				"people": [{"member": cls.evaluator.name, "role": "Grader"}],
			}
		)
		cls.draft_batch.save()

	def visible_as(self, user, doctype, name, **extra):
		frappe.set_user(user)
		try:
			rows = [row(doctype, name, **extra)]
			permitted = get_permitted_names(rows)
			return is_visible(rows[0], doctype, frappe.get_roles(), permitted, get_authored_drafts(rows))
		finally:
			frappe.set_user("Administrator")

	def test_a_draft_is_hidden_from_other_authors_students_and_guest(self):
		for user in ("Guest", self.student.name, self.other_author.name):
			with self.subTest(user=user):
				self.assertFalse(self.visible_as(user, "LMS Course", self.draft.name, published=0))
				self.assertFalse(
					self.visible_as(
						user, "LMS Batch", self.draft_batch.name, published=0, start_date="2099-01-01"
					)
				)

	def test_a_user_permission_hides_other_published_courses(self):
		allowed, hidden = (
			self._create_course(f"Palette {label} {frappe.generate_hash(length=6)}", self.author.name).name
			for label in ("Allowed", "Hidden")
		)
		add_user_permission("LMS Course", allowed, self.other_author.name)
		self.assertTrue(self.visible_as(self.other_author.name, "LMS Course", allowed, published=1))
		self.assertFalse(self.visible_as(self.other_author.name, "LMS Course", hidden, published=1))

	def test_a_course_unpublished_since_the_last_reindex_is_hidden(self):
		stale = {"results": [row("LMS Course", self.draft.name, title="Leaked", published=1, modified=1)]}
		frappe.set_user(self.student.name)
		try:
			self.assertEqual(get_grouped_results(stale), {})
		finally:
			frappe.set_user("Administrator")


LIST_ENDPOINTS = {
	"get_courses": get_courses,
	"get_course_count": get_course_count,
	"get_batches": get_batches,
	"get_batch_count": get_batch_count,
}


# A key that names a field of a linked record, one per list.
LINKED_FIELD_KEYS = {
	"get_courses": "category.category",
	"get_course_count": "category.category",
	"get_batches": "zoom_account.account_id",
	"get_batch_count": "zoom_account.account_id",
}


UNSUPPORTED_VALUES = (
	["like", ["%a%"]],
	{"like": "%a%"},
	["regexp", "a"],
	["=", "a", "b"],
	[["=", "a"]],
)


class TestListFilters(BaseTestUtils):
	"""The guest list endpoints take caller-supplied filters, so only plain values on offered fields pass."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.db.set_single_value("LMS Settings", "allow_guest_access", 1)
		cls.student = frappe._dict(name=cls._user("Filter Student"))

	def as_user(self, user, fn, *args, **kwargs):
		frappe.set_user(user)
		try:
			return fn(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def callers(self):
		return ("Guest", self.student.name)

	def assert_refused(self, user, fn, **kwargs):
		self.assertRaises(frappe.ValidationError, self.as_user, user, fn, **kwargs)

	def test_a_key_into_a_linked_record_is_refused(self):
		for user in self.callers():
			for name, endpoint in LIST_ENDPOINTS.items():
				with self.subTest(user=user, endpoint=name):
					filters = {LINKED_FIELD_KEYS[name]: ["like", "%"]}
					self.assert_refused(user, endpoint, filters=filters)

	def test_a_value_that_is_not_plain_is_refused(self):
		for user in self.callers():
			for name, endpoint in LIST_ENDPOINTS.items():
				for value in UNSUPPORTED_VALUES:
					with self.subTest(user=user, endpoint=name, value=value):
						self.assert_refused(user, endpoint, filters={"category": value})


class TestShellMetaScope(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		hash = frappe.generate_hash(length=6)
		cls.author = cls._create_user(f"meta-author-{hash}@example.com", "Meta", "Author", ["LMS Instructor"])
		cls.other_author = cls._create_user(
			f"meta-other-{hash}@example.com", "Other", "Author", ["LMS Instructor"]
		)
		cls.moderator = cls._create_user(f"meta-mod-{hash}@example.com", "Meta", "Mod", ["Moderator"])
		cls.student = cls._create_user(f"meta-stud-{hash}@example.com", "Meta", "Stud", ["LMS Student"])
		cls.enrolled = cls._create_user(f"meta-enr-{hash}@example.com", "Meta", "Enr", ["LMS Student"])

		cls.draft = cls._create_course(f"Meta Draft {hash}", instructor=cls.author.name)
		frappe.db.set_value("LMS Course", cls.draft.name, "published", 0)
		cls.live = cls._create_course(f"Meta Live {hash}", instructor=cls.author.name)
		cls._create_enrollment(cls.enrolled.name, cls.draft.name)

		cls.draft_batch = cls._create_batch(cls.live.name, cls.author.name, f"Meta Draft Batch {hash}", None)
		frappe.db.set_value("LMS Batch", cls.draft_batch.name, "published", 0)
		cls._create_batch_enrollment(cls.enrolled.name, cls.draft_batch.name)

	def meta_as(self, user, app_path):
		frappe.set_user(user)
		try:
			return get_meta_from_document(app_path) or {}
		finally:
			frappe.set_user("Administrator")

	def draft_paths(self):
		return {
			f"courses/{self.draft.name}": self.draft.title,
			f"batches/{self.draft_batch.name}": self.draft_batch.title,
			f"batches/details/{self.draft_batch.name}": self.draft_batch.title,
		}

	def test_a_draft_renders_no_meta_for_guest_or_an_unrelated_user(self):
		for user in ("Guest", self.student.name, self.other_author.name):
			for path, title in self.draft_paths().items():
				with self.subTest(user=user, path=path):
					meta = self.meta_as(user, path)
					self.assertNotIn(title, str(meta))
					self.assertFalse(meta.get("description"))

	def test_a_badge_has_no_page_to_describe(self):
		badge = frappe.get_doc(
			doctype="LMS Badge",
			title=f"Meta Badge {frappe.generate_hash(length=6)}",
			description="Not public",
			image="/assets/lms/images/badge.png",
			reference_doctype="LMS Enrollment",
			event="New",
			user_field="member",
			condition="{}",
			enabled=0,
		).insert()
		self.assertEqual(self.meta_as("Guest", f"badges/{badge.name}/x"), {})

	def test_a_profile_renders_only_for_lms_members(self):
		"""E-17: get_profile_details' rule."""
		path = f"user/{frappe.db.get_value('User', self.author.name, 'username')}"
		self.assertEqual(self.meta_as("Guest", path), {})
		self.assertEqual(self.meta_as(self.student.name, path).get("title"), self.author.full_name)


class TestShellBoot(BaseTestUtils):
	def test_the_boot_carries_no_framework_version(self):
		for user in ("Guest", "Administrator"):
			frappe.set_user(user)
			try:
				boot = get_boot()
			finally:
				frappe.set_user("Administrator")
			with self.subTest(user=user):
				self.assertNotIn("frappe_version", boot)
				self.assertNotIn(frappe.__version__, boot.values())


class TestChartDataAccess(BaseTestUtils):
	"""get_chart_data serves the charts the Statistics page draws, and no others."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		suffix = frappe.generate_hash(length=8)
		cls.student = cls._create_user(
			f"chart-student-{suffix}@example.com", "Chart", "Student", ["LMS Student"]
		).name
		cls.moderator = cls._create_user(
			f"chart-mod-{suffix}@example.com", "Chart", "Mod", ["Moderator"]
		).name
		cls.public_chart = cls._make_chart(f"Probe Public {suffix}", is_public=1)

	@classmethod
	def _make_chart(cls, name, is_public):
		chart = frappe.new_doc("Dashboard Chart")
		chart.update(
			{
				"chart_name": name,
				"chart_type": "Count",
				"document_type": "User",
				"based_on": "creation",
				"timespan": "Last Year",
				"time_interval": "Daily",
				"type": "Line",
				"is_public": is_public,
				"filters_json": "[]",
			}
		)
		chart.insert()
		return chart.name

	def _as(self, user):
		frappe.set_user(user)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_no_caller_reads_a_chart_the_statistics_page_does_not_draw(self):
		for user in ("Guest", self.student, self.moderator, "Administrator"):
			with self.subTest(user=user):
				self._as(user)
				with self.assertRaises(frappe.PermissionError):
					get_chart_data(chart_name=self.public_chart)

	def test_a_range_over_a_year_is_refused(self):
		self._as("Guest")
		for from_date, to_date in (("1000-01-01", nowdate()), (nowdate(), "3000-01-01")):
			with self.subTest(from_date=from_date, to_date=to_date):
				with self.assertRaises(frappe.ValidationError):
					get_chart_data(chart_name="New Signups", from_date=from_date, to_date=to_date)

	def test_a_date_that_is_not_a_date_is_refused(self):
		self._as("Guest")
		with self.assertRaises(frappe.ValidationError):
			get_chart_data(chart_name="New Signups", from_date="garbage")

	def test_the_last_day_counts(self):
		self._create_user(f"chart-new-{frappe.generate_hash(length=8)}@example.com", "New", "Signup", [])
		rows = get_chart_data(chart_name="New Signups", from_date=nowdate(), to_date=nowdate())
		self.assertGreater(rows[-1]["count"], 0)
