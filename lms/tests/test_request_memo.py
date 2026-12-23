import frappe

from lms.lms.access.request_memo import memoize_for_request
from lms.lms.enrollments.memberships import get_membership
from lms.lms.roles import Role
from lms.tests.test_helpers import BaseTestUtils


class TestRequestMemo(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.instructor = cls._user("Memo Instructor", Role.INSTRUCTOR)
		cls.student = cls._user("Memo Student")
		cls.other_student = cls._user("Memo Other Student")
		cls.course = cls._course_with_lessons(cls.instructor).name

	def setUp(self):
		super().setUp()
		frappe.db.value_cache.clear()
		self.calls: list[str] = []

		@memoize_for_request
		def whoami(label: str) -> list[str]:
			self.calls.append(label)
			return [frappe.session.user]

		self.whoami = whoami

	def test_answers_once_per_user_and_arguments(self):
		frappe.set_user(self.student)
		self.assertEqual(self.whoami("a"), [self.student])
		self.whoami("a")
		self.whoami("b")
		frappe.set_user(self.other_student)
		self.assertEqual(self.whoami("a"), [self.other_student])
		self.assertEqual(self.calls, ["a", "b", "a"])

	def test_a_write_or_a_rollback_drops_the_memo(self):
		frappe.set_user(self.student)
		frappe.db.savepoint("memo")
		self.whoami("a")
		frappe.db.set_value("User", self.student, "bio", "changed")
		self.whoami("a")
		frappe.db.rollback(save_point="memo")
		self.whoami("a")
		self.assertEqual(self.calls, ["a", "a", "a"])

	def test_callers_get_a_copy(self):
		self.whoami("a").append("changed")
		self.assertEqual(self.whoami("a"), [frappe.session.user])

	def test_an_enrollment_in_the_same_request_counts(self):
		frappe.set_user(self.student)
		self.assertIsNone(get_membership(self.course))
		frappe.set_user("Administrator")
		self._create_enrollment(self.student, self.course)
		frappe.set_user(self.student)
		self.assertEqual(get_membership(self.course).member, self.student)
