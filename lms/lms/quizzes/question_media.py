"""Which questions show a private file, so serve_question_resource knows who may open it."""

from datetime import datetime
from typing import NamedTuple

import frappe
from frappe.query_builder.functions import Locate
from pypika.terms import Criterion, LiteralValue

from lms.lms.access.assessment import can_access_quiz
from lms.lms.access.authored import is_content_author
from lms.lms.schedule_utils import get_schedule_block_reason

# Each LMS Question carries up to 10 option/correctness/explanation/possibility
# columns. Keep these lists as the single source of truth so any future change
# to cardinality touches one place.
QUESTION_OPTION_FIELDS = [f"option_{i}" for i in range(1, 11)]


QUESTION_CORRECTNESS_FIELDS = [f"is_correct_{i}" for i in range(1, 11)]


QUESTION_EXPLANATION_FIELDS = [f"explanation_{i}" for i in range(1, 11)]


QUESTION_POSSIBILITY_FIELDS = [f"possibility_{i}" for i in range(1, 11)]


# Prompt/options ship with the quiz attempt; explanations are answer-key material
# and are gated harder (see can_view_quiz_answers).
STUDENT_QUESTION_FIELDS = ("question", *QUESTION_OPTION_FIELDS)


QUESTION_MEDIA_FIELDS = (*STUDENT_QUESTION_FIELDS, *QUESTION_EXPLANATION_FIELDS)


class _QuestionReference(NamedTuple):
	"""One claim that `question` uses the bytes, plus the evidence behind the claim."""

	question: str
	explanation_only: bool
	attached: bool
	owner: str | None
	canonical: bool
	untouched: bool


def _cites_by_author(file_url: str, author: str, uploaded_on: datetime) -> list[tuple[str, bool]]:
	"""(question, explanation_only) for each question `author` may have written that cites
	file_url, in one query. A content match vouches only through its author, so other
	questions are not searched, nor those last saved before the upload."""
	question = frappe.qb.DocType("LMS Question")
	content_author = frappe.qb.DocType("LMS Content Author")
	authored = (
		frappe.qb.from_(content_author)
		.select(content_author.parent)
		.where(
			(content_author.parenttype == "LMS Question")
			& (content_author.author == LiteralValue(frappe.db.escape(author)))
		)
	)
	cited = Criterion.any([Locate(file_url, question[field]) > 0 for field in QUESTION_MEDIA_FIELDS])
	rows = (
		frappe.qb.from_(question)
		.select(question.name, *(question[field] for field in QUESTION_MEDIA_FIELDS))
		.where(cited)
		.where(question.name.isin(authored) | (question.owner == author))
		.where(question.modified >= uploaded_on)
		.run()
	)
	cites = []
	for name, *values in rows:
		found = {
			field
			for field, value in zip(QUESTION_MEDIA_FIELDS, values, strict=True)
			if value and file_url in value
		}
		if found & set(STUDENT_QUESTION_FIELDS):
			cites.append((name, False))
		if found & set(QUESTION_EXPLANATION_FIELDS):
			cites.append((name, True))
	return cites


def _attachment_is_explanation_only(attached_to_field: str | None) -> bool:
	"""Whether a File attachment should be gated like answer-key media.

	Empty/unknown field → explanation-only (fail closed). Only an explicit
	prompt/option field marks the attachment as student-visible on its own.
	"""
	if not attached_to_field:
		return True
	if attached_to_field in QUESTION_EXPLANATION_FIELDS:
		return True
	if attached_to_field in STUDENT_QUESTION_FIELDS:
		return False
	return True


def _resolve_question_references(file_url: str) -> list[_QuestionReference]:
	"""Every LMS Question reference to file_url, from attachments and content search.

	Rich-text uploads are frequently private-but-unattached, so the question body is
	the source of truth — same shape as lesson serve_resource.
	"""
	file_rows = frappe.db.get_all(
		"File",
		filters={"file_url": file_url, "is_private": 1},
		fields=[
			"file_url",
			"owner",
			"creation",
			"modified",
			"attached_to_doctype",
			"attached_to_name",
			"attached_to_field",
		],
		order_by="creation asc, name asc",
	)
	# The database compares without case, the disk does not.
	file_rows = [row for row in file_rows if row.file_url == file_url]
	canonical_owner = file_rows[0].owner if file_rows else None

	refs = [
		_QuestionReference(
			question=r.attached_to_name,
			# Fail closed on empty/unknown attached_to_field: an explanation image
			# that is also attached (with no field) must not clear explanation_only
			# and skip can_view_quiz_answers. A genuine prompt cite still clears the
			# flag via the student-field content search below.
			explanation_only=_attachment_is_explanation_only(r.attached_to_field),
			attached=True,
			owner=r.owner,
			canonical=r.owner == canonical_owner,
			untouched=r.creation == r.modified,
		)
		for r in file_rows
		if r.attached_to_doctype == "LMS Question" and r.attached_to_name
	]

	if canonical_owner:
		for name, explanation_only in _cites_by_author(file_url, canonical_owner, file_rows[0].creation):
			refs.append(_QuestionReference(name, explanation_only, False, canonical_owner, True, True))

	return refs


def _questions_vouched_by_owner(references: list[_QuestionReference]) -> dict[str, bool]:
	"""Vouched question names → whether only explanation fields cite the bytes.

	Only the canonical File row (the upload of the bytes) may speak. Saving a
	question that pastes another user's /private/files/ url makes Frappe insert a
	second File row attached to the question and owned by the paster
	(attach_files_to_document). That row must not vouch: its owner authors the
	question, but they did not upload the bytes.

	A canonical reference vouches when its owner currently authors the question,
	or when they placed an attachment themselves (they own the question, or the
	File row has never been edited).
	"""
	if not references:
		return {}

	question_names = {ref.question for ref in references}
	owners = frappe.db.get_all(
		"LMS Question",
		filters={"name": ("in", list(question_names))},
		fields=["name", "owner"],
	)
	question_owner = {row.name: row.owner for row in owners}

	# question → explanation_only. A student-visible cite clears the flag.
	vouched: dict[str, bool] = {}
	for ref in references:
		if not ref.owner or not ref.canonical:
			continue
		if not is_content_author("LMS Question", ref.question, ref.owner):
			placed_by_uploader = ref.attached and question_owner.get(ref.question) is not None
			if not (placed_by_uploader and (question_owner[ref.question] == ref.owner or ref.untouched)):
				continue
		if ref.question not in vouched:
			vouched[ref.question] = ref.explanation_only
		elif not ref.explanation_only:
			vouched[ref.question] = False
	return vouched


def _learner_may_receive_question_media(quiz: str, *, explanation_only: bool) -> bool:
	"""Same visibility rules as get_quiz_with_questions for the bytes in question.

	`can_access_quiz` alone is not enough: scheduling withholds the question list,
	and explanations are answer-key material gated by can_view_quiz_answers.
	"""
	from lms.lms.private_media import can_view_quiz_answers, is_quiz_staff

	if not can_access_quiz(quiz):
		return False

	row = frappe.db.get_value(
		"LMS Quiz",
		quiz,
		["enable_scheduling", "schedule_start", "schedule_end", "show_answers"],
		as_dict=True,
	)
	if not row:
		return False

	if get_schedule_block_reason(
		row.enable_scheduling, row.schedule_start, row.schedule_end
	) and not is_quiz_staff(quiz):
		return False

	if explanation_only and not can_view_quiz_answers(quiz, row.show_answers):
		return False

	return True
