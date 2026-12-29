# Copyright (c) 2023, Frappe and contributors
# For license information, please see license.txt

from urllib.parse import unquote

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.rate_limiter import rate_limit
from pypika.terms import Criterion
from werkzeug.wrappers import Response

from lms.lms.access.assessment import ASSESSMENT_READ_PTYPES
from lms.lms.access.assessment_lists import administrable_assessments, authored_condition, is_unrestricted
from lms.lms.access.authored import has_authored_content_permission
from lms.lms.access.course import render_condition
from lms.lms.access.sharing import SharedWithStaffOnly
from lms.lms.doctype.course_lesson import course_lesson
from lms.lms.doctype.lms_content_author.lms_content_author import AuthoredDocument
from lms.lms.files import get_borrowed_files, has_message
from lms.lms.learner_methods import allow_learners
from lms.lms.quizzes.question_media import (
	QUESTION_CORRECTNESS_FIELDS,
	QUESTION_MEDIA_FIELDS,
	QUESTION_OPTION_FIELDS,
	QUESTION_POSSIBILITY_FIELDS,
	_learner_may_receive_question_media,
	_questions_vouched_by_owner,
	_resolve_question_references,
)
from lms.lms.roles import Member


class LMSQuestion(SharedWithStaffOnly, AuthoredDocument, Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lms_content_author.lms_content_author import LMSContentAuthor

		authors: DF.TableMultiSelect[LMSContentAuthor]
		explanation_10: DF.SmallText | None
		explanation_1: DF.SmallText | None
		explanation_2: DF.SmallText | None
		explanation_3: DF.SmallText | None
		explanation_4: DF.SmallText | None
		explanation_5: DF.SmallText | None
		explanation_6: DF.SmallText | None
		explanation_7: DF.SmallText | None
		explanation_8: DF.SmallText | None
		explanation_9: DF.SmallText | None
		is_correct_10: DF.Check
		is_correct_1: DF.Check
		is_correct_2: DF.Check
		is_correct_3: DF.Check
		is_correct_4: DF.Check
		is_correct_5: DF.Check
		is_correct_6: DF.Check
		is_correct_7: DF.Check
		is_correct_8: DF.Check
		is_correct_9: DF.Check
		key_idea: DF.Int
		marks: DF.Int
		multiple: DF.Check
		option_10: DF.SmallText | None
		option_1: DF.SmallText | None
		option_2: DF.SmallText | None
		option_3: DF.SmallText | None
		option_4: DF.SmallText | None
		option_5: DF.SmallText | None
		option_6: DF.SmallText | None
		option_7: DF.SmallText | None
		option_8: DF.SmallText | None
		option_9: DF.SmallText | None
		possibility_10: DF.SmallText | None
		possibility_1: DF.SmallText | None
		possibility_2: DF.SmallText | None
		possibility_3: DF.SmallText | None
		possibility_4: DF.SmallText | None
		possibility_5: DF.SmallText | None
		possibility_6: DF.SmallText | None
		possibility_7: DF.SmallText | None
		possibility_8: DF.SmallText | None
		possibility_9: DF.SmallText | None
		question: DF.TextEditor | None
		type: DF.Literal["Choices", "User Input", "Open Ended"]
	# end: auto-generated types

	def validate(self) -> None:
		if not has_message(self.question):
			frappe.throw(_("Add the question text."), frappe.MandatoryError)
		validate_correct_answers(self)
		self.validate_private_files()
		self.validate_type_in_quizzes()
		update_question_title(self)

	def validate_private_files(self) -> None:
		"""A citation is served to the quiz's readers once its uploader is an author, and
		whoever writes a question names its authors."""
		if Member().is_moderator:
			return
		for file_url in get_borrowed_files(self, QUESTION_MEDIA_FIELDS):
			citing = _questions_vouched_by_owner(_resolve_question_references(file_url))
			if not readable_questions(set(citing), frappe.session.user):
				frappe.throw(
					_("You cannot use the file {0} in this question. Upload it yourself.").format(file_url),
					frappe.PermissionError,
				)

	def validate_type_in_quizzes(self) -> None:
		"""An open-ended question shares a quiz only with others like it, the rule of LMSQuiz."""
		if self.is_new() or not self.has_value_changed("type"):
			return
		quizzes = frappe.get_all("LMS Quiz Question", {"question": self.name}, pluck="parent")
		others = frappe.get_all(
			"LMS Quiz Question",
			{"parent": ("in", quizzes), "question": ("!=", self.name)},
			["type", "parent"],
		)
		for row in others:
			if "Open Ended" in (self.type, row.type) and self.type != row.type:
				frappe.throw(
					_("The quiz {0} cannot mix open-ended questions with other types.").format(row.parent)
				)


def validate_correct_answers(question: LMSQuestion) -> None:
	if question.type == "Choices":
		validate_duplicate_options(question)
		validate_minimum_options(question)
		validate_correct_options(question)
	elif question.type == "User Input":
		validate_possible_answer(question)


def validate_duplicate_options(question: LMSQuestion) -> None:
	options = [question.get(f) for f in QUESTION_OPTION_FIELDS if question.get(f)]
	if len(set(options)) != len(options):
		frappe.throw(_("Duplicate options found for this question."))


def validate_correct_options(question: LMSQuestion) -> None:
	correct_options = get_correct_options(question)

	if len(correct_options) > 1:
		question.multiple = 1
	else:
		question.multiple = 0

	if not len(correct_options):
		frappe.throw(_("At least one option must be correct for this question."))


def validate_minimum_options(question: LMSQuestion) -> None:
	if question.type == "Choices" and (not question.option_1 or not question.option_2):
		frappe.throw(_("Minimum two options are required for multiple choice questions."))


def validate_possible_answer(question: LMSQuestion) -> None:
	if not any(question.get(f) for f in QUESTION_POSSIBILITY_FIELDS):
		frappe.throw(
			_("Add at least one possible answer for this question: {0}").format(
				frappe.bold(question.question)
			)
		)


def update_question_title(question: LMSQuestion) -> None:
	if not question.is_new():
		question_rows = frappe.get_all("LMS Quiz Question", {"question": question.name}, ["name", "parent"])

		for row in question_rows:
			frappe.db.set_value(
				"LMS Quiz Question", row.name, {"question_detail": question.question, "type": question.type}
			)
			# get_quiz_with_questions reads the quiz from the document cache.
			frappe.clear_document_cache("LMS Quiz", row.parent)


def get_correct_options(question: LMSQuestion) -> list[str]:
	return [f for f in QUESTION_CORRECTNESS_FIELDS if question.get(f) == 1]


def _deny_question_resource(file_url: str, reason: str) -> None:
	frappe.logger("lms.security").warning(
		"Question resource access denied: user=%s file_url=%s reason=%s",
		frappe.session.user,
		file_url,
		reason,
	)


# Same ceiling rationale as lesson serve_resource: charged per asset, shared NAT,
# broken <img> on 429 with no toast. Enumeration is held off by the visibility gate.
@allow_learners
@frappe.whitelist(methods=["GET"])
@rate_limit(limit=20000, seconds=60 * 60)
def serve_question_resource(file_url: str) -> Response:
	"""Access-gated streaming of private quiz-question media.

	Native /private/files/ needs a File read the learner does not hold, so
	get_quiz_with_questions rewrites embedded URLs here. The owning question is
	resolved from its HTML fields (and any File attachment), vouched to the
	uploader/author, then gated by the same visibility rules that deliver the
	question HTML (quiz access, schedule window, answer-key for explanations).
	"""
	if not isinstance(file_url, str):
		frappe.throw(_("file_url must be a string"))

	file_url = unquote(file_url)

	if ".." in file_url:
		frappe.throw(_("Invalid file path"))

	file_row = frappe.db.get_value(
		"File", {"file_url": file_url, "is_private": 1}, ["file_name"], as_dict=True
	)
	if not file_row:
		_deny_question_resource(file_url, "no matching private file")
		raise frappe.PermissionError

	references = _resolve_question_references(file_url)
	if not references:
		_deny_question_resource(file_url, "file not referenced by any question")
		raise frappe.PermissionError

	vouched = _questions_vouched_by_owner(references)
	if not vouched:
		_deny_question_resource(file_url, "no referencing question is authored by the file owner")
		raise frappe.PermissionError

	# A quiz that only cites the file via an explanation needs answer visibility;
	# if any vouched question cites it from the prompt/options, treat as student media.
	placements = frappe.get_all(
		"LMS Quiz Question",
		filters={"question": ("in", list(vouched))},
		fields=["parent", "question"],
	)
	quiz_explanation_only: dict[str, bool] = {}
	for row in placements:
		explanation_only = vouched[row.question]
		if row.parent not in quiz_explanation_only:
			quiz_explanation_only[row.parent] = explanation_only
		elif not explanation_only:
			quiz_explanation_only[row.parent] = False

	if not quiz_explanation_only:
		_deny_question_resource(file_url, "question not placed in any quiz")
		raise frappe.PermissionError

	if not any(
		_learner_may_receive_question_media(quiz, explanation_only=explanation_only)
		for quiz, explanation_only in quiz_explanation_only.items()
	):
		_deny_question_resource(file_url, "question media visibility denied for all quizzes")
		raise frappe.PermissionError

	relative_path = file_url.split("/private", 1)[1] if "/private" in file_url else file_url
	return course_lesson._serve_private_file(relative_path, file_row.file_name)


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	"""Staff read a question in a quiz they may read, and write one when they may edit every
	quiz that holds it; its authors and Moderators do both."""
	user = user or frappe.session.user
	if doc.is_new():
		return True
	if ptype in ASSESSMENT_READ_PTYPES:
		return bool(readable_questions({doc.name}, user))
	if ptype == "write":
		quizzes = frappe.get_all(
			"LMS Quiz Question", filters={"question": doc.name, "parenttype": "LMS Quiz"}, pluck="parent"
		)
		# Every quiz: one's own quiz may hold a question someone else wrote for theirs.
		if quizzes and all(
			frappe.has_permission("LMS Quiz", "write", doc=quiz, user=user) for quiz in quizzes
		):
			return True
	return has_authored_content_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	condition = readable_question_condition(user or frappe.session.user)
	return "" if condition is None else render_condition(condition)


def readable_questions(names: set[str], user: str) -> set[str]:
	"""Those of `names` that `user` may read."""
	condition = readable_question_condition(user)
	if condition is None or not names:
		return names
	question = frappe.qb.DocType("LMS Question")
	query = frappe.qb.from_(question).select(question.name).where(question.name.isin(list(names)) & condition)
	return set(query.run(pluck=True))


def readable_question_condition(user: str) -> Criterion | None:
	"""Questions `user` authors or that sit in a quiz they may read; None for Moderators."""
	if is_unrestricted(user):
		return None
	question = frappe.qb.DocType("LMS Question")
	row = frappe.qb.DocType("LMS Quiz Question")
	in_readable_quiz = (
		frappe.qb.from_(row)
		.select(row.question)
		.where(
			(row.parenttype == "LMS Quiz")
			& row.parent.isin(administrable_assessments("LMS Quiz", user, include_evaluators=True))
		)
	)
	return Bracket(question.name.isin(in_readable_quiz) | authored_condition("LMS Question", question, user))
