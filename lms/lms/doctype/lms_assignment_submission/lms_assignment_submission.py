# Copyright (c) 2021, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.model.document import Document
from frappe.utils import validate_url

from lms.lms.access.assessment import can_access_assessment
from lms.lms.access.submission import (
	_assessment_submission_query_conditions,
	assessment_submission_has_permission,
)
from lms.lms.html_sanitizer import sanitize_rich_text
from lms.lms.people import ADMIN_SITE_ROLES, can_grade
from lms.lms.schedule_utils import assert_within_schedule
from lms.lms.utils import PRIVILEGED_ROLES, get_attachable_files, get_lms_route, validate_attachable_file

# The files an Audio assignment's player can play, as frontend/src/utils/audio.ts lists them.
AUDIO_EXTENSIONS = (".mp3", ".wav", ".ogg", ".m4a", ".aac", ".oga", ".opus", ".weba")


class LMSAssignmentSubmission(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		answer: DF.TextEditor | None
		assignment: DF.Link
		assignment_attachment: DF.Attach | None
		assignment_title: DF.Data | None
		comments: DF.TextEditor | None
		course: DF.Link | None
		evaluator: DF.Link | None
		lesson: DF.Link | None
		member: DF.Link
		member_name: DF.Data | None
		question: DF.TextEditor | None
		status: DF.Literal["Pass", "Fail", "Not Graded", "Not Applicable"]
		type: DF.Literal["Document", "PDF", "URL", "Image", "Text", "Audio"]
	# end: auto-generated types

	def validate(self):
		self.enforce_member_ownership()
		self.enforce_assignment_access()
		self.enforce_grading_permission()
		self.sanitize_rich_text_fields()
		self.validate_schedule_window()
		self.validate_duplicates()
		self.validate_url()
		self.validate_audio_attachment()
		validate_attachable_file(self, "assignment_attachment")
		self.validate_status()

	def validate_audio_attachment(self):
		"""The upload picker filters by type in the browser; a submission saved through the API skips it."""
		if not self.assignment_attachment:
			return
		if frappe.db.get_value("LMS Assignment", self.assignment, "type") != "Audio":
			return
		path = self.assignment_attachment.split("?", 1)[0].lower()
		if not path.endswith(AUDIO_EXTENSIONS):
			frappe.throw(
				_("Upload an audio file: {0}.").format(
					", ".join(ext.lstrip(".") for ext in AUDIO_EXTENSIONS)
				),
				title=_("Not an Audio File"),
			)

	def sanitize_rich_text_fields(self):
		"""Drop form controls the framework's allowlist keeps: `comments` is mailed as
		`email_content`, and both fields render outside the SPA where v-safe-html does not."""
		for field in ("comments", "answer"):
			self.set(field, sanitize_rich_text(self.get(field)))

	def validate_schedule_window(self):
		"""Students cannot create or edit submission content outside the window.

		Privileged roles may still grade (and manage submissions) outside the
		schedule.
		"""
		if PRIVILEGED_ROLES & set(frappe.get_roles()):
			return

		if not self.assignment:
			return

		schedule = frappe.db.get_value(
			"LMS Assignment",
			self.assignment,
			["title", "enable_scheduling", "schedule_start", "schedule_end"],
			as_dict=True,
		)
		if not schedule:
			return

		assert_within_schedule(
			schedule.enable_scheduling,
			schedule.schedule_start,
			schedule.schedule_end,
			label=schedule.title or _("This assignment"),
		)

	def enforce_grading_permission(self):
		"""Only evaluators may set the grading fields.

		Prevents a student from grading their own submission (e.g. flipping status from
		"Not Graded" to "Pass" via frappe.client.set_value). On create the grading fields
		are reset to their defaults; on update they are reverted to the stored values.
		"""
		roles = set(frappe.get_roles())
		if can_grade() or ADMIN_SITE_ROLES & roles:
			return

		# Revert grading fields to their stored values on update, or to safe defaults on
		# create / when no baseline is available (fail closed, never fail open).
		previous = None if self.is_new() else self.get_doc_before_save()
		defaults = {"status": "Not Graded", "comments": None, "evaluator": None}
		baseline = {
			field: previous.get(field) if previous else default for field, default in defaults.items()
		}
		changed = any((self.get(field) or None) != (value or None) for field, value in baseline.items())
		if changed and PRIVILEGED_ROLES & roles:
			frappe.throw(_("Only evaluators can grade submissions."), frappe.PermissionError)
		self.update(baseline)

	def enforce_assignment_access(self):
		"""A learner answers only an assignment a course or batch of theirs places.
		The fetch_from fields would otherwise copy any assignment's question back."""
		if PRIVILEGED_ROLES & set(frappe.get_roles()):
			return
		if not can_access_assessment("LMS Assignment", self.assignment):
			frappe.throw(_("You do not have access to this assignment."), frappe.PermissionError)

	def enforce_member_ownership(self):
		if PRIVILEGED_ROLES & set(frappe.get_roles()):
			return
		if self.member and self.member != frappe.session.user:
			frappe.throw(
				_("You can only submit assignments for your own account."),
				frappe.PermissionError,
			)
		self.member = frappe.session.user

	def on_update(self):
		self.validate_private_attachments()
		self.complete_lessons_on_pass()

	def complete_lessons_on_pass(self):
		if self.status != "Pass" or not self.has_value_changed("status"):
			return
		from lms.lms.doctype.course_lesson.course_lesson import complete_lessons_after_grading

		complete_lessons_after_grading(self.member, "LMS Assignment", self.assignment)

	def validate_duplicates(self):
		if frappe.db.exists(
			"LMS Assignment Submission",
			{"assignment": self.assignment, "member": self.member, "name": ["!=", self.name]},
		):
			title = (
				frappe.db.get_value("Course Lesson", self.lesson, "title")
				if self.lesson
				else frappe.db.get_value("LMS Assignment", self.assignment, "title")
			)
			frappe.throw(_("A submission for {0} by {1} already exists.").format(title, self.member_name))

	def validate_url(self):
		if self.type == "URL" and not validate_url(self.answer, True, ["http", "https"]):
			frappe.throw(_("Please enter a valid URL."))

	def validate_status(self):
		if self.is_new():
			return
		doc_before_save = self.get_doc_before_save()
		if not doc_before_save:
			return
		if doc_before_save.status != self.status or doc_before_save.comments != self.comments:
			self.trigger_update_notification()

	def validate_private_attachments(self):
		if self.type == "Text":
			from bs4 import BeautifulSoup

			soup = BeautifulSoup(self.answer, "html.parser")
			images = soup.find_all("img")
			self.attach_images_to_document(images)

	def attach_images_to_document(self, images):
		sources = []
		for img in images:
			src = img.get("src", "")
			if src.startswith("/private/files/"):
				sources.append(src)

		files = get_attachable_files(sources, self, frappe.session.user)
		for src in sources:
			file = files.get(src)
			if file:
				frappe.db.set_value(
					"File",
					file.name,
					{
						"attached_to_doctype": self.doctype,
						"attached_to_name": self.name,
						"attached_to_field": "answer",
					},
				)

	def trigger_update_notification(self):
		notification = frappe._dict(
			{
				"subject": _("The instructor has left a comment on your assignment {0}").format(
					frappe.bold(self.assignment_title)
				),
				"email_content": self.comments,
				"document_type": self.doctype,
				"document_name": self.name,
				"from_user": self.evaluator,
				"type": "Alert",
				"link": get_lms_route(f"assignment-submission/{self.assignment}/{self.name}"),
			}
		)
		make_notification_logs(notification, [self.member])


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_submission_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return _assessment_submission_query_conditions("LMS Assignment Submission", user)
