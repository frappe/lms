import contextlib
from unittest.mock import patch

import frappe
from frappe.cache_manager import clear_defaults_cache
from frappe.tests import IntegrationTestCase
from frappe.utils import background_jobs
from frappe.utils.fixtures import sync_fixtures

from lms import install
from lms.demo.demo_data import clear_demo_data, create_demo_data
from lms.install import build_search_index
from lms.lms import onboarding, telemetry
from lms.tests.test_helpers import BaseTestUtils


@contextlib.contextmanager
def capture_queue_pushes():
	pushes = []

	class RecordingQueue:
		count = 0

		def enqueue_call(self, *args, **kwargs):
			pushes.append(kwargs)

	original_get_queue = background_jobs.get_queue
	background_jobs.get_queue = lambda *args, **kwargs: RecordingQueue()
	try:
		yield pushes
	finally:
		background_jobs.get_queue = original_get_queue


class TestBackgroundJobOrdering(BaseTestUtils):
	def setUp(self):
		super().setUp()
		self._create_user("frappe@example.com", "Frappe", "Admin", ["Moderator", "LMS Instructor"])
		self._create_evaluator()
		with capture_queue_pushes():
			self.course = self._create_course(f"Ordering Course {frappe.generate_hash()}")

	def assert_pushed_only_on_commit(self, pushes, message):
		self.assertEqual(pushes, [], message)
		frappe.db.after_commit.run()
		self.assertEqual(len(pushes), 1, "the job was never queued on commit")

	def test_batch_inserted_published_queues_notification_only_on_commit(self):
		with capture_queue_pushes() as pushes:
			frappe.db.after_commit.reset()
			self._create_batch(self.course.name, title=f"Ordering Batch {frappe.generate_hash()}")
			self.assert_pushed_only_on_commit(
				pushes, "inserting a published batch queued its notification before commit"
			)


class TestDemoData(BaseTestUtils):
	def setUp(self):
		super().setUp()
		clear_demo_data()
		self.real_user = self._create_user("real.user@example.com", "Real", "User", ["LMS Student"])
		self.real_user.db_set("user_image", "/files/real.png")
		self.admin = self._create_user("demo.admin@example.com", "Demo", "Admin", ["Moderator"])

	def _create(self):
		create_demo_data({"email": self.admin.email})

	def test_clear_demo_data_keeps_a_real_account_on_a_sample_address(self):
		"""E-21"""
		staff = self._create_user("john.doe@example.com", "John", "Doe", ["Moderator"])
		self._create()
		clear_demo_data()

		self.assertTrue(frappe.db.exists("User", staff.name))

	def test_the_clear_endpoint_refuses_a_site_without_demo_data(self):
		"""E-21"""
		frappe.db.set_single_value("LMS Settings", "demo_data_present", 0)
		with self.assertRaises(frappe.ValidationError):
			onboarding.clear_demo_data()


USER_FIELDS = {
	"country",
	"verify_terms",
	"user_category",
	"cover_image",
	"open_to",
	"linkedin",
	"github",
	"twitter",
	"medium",
	"profession",
	"hide_private",
	"education_details",
	"education",
	"work_experience_details",
	"work_experience",
	"internship",
	"certification_details",
	"certification",
	"skill_details",
	"skill",
	"carrer_preference_details",
	"preferred_functions",
	"preferred_location",
	"career_preference_column",
	"preferred_industries",
	"dream_companies",
	"work_environment",
	"attire",
	"collaboration",
	"role",
	"work_environment_column",
	"location_preference",
	"time",
	"company_type",
	"headline",
	"city",
	"college",
	"branch",
}


SEEDED = {
	"LMS Category": ["Web Development", "Business", "Design", "Personal Development", "Finance"],
	"Function": ["Consulting", "Legal", "Product", "Other"],
	"Industry": ["Accounting", "Architecture", "Engineering", "Other"],
}


def user_field_names():
	return set(
		frappe.get_all(
			"Custom Field",
			filters={"dt": "User", "fieldname": ["in", list(USER_FIELDS)]},
			pluck="fieldname",
		)
	)


class TestInstall(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_cache(doctype="User")

	def test_migrate_keeps_a_deleted_category_deleted(self):
		frappe.get_doc({"doctype": "LMS Category", "category": "Business"}).insert(ignore_if_duplicate=True)
		frappe.db.delete("LMS Category", "Business")

		sync_fixtures("lms")

		self.assertFalse(frappe.db.exists("LMS Category", "Business"))

	def test_install_seeds_the_shipped_records(self):
		"""Control: without the fixtures hook (#1025) a fresh install still seeds. Audit finding #67."""
		for doctype, names in SEEDED.items():
			frappe.db.delete(doctype, {"name": ["in", names]})

		install.create_default_records()

		for doctype, names in SEEDED.items():
			for name in names:
				self.assertTrue(frappe.db.exists(doctype, name), f"{doctype} {name}")

	def test_uninstall_removes_only_lms_user_fields(self):
		for dt, fieldname in (("ToDo", "city"), ("Note", "branch"), ("ToDo", "twitter")):
			frappe.get_doc(
				{
					"doctype": "Custom Field",
					"name": f"{dt}-{fieldname}",
					"dt": dt,
					"fieldname": fieldname,
					"label": fieldname,
					"fieldtype": "Data",
				}
			).db_insert()

		install.delete_custom_fields()

		self.assertEqual(user_field_names(), set())
		for name in ("ToDo-city", "Note-branch", "ToDo-twitter"):
			self.assertTrue(frappe.db.exists("Custom Field", name), name)


class TestSearchIndexBuild(IntegrationTestCase):
	"""Frappe builds, resumes and schedules the Learning index itself (issue #2859)."""

	def test_install_queues_the_first_build(self):
		with (
			patch("lms.sqlite.LearningSearch.index_exists", return_value=False),
			patch("frappe.search.sqlite_search.os.path.exists", return_value=False),
			patch("frappe.search.sqlite_search.frappe.enqueue") as enqueue,
		):
			build_search_index()

		paths = [call.kwargs.get("search_class_path") for call in enqueue.call_args_list]
		self.assertIn("lms.sqlite.LearningSearch", paths)


class TestTelemetry(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._create_user(
			f"telemetry-instructor-{frappe.generate_hash(length=8)}@example.com",
			"Telemetry",
			"Instructor",
			["LMS Instructor"],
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

	def _demo_course(self):
		"""The example course, made the way setup makes it: nothing sent, then kept by name."""
		frappe.flags.in_lms_demo = True
		try:
			course = self._course(published=1)
		finally:
			frappe.flags.in_lms_demo = False
		frappe.db.set_default(telemetry.DEMO_COURSE_KEY, course.name)
		return course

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

	def test_the_demo_course_and_its_content_are_not_sent(self):
		course = self._demo_course()
		chapter = self._create_chapter(None, course.name)
		self._create_lesson(f"Lesson {frappe.generate_hash(length=6)}", chapter.name, course.name)
		self._create_enrollment(self.learner.name, course.name)

		self.assertEqual(self._events(), [])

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

	def test_no_title_or_name_is_sent(self):
		course = self._course(published=1)
		sent = str(self.capture.call_args_list)
		self.assertNotIn(course.title, sent)
		self.assertNotIn(course.name, sent)
