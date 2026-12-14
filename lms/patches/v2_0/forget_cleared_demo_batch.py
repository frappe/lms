import frappe

from lms.lms.telemetry import DEMO_BATCH_KEY


def execute() -> None:
	"""clear_demo_data kept the demo batch's name after deleting it, so a real batch made
	later with the demo's title took that name and the next clear deleted it."""
	# The raw default: demo_batch() already hides a name whose batch is gone.
	batch = frappe.db.get_default(DEMO_BATCH_KEY)
	if batch and not frappe.db.exists("LMS Batch", batch):
		frappe.defaults.clear_default(DEMO_BATCH_KEY)
