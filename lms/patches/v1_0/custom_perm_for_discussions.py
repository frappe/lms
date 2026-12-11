import frappe

from lms.lms.roles import LMS_ROLES


def execute() -> None:
	# Current names: rename_staff_roles runs before this patch.
	for role in LMS_ROLES:
		if not frappe.db.exists("Role", role):
			continue
		add_perm_for_discussion_topic(role)
		add_perm_for_discussion_reply(role)


def add_perm_for_discussion_topic(role: str) -> None:
	topic_roles = frappe.permissions.get_doctype_roles("Discussion Topic")
	if role in topic_roles:
		return

	topic_perm = frappe.new_doc("Custom DocPerm")
	topic_perm.parent = "Discussion Topic"
	topic_perm.role = role
	topic_perm.if_owner = 1
	topic_perm.read = 1
	topic_perm.write = 1
	topic_perm.create = 1
	topic_perm.delete = 1
	topic_perm.insert()
	frappe.db.commit()


def add_perm_for_discussion_reply(role: str) -> None:
	reply_roles = frappe.permissions.get_doctype_roles("Discussion Reply")
	if role in reply_roles:
		return

	reply_perm = frappe.new_doc("Custom DocPerm")
	reply_perm.parent = "Discussion Reply"
	reply_perm.role = role
	reply_perm.if_owner = 1
	reply_perm.read = 1
	reply_perm.write = 1
	reply_perm.create = 1
	reply_perm.delete = 1
	reply_perm.insert()
	frappe.db.commit()
