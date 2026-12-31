# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

import json
import secrets
from datetime import timedelta
from typing import TypedDict, cast

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, get_datetime, now_datetime

from lms.lms.access.assessment import can_access_quiz, can_administer_assessment
from lms.lms.ai.quiz_pick import personal_questions
from lms.lms.doctype.lms_quiz_submission.lms_quiz_submission import MaximumAttemptsExceededError
from lms.lms.learner_methods import allow_learners
from lms.lms.private_media import get_questions_by_name
from lms.lms.quizzes.grading import check_choice_answers, check_input_answers
from lms.lms.schedule_utils import assert_within_schedule

# The browser submits when its timer reaches zero; this covers the request's trip here.
GRACE_SECONDS = 60


class QuizAttemptStart(TypedDict):
	questions: list[str]
	questions_by_name: dict[str, dict]
	seconds_left: int | None
	checked: list[str]
	resumed: bool


class ExpiredQuizAttempt(TypedDict):
	expired_result: dict


class AnswerCheck(TypedDict):
	result: list[int] | int
	explanations: dict[str, str]


class LMSQuizAttempt(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		checked: DF.JSON | None
		deadline: DF.Datetime | None
		member: DF.Link
		questions: DF.JSON | None
		quiz: DF.Link
	# end: auto-generated types

	@property
	def drawn_questions(self) -> list[str]:
		return frappe.parse_json(self.questions or "[]")

	@property
	def question_names(self) -> list[str]:
		"""The drawn questions still in the quiz: its author may remove one meanwhile."""
		in_quiz = frappe.get_all(
			"LMS Quiz Question", {"parent": self.quiz, "parenttype": "LMS Quiz"}, pluck="question"
		)
		return [question for question in self.drawn_questions if question in in_quiz]

	@property
	def checked_answers(self) -> dict[str, list]:
		return frappe.parse_json(self.checked or "{}")

	@property
	def is_expired(self) -> bool:
		return bool(self.deadline) and now_datetime() > get_datetime(self.deadline) + timedelta(
			seconds=GRACE_SECONDS
		)

	@property
	def seconds_left(self) -> int | None:
		if not self.deadline:
			return None
		return max(0, int((get_datetime(self.deadline) - now_datetime()).total_seconds()))

	def get_start_payload(self) -> dict:
		questions = self.question_names
		return {
			"questions": questions,
			"questions_by_name": get_questions_by_name(questions),
			"seconds_left": self.seconds_left,
			"checked": [question for question in self.checked_answers if question in questions],
		}

	def check(self, question: str, answers: list) -> None:
		"""Record `answers` to `question`. The first check is the answer that counts."""
		if question not in self.question_names:
			frappe.throw(_("This question is not part of your attempt."), frappe.PermissionError)
		if self.is_expired:
			frappe.throw(_("The time for this quiz is up."))
		checked = self.checked_answers
		if question in checked:
			frappe.throw(_("You already checked this question. Your first answer counts."))
		checked[question] = answers
		self.checked = json.dumps(checked)
		# nosemgrep: lms-unjustified-ignore-permissions - the caller's own attempt, loaded by member; learners hold no DocPerm
		self.save(ignore_permissions=True)

	def get_results_to_score(self, results: list[dict], question_names: list[str]) -> list[dict]:
		"""The answers this attempt counts, in the order of `question_names` (self.question_names,
		read once by the caller): a checked answer wins over the one sent at submit, and after
		the deadline only checked answers count."""
		drawn = self.drawn_questions
		if any(row["question_name"] not in drawn for row in results):
			frappe.throw(_("Answer only the questions of your attempt."), frappe.ValidationError)
		by_question = {} if self.is_expired else {row["question_name"]: row for row in results}
		for question, answers in self.checked_answers.items():
			by_question[question] = {"question_name": question, "answer": answers}
		return [by_question[question] for question in question_names if question in by_question]


def get_open_attempt(
	quiz: str, member: str | None = None, *, for_update: bool = False
) -> LMSQuizAttempt | None:
	"""The member's open attempt at `quiz`. There is at most one: (quiz, member) is unique.
	`for_update` queues the member's own requests on their User row. A locking read on the
	(quiz, member) index would gap-lock other learners' inserts into the same quiz."""
	member = member or frappe.session.user
	if for_update:
		frappe.db.get_value("User", member, "name", for_update=True)
	name = frappe.db.get_value("LMS Quiz Attempt", {"quiz": quiz, "member": member})
	if name and for_update:
		# By primary key, so it sees an attempt another request of this member just closed.
		name = frappe.db.get_value("LMS Quiz Attempt", name, "name", for_update=True)
	return frappe.get_doc("LMS Quiz Attempt", name) if name else None


def draw_questions(quiz: dict) -> list[str]:
	"""The questions of one attempt: an AI course's pick for the caller, all in order, or
	shuffled and cut to the quiz's limit."""
	questions = frappe.get_all(
		"LMS Quiz Question",
		{"parent": quiz.name, "parenttype": "LMS Quiz"},
		pluck="question",
		order_by="idx",
	)
	picked = personal_questions(
		quiz | {"questions": [{"question": question} for question in questions]}, frappe.session.user
	)
	if picked is not None:
		return picked
	if quiz.shuffle_questions:
		secrets.SystemRandom().shuffle(questions)
		if cint(quiz.limit_questions_to):
			questions = questions[: cint(quiz.limit_questions_to)]
	return questions


# Counted when an attempt is made: opening a quiz again resumes the open one.
@rate_limit(key="quiz", limit=30, seconds=60 * 60, user_based=True)
def count_quiz_attempt() -> None:
	"""Refuse a user's 31st attempt at one quiz in an hour."""


def new_attempt(quiz: str) -> LMSQuizAttempt:
	"""Draw the caller's questions and start the clock, inside the schedule and the attempt limit."""
	details = cast(
		frappe._dict,
		frappe.db.get_value(
			"LMS Quiz",
			quiz,
			[
				"name",
				"title",
				"duration",
				"max_attempts",
				"shuffle_questions",
				"limit_questions_to",
				"drafted_for_course",
				"enable_scheduling",
				"schedule_start",
				"schedule_end",
			],
			as_dict=True,
		),
	)
	assert_within_schedule(
		details.enable_scheduling,
		details.schedule_start,
		details.schedule_end,
		label=details.title or _("This quiz"),
	)
	member = frappe.session.user
	if details.max_attempts and details.max_attempts <= frappe.db.count(
		"LMS Quiz Submission", {"quiz": quiz, "member": member}
	):
		frappe.throw(
			_("You have exceeded the maximum number of attempts ({0}) for this quiz").format(
				details.max_attempts
			),
			MaximumAttemptsExceededError,
		)
	# The counter's key. The database finds a quiz by its name in any case.
	frappe.form_dict.quiz = details.name
	count_quiz_attempt()
	minutes = cint(details.duration)
	deadline = now_datetime() + timedelta(minutes=minutes) if minutes else None
	if deadline and details.enable_scheduling and details.schedule_end:
		deadline = min(deadline, get_datetime(details.schedule_end))
	attempt = frappe.get_doc(
		{
			"doctype": "LMS Quiz Attempt",
			"quiz": quiz,
			"member": member,
			"questions": json.dumps(draw_questions(details)),
			"checked": "{}",
			"deadline": deadline,
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own attempt at a quiz checked by start_quiz_attempt
	attempt.insert(ignore_permissions=True)
	return attempt


@allow_learners
@frappe.whitelist(methods=["POST"])
def start_quiz_attempt(quiz: str) -> QuizAttemptStart | ExpiredQuizAttempt:
	"""Start or resume the caller's attempt at a quiz they may take: its questions and time left.
	An attempt whose time is up is submitted instead, with the answers checked in time, and
	its result returned. Starting another then could exceed max_attempts and roll it back."""
	if not can_access_quiz(quiz):
		frappe.throw(_("You are not authorized to take this quiz."), frappe.PermissionError)
	attempt = get_open_attempt(quiz, for_update=True)
	if attempt and attempt.is_expired:
		from lms.lms.doctype.lms_quiz.lms_quiz import record_attempt

		return {"expired_result": record_attempt(attempt, [], 0, "timer_expired", None)}
	return {**(attempt or new_attempt(quiz)).get_start_payload(), "resumed": bool(attempt)}


@allow_learners
@frappe.whitelist(methods=["POST"])
def check_answer(quiz: str, question: str, answers: list[str | None]) -> AnswerCheck:
	"""Check an answer in the caller's attempt at a quiz that shows answers, and record it:
	the first checked answer is the one that counts. The quiz's staff check without an attempt."""
	if not can_access_quiz(quiz):
		frappe.throw(_("You are not authorized to view this quiz."), frappe.PermissionError)
	is_staff = can_administer_assessment("LMS Quiz", quiz)
	if not is_staff and not frappe.get_cached_value("LMS Quiz", quiz, "show_answers"):
		frappe.throw(_("Live answer checking is not enabled for this quiz."), frappe.PermissionError)
	attempt = get_open_attempt(quiz, for_update=True)
	if attempt:
		attempt.check(question, answers)
	elif not is_staff:
		frappe.throw(_("Start the quiz before you check an answer."))
	elif not frappe.db.exists("LMS Quiz Question", {"parent": quiz, "question": question}):
		frappe.throw(_("Question not found in this quiz."), frappe.PermissionError)

	details = get_questions_by_name([question], explanations=True).get(question, {})
	if details.get("type") == "Choices":
		result = check_choice_answers(question, answers)
	else:
		result = check_input_answers(question, answers[0] if answers and answers[0] else "")
	explanations = {field: value for field, value in details.items() if field.startswith("explanation_")}
	return {"result": result, "explanations": explanations}


def on_doctype_update() -> None:
	frappe.db.add_unique("LMS Quiz Attempt", ["quiz", "member"], constraint_name="unique_quiz_member")
