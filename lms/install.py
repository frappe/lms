from typing import Any

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.permissions import add_permission, update_permission_property
from frappe.search.sqlite_search import build_index_in_background

from lms.lms.discussions.access import add_discussion_indexes
from lms.lms.enrollment_constraints import ensure_enrollment_unique_constraints
from lms.lms.roles import Role
from lms.lms.sidebar import seed_sidebar_items

LEGACY_USER_FIELDS = ["profile_complete"]


def after_install() -> None:
	create_default_records()
	create_lms_custom_fields()
	create_batch_source()
	give_discussion_permission()
	give_user_list_permission()
	give_event_permission()
	give_invitation_permission()
	ensure_batch_enrollment_index()
	ensure_enrollment_unique_constraints()
	ensure_course_progress_unique_constraint()
	add_discussion_indexes()
	build_search_index()


def build_search_index() -> None:
	"""Queue the first search index build. Frappe builds it on migrate and every three hours,
	and an install is neither, so a new site would wait up to three hours for search."""
	build_index_in_background()


def ensure_batch_enrollment_index() -> None:
	"""Add the composite (batch, member) index on fresh installs, which skip the patch that adds it; idempotent."""
	if not frappe.db.table_exists("LMS Batch Enrollment"):
		return
	frappe.db.add_index("LMS Batch Enrollment", ["batch", "member"])


def ensure_course_progress_unique_constraint() -> None:
	"""Fresh installs skip delete_duplicate_course_progress, the patch that adds this; idempotent."""
	if not frappe.db.table_exists("LMS Course Progress"):
		return
	frappe.db.add_unique("LMS Course Progress", ["member", "lesson"])


def after_sync() -> None:
	seed_sidebar_items()
	create_lms_roles()
	set_default_certificate_print_format()
	give_lms_roles_to_admin()


def before_uninstall() -> None:
	delete_custom_fields()
	delete_lms_roles()


def create_lms_roles() -> None:
	create_course_creator_role()
	create_moderator_role()
	create_evaluator_role()
	create_lms_student_role()


def create_course_creator_role() -> None:
	create_lms_role(Role.INSTRUCTOR)


def create_moderator_role() -> None:
	create_lms_role(Role.MODERATOR)


def create_evaluator_role() -> None:
	create_lms_role(Role.EVALUATOR)


def create_lms_student_role() -> None:
	create_lms_role(Role.STUDENT)


def create_lms_role(role: Role) -> None:
	"""With desk access: LMS users are System Users, so roles and DocPerms decide what they reach."""
	if frappe.db.exists("Role", role):
		frappe.db.set_value("Role", role, "desk_access", 1)
	else:
		frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert()


def set_default_certificate_print_format() -> None:
	filters = {
		"doc_type": "LMS Certificate",
		"property": "default_print_format",
	}
	if not frappe.db.exists("Property Setter", filters):
		filters.update(
			{
				"doctype_or_field": "DocType",
				"property_type": "Data",
				"value": "Certificate",
			}
		)

		doc = frappe.new_doc("Property Setter")
		doc.update(filters)
		doc.save()


def load_install_data(filename: str) -> dict[str, Any] | list[dict[str, Any]]:
	return frappe.get_file_json(frappe.get_app_path("lms", "install_data", filename))


def create_default_records() -> None:
	for filename in ("lms_category.json", "function.json", "industry.json"):
		for record in load_install_data(filename):
			frappe.get_doc(record).insert(ignore_if_duplicate=True)


def create_lms_custom_fields() -> None:
	create_custom_fields(load_install_data("custom_field.json"), update=False)


# The name it had while it created only User fields.
create_user_custom_fields = create_lms_custom_fields


def delete_custom_fields() -> None:
	for dt, fields in load_install_data("custom_field.json").items():
		fieldnames = [field["fieldname"] for field in fields]
		frappe.db.delete("Custom Field", {"dt": dt, "fieldname": ["in", fieldnames]})
	frappe.db.delete("Custom Field", {"dt": "User", "fieldname": ["in", LEGACY_USER_FIELDS]})


def create_batch_source() -> None:
	sources = [
		"Newsletter",
		"LinkedIn",
		"Twitter",
		"Website",
		"Friend/Colleague/Connection",
		"Google Search",
	]

	for source in sources:
		if not frappe.db.exists("LMS Source", source):
			doc = frappe.new_doc("LMS Source")
			doc.source = source
			doc.save()


def give_lms_roles_to_admin() -> None:
	roles = [Role.INSTRUCTOR, Role.MODERATOR, Role.EVALUATOR]
	for role in roles:
		if not frappe.db.exists("Has Role", {"parent": "Administrator", "role": role}):
			doc = frappe.new_doc("Has Role")
			doc.parent = "Administrator"
			doc.parenttype = "User"
			doc.parentfield = "roles"
			doc.role = role
			doc.save()


def give_user_list_permission() -> None:
	doctype = "User"
	create_role(doctype, "Moderator", 0)
	# Select resolves User links and pickers without opening anyone's profile.
	for role in [Role.INSTRUCTOR, Role.EVALUATOR]:
		create_role(doctype, role, 0, read=0)
	create_role(doctype, "System Manager", 1, write=1)


# email-ids: learners and staff may hold read again once no user ID is an email.
def give_discussion_permission() -> None:
	"""Only Moderators and System Managers hold DocPerms on discussions; everyone else reads
	and posts through lms.lms.discussions.threads. add_permission keeps the standard System Manager row."""
	for doctype in ("Discussion Topic", "Discussion Reply"):
		frappe.db.delete(
			"Custom DocPerm",
			{
				"parent": doctype,
				"role": ("in", (Role.STUDENT, Role.INSTRUCTOR, Role.EVALUATOR, "Class Evaluator")),
			},
		)
		for role in (Role.MODERATOR, Role.SYSTEM_MANAGER):
			create_role(doctype, role, 0, write=1, create=1)
			update_permission_property(doctype, role, 0, "delete", 1)
		frappe.clear_cache(doctype=doctype)


def give_event_permission() -> None:
	doctype = "Event"
	roles = [Role.MODERATOR, Role.EVALUATOR]
	for role in roles:
		permlevel = 0
		create_role(doctype, role, permlevel, 1, 1)
	create_role(doctype, "System Manager", 0, 1, 1)


def give_invitation_permission() -> None:
	"""Moderators invite through the framework's User Invitation (hooks.user_invitation), whose
	settings page lists it. The doctype's own hooks keep them to Learning's invites."""
	# Absent on older Frappe.
	if frappe.db.exists("DocType", "User Invitation"):
		create_role("User Invitation", Role.MODERATOR, 0)


def create_role(
	doctype: str, role: Role | str, permlevel: int, write: int = 0, create: int = 0, read: int = 1
) -> None:
	if frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": permlevel}):
		return

	add_permission(doctype, role, permlevel)
	update_permission_property(doctype, role, permlevel, "select", 1)
	if read == 0:
		update_permission_property(doctype, role, permlevel, "read", 0)

	# Only what the caller asks for: write or create on User would let a role
	# change any account, System Managers' included.
	if write == 1:
		update_permission_property(doctype, role, permlevel, "write", 1)
	if create == 1:
		update_permission_property(doctype, role, permlevel, "create", 1)


def delete_lms_roles() -> None:
	roles = [Role.INSTRUCTOR, Role.MODERATOR, Role.EVALUATOR, Role.STUDENT]
	for role in roles:
		if frappe.db.exists("Role", role):
			frappe.db.delete("Has Role", {"role": role})
			frappe.db.delete("Custom DocPerm", {"role": role})
			frappe.db.delete("Role", role)
