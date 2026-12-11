import frappe
from frappe import _

from lms.lms.roles import Role

# New name: the old names it replaces, newest first.
RENAMES = {
	Role.EVALUATOR: ("Batch Evaluator", "Class Evaluator"),
	Role.INSTRUCTOR: ("Course Creator",),
}


def execute() -> None:
	"""Rename the staff roles, so Has Role rows, DocPerms and Custom DocPerms follow.
	Checks every conflict first, so a refused migration renames nothing."""
	renames = {new: old for new, olds in RENAMES.items() if (old := find_role(olds))}
	conflicts = [(old, new) for new, old in renames.items() if frappe.db.exists("Role", new)]
	if conflicts:
		frappe.throw(
			_(
				"These roles exist under both names: {0}. Merge or delete one of each pair, then migrate again."
			).format(", ".join(f"{old} / {new}" for old, new in conflicts))
		)
	for new, old in renames.items():
		frappe.rename_doc("Role", old, new, force=True)
		frappe.db.set_value("Role", new, "role_name", new)


def find_role(names: tuple[str, ...]) -> str | None:
	return next((name for name in names if frappe.db.exists("Role", name)), None)
