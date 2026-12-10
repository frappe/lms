# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

import html
import os
import re
import warnings
from binascii import Error as BinasciiError
from functools import partial
from typing import TYPE_CHECKING, TypedDict

import frappe
from frappe import _, safe_decode
from frappe.core.doctype.file.utils import get_random_filename
from frappe.model.document import Document
from frappe.utils import (
	cint,
	comma_and,
	cstr,
	escape_html,
	strip_html_tags,
)
from frappe.utils.file_manager import safe_b64decode
from frappe.utils.html_utils import sanitize_html

from lms.lms.quiz_proctoring import (
	ALLOWED_DATAURL_IMAGE_EXTENSIONS,
	_build_proctoring_record,
	_parse_json_arg,
	_save_violation_events,
)

# fuzzywuzzy warns on import unless python-Levenshtein is installed. That
# package scores differently from difflib and would change which answers pass.
with warnings.catch_warnings():
	warnings.filterwarnings("ignore", message="Using slow pure-python SequenceMatcher")
	from fuzzywuzzy import fuzz

from lms.lms.access.assessment import assessment_has_permission, assessment_query_conditions
from lms.lms.access.sharing import ShareableAssessment
from lms.lms.doctype.lms_content_author.lms_content_author import AuthoredDocument
from lms.lms.doctype.lms_question.lms_question import (
	QUESTION_CORRECTNESS_FIELDS,
	QUESTION_OPTION_FIELDS,
	QUESTION_POSSIBILITY_FIELDS,
)
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import get_open_attempt
from lms.lms.lesson_assessments import RenamableAssessment
from lms.lms.lesson_completion import get_lesson_course, save_progress
from lms.lms.schedule_utils import assert_within_schedule, validate_schedule_fields
from lms.lms.utils import (
	QUESTION_PRIVATE_MEDIA_ENDPOINT,
	generate_slug,
	get_questions_by_name,
	is_quiz_staff,
	rewrite_private_media,
	without_user_ids,
)

if TYPE_CHECKING:
	from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import LMSQuizAttempt


class LMSQuiz(RenamableAssessment, ShareableAssessment, AuthoredDocument, Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lms_content_author.lms_content_author import LMSContentAuthor
		from lms.lms.doctype.lms_quiz_question.lms_quiz_question import LMSQuizQuestion

		authors: DF.TableMultiSelect[LMSContentAuthor]
		course: DF.Link | None
		drafted_for_course: DF.Link | None
		duration: DF.Data | None
		enable_negative_marking: DF.Check
		enable_proctoring: DF.Check
		enable_scheduling: DF.Check
		enforce_fullscreen: DF.Check
		general_access: DF.Literal["Restricted", "All staff"]
		lesson: DF.Link | None
		limit_questions_to: DF.Int
		marks_to_cut: DF.Int
		max_attempts: DF.Int
		max_violations: DF.Int
		passing_percentage: DF.Int
		questions: DF.Table[LMSQuizQuestion]
		schedule_end: DF.Datetime | None
		schedule_start: DF.Datetime | None
		show_answers: DF.Check
		show_submission_history: DF.Check
		shuffle_questions: DF.Check
		title: DF.Data
		total_marks: DF.Int
	# end: auto-generated types

	def throw_length_exceeded_error(self, df, max_length, value):
		if df.fieldname == "title":
			frappe.throw(
				_("Title must be {0} characters or fewer.").format(max_length),
				frappe.CharacterLengthExceededError,
			)
		super().throw_length_exceeded_error(df, max_length, value)

	def validate(self):
		self.validate_duplicate_questions()
		self.validate_limit()
		self.calculate_total_marks()
		self.validate_open_ended_questions()
		validate_schedule_fields(self)

	def validate_duplicate_questions(self):
		questions = [row.question for row in self.questions]
		rows = [i + 1 for i, x in enumerate(questions) if questions.count(x) > 1]
		if len(rows):
			frappe.throw(_("Rows {0} have the duplicate questions.").format(frappe.bold(comma_and(rows))))

	def validate_limit(self):
		if not self.shuffle_questions and self.limit_questions_to:
			self.limit_questions_to = 0

		if self.limit_questions_to and cint(self.limit_questions_to) >= len(self.questions):
			frappe.throw(_("Limit cannot be greater than or equal to the number of questions in the quiz."))

		if self.limit_questions_to and cint(self.limit_questions_to) < len(self.questions):
			marks = [question.marks for question in self.questions]
			if len(set(marks)) > 1:
				frappe.throw(_("All questions should have the same marks if the limit is set."))

	def calculate_total_marks(self):
		if len(self.questions) == 0:
			self.total_marks = 0
			# Fill the required pass mark only when unset; never overwrite the author's.
			if self.passing_percentage in (None, ""):
				self.passing_percentage = 100
			return

		if self.limit_questions_to:
			self.total_marks = sum(
				question.marks for question in self.questions[: cint(self.limit_questions_to)]
			)
		else:
			self.total_marks = sum(cint(question.marks) for question in self.questions)

	def validate_open_ended_questions(self):
		types = [question.type for question in self.questions]
		types = set(types)

		if "Open Ended" in types:
			if len(types) > 1:
				frappe.throw(
					_(
						"If you want open ended questions then make sure each question in the quiz is of open ended type."
					)
				)
			else:
				self.show_answers = 0

	def autoname(self):
		if not self.name:
			self.name = generate_slug(self.title, "LMS Quiz")

	def on_trash(self):
		frappe.db.delete("LMS Quiz Attempt", {"quiz": self.name})


def _validate_quiz_results(results):
	"""Coarse shape check before process_results reads result["question_name"] / ["answer"].
	Rejects genuinely malformed items (non-dict, no question_name, or an answer that isn't a
	list) with a clean validation error. A blank/null answer element is NOT rejected here: the
	UI legitimately emits answer=[null] for a skipped open-ended question; process_results
	normalises those to "" so a student can still submit a partially-answered quiz."""
	for result in results:
		if not (isinstance(result, dict) and result.get("question_name")):
			frappe.throw(_("Invalid quiz results submitted."), frappe.ValidationError)
		answer = result.get("answer")
		if answer is not None and not isinstance(answer, list):
			frappe.throw(_("Invalid quiz results submitted."), frappe.ValidationError)


# Functional form: `pass` is a keyword.
QuizSubmitResult = TypedDict(
	"QuizSubmitResult",
	{
		"score": int,
		"score_out_of": int,
		"submission": str,
		"pass": bool,
		"percentage": float,
		"is_open_ended": bool,
		"correct": int,
		"wrong": int,
		"unanswered": int,
		"answers": list[dict],
	},
)


@frappe.whitelist(methods=["POST"])
def submit_quiz(
	quiz: str,
	results: str | None = None,
	violation_count: int = 0,
	submission_reason: str = "manual",
	violation_events: str | None = None,
) -> QuizSubmitResult:
	"""Submit the caller's open attempt at a quiz (start_quiz_attempt) and score it. Answers
	checked during the attempt count over those sent here; after the time is up, only they count."""
	results = _parse_json_arg(results, _("quiz results")) if results else []
	if not isinstance(results, list):
		frappe.throw(_("Invalid quiz results submitted."), frappe.ValidationError)
	_validate_quiz_results(results)

	attempt = get_open_attempt(quiz, for_update=True)
	if not attempt:
		frappe.throw(_("Start the quiz before you submit it."), frappe.ValidationError)
	return record_attempt(attempt, results, violation_count, submission_reason, violation_events)


def record_attempt(
	attempt: "LMSQuizAttempt",
	results: list,
	violation_count: int,
	submission_reason: str,
	violation_events: str | None,
) -> QuizSubmitResult:
	"""Score `attempt` as a submission, record the lesson's progress, and close the attempt."""
	from lms.lms.access.assessment import can_access_quiz

	quiz_details = frappe.db.get_value(
		"LMS Quiz",
		attempt.quiz,
		[
			"name",
			"title",
			"total_marks",
			"passing_percentage",
			"lesson",
			"course",
			"enable_negative_marking",
			"marks_to_cut",
			"enable_proctoring",
			"max_violations",
			"enable_scheduling",
			"schedule_start",
			"schedule_end",
			"show_answers",
		],
		as_dict=1,
	)
	if not can_access_quiz(attempt.quiz):
		frappe.throw(_("You are not authorized to submit this quiz."), frappe.PermissionError)
	assert_within_schedule(
		quiz_details.enable_scheduling,
		quiz_details.schedule_start,
		quiz_details.schedule_end,
		label=quiz_details.title or _("This quiz"),
	)
	if attempt.is_expired:
		submission_reason = "timer_expired"

	data = process_results(attempt.get_results_to_score(results), quiz_details)
	proctoring = _build_proctoring_record(quiz_details, violation_count, submission_reason, violation_events)
	# Score and percentage are the submission's: its validate() computes them.
	submission = create_submission(
		attempt.quiz,
		data["results"],
		quiz_details.total_marks,
		quiz_details.passing_percentage,
		violation_count=proctoring["violation_count"],
		submission_reason=proctoring["submission_reason"],
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own attempt, now scored; learners hold no DocPerm
	attempt.delete(ignore_permissions=True, delete_permanently=True)
	save_progress_after_quiz(quiz_details)
	_save_violation_events(submission.name, proctoring["events"])
	_attach_answer_files(data["answer_files"], submission.name)

	percentage = submission.percentage or 0
	return {
		"score": submission.score,
		"score_out_of": submission.score_out_of,
		"submission": submission.name,
		"pass": percentage >= quiz_details.passing_percentage,
		"percentage": percentage,
		"is_open_ended": data["is_open_ended"],
		**_answer_counts(data["results"], len(attempt.question_names)),
		# Which questions were right is part of the answers, so it follows the quiz's setting.
		"answers": _answer_list(data["results"])
		if quiz_details.show_answers and not data["is_open_ended"]
		else [],
	}


def _answer_counts(results: list, total_questions: int) -> dict:
	"""Correct, wrong and not answered, for the result screen. A blank answer counts
	as not answered, and so does a question the attempt never reached, which has no
	result row at all."""
	answered = [row for row in results if cstr(row.get("answer")).strip()]
	correct = sum(1 for row in answered if row.get("is_correct"))
	return {
		"correct": correct,
		"wrong": len(answered) - correct,
		"unanswered": max(total_questions - len(answered), 0),
	}


def _answer_list(results: list) -> list[dict]:
	"""Each answered question of the attempt as plain text, and whether it was right; a blank
	answer is neither."""
	# The quiz row's copy of the question is fetched into a Text field, which drops the
	# paragraph tags, so the text comes from the question itself.
	names = [row.get("question_name") for row in results]
	texts = dict(
		frappe.get_all(
			"LMS Question", filters={"name": ["in", names]}, fields=["name", "question"], as_list=True
		)
	)
	return [
		{
			"question": _plain_question(texts.get(row.get("question_name"), row.get("question"))),
			"correct": bool(row.get("is_correct")) if cstr(row.get("answer")).strip() else None,
		}
		for row in results
	]


# A closing block tag or a line break ends a run of words.
BLOCK_BREAK = re.compile(r"</(?:p|div|li|h[1-6]|pre|blockquote)>|<br\s*/?>", re.IGNORECASE)


def _plain_question(question: str | None) -> str:
	"""The question as one line of text, so paragraphs do not run into each other."""
	text = strip_html_tags(BLOCK_BREAK.sub(" ", cstr(question)))
	return " ".join(html.unescape(text).split())


def _attach_answer_files(file_names: list[str], submission: str) -> None:
	"""Bind a learner's inline answer images to the submission that carries them.

	A private File with no attachment is readable by its owner alone, which would hide
	the learner's evidence from the grader. Attaching defers to File.has_permission,
	and so to LMS Quiz Submission's own read rule.
	"""
	if not file_names:
		return

	File = frappe.qb.DocType("File")
	(
		frappe.qb.update(File)
		.set(File.attached_to_doctype, "LMS Quiz Submission")
		.set(File.attached_to_name, submission)
		.where(File.name.isin(file_names))
	).run()


def process_results(results: list, quiz_details: dict):
	is_open_ended = False
	answer_files: list[str] = []

	for result in results:
		question_details = frappe.db.get_value(
			"LMS Quiz Question",
			{"parent": quiz_details.name, "question": result["question_name"]},
			["question", "marks", "question_detail", "type"],
			as_dict=1,
		)
		# The question must belong to this quiz. A stale/forged submission can name a row
		# that no longer resolves for quiz_details; reject cleanly instead of NoneType-500ing.
		if not question_details:
			frappe.throw(_("Invalid quiz results submitted."), frappe.ValidationError)

		# Normalise the answer to a non-empty list of strings so re.sub/join/[0] below can't
		# choke on a null/empty element (the UI sends [null] for a skipped open-ended answer).
		result["answer"] = [a if isinstance(a, str) else "" for a in (result.get("answer") or [])] or [""]

		result["question_name"] = question_details.question
		result["question"] = question_details.question_detail
		result["marks_out_of"] = question_details.marks
		result["question_type"] = question_details.type

		if question_details.type != "Open Ended":
			if question_details.type == "User Input":
				correct = bool(check_input_answers(question_details.question, result["answer"][0]))
			else:
				correct = verify_answer(question_details.question, result["answer"])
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
				r'<img[^>]*src\s*=\s*["\'](?=data:)(.*?)["\']',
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


def verify_answer(question: str, answer: list):
	question_details = get_question_details(question)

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


def get_corrupted_image_msg():
	return _("Image: Corrupted Data Stream")


def create_submission(
	quiz: str,
	results: list,
	score_out_of: int,
	passing_percentage: float,
	violation_count: int = 0,
	submission_reason: str = "manual",
):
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


def save_progress_after_quiz(quiz_details: dict):
	"""save_progress decides whether this attempt is enough to complete the lesson."""
	if not quiz_details.lesson or not quiz_details.course:
		return

	# save_progress refuses a locked lesson by raising, which would roll back the
	# submission create_submission() has already written. A quiz can be reached
	# without its lesson being open — can_access_quiz also grants through an
	# LMS Assessment on a batch — so skip the progress write instead of failing the
	# submit. The throw stays in _save_progress, which is the boundary for the
	# direct-call bypass.
	from lms.lms.access.lesson import get_locked_lessons

	course = get_lesson_course(quiz_details.lesson)
	if not course or quiz_details.lesson in get_locked_lessons(course):
		return

	save_progress(quiz_details.lesson, course)


def get_question_details(question: str):
	fields = ["multiple"] + QUESTION_OPTION_FIELDS + QUESTION_CORRECTNESS_FIELDS
	return frappe.db.get_value("LMS Question", question, fields, as_dict=1)


def check_choice_answers(question: str, answers: list):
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


def check_input_answers(question: str, answer: str):
	question_details = frappe.db.get_value("LMS Question", question, QUESTION_POSSIBILITY_FIELDS, as_dict=1)
	for field in QUESTION_POSSIBILITY_FIELDS:
		possibility = question_details[field]
		if possibility and fuzz.token_sort_ratio(possibility, answer) > 85:
			return 1
	return 0


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return assessment_query_conditions("LMS Quiz", user)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_quiz_with_questions(quiz: str, student_view: str | None = None) -> dict:
	"""A quiz the caller may open. Its staff get every question with the answer key;
	learners get the questions with their attempt (start_quiz_attempt), so here only
	the question rows' type and marks. Outside the schedule no question is returned."""
	from lms.lms.access.assessment import can_access_quiz
	from lms.lms.schedule_utils import enrich_schedule_payload
	from lms.lms.student_view import MODES

	if not can_access_quiz(quiz):
		frappe.logger("lms.security").warning(
			"Quiz access denied: user=%s quiz=%s", frappe.session.user, quiz
		)
		frappe.throw(_("You are not authorized to view this quiz."), frappe.PermissionError)

	quiz_doc = without_user_ids(enrich_schedule_payload(frappe.get_doc("LMS Quiz", quiz).as_dict()))
	staff = is_quiz_staff(quiz, student_view in MODES)
	rows = quiz_doc.get("questions") or []
	if quiz_doc.get("schedule_block_reason") and not staff:
		quiz_doc["questions"] = []
		return {"quiz": quiz_doc, "questions_by_name": {}}
	if not staff:
		_keep_personal_questions(quiz_doc)
		quiz_doc["questions"] = [
			{field: row.get(field) for field in ("question", "type", "marks")}
			for row in quiz_doc["questions"]
		]
		return {"quiz": quiz_doc, "questions_by_name": {}}

	for row in rows:
		if row.get("question_detail"):
			row["question_detail"] = rewrite_private_media(
				row["question_detail"], QUESTION_PRIVATE_MEDIA_ENDPOINT
			)
	names = [row.get("question") for row in rows if row.get("question")]
	return {"quiz": quiz_doc, "questions_by_name": get_questions_by_name(names, explanations=True)}


def _keep_personal_questions(quiz_doc: dict) -> None:
	"""An AI course's check shows each learner the questions picked for them; the browser's own
	shuffle and limit then keep exactly that set."""
	from lms.lms.ai.quiz_pick import personal_questions

	picked = personal_questions(quiz_doc, frappe.session.user)
	if picked is None:
		return
	# Each attempt gets a fresh pick, so the page asks again before a retake.
	quiz_doc["personal_pick"] = 1
	quiz_doc["questions"] = [row for row in quiz_doc["questions"] if row.get("question") in picked]
