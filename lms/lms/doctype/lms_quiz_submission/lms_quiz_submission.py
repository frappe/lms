# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

from typing import Any

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.model.document import Document
from frappe.query_builder.functions import Count
from frappe.utils import cint

from lms.lms.access.submission import (
	assessment_submission_has_permission,
	can_grade_own,
	get_submission_scope,
	require_grader,
	set_submission_scope,
	submission_query_conditions,
)
from lms.lms.ai.quiz_pick import picked_for
from lms.lms.html_sanitizer import sanitize_rich_text
from lms.lms.learner_methods import allow_learners
from lms.lms.lessons.completion import complete_lessons_after_grading
from lms.lms.users.public import without_user_ids
from lms.lms.utils import get_lms_route


class LMSQuizSubmission(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lms_quiz_result.lms_quiz_result import LMSQuizResult

		batch: DF.Link | None
		course: DF.Link | None
		member: DF.Link | None
		member_image: DF.AttachImage | None
		member_name: DF.Data | None
		passing_percentage: DF.Int
		percentage: DF.Int
		quiz: DF.Link | None
		quiz_title: DF.Data | None
		result: DF.Table[LMSQuizResult]
		score: DF.Int
		score_out_of: DF.Int
		submission_reason: DF.Data | None
		violation_count: DF.Int
	# end: auto-generated types

	@property
	def member_image(self) -> str | None:
		return frappe.db.get_value("User", self.member, "user_image")

	def before_insert(self) -> None:
		set_submission_scope(self)
		self.lock_member_attempts()

	def validate(self) -> None:
		# Graded submissions must stay saveable after the quiz's questions change.
		if self.is_new():
			self.validate_result_questions()
		else:
			self.validate_grading()
		self.sanitize_result_html()
		self.validate_marks()
		self.set_percentage()

	def validate_grading(self) -> None:
		"""Only a reviewer of the submission changes its marks, and only
		on open-ended answers."""
		stored = {row.name: row for row in self.get_doc_before_save().result}
		changed = [
			row
			for row in self.result
			if row.name in stored and cint(row.marks) != cint(stored[row.name].marks)
		]
		if not changed:
			return
		require_grader(self)
		if any(row.question_type != "Open Ended" for row in changed):
			frappe.throw(_("Only open-ended answers are graded by hand."))
		if any(cint(row.marks) < 0 for row in changed):
			frappe.throw(_("Marks cannot be negative."))

	def sanitize_result_html(self) -> None:
		"""A child doctype fires no doc_events, so the parent cleans its rows. Both fields
		render outside the SPA (reports, exports, the jinja portal)."""
		for row in self.result:
			row.answer = sanitize_rich_text(row.answer)
			row.question = sanitize_rich_text(row.question)

	def after_insert(self) -> None:
		self.validate_if_max_attempts_exceeded()

	def on_trash(self) -> None:
		for log in frappe.get_all("LMS Quiz Violation Log", {"quiz_submission": self.name}, pluck="name"):
			# nosemgrep: lms-unjustified-ignore-permissions - the log of the submission whose delete was authorised
			frappe.delete_doc("LMS Quiz Violation Log", log, ignore_permissions=True)

	def on_update(self) -> None:
		self.notify_member()
		self.complete_lessons_on_pass()

	def complete_lessons_on_pass(self) -> None:
		"""A grade that lifts a saved attempt to passing. The learner's own submit records
		its progress itself, through save_progress_after_quiz."""
		if not self.get_doc_before_save() or not self.has_value_changed("percentage"):
			return
		passing_percentage = self.get_quiz_setting("passing_percentage")
		if (self.percentage or 0) < (passing_percentage or 0):
			return

		complete_lessons_after_grading(self.member, "LMS Quiz", self.quiz)

	def grade(self, marks: dict[str, int]) -> None:
		"""Set the marks of open-ended answers, by result row. Choice and input answers
		were marked on submit. validate_grading checks the caller."""
		require_grader(self)
		if not marks:
			frappe.throw(_("Send the marks to give."))
		rows = {row.name: row for row in self.result}
		for name, value in marks.items():
			if name not in rows:
				frappe.throw(_("Only open-ended answers are graded by hand."))
			rows[name].marks = cint(value)
		# nosemgrep: lms-unjustified-ignore-permissions - validate_grading allows only a grader of this submission; staff hold no write DocPerm here
		self.save(ignore_permissions=True)

	def get_quiz_setting(self, field: str) -> Any:
		"""A field of the submission's quiz, from the document cache."""
		return frappe.get_cached_value("LMS Quiz", self.quiz or "", field)

	def lock_member_attempts(self) -> None:
		"""One member's attempts queue on their User row, so the count after an insert
		sees every attempt that got in before it."""
		if self.get_quiz_setting("max_attempts"):
			frappe.db.get_value("User", self.member, "name", for_update=True)

	def validate_if_max_attempts_exceeded(self) -> None:
		max_attempts = self.get_quiz_setting("max_attempts")
		if not max_attempts:
			return

		# Counted after the insert, as a locking read so it sees attempts committed while
		# this one queued. Counting first would lock the index gap another learner inserts
		# into while that learner's count locks the same gap, deadlocking the two inserts.
		# On the (member, quiz) index only: through the quiz index the count locks other
		# learners' uncommitted rows of the same quiz, and two of them deadlock.
		submission = frappe.qb.DocType(self.doctype)
		current_user_submission_count = (
			frappe.qb.from_(submission)
			.force_index(MEMBER_QUIZ_INDEX)
			.select(Count("*"))
			.where((submission.member == self.member) & (submission.quiz == self.quiz))
			.for_update()
			.run()[0][0]
		)
		if current_user_submission_count > max_attempts:
			frappe.throw(
				_("You have exceeded the maximum number of attempts ({0}) for this quiz").format(
					max_attempts
				),
				MaximumAttemptsExceededError,
			)

	def validate_result_questions(self) -> None:
		quiz_questions = set(
			frappe.get_all(
				"LMS Quiz Question",
				filters={"parent": self.quiz, "parenttype": "LMS Quiz"},
				pluck="question",
			)
		)
		answered = set()
		for row in self.result:
			if row.question_name not in quiz_questions:
				frappe.throw(_("Row {0}: this question is not part of the quiz.").format(row.idx))
			if row.question_name in answered:
				frappe.throw(
					_("Row {0}: this question is already answered in this submission.").format(row.idx)
				)
			answered.add(row.question_name)

		limit = cint(self.get_quiz_setting("limit_questions_to"))
		if limit and len(self.result) > limit:
			frappe.throw(_("This quiz takes answers to at most {0} questions.").format(limit))

		picked = picked_for(self.quiz, self.member)
		if picked and not answered <= set(picked):
			frappe.throw(_("Answer the questions this attempt showed you."))

	def validate_marks(self) -> None:
		self.score = 0
		for row in self.result:
			if cint(row.marks) > cint(row.marks_out_of):
				frappe.throw(
					_(
						"Marks for question number {0} cannot be greater than the marks allotted for that question."
					).format(row.idx)
				)
			else:
				self.score += cint(row.marks)
		self.score = max(0, self.score)

	def set_percentage(self) -> None:
		if self.score_out_of:
			# Floored at zero, or negative marking throws the whole submission away.
			self.percentage = max(0, self.score * 100 / self.score_out_of)

	def notify_member(self) -> None:
		if self.score != 0 and self.has_value_changed("score"):
			notification = frappe._dict(
				{
					"subject": _("You have got a score of {0} for the quiz {1}").format(
						(frappe.bold(self.score)), frappe.bold(self.quiz_title)
					),
					"email_content": _(
						"There has been an update on your submission. You have got a score of {0} for the quiz {1}"
					).format(frappe.bold(self.score), frappe.bold(self.quiz_title)),
					"document_type": self.doctype,
					"document_name": self.name,
					"for_user": self.member,
					"from_user": frappe.session.user,
					"type": "Alert",
					# The quiz page, not the submission: learners cannot read the staff review page.
					"link": get_lms_route(f"quiz/{self.quiz}"),
				}
			)

			make_notification_logs(notification, [self.member])


def delete_attempts(quizzes: list[str], member: str, course: str) -> None:
	"""Forget `member`'s attempts at `quizzes` in `course`: the open one and every submission.
	What they did in another course that places the same quiz stays."""
	filed_here = [quiz for quiz in quizzes if get_filing_course(quiz, member) == course]
	frappe.db.delete("LMS Quiz Attempt", {"quiz": ("in", filed_here), "member": member})
	attempts = {"quiz": ("in", quizzes), "member": member, "course": course}
	for submission in frappe.get_all("LMS Quiz Submission", attempts, pluck="name"):
		# nosemgrep: lms-unjustified-ignore-permissions - the caller checked who may start the learner over
		frappe.delete_doc("LMS Quiz Submission", submission, ignore_permissions=True)


def get_filing_course(quiz: str, member: str) -> str | None:
	"""The course set_submission_scope would stamp on `member`'s next submission of `quiz`."""
	return next(iter(get_submission_scope("LMS Quiz Submission", quiz, member)[0]), None)


# The attempt count locks the member's own rows through this index.
MEMBER_QUIZ_INDEX = "member_quiz_index"


def on_doctype_update() -> None:
	frappe.db.add_index("LMS Quiz Submission", ["member", "quiz"], MEMBER_QUIZ_INDEX)


class MaximumAttemptsExceededError(frappe.DuplicateEntryError):
	pass


@frappe.whitelist(methods=["POST"])
def grade_quiz_submission(submission: str, marks: dict[str, int]) -> dict:
	"""Grade the open-ended answers of a submission: marks by result row. For its reviewers.
	Returns the saved submission."""
	doc = frappe.get_doc("LMS Quiz Submission", submission)
	doc.grade(marks)
	doc.apply_fieldlevel_read_permissions()
	# email-ids: graders may get `member`, `owner` and `modified_by` again once no user ID is an email.
	submission = without_user_ids(doc.as_dict())
	submission["username"] = frappe.db.get_value("User", submission.pop("member"), "username")
	return submission


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def can_grade_own_submission(submission: str) -> bool:
	"""Whether the caller may grade this submission of their own."""
	own = frappe.db.get_value(
		"LMS Quiz Submission",
		{"name": submission, "member": frappe.session.user},
		["quiz", "course", "batch"],
		as_dict=True,
	)
	return bool(own) and can_grade_own("LMS Quiz Submission", own)


# email-ids: learners may list their attempts through REST again once no user ID is an email.
@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_own_attempts(quiz: str) -> list[dict]:
	"""The caller's attempts at `quiz`, newest first."""
	return frappe.get_all(
		"LMS Quiz Submission",
		{"quiz": quiz, "member": frappe.session.user},
		["name", "creation", "score", "score_out_of", "percentage", "passing_percentage"],
		order_by="creation desc",
	)


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_submission_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return submission_query_conditions("LMS Quiz Submission", user)
