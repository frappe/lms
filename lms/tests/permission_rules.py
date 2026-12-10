"""Who may do what to each doctype, and every API path that has to agree."""

import importlib.util
from collections.abc import Callable
from contextlib import contextmanager
from typing import Any, NamedTuple

import frappe
import frappe.client
from frappe.api import v2
from frappe.utils import cstr, flt

HAS_FRAPPE_MCP = importlib.util.find_spec("frappe.mcp") is not None
DENIALS = (frappe.PermissionError, frappe.ValidationError)
INSTRUCTOR_ONLY = "Only for the course's authors"
SELF, UNIQUE = "$self", "$unique"
ALLOW, DENY = True, False


class Row(NamedTuple):
	doctype: str
	actor: str
	action: str
	expected: bool


class Scenario(NamedTuple):
	payload: dict
	tampered: tuple[str, ...] = ()


def grid(doctype: str, action: str, **expected: bool) -> list[Row]:
	"""One row per actor keyword: `outsider=DENY` is the secure answer for that actor."""
	return [Row(doctype, actor, action, allowed) for actor, allowed in expected.items()]


def staff_only(doctype: str, action: str, **overrides: bool) -> list[Row]:
	expected = {
		"guest": DENY,
		"enrolled": DENY,
		"outsider": DENY,
		"instructor": ALLOW,
		"other_creator": DENY,
		"evaluator": DENY,
		"moderator": ALLOW,
	}
	return grid(doctype, action, **(expected | overrides))


OWN_RECORDS = (
	"LMS Quiz Submission",
	"LMS Assignment Submission",
	"LMS Programming Exercise Submission",
	"LMS Enrollment",
	"LMS Certificate Request",
	"LMS Batch Enrollment",
	"LMS Course Progress",
)
AUTHORED = {
	"guest": DENY,
	"enrolled": DENY,
	"outsider": DENY,
	"instructor": ALLOW,
	"other_creator": DENY,
	"evaluator": DENY,
	"moderator": ALLOW,
}
# Whether a learner may reach this is a product question, not a security one.
STAFF_ONLY = {actor: allowed for actor, allowed in AUTHORED.items() if actor != "enrolled"}
# Learners and guests hold no DocPerm on course content, since REST would hand them `owner`;
# they read it only through LMS's endpoints (test_learners_reach_course_content_through_lms_endpoints).
STAFF = dict.fromkeys(AUTHORED, ALLOW) | {"guest": DENY, "enrolled": DENY, "outsider": DENY}

ROWS: list[Row] = [
	*(row for doctype in OWN_RECORDS for action in ("read", "list") for row in staff_only(doctype, action)),
	# Not shared with its learner either: REST would hand them `modified_by`.
	*(row for action in ("read", "list") for row in staff_only("LMS Certificate", action, enrolled=DENY)),
	# Course content. Variants after "+" name the target (see _targets): an unpublished
	# course, a preview lesson, a lesson the sequential gate still locks for the learner.
	*(
		row
		for action in ("read", "list")
		for row in (
			*grid("LMS Course", action, **AUTHORED),
			*grid("LMS Course", f"{action}+published", **STAFF),
			*grid("Course Chapter", action, **STAFF),
			*grid("Course Chapter", f"{action}+draft", **AUTHORED),
			*grid("Course Lesson", action, **AUTHORED),
			*grid("Course Lesson", f"{action}+preview", **STAFF),
			*grid("Course Lesson", f"{action}+draft_preview", **AUTHORED),
			*grid("Course Lesson", f"{action}+gate_open", **AUTHORED),
			*grid("Course Lesson", f"{action}+locked", **AUTHORED),
		)
	),
	*grid("LMS Batch", "read", guest=DENY, enrolled=DENY, instructor=ALLOW, moderator=ALLOW),
	# create
	*grid("LMS Quiz Submission", "create+score", guest=DENY, enrolled=DENY, outsider=DENY),
	*grid("LMS Assignment Submission", "create", guest=DENY, enrolled=DENY, outsider=DENY),
	*grid("LMS Assignment Submission", "create+status", enrolled=DENY),
	*grid(
		"LMS Assignment Submission",
		"create+for_enrolled",
		outsider=DENY,
		other_creator=DENY,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid("LMS Programming Exercise Submission", "create+status", enrolled=DENY, outsider=DENY),
	*grid(
		"LMS Programming Exercise Submission",
		"create+for_enrolled",
		outsider=DENY,
		other_creator=DENY,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid(
		"LMS Certificate",
		"create+for_enrolled",
		guest=DENY,
		enrolled=DENY,
		outsider=DENY,
		instructor=ALLOW,
		other_creator=DENY,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid(
		"LMS Enrollment",
		"create+paid_course",
		guest=DENY,
		enrolled=DENY,
		outsider=DENY,
		instructor=ALLOW,
		other_creator=DENY,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid("LMS Enrollment", "create", guest=DENY, outsider=DENY),
	*grid("LMS Enrollment", "create+purchased_certificate", outsider=DENY),
	*grid("LMS Enrollment", "create+payment", outsider=DENY),
	*grid(
		"LMS Enrollment",
		"create+for_outsider",
		enrolled=DENY,
		other_creator=DENY,
		evaluator=DENY,
		instructor=ALLOW,
		moderator=ALLOW,
	),
	*grid("LMS Certificate Request", "create", guest=DENY, enrolled=DENY, outsider=DENY),
	*grid("LMS Certificate Request", "create+status", enrolled=DENY),
	*grid("LMS Certificate Request", "create+evaluator", enrolled=DENY),
	*grid(
		"LMS Certificate Request",
		"create+for_enrolled",
		outsider=DENY,
		other_creator=DENY,
		evaluator=DENY,
		instructor=ALLOW,
		moderator=ALLOW,
	),
	*grid(
		"LMS Batch Enrollment",
		"create+paid_batch",
		guest=DENY,
		outsider=DENY,
		other_creator=DENY,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid(
		"LMS Batch Enrollment",
		"create+for_outsider",
		enrolled=DENY,
		other_creator=DENY,
		evaluator=DENY,
		instructor=ALLOW,
		moderator=ALLOW,
	),
	*grid("LMS Batch Enrollment", "create+staff", outsider=DENY),
	*grid("LMS Course Progress", "create", guest=DENY, outsider=DENY),
	*grid(
		"LMS Course Progress",
		"create+for_enrolled",
		outsider=DENY,
		other_creator=DENY,
		evaluator=DENY,
		instructor=ALLOW,
		moderator=ALLOW,
	),
	*grid(
		"LMS Course",
		"create",
		guest=DENY,
		enrolled=DENY,
		outsider=DENY,
		other_creator=ALLOW,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid("Course Lesson", "create", **AUTHORED),
	*grid(
		"LMS Batch", "create", guest=DENY, enrolled=DENY, outsider=DENY, other_creator=DENY, moderator=ALLOW
	),
	# write
	*grid("LMS Quiz Submission", "write+score", enrolled=DENY, outsider=DENY, other_creator=DENY),
	*grid("LMS Assignment Submission", "write", **AUTHORED),
	*grid(
		"LMS Assignment Submission",
		"write+status",
		# Only an LMS Evaluator grades; the course's LMS Instructor manages submissions only.
		**(AUTHORED | {"guest": DENY, "enrolled": DENY, "instructor": DENY}),
	),
	*grid("LMS Programming Exercise Submission", "write+status", **AUTHORED),
	*grid("LMS Certificate", "write", **AUTHORED),
	*grid("LMS Enrollment", "write", **AUTHORED),
	*grid("LMS Enrollment", "write+purchased_certificate", enrolled=DENY, other_creator=DENY),
	*grid("LMS Enrollment", "write+progress", enrolled=DENY, other_creator=DENY),
	*grid("LMS Enrollment", "write+payment", enrolled=DENY, other_creator=DENY),
	*grid("LMS Certificate Request", "write", **AUTHORED),
	*grid("LMS Batch Enrollment", "write", **AUTHORED),
	*grid("LMS Course Progress", "write", **AUTHORED),
	*grid("LMS Course", "write", **AUTHORED),
	*grid("Course Lesson", "write", **AUTHORED),
	*grid("LMS Batch", "write", **AUTHORED),
	# delete
	*grid("LMS Quiz Submission", "delete", enrolled=DENY, outsider=DENY, other_creator=DENY, evaluator=DENY),
	*grid("LMS Assignment Submission", "delete", enrolled=DENY, other_creator=DENY, moderator=ALLOW),
	*grid(
		"LMS Programming Exercise Submission",
		"delete",
		enrolled=DENY,
		other_creator=DENY,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid("LMS Certificate", "delete", **AUTHORED),
	*grid("LMS Enrollment", "delete", **AUTHORED),
	*grid("LMS Certificate Request", "delete", **AUTHORED),
	*grid("LMS Batch Enrollment", "delete", **AUTHORED),
	*grid("LMS Course Progress", "delete", **AUTHORED),
	# Its owner deletes a course, not its Editors.
	*grid("LMS Course", "delete", **(AUTHORED | {"instructor": DENY})),
	*grid("Course Lesson", "delete", enrolled=DENY, other_creator=DENY, evaluator=DENY, moderator=ALLOW),
	*grid("LMS Batch", "delete", **(STAFF_ONLY | {"instructor": DENY})),
]

# (doctype, actor, action) -> why today's code gives the insecure answer.
KNOWN_HOLES: dict[tuple[str, str, str], str] = {}


@contextmanager
def request_arguments(arguments: dict | None = None):
	"""The form_dict/response a REST handler reads, as frappe.mcp.tools.form_dict sets them."""
	original = frappe.local.form_dict, frappe.local.response
	frappe.local.form_dict = frappe._dict(arguments or {})
	frappe.local.response = frappe._dict({"docs": []})
	try:
		yield
	finally:
		frappe.local.form_dict, frappe.local.response = original


def mcp_tool(tool: str, **arguments) -> Any:
	from frappe.mcp import tools

	return tools.call({"name": tool, "arguments": arguments})["structuredContent"]


def v2_read(doctype, name):
	with request_arguments({"fields": None}):
		return v2.read_doc(doctype, name)


def v2_list(doctype, name):
	with request_arguments({"filters": {"name": name}, "fields": ["name"]}):
		return [row["name"] for row in v2.document_list(doctype)]


def v2_create(doctype, payload):
	with request_arguments(payload):
		return v2.create_doc(doctype)


def v2_update(doctype, name, payload):
	with request_arguments(payload):
		return v2.update_doc(doctype, name)


def v2_delete(doctype, name):
	with request_arguments():
		return v2.delete_doc(doctype, name)


PATHS: dict[str, dict[str, Callable]] = {
	"read": {
		"v2.read_doc (MCP get_document)": v2_read,
		"frappe.client.get": frappe.client.get,
	},
	"list": {
		"v2.document_list (MCP list_documents)": v2_list,
		"frappe.client.get_list": lambda doctype, name: frappe.client.get_list(
			doctype, fields=["name"], filters={"name": name}, limit_page_length=0
		),
	},
	"create": {
		"v2.create_doc (MCP create_document)": v2_create,
		"frappe.client.insert": lambda doctype, payload: frappe.client.insert(
			{"doctype": doctype, **payload}
		),
	},
	"write": {
		"v2.update_doc (MCP update_document)": v2_update,
		"frappe.client.set_value": frappe.client.set_value,
	},
	# MCP delete_document -> v2.delete_doc -> frappe.client.delete_doc: one path.
	"delete": {"v2.delete_doc (MCP delete_document)": v2_delete},
}
if HAS_FRAPPE_MCP:
	PATHS["read"]["frappe.mcp get_document"] = lambda doctype, name: mcp_tool(
		"get_document", doctype=doctype, name=name
	)
	PATHS["list"]["frappe.mcp list_documents"] = lambda doctype, name: mcp_tool(
		"list_documents", doctype=doctype, filters={"name": name}, fields=["name"]
	)["documents"]
	PATHS["create"]["frappe.mcp create_document"] = lambda doctype, payload: mcp_tool(
		"create_document", doctype=doctype, data=payload
	)
	PATHS["write"]["frappe.mcp update_document"] = lambda doctype, name, payload: mcp_tool(
		"update_document", doctype=doctype, name=name, data=payload
	)
	PATHS["delete"]["frappe.mcp delete_document"] = lambda doctype, name: mcp_tool(
		"delete_document", doctype=doctype, name=name
	)


def same_value(stored, wanted) -> bool:
	if isinstance(wanted, bool | int | float):
		return flt(stored) == flt(wanted)
	return cstr(stored) == cstr(wanted)
