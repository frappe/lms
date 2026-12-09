# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

import html
import json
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
	convert_utc_to_system_timezone,
	cstr,
	escape_html,
	get_datetime,
	now_datetime,
	strip_html_tags,
)
from frappe.utils.file_manager import safe_b64decode
from frappe.utils.html_utils import sanitize_html

# fuzzywuzzy warns on import unless python-Levenshtein is installed. That
# package scores differently from difflib and would change which answers pass.
with warnings.catch_warnings():
	warnings.filterwarnings("ignore", message="Using slow pure-python SequenceMatcher")
	from fuzzywuzzy import fuzz

from lms.lms.access.assessment import assessment_has_permission, assessment_query_conditions
from lms.lms.access.sharing import ShareableAssessment
from lms.lms.access.submission import can_review_submission
from lms.lms.doctype.course_lesson.course_lesson import (
	get_lesson_course,
	save_progress,
)
from lms.lms.doctype.lms_content_author.lms_content_author import AuthoredDocument
from lms.lms.doctype.lms_question.lms_question import (
	QUESTION_CORRECTNESS_FIELDS,
	QUESTION_OPTION_FIELDS,
	QUESTION_POSSIBILITY_FIELDS,
)
from lms.lms.doctype.lms_quiz_attempt.lms_quiz_attempt import get_open_attempt
from lms.lms.lesson_assessments import RenamableAssessment
from lms.lms.roles import Member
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

# Quiz answers may embed inline images as data: URIs. Only raster image types are
# permitted. A data: URI with an active-document extension (.xhtml, .xsl, .html,
# .js, …) would otherwise be written to the public /files/ dir and served inline,
# enabling stored XSS on the LMS origin. SVG is excluded (script-bearing).
ALLOWED_DATAURL_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp"}

VIOLATION_EVENT_TYPES = {
	"tab_switch",
	"no_face",
	"multiple_faces",
	"focus_loss",
	"camera_disconnect",
	"fullscreen_exit",
}
SUBMISSION_REASONS = {"manual", "timer_expired", "max_violations", "browser_closed", "left_page"}
# One attempt cannot plausibly produce more proctoring events than this; the rest is a flood.
MAX_VIOLATION_EVENTS = 500
# Proctoring frames are ~320px JPEGs, so a frame past this is not a frame. Held as a
# data: URI length because that is the form it arrives in, and rejecting it before the
# base64 is decoded is what keeps a hostile payload cheap.
MAX_VIOLATION_FRAME_CHARS = 400_000
MAX_VIOLATION_FRAME_BYTES = 250 * 1024
# Per attempt, not per event: an attempt that trips two hundred times does not need two
# hundred stills to show what happened.
MAX_VIOLATION_FRAMES = 40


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


def _parse_json_arg(raw, label):
	"""Parse a client-supplied JSON-string argument, raising a clean error (not a 500)."""
	try:
		return json.loads(raw)
	except (TypeError, ValueError):
		frappe.throw(_("Invalid {0} submitted.").format(label), frappe.ValidationError)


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


def _build_proctoring_record(
	quiz_details: dict,
	violation_count: int,
	submission_reason: str,
	violation_events: str | None,
) -> dict:
	"""Decide what proctoring evidence is actually stored for a submission.

	Every field here is reported by the learner's own browser, so the fields are checked against
	each other rather than believed one at a time. The event log is treated as the record and the
	stored count is derived from it, so a learner cannot log five tab switches and report zero,
	nor inflate a count past the events behind it. A caller that sends no event list at all (the
	pagehide beacon) keeps its reported count — there is nothing to derive from — but still cannot
	claim a reason its count does not support.

	What cross-checking cannot do is catch a client that reports nothing. An empty event list with
	a zero count is indistinguishable from an attempt that had nothing to report, and no rule here
	can separate them while the browser is the only witness — tightening one field only moves
	which field a tampered client has to lie about. So a clean log is the absence of evidence, not
	evidence of absence. Making silence itself suspicious takes a client that checks in on a
	schedule, so that a gap in the trail is the finding.
	"""
	reason = submission_reason if submission_reason in SUBMISSION_REASONS else "manual"

	if not quiz_details.enable_proctoring:
		# Nothing was being watched, so there is no evidence to keep whatever the client sent.
		return {
			"violation_count": 0,
			"submission_reason": "manual" if reason == "max_violations" else reason,
			"events": [],
		}

	events = _normalise_violation_events(violation_events)
	if violation_events:
		count = sum(1 for event in events if event["severity"] == "violation")
	else:
		count = cint(violation_count)

	max_violations = cint(quiz_details.max_violations)
	# The count is the evidence; make the reason agree with it in both directions.
	if max_violations and count >= max_violations:
		reason = "max_violations"
	elif reason == "max_violations":
		reason = "manual"

	return {"violation_count": count, "submission_reason": reason, "events": events}


def _normalise_violation_events(raw_events: str | None) -> list[dict]:
	"""Coerce the client's event list into rows we are willing to store: a known event type, a
	known severity, and a timestamp that cannot be in the future."""
	if not raw_events:
		return []

	events = _parse_json_arg(raw_events, _("violation events"))
	if not isinstance(events, list):
		frappe.throw(_("Invalid violation events submitted."), frappe.ValidationError)

	received_at = now_datetime()
	normalised = []
	for event in events[:MAX_VIOLATION_EVENTS]:
		if not isinstance(event, dict):
			continue
		event_type = event.get("eventType") or event.get("event_type")
		if event_type not in VIOLATION_EVENT_TYPES:
			continue
		severity = event.get("severity")
		normalised.append(
			{
				"event_type": event_type,
				"severity": severity if severity in ("violation", "warning") else "violation",
				"timestamp": _violation_event_timestamp(event.get("timestamp"), received_at),
				"frame": _violation_event_frame(event.get("frame")),
			}
		)
	return normalised


def _violation_event_frame(raw_frame):
	"""Keep the camera still only if it is plausibly one. Anything else is dropped rather than
	thrown for: the frame is supporting evidence, and losing it must not cost the submission."""
	if not isinstance(raw_frame, str):
		return None
	if not raw_frame.startswith("data:image/"):
		return None
	if len(raw_frame) > MAX_VIOLATION_FRAME_CHARS:
		return None
	return raw_frame


def _violation_event_timestamp(raw_timestamp, received_at):
	"""JS sends Date.toISOString(), which is always UTC — store it in the site's timezone so the
	instructor's activity table reads in the same clock as every other date on the page. A stamp
	we cannot parse, or one from a client clock running ahead of ours, becomes the receive time."""
	if not raw_timestamp:
		return received_at
	try:
		timestamp = convert_utc_to_system_timezone(get_datetime(raw_timestamp)).replace(tzinfo=None)
	except Exception:
		return received_at
	return received_at if not timestamp or timestamp > received_at else timestamp


def _save_violation_events(submission_name: str, events: list[dict]):
	"""Best effort. The graded submission is already saved and carries the headline
	violation_count, so losing the detail log must not fail the learner's submission."""
	if not events:
		return

	user = frappe.session.user
	now = now_datetime()
	# Names are ours to choose, so they are kept: the camera stills are attached to these
	# rows afterwards, and bulk_insert hands nothing back to attach them to.
	names = [frappe.generate_hash(length=10) for _ in events]
	rows = [
		(
			name,
			now,  # creation
			now,  # modified
			user,  # modified_by
			user,  # owner
			0,  # docstatus
			0,  # idx
			submission_name,  # quiz_submission
			event["event_type"],
			event["severity"],
			event["timestamp"],
		)
		for name, event in zip(names, events, strict=True)
	]
	try:
		frappe.db.bulk_insert(
			"LMS Quiz Violation Log",
			fields=[
				"name",
				"creation",
				"modified",
				"modified_by",
				"owner",
				"docstatus",
				"idx",
				"quiz_submission",
				"event_type",
				"severity",
				"timestamp",
			],
			values=rows,
		)
	except Exception:
		frappe.log_error(title=f"Could not save quiz violation events for {submission_name}")
		return

	_attach_violation_frames(names, events)


def _attach_violation_frames(names: list[str], events: list[dict]):
	"""Store each camera still as a private File hung off its own log row, so a frame is
	reachable only through the row it belongs to and inherits that row's audience.

	Best effort for the same reason as the log itself: a frame that will not decode is not
	worth failing a graded submission over."""
	saved = 0
	for name, event in zip(names, events, strict=True):
		if saved >= MAX_VIOLATION_FRAMES:
			break
		if not event.get("frame"):
			continue
		try:
			if _save_violation_frame(name, event["frame"]):
				saved += 1
		except Exception:
			frappe.log_error(title=f"Could not save proctoring frame for {name}")


def _save_violation_frame(log_name: str, data_url: str) -> bool:
	"""Decode one data: URI onto a private File attached to log_name. Returns whether it
	was stored."""
	headers, separator, content = data_url.partition(",")
	if not separator or not content:
		return False

	mimetype = headers.split("data:", 1)[1].split(";", 1)[0]
	if not mimetype.lower().startswith("image/"):
		return False

	try:
		decoded = safe_b64decode(content.encode("utf-8"))
	except BinasciiError:
		return False
	if not decoded or len(decoded) > MAX_VIOLATION_FRAME_BYTES:
		return False

	filename = get_random_filename(content_type=mimetype)
	# Same allowlist the answer images use: an active-document extension here would be
	# written under /files/ and served inline.
	if os.path.splitext(filename)[1].lower() not in ALLOWED_DATAURL_IMAGE_EXTENSIONS:
		return False

	# The learner is writing evidence against their own attempt: File checks write on the
	# doctype it is attached to, and a student holds nothing on LMS Quiz Violation Log; its
	# reviewers only read it. Without the bypass the attachment fails for exactly the
	# person it is meant to record. The row it hangs off was created by this same call chain a
	# moment earlier, and the frame reaches nobody the row does not.
	# nosemgrep: lms-unjustified-ignore-permissions - proctoring evidence written by the learner it records
	frappe.get_doc(
		{
			"doctype": "File",
			"file_name": filename,
			"content": decoded,
			"decode": False,
			"is_private": 1,
			"attached_to_doctype": "LMS Quiz Violation Log",
			"attached_to_name": log_name,
		}
	).insert(ignore_permissions=True)
	return True


class ViolationLogRow(TypedDict):
	name: str
	event_type: str
	severity: str
	timestamp: str | None
	frame: str | None


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_quiz_violation_logs(submission: str) -> list[ViolationLogRow]:
	"""A quiz submission's proctoring log with each event's camera frame. For the learner
	who took it, and its reviewers."""
	stored = frappe.db.get_value(
		"LMS Quiz Submission", submission, ["member", "quiz", "course", "batch"], as_dict=True
	)
	if not stored:
		frappe.throw(_("Invalid submission."), frappe.ValidationError)
	query = {
		"filters": {"quiz_submission": submission},
		"fields": ["name", "event_type", "severity", "timestamp"],
		"order_by": "timestamp asc",
	}
	if stored.member == frappe.session.user:
		# The learner reads their own log; they hold no DocPerm on it (learner_access.py).
		# nosemgrep: lms-unjustified-ignore-permissions - the caller is the submission's own member
		logs = frappe.get_all("LMS Quiz Violation Log", **query)
	else:
		frappe.has_permission("LMS Quiz Violation Log", "read", throw=True)
		if not can_review_submission("LMS Quiz Submission", stored):
			frappe.throw(_("Insufficient Permission"), frappe.PermissionError)
		logs = frappe.get_list("LMS Quiz Violation Log", **query)
	_attach_frame_urls(logs)
	return logs


def _attach_frame_urls(logs: list[dict]):
	"""Fold each row's camera still onto the row, in one query. Every row given was read
	through get_list, so its frame is the caller's to see."""
	if not logs:
		return

	# nosemgrep: lms-unjustified-ignore-permissions - the rows these hang off were authorised above
	frames = frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": "LMS Quiz Violation Log",
			"attached_to_name": ("in", [log["name"] for log in logs]),
		},
		fields=["attached_to_name", "file_url"],
		ignore_permissions=True,
	)
	by_log = {frame["attached_to_name"]: frame["file_url"] for frame in frames}
	for log in logs:
		log["frame"] = by_log.get(log["name"])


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


@frappe.whitelist(methods=["GET", "POST"])
def get_question_meta(questions: str | list):
	"""Return {question_name: {quizzes, type, multiple}} for the authoring UI.

	`multiple` comes from LMS Question because the quiz's own child row has no such
	column, so a collapsed card reading the row alone badges every multiple choice
	question as single until it is opened.
	"""
	if not (Member().is_moderator or Member().is_course_creator):
		frappe.throw(_("You are not permitted to read question details."), frappe.PermissionError)

	if isinstance(questions, str):
		try:
			questions = json.loads(questions)
		except (ValueError, TypeError):
			frappe.throw(_("questions must be a JSON list of question names."))
	if not isinstance(questions, list):
		frappe.throw(_("questions must be a list."))
	questions = [q for q in questions if isinstance(q, str) and q]
	if not questions:
		return {}

	QQ = frappe.qb.DocType("LMS Quiz Question")
	rows = (
		frappe.qb.from_(QQ)
		.select(QQ.question, QQ.parent)
		.where(QQ.question.isin(questions))
		.where(QQ.parenttype == "LMS Quiz")
	).run(as_dict=True)

	seen = {}
	for row in rows:
		seen.setdefault(row.question, set()).add(row.parent)

	meta = {}
	# get_list: only questions the caller may read (lms_question.has_permission).
	for question in frappe.get_list(
		"LMS Question", filters={"name": ["in", questions]}, fields=["name", "type", "multiple"]
	):
		meta[question["name"]] = {
			"quizzes": len(seen.get(question["name"], ())),
			"type": question["type"],
			"multiple": cint(question["multiple"]),
		}
	return meta


QUESTION_BANK_TYPES = ("Choices", "User Input", "Open Ended")


def _name_list(value):
	"""Coerce a whitelisted list argument, which may arrive as a JSON string."""
	if isinstance(value, str):
		# parse_json raises on anything that is not JSON, and a filter narrowing the
		# bank is not worth a 500: an unreadable one narrows nothing.
		try:
			value = frappe.parse_json(value)
		except Exception:
			return []
	if not isinstance(value, list):
		return []
	return [item for item in value if isinstance(item, str) and item]


@frappe.whitelist(methods=["GET", "POST"])
def get_question_bank(
	quiz: str | None = None,
	search: str | None = None,
	question_type: str | None = None,
	exclude: list | str | None = None,
	allowed_types: list | str | None = None,
):
	"""List reusable LMS Questions for the bank picker, flagged for `quiz`."""
	if not (Member().is_moderator or Member().is_course_creator):
		frappe.throw(_("You are not permitted to access the question bank."), frappe.PermissionError)

	filters = {}
	# The types this quiz can still take. Applied here rather than after the fact: one
	# page is all the picker gets, so a quiz holding the 100 most recently modified
	# questions drew an empty bank with hundreds left to choose from.
	offered = [t for t in _name_list(allowed_types) if t in QUESTION_BANK_TYPES]
	if question_type in QUESTION_BANK_TYPES:
		# Intersected, never replaced. A type the quiz cannot take has nothing to
		# offer, and answering with rows the picker then drops reads as a bug.
		if offered and question_type not in offered:
			return []
		filters["type"] = question_type
	elif offered:
		filters["type"] = ["in", offered]

	# Same reason. The caller knows which questions the quiz holds, including the rows
	# staged this session that no saved quiz row accounts for yet.
	excluded = _name_list(exclude)
	if excluded:
		filters["name"] = ["not in", excluded]

	or_filters = None
	if search and isinstance(search, str):
		like = f"%{search.strip()}%"
		or_filters = {"question": ["like", like], "name": ["like", like]}

	# get_list: the bank offers only questions the caller may read.
	questions = frappe.get_list(
		"LMS Question",
		filters=filters,
		or_filters=or_filters,
		fields=["name", "question", "type", "multiple", "marks"],
		order_by="modified desc",
		limit_page_length=100,
	)
	if not questions:
		return []

	in_quiz = set()
	if quiz and isinstance(quiz, str):
		in_quiz = set(
			frappe.get_all(
				"LMS Quiz Question",
				filters={"parent": quiz, "parenttype": "LMS Quiz"},
				pluck="question",
			)
		)

	# Marks belong to the question now. A quiz's own row can still carry a different
	# number, but the bank offers the question's, which is what a new row starts on.
	for q in questions:
		q["already_in_quiz"] = q["name"] in in_quiz
		# cint, not `or 1`: a question deliberately worth 0 marks (the field is
		# non_negative, not > 0) would otherwise be offered to the quiz as worth 1.
		q["default_marks"] = cint(q["marks"]) if q.get("marks") is not None else 1
	return questions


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
