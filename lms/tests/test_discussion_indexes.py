import frappe
from frappe.tests import UnitTestCase

from lms.lms.discussion import add_discussion_indexes


class TestDiscussionIndexes(UnitTestCase):
	def test_after_migrate_indexes_the_columns_the_permission_queries_filter_on(self):
		add_discussion_indexes()

		self.assertTrue(frappe.db.has_index("tabDiscussion Reply", "topic_index"))
		self.assertTrue(
			frappe.db.has_index("tabDiscussion Topic", "reference_doctype_reference_docname_index")
		)
