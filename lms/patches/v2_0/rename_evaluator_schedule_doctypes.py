import frappe
from frappe import _
from frappe.model.rename_doc import rename_doc


def execute():
	"""Course Evaluator becomes Evaluator Schedule, after its child table Evaluator Schedule
	becomes Evaluator Slot. Every conflict stops the migration before anything is renamed."""
	if not frappe.db.exists("DocType", "Course Evaluator"):
		return
	check_conflicts()
	frappe.flags.ignore_route_conflict_validation = True
	try:
		rename_doc("DocType", "Evaluator Schedule", "Evaluator Slot", force=True)
		rename_doc("DocType", "Course Evaluator", "Evaluator Schedule", force=True)
	finally:
		frappe.flags.ignore_route_conflict_validation = False


def check_conflicts():
	if frappe.db.exists("DocType", "Evaluator Slot"):
		frappe.throw(
			_("A DocType named Evaluator Slot already exists. Rename or delete it, then migrate again.")
		)
	if not frappe.db.get_value("DocType", "Evaluator Schedule", "istable"):
		frappe.throw(
			_(
				"Evaluator Schedule is not the Course Evaluator child table. Rename or delete it, then migrate again."
			)
		)
	# Records are named by evaluator (autoname field:evaluator); older ones may not be.
	misnamed = frappe.db.sql_list("select name from `tabCourse Evaluator` where name != evaluator")
	if misnamed:
		frappe.throw(
			_(
				"These Course Evaluator records are not named by their evaluator: {0}. Fix them, then migrate again."
			).format(", ".join(misnamed))
		)
