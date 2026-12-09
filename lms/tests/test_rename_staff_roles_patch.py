from unittest.mock import patch

import frappe
from frappe.permissions import add_permission

from lms.lms.test_helpers import BaseTestUtils
from lms.patches.v2_0 import rename_staff_roles


class TestRenameStaffRolesPatch(BaseTestUtils):
	"""Run on stand-in role names: the real roles are already renamed on the test site."""

	def setUp(self):
		super().setUp()
		suffix = frappe.generate_hash(length=6)
		self.old, self.new = f"Old Staff {suffix}", f"New Staff {suffix}"
		frappe.get_doc({"doctype": "Role", "role_name": self.old}).insert()
		self.user = self._create_user(f"role-rename-{suffix}@example.com", "Role", "Rename", [self.old])
		add_permission("LMS Batch", self.old)
		self.addCleanup(self.drop_roles)

	def drop_roles(self):
		frappe.set_user("Administrator")
		for role in (self.old, self.new):
			frappe.db.delete("Has Role", {"role": role})
			frappe.db.delete("Custom DocPerm", {"role": role})
			frappe.db.delete("Role", role)

	def run_patch(self):
		with patch.object(rename_staff_roles, "RENAMES", {self.new: ("Missing Role", self.old)}):
			rename_staff_roles.execute()

	def test_holders_and_permissions_follow_the_renamed_role(self):
		self.run_patch()
		self.run_patch()

		self.assertFalse(frappe.db.exists("Role", self.old))
		self.assertEqual(frappe.db.get_value("Role", self.new, "role_name"), self.new)
		self.assertTrue(frappe.db.exists("Has Role", {"parent": self.user.name, "role": self.new}))
		self.assertTrue(frappe.db.exists("Custom DocPerm", {"parent": "LMS Batch", "role": self.new}))
		self.assertFalse(frappe.db.exists("Custom DocPerm", {"role": self.old}))

	def test_an_existing_role_with_the_new_name_stops_the_patch(self):
		frappe.get_doc({"doctype": "Role", "role_name": self.new}).insert()
		with self.assertRaisesRegex(frappe.ValidationError, "exist under both names"):
			self.run_patch()
		self.assertTrue(frappe.db.exists("Has Role", {"parent": self.user.name, "role": self.old}))
