# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

from typing import TYPE_CHECKING, TypedDict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import (
	cint,
	comma_and,
)

from lms.lms.access.assessment import assessment_has_permission, can_access_quiz
from lms.lms.access.assessment_lists import assessment_query_conditions
from lms.lms.access.sharing import SharedWithStaffOnly
from lms.lms.ai.quiz_pick import personal_questions
from lms.lms.doctype.lms_content_author.lms_content_author import AuthoredDocument
from lms.lms.doctype.lms_question.lms_question import readable_questions
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import get_open_attempt
from lms.lms.learner_methods import allow_learners
from lms.lms.lessons.assessments import RenamableAssessment
from lms.lms.private_media import (
	QUESTION_PRIVATE_MEDIA_ENDPOINT,
	get_questions_by_name,
	is_quiz_staff,
	rewrite_private_media,
)
from lms.lms.quizzes.answers import _answer_counts, _answer_list, _attach_answer_files
from lms.lms.quizzes.grading import create_submission, process_results, save_progress_after_quiz
from lms.lms.quizzes.proctoring import _build_proctoring_record, _parse_json_arg
from lms.lms.quizzes.violations import _save_violation_events
from lms.lms.schedule_utils import assert_within_schedule, enrich_schedule_payload, validate_schedule_fields
from lms.lms.student_view import MODES
from lms.lms.users.public import without_user_ids
from lms.lms.utils import generate_slug

if TYPE_CHECKING:
	from frappe.core.doctype.docfield.docfield import DocField


if TYPE_CHECKING:
	from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import LMSQuizAttempt


class LMSQuiz(RenamableAssessment, SharedWithStaffOnly, AuthoredDocument, Document):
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

	def throw_length_exceeded_error(self, df: "DocField", max_length: int | None, value: object) -> None:
		if df.fieldname == "title":
			frappe.throw(
				_("Title must be {0} characters or fewer.").format(max_length),
				frappe.CharacterLengthExceededError,
			)
		super().throw_length_exceeded_error(df, max_length, value)

	def validate(self) -> None:
		self.validate_added_questions()
		self.validate_duplicate_questions()
		self.validate_limit()
		self.calculate_total_marks()
		self.validate_open_ended_questions()
		validate_schedule_fields(self)

	def validate_added_questions(self) -> None:
		"""A quiz takes only questions its editor may read; the ones it already had stay."""
		if self.flags.ignore_permissions:
			return
		before = self.get_doc_before_save()
		stored = {row.question for row in before.questions} if before else set()
		added = {row.question for row in self.questions} - stored
		refused = added - readable_questions(added, frappe.session.user)
		if refused:
			frappe.throw(
				_("You are not authorized to add the question {0} to this quiz.").format(min(refused)),
				frappe.PermissionError,
			)

	def validate_duplicate_questions(self) -> None:
		questions = [row.question for row in self.questions]
		rows = [i + 1 for i, x in enumerate(questions) if questions.count(x) > 1]
		if len(rows):
			frappe.throw(_("Rows {0} have the duplicate questions.").format(frappe.bold(comma_and(rows))))

	def validate_limit(self) -> None:
		if not self.shuffle_questions and self.limit_questions_to:
			self.limit_questions_to = 0

		if self.limit_questions_to and cint(self.limit_questions_to) >= len(self.questions):
			frappe.throw(_("Limit cannot be greater than or equal to the number of questions in the quiz."))

		if self.limit_questions_to and cint(self.limit_questions_to) < len(self.questions):
			marks = [question.marks for question in self.questions]
			if len(set(marks)) > 1:
				frappe.throw(_("All questions should have the same marks if the limit is set."))

	def calculate_total_marks(self) -> None:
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

	def validate_open_ended_questions(self) -> None:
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

	def autoname(self) -> None:
		if not self.name:
			if not self.title:
				frappe.throw(_("Title is required."), frappe.MandatoryError)
			self.name = generate_slug(self.title, "LMS Quiz")

	def on_trash(self) -> None:
		frappe.db.delete("LMS Quiz Attempt", {"quiz": self.name})


def _validate_quiz_results(results: list) -> None:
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


@allow_learners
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
	# A timed attempt ends by the schedule's end, so it closes as timer_expired after it.
	if not attempt.deadline:
		assert_within_schedule(
			quiz_details.enable_scheduling,
			quiz_details.schedule_start,
			quiz_details.schedule_end,
			label=quiz_details.title or _("This quiz"),
		)
	if attempt.is_expired:
		submission_reason = "timer_expired"

	question_names = attempt.question_names
	data = process_results(attempt.get_results_to_score(results, question_names), quiz_details)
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
	# Nothing links to an attempt, so delete_doc's link checks and cleanup are skipped.
	frappe.db.delete("LMS Quiz Attempt", {"name": attempt.name})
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
		**_answer_counts(data["results"], len(question_names)),
		# Which questions were right is part of the answers, so it follows the quiz's setting.
		"answers": _answer_list(data["results"])
		if quiz_details.show_answers and not data["is_open_ended"]
		else [],
	}


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return assessment_query_conditions("LMS Quiz", user)


class QuizWithQuestions(TypedDict):
	quiz: dict
	questions_by_name: dict


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_quiz_with_questions(quiz: str, student_view: str | None = None) -> QuizWithQuestions:
	"""A quiz the caller may open. Its staff get every question with the answer key;
	learners get the questions with their attempt (start_quiz_attempt), so here only
	the question rows' type and marks. Outside the schedule no question is returned."""
	if not can_access_quiz(quiz):
		frappe.logger("lms.security").warning(
			"Quiz access denied: user=%s quiz=%s", frappe.session.user, quiz
		)
		frappe.throw(_("You are not authorized to view this quiz."), frappe.PermissionError)

	quiz_doc = without_user_ids(enrich_schedule_payload(frappe.get_cached_doc("LMS Quiz", quiz).as_dict()))
	staff = is_quiz_staff(quiz, student_view in MODES)
	rows = quiz_doc.get("questions") or []
	# Kept when questions are withheld: the attempt history shows graded-later scores as pending.
	quiz_doc["is_open_ended"] = any(row.get("type") == "Open Ended" for row in rows)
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
	picked = personal_questions(quiz_doc, frappe.session.user)
	if picked is None:
		return
	# Each attempt gets a fresh pick, so the page asks again before a retake.
	quiz_doc["personal_pick"] = 1
	quiz_doc["questions"] = [row for row in quiz_doc["questions"] if row.get("question") in picked]
