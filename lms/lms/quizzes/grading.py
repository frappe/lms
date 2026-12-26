"""Marking a quiz's answers and saving the submission."""

import os
import re
from binascii import Error as BinasciiError
from difflib import SequenceMatcher
from functools import partial
from typing import TYPE_CHECKING, Any

import frappe
from frappe import _, safe_decode
from frappe.core.doctype.file.utils import get_random_filename
from frappe.utils import escape_html
from frappe.utils.file_manager import safe_b64decode
from frappe.utils.html_utils import sanitize_html

from lms.lms.access.lesson import get_locked_lessons
from lms.lms.lessons.completion import get_lesson_course, save_progress
from lms.lms.quizzes.question_media import (
	QUESTION_CORRECTNESS_FIELDS,
	QUESTION_OPTION_FIELDS,
	QUESTION_POSSIBILITY_FIELDS,
)
from lms.lms.quizzes.violations import ALLOWED_DATAURL_IMAGE_EXTENSIONS

ANSWER_KEY_FIELDS = [
	"name",
	"type",
	"multiple",
	*QUESTION_OPTION_FIELDS,
	*QUESTION_CORRECTNESS_FIELDS,
	*QUESTION_POSSIBILITY_FIELDS,
]

if TYPE_CHECKING:
	from lms.lms.doctype.lms_quiz_submission.lms_quiz_submission import LMSQuizSubmission


def process_results(results: list, quiz_details: dict) -> dict[str, Any]:
	is_open_ended = False
	answer_files: list[str] = []

	names = [result["question_name"] for result in results]
	quiz_rows = {
		row.question: row
		for row in frappe.get_all(
			"LMS Quiz Question",
			{"parent": quiz_details.name, "question": ("in", names)},
			["question", "marks", "question_detail"],
		)
	}
	# The question's own type and answers: the copy on the quiz's row may be from before its author changed it.
	questions = {
		row.name: row for row in frappe.get_all("LMS Question", {"name": ("in", names)}, ANSWER_KEY_FIELDS)
	}

	for result in results:
		question_details = quiz_rows.get(result["question_name"])
		answer_key = questions.get(result["question_name"])
		# The question must belong to this quiz; a stale or forged submission names one that does not.
		if not question_details or not answer_key:
			frappe.throw(_("Invalid quiz results submitted."), frappe.ValidationError)

		question_details.type = answer_key.type

		# Normalise the answer to a non-empty list of strings so re.sub/join/[0] below can't
		# choke on a null/empty element (the UI sends [null] for a skipped open-ended answer).
		result["answer"] = [a if isinstance(a, str) else "" for a in (result.get("answer") or [])] or [""]

		result["question_name"] = question_details.question
		result["question"] = question_details.question_detail
		result["marks_out_of"] = question_details.marks
		result["question_type"] = question_details.type

		if question_details.type != "Open Ended":
			if question_details.type == "User Input":
				correct = bool(matches_a_possibility(answer_key, result["answer"][0]))
			else:
				correct = verify_answer(answer_key, result["answer"])
			result["answer"] = ", ".join(result["answer"])
			if correct:
				result["marks"] = question_details.marks
			else:
				result["marks"] = -quiz_details.marks_to_cut if quiz_details.enable_negative_marking else 0
			result["is_correct"] = 1 if correct else 0

		else:
			is_open_ended = True
			result["is_correct"] = 0
			# An evaluator grades it later; whatever marks the page sent do not count.
			result["marks"] = 0
			answer = re.sub(
				# Up to the next tag only, or a run of open tags reads the answer once for each.
				r'<img[^<>]*src\s*=\s*["\'](?=data:)(.*?)["\']',
				partial(_save_file, answer_files),
				result["answer"][0],
			)
			# Defense-in-depth: the answer is later rendered in the instructor's
			# privileged grading view (QuizSubmission.vue). The frontend already
			# wraps it in sanitizeRichHTML, but a student-controlled answer must
			# not be stored as live HTML that other surfaces could render raw.
			result["answer"] = sanitize_html(answer, always_sanitize=True)

	return {
		"results": results,
		"is_open_ended": is_open_ended,
		"answer_files": answer_files,
	}


def verify_answer(question_details: dict, answer: list) -> bool | int:
	if question_details.multiple:
		for option_field, correctness_field in zip(
			QUESTION_OPTION_FIELDS, QUESTION_CORRECTNESS_FIELDS, strict=True
		):
			option = question_details[option_field]
			is_correct = question_details[correctness_field]
			if option in answer and not is_correct:
				return False
			if is_correct and option not in answer:
				return False
		return True

	correct = False
	for option_field, correctness_field in zip(
		QUESTION_OPTION_FIELDS, QUESTION_CORRECTNESS_FIELDS, strict=True
	):
		if question_details[option_field] in answer:
			correct = question_details[correctness_field]
	return correct


def _save_file(created: list[str], match: re.Match) -> str:
	data = match.group(1).split("data:")[1]
	headers, content = data.split(",")
	mtype = headers.split(";", 1)[0]

	if not mtype.lower().startswith("image/"):
		frappe.throw(_("Only image data is allowed in quiz answers."))

	if isinstance(content, str):
		content = content.encode("utf-8")
	if b"," in content:
		content = content.split(b",")[1]

	try:
		content = safe_b64decode(content)
	except BinasciiError:
		frappe.flags.has_dataurl = True
		return f'<img src="#broken-image" alt="{get_corrupted_image_msg()}"'

	if "filename=" in headers:
		filename = headers.split("filename=")[-1]
		filename = safe_decode(filename).split(";", 1)[0]

	else:
		filename = get_random_filename(content_type=mtype)

	if os.path.splitext(filename)[1].lower() not in ALLOWED_DATAURL_IMAGE_EXTENSIONS:
		frappe.throw(_("File type of {0} is not allowed in quiz answers.").format(escape_html(filename)))

	# Private, not public: a /files/ answer image is readable by anyone holding the URL,
	# including the other learners sitting the same quiz. submit_quiz then binds it to
	# the submission, which is what lets the grader read it.
	_file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": filename,
			"content": content,
			"decode": False,
			"is_private": True,
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the learner's own answer image; record_attempt attaches it to their submission
	_file.save(ignore_permissions=True)
	created.append(_file.name)
	file_url = _file.unique_url
	frappe.flags.has_dataurl = True

	return f'<img src="{file_url}"'


def get_corrupted_image_msg() -> str:
	return _("Image: Corrupted Data Stream")


def create_submission(
	quiz: str,
	results: list,
	score_out_of: int,
	passing_percentage: float,
	violation_count: int = 0,
	submission_reason: str = "manual",
) -> "LMSQuizSubmission":
	submission = frappe.new_doc("LMS Quiz Submission")
	# Score and percentage are calculated by the controller function
	submission.update(
		{
			"doctype": "LMS Quiz Submission",
			"quiz": quiz,
			"result": _result_rows(results),
			"score": 0,
			"score_out_of": score_out_of,
			"member": frappe.session.user,
			"percentage": 0,
			"passing_percentage": passing_percentage,
			"violation_count": violation_count,
			"submission_reason": submission_reason,
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own attempt, scored on the server; learners hold no DocPerm
	submission.insert(ignore_permissions=True)
	return submission


RESULT_ROW_FIELDS = (
	"question_name",
	"question",
	"question_type",
	"answer",
	"is_correct",
	"marks",
	"marks_out_of",
)


def _result_rows(results: list) -> list[dict]:
	"""Copy only the fields process_results derives: the rows are client dicts, and taken
	verbatim a forged owner, creation or idx stuck to the child row."""
	return [{field: row.get(field) for field in RESULT_ROW_FIELDS} for row in results]


def save_progress_after_quiz(quiz_details: dict) -> None:
	"""save_progress decides whether this attempt is enough to complete the lesson."""
	if not quiz_details.lesson or not quiz_details.course:
		return

	# save_progress refuses a locked lesson by raising, which would roll back the
	# submission create_submission() has already written. A quiz can be reached
	# without its lesson being open — can_access_quiz also grants through an
	# LMS Assessment on a batch — so skip the progress write instead of failing the
	# submit. The throw stays in _save_progress, which is the boundary for the
	# direct-call bypass.

	course = get_lesson_course(quiz_details.lesson)
	if not course or quiz_details.lesson in get_locked_lessons(course):
		return

	save_progress(quiz_details.lesson, course)


def get_question_details(question: str) -> frappe._dict:
	fields = ["multiple"] + QUESTION_OPTION_FIELDS + QUESTION_CORRECTNESS_FIELDS
	return frappe.db.get_value("LMS Question", question, fields, as_dict=1)


def check_choice_answers(question: str, answers: list) -> list[int]:
	question_details = get_question_details(question)
	is_correct = []

	for option_field, correctness_field in zip(
		QUESTION_OPTION_FIELDS, QUESTION_CORRECTNESS_FIELDS, strict=True
	):
		if question_details[option_field] in answers:
			is_correct.append(question_details[correctness_field])
		elif question_details[correctness_field]:
			is_correct.append(2)
		else:
			is_correct.append(0)

	return is_correct


def check_input_answers(question: str, answer: str) -> int:
	question_details = frappe.db.get_value("LMS Question", question, QUESTION_POSSIBILITY_FIELDS, as_dict=1)
	return matches_a_possibility(question_details, answer)


def answer_similarity(expected: str, answer: str) -> int:
	"""How alike two answers are, from 0 to 100, ignoring case, punctuation and word order."""
	expected, answer = _sorted_words(expected), _sorted_words(answer)
	if expected == answer:
		return 100
	return round(100 * SequenceMatcher(None, expected, answer).ratio())


def _sorted_words(text: str) -> str:
	# Accented Latin letters are dropped, as fuzzywuzzy did, so the same answers keep passing.
	text = re.sub("[\x80-\xff]", "", text)
	return " ".join(sorted(re.sub(r"\W", " ", text).lower().split()))


def matches_a_possibility(question_details: dict, answer: str) -> int:
	for field in QUESTION_POSSIBILITY_FIELDS:
		possibility = question_details[field]
		if possibility and answer_similarity(possibility, answer) > 85:
			return 1
	return 0
