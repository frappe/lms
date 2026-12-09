import frappe
from frappe.tests import IntegrationTestCase

from lms.lms.telemetry import DEMO_BATCH_KEY
from lms.patches.v2_0.forget_cleared_demo_batch import execute


class TestForgetClearedDemoBatch(IntegrationTestCase):
	def test_the_name_of_a_deleted_demo_batch_is_forgotten(self):
		frappe.db.set_default(DEMO_BATCH_KEY, f"gone-{frappe.generate_hash(length=6)}")

		execute()

		self.assertIsNone(frappe.db.get_default(DEMO_BATCH_KEY))
