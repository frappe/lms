import frappe
from frappe import _
from frappe.model.rename_doc import rename_doc


def execute() -> None:
	"""Course Evaluator becomes Evaluator Schedule, after its child table Evaluator Schedule
	becomes Evaluator Slot. Every conflict stops the migration before anything is renamed."""
	if not frappe.db.exists("DocType", "Course Evaluator"):
		return
	# A rerun after the second rename failed finds the first one done.
	slot_renamed = is_slot_renamed()
	check_conflicts(slot_renamed)
	in_import = frappe.flags.in_import
	ignore_route_conflict = frappe.flags.ignore_route_conflict_validation
	frappe.flags.ignore_route_conflict_validation = True
	# Developer-mode benches would otherwise write the renamed doctypes over the repo's JSON.
	frappe.flags.in_import = True
	try:
		if not slot_renamed:
			rename_doc("DocType", "Evaluator Schedule", "Evaluator Slot", force=True)
		rename_doc("DocType", "Course Evaluator", "Evaluator Schedule", force=True)
	finally:
		frappe.flags.ignore_route_conflict_validation = ignore_route_conflict
		frappe.flags.in_import = in_import


def is_slot_renamed() -> bool:
	return bool(
		frappe.db.exists(
			"DocField",
			{"parent": "Course Evaluator", "fieldtype": "Table", "options": "Evaluator Slot"},
		)
	)


def check_conflicts(slot_renamed: bool) -> None:
	if not slot_renamed and frappe.db.exists("DocType", "Evaluator Slot"):
		frappe.throw(
			_("A DocType named Evaluator Slot already exists. Rename or delete it, then migrate again.")
		)
	if not slot_renamed and not frappe.db.get_value("DocType", "Evaluator Schedule", "istable"):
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
