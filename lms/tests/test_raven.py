import importlib.util
import sys

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from lms import raven_provider
from lms.lms.people import GRADER, add_missing_rows
from lms.raven_provider import (
	ProviderDataError,
	default_evaluator,
)


def _minimal_course():
	"""A course fixture these tests only ever pass by name, never dereference."""
	return frappe.get_doc(
		{
			"doctype": "LMS Course",
			"title": f"Raven Provider Course {frappe.generate_hash(length=6)}",
			"short_introduction": "Minimal course for raven_provider tests.",
			"description": "Minimal course for raven_provider tests.",
			"instructors": [{"instructor": "Administrator"}],
		}
	).insert()


class TestOptionalRavenIntegrationImport(UnitTestCase):
	def test_imports_without_raven_integration(self):
		blocked = ("raven_integration", "raven_integration.exceptions")
		saved = {name: sys.modules.get(name) for name in blocked}
		# A None entry in sys.modules makes the import machinery raise ImportError,
		# which is exactly what an uninstalled app looks like.
		for name in blocked:
			sys.modules[name] = None
		try:
			# Load a throwaway copy so the shared module object is never mutated.
			spec = importlib.util.spec_from_file_location(
				"lms_raven_provider_without_raven", raven_provider.__file__
			)
			module = importlib.util.module_from_spec(spec)
			spec.loader.exec_module(module)
		finally:
			for name, original in saved.items():
				if original is None:
					sys.modules.pop(name, None)
				else:
					sys.modules[name] = original

		self.assertTrue(issubclass(module.ProviderDataError, Exception))
		with self.assertRaises(module.ProviderDataError):
			module.default_evaluator({"rule_type": "No Such Rule"})


class TestStudentsOfCoursesRule(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		course = _minimal_course()
		cls.course = course.name
		cls.in_course = frappe.get_doc(
			{
				"doctype": "User",
				"email": "raven-in-course@example.com",
				"first_name": "InCourse",
				"send_welcome_email": 0,
			}
		).insert()
		cls.enrollment = frappe.get_doc(
			{
				"doctype": "LMS Enrollment",
				"member": cls.in_course.name,
				"course": cls.course,
			}
		).insert()
		cls.unenrolled = frappe.get_doc(
			{
				"doctype": "User",
				"email": "raven-test-unenrolled@example.com",
				"first_name": "Unenrolled",
				"send_welcome_email": 0,
			}
		).insert()

	def test_matches_only_course_enrollees(self):
		rule = {
			"rule_type": "Student",
			"student_scope": "Enrolled",
			"enrolled_in": "Courses",
			"payment_filter": "Any",
			"courses": [self.course],
		}
		elsewhere = {"doctype": "LMS Enrollment", "member": self.unenrolled.name}
		frappe.get_doc({**elsewhere, "course": _minimal_course().name}).insert()
		matched = default_evaluator(rule)
		self.assertIn(self.in_course.name, matched)
		self.assertNotIn(self.unenrolled.name, matched)

	def test_paid_only_filters_out_unpaid(self):
		rule = {
			"rule_type": "Student",
			"student_scope": "Enrolled",
			"enrolled_in": "Courses",
			"payment_filter": "Paid",
			"courses": [self.course],
		}
		matched = default_evaluator(rule)
		self.assertNotIn(self.in_course.name, matched)


class TestStudentScope(IntegrationTestCase):
	"""The Student cascade's two ends: All, and Enrolled across both scopes."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		course = _minimal_course()
		cls.course = course.name

		cls.student = frappe.get_doc(
			{
				"doctype": "User",
				"email": "raven-student-scope@example.com",
				"first_name": "Raven Student Scope",
				"send_welcome_email": 0,
			}
		).insert()
		cls.student.add_roles("LMS Student")

		cls.roleless = frappe.get_doc(
			{
				"doctype": "User",
				"email": "raven-no-student-role@example.com",
				"first_name": "Raven No Student Role",
				"send_welcome_email": 0,
			}
		).insert()
		frappe.db.delete("Has Role", {"parent": cls.roleless.name, "role": "LMS Student"})

		cls.batch = frappe.get_doc(
			{
				"doctype": "LMS Batch",
				"title": f"Raven Student Scope Batch {frappe.generate_hash(length=6)}",
				"start_date": frappe.utils.today(),
				"end_date": frappe.utils.add_days(frappe.utils.today(), 7),
				"description": "Student scope batch fixture",
				"batch_details": "Student scope batch fixture",
				"start_time": "09:00:00",
				"end_time": "10:00:00",
				"timezone": "Asia/Kolkata",
				"instructors": [{"instructor": "Administrator"}],
				"courses": [{"course": cls.course}],
			}
		).insert()

	def test_an_unknown_scope_is_unevaluable_rather_than_empty(self):
		for gone in ("Everyone", ""):
			with self.assertRaises(ProviderDataError):
				default_evaluator({"rule_type": "Student", "student_scope": gone})


class TestStaffRule(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		course = _minimal_course()
		cls.course = course.name

		cls.users = {}
		for key, email in (
			("instructor", "raven-instructor@example.com"),
			("creator", "raven-creator@example.com"),
			("evaluator", "raven-evaluator@example.com"),
			("moderator", "raven-moderator@example.com"),
			("assigned_evaluator", "raven-assigned-evaluator@example.com"),
			("disabled", "raven-disabled-mod@example.com"),
			("other", "raven-nostaff@example.com"),
		):
			cls.users[key] = frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": email.split("@")[0],
					"send_welcome_email": 0,
				}
			).insert()

		cls.users["creator"].add_roles("LMS Instructor")
		cls.users["evaluator"].add_roles("LMS Evaluator")
		cls.users["moderator"].add_roles("Moderator")

		# Holds the role but is switched off: the sync cannot link a member row to a
		# user with no Raven User row, so a disabled holder must not be named.
		cls.users["disabled"].add_roles("Moderator")
		frappe.db.set_value("User", cls.users["disabled"].name, "enabled", 0)

		# Tagged the way older data is: People now refuses a role-less instructor, but
		# such rows survive the migration, and these cases are about exactly them.
		_tag_legacy_instructor("LMS Course", cls.course, cls.users["instructor"].name)
		cls.users["assigned_evaluator"].add_roles("LMS Evaluator")
		add_missing_rows("LMS Course", cls.course, [(cls.users["assigned_evaluator"].name, GRADER)])

	def _rule(self, **kwargs) -> dict:
		base = {
			"rule_type": "Staff",
			"staff_kind": None,
			"platform_roles": [],
			"assigned_as": None,
			"assigned_scope": "Any",
			"staff_scope_batches": [],
			"staff_scope_courses": [],
		}
		base.update(kwargs)
		return base

	def _assigned(self, **kwargs) -> dict:
		return self._rule(staff_kind="Assigned on", **kwargs)

	# --- Assigned on: named in a course or batch's own field ---

	# --- Assigned on: Evaluator, the other per-record tagging ---

	# --- A scope chosen but left empty ---

	def test_an_empty_chosen_scope_matches_nobody_rather_than_everyone(self):
		for as_what in ("Instructor", "Evaluator"):
			for scope, field in (
				("Courses", "staff_scope_courses"),
				("Batches", "staff_scope_batches"),
			):
				members = default_evaluator(
					self._assigned(assigned_as=as_what, assigned_scope=scope, **{field: []})
				)
				self.assertEqual(members, set(), f"{as_what} scoped to empty {scope} matched {members}")

	def test_a_staff_rule_names_only_the_enabled_staff_it_describes(self):
		other_course = _minimal_course().name
		_tag_legacy_instructor("LMS Course", other_course, self.users["creator"].name)
		add_missing_rows("LMS Course", other_course, [(self.users["evaluator"].name, GRADER)])
		on_course = {"assigned_scope": "Courses", "staff_scope_courses": [self.course]}
		rules = {
			"a platform role": (
				self._rule(staff_kind="Platform role", platform_roles=["Moderator"]),
				"moderator",
				("disabled", "creator", "other"),
			),
			"the instructors of a course": (
				self._assigned(assigned_as="Instructor", **on_course),
				"instructor",
				("creator", "moderator", "other"),
			),
			"the graders of a course": (
				self._assigned(assigned_as="Evaluator", **on_course),
				"assigned_evaluator",
				("evaluator", "instructor", "other"),
			),
		}
		for case, (rule, named, left_out) in rules.items():
			with self.subTest(case=case):
				members = default_evaluator(rule)
				self.assertIn(self.users[named].name, members)
				self.assertFalse(members & {self.users[key].name for key in left_out})

	# --- Platform role: a site-wide Frappe role ---

	# --- All: the three platform roles, and deliberately nothing else ---

	# --- The vocabulary this replaced ---


class TestGetRavenSetup(UnitTestCase):
	def setUp(self):
		self._installed = frappe.get_installed_apps

	def tearDown(self):
		frappe.get_installed_apps = self._installed
		sys.modules.pop("raven_integration.api", None)

	def _patch_apps(self, apps):
		frappe.get_installed_apps = lambda *a, **k: apps

	def test_gate_follows_the_manager_roles_hook(self):
		self._patch_apps(["frappe", "lms"])
		real_only_for = frappe.only_for
		real_get_hooks = frappe.get_hooks
		seen = []

		def fake_hooks(hook=None, *args, **kwargs):
			if hook == "raven_integration_manager_roles":
				return ["Moderator"]
			return real_get_hooks(hook, *args, **kwargs)

		frappe.only_for = lambda roles, *a, **k: seen.append(roles)
		frappe.get_hooks = fake_hooks
		try:
			raven_provider.get_raven_setup()
		finally:
			frappe.only_for = real_only_for
			frappe.get_hooks = real_get_hooks

		self.assertEqual(seen, [["System Manager", "Moderator"]])


def _tag_legacy_instructor(doctype: str, name: str, user: str) -> None:
	frappe.get_doc(
		{
			"doctype": "Course Instructor",
			"parent": name,
			"parenttype": doctype,
			"parentfield": "instructors",
			"instructor": user,
		}
	).db_insert()
