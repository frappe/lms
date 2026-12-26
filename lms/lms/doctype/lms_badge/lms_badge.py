# Copyright (c) 2024, Frappe and contributors
# For license information, please see license.txt

import json

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.locking import locked_count


class LMSBadge(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		condition: DF.Code
		description: DF.SmallText
		enabled: DF.Check
		event: DF.Literal["New", "Value Change", "Manual Assignment"]
		field_to_check: DF.Literal[None]
		grant_only_once: DF.Check
		image: DF.AttachImage
		reference_doctype: DF.Link
		title: DF.Data
		user_field: DF.Literal[None]
	# end: auto-generated types

	def validate(self) -> None:
		# A badge reads its reference rows for whoever triggers it, so its author must read them too.
		if not frappe.has_permission(self.reference_doctype, "read"):
			frappe.throw(
				_("You cannot read {0}, so a badge cannot be awarded for it.").format(
					_(self.reference_doctype)
				),
				frappe.PermissionError,
			)
		field = frappe.get_meta(self.reference_doctype).get_field(self.user_field)
		is_user_link = field and field.fieldtype == "Link" and field.options == "User"
		if self.user_field not in ("owner", "modified_by") and not is_user_link:
			frappe.throw(
				_("{0} is not a User field on {1}.").format(self.user_field, _(self.reference_doctype))
			)

	def on_update(self) -> None:
		if self.event == "Manual Assignment" and self.condition:
			try:
				json.loads(self.condition)
			except ValueError:
				frappe.throw(_("Condition must be in valid JSON format."))
		elif self.condition:
			# Syntax check only: the code object is discarded, and the condition runs
			# through frappe.safe_eval. ast.parse would be looser than the compiler.
			try:
				compile(
					self.condition, "<string>", "eval"
				)  # nosemgrep: frappe-semgrep-rules.rules.security.frappe-codeinjection-eval - never run, safe_eval runs it
			except Exception:
				frappe.throw(_("Condition must be valid python code."))

		self.clear_badge_map()

	def on_trash(self) -> None:
		self.clear_badge_map()

	def clear_badge_map(self) -> None:
		doctypes = {self.reference_doctype}
		if before := self.get_doc_before_save():
			doctypes.add(before.reference_doctype)
		for doctype in doctypes:
			frappe.cache_manager.clear_doctype_map("LMS Badge", doctype)

	def apply(self, doc: Document) -> None:
		member = doc.get(self.user_field)
		if member and self.rule_condition_satisfied(doc):
			award(self, member)

	def rule_condition_satisfied(self, doc: Document) -> bool:
		if self.event == "Manual Assignment" or not self.condition:
			return False

		doc_before_save = doc.get_doc_before_save()
		if self.event == "New" and doc_before_save is not None:
			return False

		if not eval_condition(doc, self.condition):
			return False

		if self.event == "Value Change" and doc_before_save is not None:
			return not eval_condition(doc_before_save, self.condition)

		return True


def award(doc: LMSBadge, member: str) -> str | None:
	once = doc.grant_only_once or doc.event == "Value Change"
	if once:
		frappe.db.get_value("LMS Badge", doc.name, "name", for_update=True)
		if frappe.db.exists(
			"LMS Badge Assignment",
			{"badge": doc.name, "member": member},
		):
			return

	frappe.db.savepoint("badge_award")
	assignment = frappe.new_doc("LMS Badge Assignment")
	assignment.update(
		{
			"badge": doc.name,
			"member": member,
			"issued_on": frappe.utils.now(),
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - awarded by a badge rule on a saved document, or by assign_badge to a badge editor's own rule; learners hold no DocPerm here
	assignment.save(ignore_permissions=True)
	# The check above reads a snapshot that misses an award committed while this one waited on the lock.
	if once and locked_count("LMS Badge Assignment", {"badge": doc.name, "member": member}) > 1:
		frappe.db.rollback(save_point="badge_award")
		return None
	return assignment.name


def eval_condition(doc: Document, condition: str) -> bool:
	return condition and frappe.safe_eval(condition, None, {"doc": doc.as_dict()})


@frappe.whitelist(methods=["POST"])
def assign_badge(badge_name: str) -> str | None:
	"""Award a Manual Assignment badge to every match of its condition. Needs write on the badge."""
	badge = frappe.get_doc("LMS Badge", badge_name)
	badge.check_permission("write")
	if badge.event != "Manual Assignment":
		return None

	docs = frappe.get_list(
		badge.reference_doctype, filters=json.loads(badge.condition), fields=["name", badge.user_field]
	)
	members = [member for doc in docs if (member := doc.get(badge.user_field))]
	# Only real users, so a stray column value never reaches an error message.
	users = set(frappe.get_all("User", {"name": ["in", members]}, pluck="name")) if members else set()
	assignments = [award(badge, member) for member in members if member in users]
	return "success" if any(assignments) else "failed"


def process_badges(doc: Document, state: str) -> None:
	if (
		frappe.flags.in_patch
		or frappe.flags.in_install
		or frappe.flags.in_migrate
		or frappe.flags.in_import
		or frappe.flags.in_setup_wizard
	):
		return

	for d in frappe.cache_manager.get_doctype_map(
		"LMS Badge", doc.doctype, dict(reference_doctype=doc.doctype, enabled=1)
	):
		apply_badge(d.get("name"), doc)


def apply_badge(badge_name: str, doc: Document) -> None:
	"""Award one badge for `doc` without letting a badge error fail the save of `doc`."""
	savepoint = f"lms_badge_{frappe.generate_hash(length=10)}"
	messages = len(frappe.local.message_log)
	frappe.db.savepoint(savepoint)
	try:
		badge = frappe.get_doc("LMS Badge", badge_name)
		if badge.enabled:
			badge.apply(doc)
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		del frappe.local.message_log[messages:]
		frappe.log_error(
			title=f"Could not award badge {badge_name} for {doc.doctype} {doc.name}",
			reference_doctype=doc.doctype,
			reference_name=doc.name,
		)
	else:
		frappe.db.release_savepoint(savepoint)
