"""Description and keywords meta tags of a course or batch page, set by its authors."""

import frappe
from frappe import _

from lms.lms.access.batch import can_instruct_batch
from lms.lms.access.course import can_author_course
from lms.lms.roles import STAFF_ROLES


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_meta_info(type: str, route: str) -> list[dict]:
	"""The meta tags of a course or batch page, for those who may edit them."""
	if not isinstance(type, str) or not isinstance(route, str):
		frappe.throw(_("Meta type and route must be strings."))
	validate_meta_data_permissions(type, route)
	return frappe.get_all("Website Meta Tag", {"parent": f"{type}/{route}"}, ["name", "key", "value"])


@frappe.whitelist(methods=["POST"])
def update_meta_info(meta_type: str, route: str, meta_tags: list) -> None:
	"""Set a course or batch page's description and keywords, for its authors."""
	frappe.only_for(STAFF_ROLES)
	if not isinstance(meta_type, str) or not isinstance(route, str):
		frappe.throw(_("Meta type and route must be strings."))
	validate_meta_data_permissions(meta_type, route)
	validate_meta_tags(meta_tags)

	parent_name = f"{meta_type}/{route}"
	for tag in meta_tags:
		existing_tag = frappe.db.exists(
			"Website Meta Tag",
			{
				"parent": parent_name,
				"parenttype": "Website Route Meta",
				"parentfield": "meta_tags",
				"key": tag["key"],
			},
		)
		if existing_tag:
			if not tag.get("value"):
				frappe.db.delete("Website Meta Tag", existing_tag)
				continue
			frappe.db.set_value("Website Meta Tag", existing_tag, "value", tag["value"])
		elif tag.get("value"):
			tag_properties = {
				"parent": parent_name,
				"parenttype": "Website Route Meta",
				"parentfield": "meta_tags",
				"key": tag["key"],
				"value": tag["value"],
			}

			parent_exists = frappe.db.exists("Website Route Meta", parent_name)
			if not parent_exists:
				create_meta(parent_name, tag_properties)
			else:
				create_meta_tag(tag_properties)


def validate_meta_tags(meta_tags: list) -> None:
	if not isinstance(meta_tags, list):
		frappe.throw(_("Meta tags should be a list."))
	for tag in meta_tags:
		if tag.get("value"):
			tag["value"] = frappe.utils.strip_html_tags(str(tag["value"]))


def create_meta(parent_name: str, tag_properties: dict) -> None:
	route_meta = frappe.new_doc("Website Route Meta")
	route_meta.update(
		{
			"__newname": parent_name,
		}
	)
	route_meta.append("meta_tags", tag_properties)
	# nosemgrep: lms-unjustified-ignore-permissions - only System Manager has DocPerms; caller can modify the course/batch
	route_meta.insert(ignore_permissions=True)


def create_meta_tag(tag_properties: dict) -> None:
	new_tag = frappe.new_doc("Website Meta Tag")
	new_tag.update(tag_properties)
	# nosemgrep: lms-unjustified-ignore-permissions - only System Manager has DocPerms; caller can modify the course/batch
	new_tag.insert(ignore_permissions=True)


def validate_meta_data_permissions(meta_type: str, route: str) -> None:
	if meta_type == "courses":
		allowed = can_author_course(route)
	elif meta_type == "batches":
		allowed = can_instruct_batch(route)
	else:
		allowed = False

	if not allowed:
		frappe.throw(_("You do not have permission to access these meta tags."), frappe.PermissionError)
