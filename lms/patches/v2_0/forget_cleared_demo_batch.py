import frappe

from lms.lms.telemetry import DEMO_BATCH_KEY, demo_batch


def execute():
	"""clear_demo_data kept the demo batch's name after deleting it, so a real batch made
	later with the demo's title took that name and the next clear deleted it."""
	batch = demo_batch()
	if batch and not frappe.db.exists("LMS Batch", batch):
		frappe.defaults.clear_default(DEMO_BATCH_KEY)
