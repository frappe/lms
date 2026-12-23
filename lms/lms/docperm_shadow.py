# Copyright (c) 2026, FOSS United and Contributors
# For license information, please see license.txt

"""Report the LMS permissions a site's Custom DocPerm rows have made inert or changed.

`frappe.model.meta.Meta.set_custom_permissions` replaces a doctype's permissions with its
Custom DocPerm rows whenever any exist, so a single row written by Role Permissions Manager
discards every permission row LMS ships for that doctype -- including the permlevel > 0 rows
that keep a field out of reach. The shipped rows stay in `tabDocPerm` and simply stop
applying, so nothing raises and nothing is logged. This has to be looked for.
"""

import click
import frappe
from frappe.modules.utils import get_module_list
from frappe.permissions import rights

from lms.lms.roles import Role

ALERT_TITLE = "Custom DocPerm rows are overriding the permissions LMS ships"

# Rights compared at permlevel 0. Custom DocPerm defaults `export` to 1, so the rest would warn on every row.
COMPARED_RIGHTS = ("read", "write", "create", "delete", "submit", "cancel", "amend")
COMPARED_ROLES = (Role.MODERATOR, Role.INSTRUCTOR, Role.EVALUATOR)

# Doctypes LMS shadows on purpose, on every site: install.py (User, Event),
# lms/patches/v1_0/custom_perm_for_discussions.py and install.py::give_discussion_permission
# (Discussion Topic, Discussion Reply). The list is the one
# lms/patches/v2_0/restore_system_manager_perms.py already carries the standard rows across
# for. They are frappe's doctypes, so the module scope below excludes them too; this is here
# so widening that scope cannot quietly turn LMS's own shadow into an alert.
LMS_MANAGED_CUSTOM_DOCPERM_DOCTYPES = ("User", "Event", "Discussion Topic", "Discussion Reply")


def get_shadowed_permlevel_rows() -> dict[str, list[tuple[str, int]]]:
	"""Return shipped (role, permlevel) grants missing from or narrowed by a custom set."""
	candidates = _get_lms_doctypes()
	if not candidates:
		return {}

	custom_rows = frappe.get_all(
		"Custom DocPerm",
		filters={"parent": ("in", candidates)},
		fields=["parent", "role", "permlevel", *rights],
		limit_page_length=0,
	)
	if not custom_rows:
		return {}
	custom_permissions = {}
	for row in custom_rows:
		custom_permissions.setdefault((row.parent, row.role, row.permlevel), []).append(row)

	inert_rows = frappe.get_all(
		"DocPerm",
		filters={
			"parent": ("in", {row.parent for row in custom_rows}),
			"parenttype": "DocType",
			"permlevel": (">", 0),
		},
		fields=["parent", "role", "permlevel", *rights],
		order_by="parent asc, permlevel asc, role asc",
		limit_page_length=0,
	)

	shadowed: dict[str, list[tuple[str, int]]] = {}
	for row in inert_rows:
		custom = custom_permissions.get((row.parent, row.role, row.permlevel), [])
		if _custom_rows_cover(row, custom):
			continue
		pair = (row.role, row.permlevel)
		if pair not in shadowed.setdefault(row.parent, []):
			shadowed[row.parent].append(pair)
	return shadowed


def get_permlevel_zero_drift() -> dict[str, list[str]]:
	"""Per LMS doctype with Custom DocPerm rows: rights Moderator, Instructor and Evaluator lose
	or gain at permlevel 0 against the shipped rows."""
	doctypes = set(frappe.get_all("Custom DocPerm", {"parent": ("in", _get_lms_doctypes())}, pluck="parent"))
	if not doctypes:
		return {}
	custom = _get_rights("Custom DocPerm", doctypes)
	shipped = _get_rights("DocPerm", doctypes, parenttype="DocType")

	drift: dict[str, list[str]] = {}
	for doctype, role in sorted(shipped.keys() | custom.keys()):
		before, after = shipped.get((doctype, role), set()), custom.get((doctype, role), set())
		changes = [
			f"{verb} {', '.join(right for right in COMPARED_RIGHTS if right in rights_changed)}"
			for verb, rights_changed in (("loses", before - after), ("gains", after - before))
			if rights_changed
		]
		if changes:
			drift.setdefault(doctype, []).append(f"{role} {' and '.join(changes)}")
	return drift


def get_doctypes_with_learner_rows() -> list[str]:
	"""LMS doctypes where a Custom DocPerm row gives LMS Student a permission."""
	rows = frappe.get_all(
		"Custom DocPerm",
		{"parent": ("in", _get_lms_doctypes()), "role": Role.STUDENT},
		pluck="parent",
	)
	return sorted(set(rows))


def warn_about_shadowed_permlevels() -> None:
	"""after_migrate: name the LMS permissions this site's Custom DocPerm rows override."""
	shadowed = get_shadowed_permlevel_rows()
	drift = get_permlevel_zero_drift()
	learner_doctypes = get_doctypes_with_learner_rows()
	if not (shadowed or drift or learner_doctypes):
		return

	frappe.log_error(title=ALERT_TITLE, message=_describe_shadow(shadowed, drift, learner_doctypes))
	names = sorted({*shadowed, *drift, *learner_doctypes})
	click.secho(f"{ALERT_TITLE}: {', '.join(names)}. See Error Log for the rows and the fix.", fg="yellow")


def _get_rights(table: str, doctypes: set[str], **filters: str) -> dict[tuple[str, str], set[str]]:
	rows = frappe.get_all(
		table,
		{"parent": ("in", doctypes), "permlevel": 0, "role": ("in", COMPARED_ROLES), **filters},
		["parent", "role", *COMPARED_RIGHTS],
		limit_page_length=0,
	)
	granted: dict[tuple[str, str], set[str]] = {}
	for row in rows:
		granted.setdefault((row.parent, row.role), set()).update(r for r in COMPARED_RIGHTS if row.get(r))
	return granted


def _custom_rows_cover(shipped: dict, custom_rows: list) -> bool:
	"""Whether the Custom DocPerm rows replacing a shipped row still carry every grant it
	made. Frappe ignores `if_owner` above permlevel 0, so it does not narrow these rows."""
	return all(any(perm.get(ptype) for perm in custom_rows) for ptype in rights if shipped.get(ptype))


def _get_lms_doctypes() -> set[str]:
	# `istable` doctypes are skipped by set_custom_permissions, so a child table cannot be
	# shadowed. Modules come from lms/modules.txt rather than a LIKE pattern: the app ships
	# both "LMS" and "Job", and a "%LMS%" filter drops every Job doctype without saying so.
	doctypes = frappe.get_all(
		"DocType",
		filters={"module": ("in", get_module_list("lms")), "custom": 0, "istable": 0},
		pluck="name",
	)
	return set(doctypes) - set(LMS_MANAGED_CUSTOM_DOCPERM_DOCTYPES)


def _describe_shadow(
	shadowed: dict[str, list[tuple[str, int]]], drift: dict[str, list[str]], learner_doctypes: list[str]
) -> str:
	lines = []
	if drift:
		lines += [
			"A doctype's Custom DocPerm rows replace every permission LMS ships for it. At permlevel 0",
			"these LMS roles now differ from the shipped permissions:",
			*(f"  {doctype} - {'; '.join(changes)}" for doctype, changes in drift.items()),
			"Delete that doctype's Custom DocPerm rows to get the shipped permissions back, or",
			"re-apply your customisation on top of the shipped rows in Role Permissions Manager.",
			"",
		]
	if learner_doctypes:
		lines += [
			"LMS Student holds no permission on LMS doctypes: learners use LMS methods. Delete the",
			f"LMS Student Custom DocPerm rows on: {', '.join(learner_doctypes)}.",
			"",
		]
	if shadowed:
		lines += [
			"These LMS doctypes carry Custom DocPerm rows that omit or narrow some shipped permlevel grants.",
			"Missing field-level read or write grants can hide fields or reset submitted values.",
		]
		for doctype, rows in shadowed.items():
			inert = ", ".join(f"{role} (permlevel {permlevel})" for role, permlevel in rows)
			custom_rows = frappe.db.count("Custom DocPerm", {"parent": doctype})
			plural = "" if custom_rows == 1 else "s"
			lines.append(f"  {doctype} - inert under {custom_rows} Custom DocPerm row{plural}: {inert}")
		lines += [
			"Add the listed role and permlevel rows back in Role Permissions Manager, or delete that",
			"doctype's Custom DocPerm rows to fall back to what LMS ships.",
		]
	lines.append("This runs on every migrate and stops reporting once the rows match again.")
	return "\n".join(lines)
