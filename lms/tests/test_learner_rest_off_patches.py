import frappe

from lms.lms.roles import Role
from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0 import remove_learner_shares, revoke_learner_docperms


class TestLearnerRestOffPatches(BaseTestUtils):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.learner = cls._create_user("rest-off-learner@example.com", "Rest", "Learner", [Role.STUDENT])
		cls.staff = cls._create_user("rest-off-staff@example.com", "Rest", "Staff", [Role.COURSE_CREATOR])

	def _custom_roles(self, doctype: str) -> set[str]:
		return set(frappe.get_all("Custom DocPerm", {"parent": doctype}, pluck="role"))

	def test_a_customised_set_loses_the_learner_row_and_staff_keep_its_access(self):
		for role in (Role.STUDENT, Role.SYSTEM_MANAGER):
			# nosemgrep: lms-unjustified-ignore-permissions - test fixture
			frappe.get_doc(
				{"doctype": "Custom DocPerm", "parent": "LMS Source", "role": role, "read": 1}
			).insert(ignore_permissions=True)

		revoke_learner_docperms.execute()

		roles = self._custom_roles("LMS Source")
		self.assertNotIn(Role.STUDENT, roles)
		self.assertIn(Role.COURSE_CREATOR, roles)
		self.assertIn(Role.SYSTEM_MANAGER, roles)

	def test_learner_and_everyone_shares_go_and_staff_shares_stay(self):
		# nosemgrep: lms-unjustified-ignore-permissions - test fixture
		source = frappe.get_doc({"doctype": "LMS Source", "source": "rest-off-source"}).insert(
			ignore_permissions=True, ignore_if_duplicate=True
		)
		for user, everyone in ((self.learner.name, 0), (self.staff.name, 0), (None, 1)):
			frappe.share.add_docshare(
				"LMS Source", source.name, user, everyone=everyone, flags={"ignore_share_permission": True}
			)

		remove_learner_shares.execute()

		shares = frappe.get_all(
			"DocShare", {"share_doctype": "LMS Source", "share_name": source.name}, ["user", "everyone"]
		)
		self.assertEqual([(row.user, row.everyone) for row in shares], [(self.staff.name, 0)])
