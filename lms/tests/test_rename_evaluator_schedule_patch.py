from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from lms.patches.v2_0 import rename_evaluator_schedule_doctypes as rename_patch


class TestRenameEvaluatorSchedulePatch(IntegrationTestCase):
	"""The rename itself was checked by migrating a site with the old names; here, the refusals."""

	def test_a_migrated_site_is_left_alone(self):
		with patch.object(rename_patch, "rename_doc") as rename_doc:
			rename_patch.execute()
		rename_doc.assert_not_called()

	def test_an_existing_evaluator_slot_doctype_stops_the_migration(self):
		real_exists = frappe.db.exists

		def exists(doctype, name=None, *args, **kwargs):
			if (doctype, name) == ("DocType", "Course Evaluator"):
				return name
			return real_exists(doctype, name, *args, **kwargs)

		with (
			patch.object(frappe.db, "exists", side_effect=exists),
			patch.object(rename_patch, "rename_doc") as rename_doc,
			self.assertRaisesRegex(frappe.ValidationError, "Evaluator Slot already exists"),
		):
			rename_patch.execute()
		rename_doc.assert_not_called()

	def test_a_rerun_after_the_slot_rename_renames_only_course_evaluator(self):
		real_exists = frappe.db.exists
		renamed = []

		def exists(doctype, name=None, *args, **kwargs):
			if (doctype, name) == ("DocType", "Course Evaluator"):
				return name
			if doctype == "DocField" and name == {
				"parent": "Course Evaluator",
				"fieldtype": "Table",
				"options": "Evaluator Slot",
			}:
				return "row"
			return real_exists(doctype, name, *args, **kwargs)

		def rename_doc(doctype, old, new, **kwargs):
			renamed.append((old, new, frappe.flags.in_import))

		with (
			patch.object(frappe.db, "exists", side_effect=exists),
			patch.object(frappe.db, "sql_list", return_value=[]),
			patch.object(rename_patch, "rename_doc", side_effect=rename_doc),
			patch.dict(frappe.flags, {"ignore_route_conflict_validation": "set by the caller"}),
		):
			rename_patch.execute()
			self.assertEqual(frappe.flags.ignore_route_conflict_validation, "set by the caller")
		self.assertEqual(renamed, [("Course Evaluator", "Evaluator Schedule", True)])
		self.assertFalse(frappe.flags.in_import)
