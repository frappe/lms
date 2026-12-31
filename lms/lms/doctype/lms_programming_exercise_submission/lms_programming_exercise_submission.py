# Copyright (c) 2025, Frappe and contributors
# For license information, please see license.txt

from typing import TypedDict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from frappe.utils import cstr

from lms.lms.access.assessment import can_access_assessment, can_administer_assessment
from lms.lms.access.submission import (
	assessment_submission_has_permission,
	set_submission_scope,
	submission_query_conditions,
)
from lms.lms.code_runner import code_to_store, refuse_paused_runs, run_test_cases
from lms.lms.learner_access import can_read
from lms.lms.learner_methods import allow_learners

LIST_FIELDS = ("name", "exercise", "exercise_title", "member_name", "member_image", "status", "modified")


class LMSProgrammingExerciseSubmission(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lms_test_case_submission.lms_test_case_submission import LMSTestCaseSubmission

		batch: DF.Link | None
		code: DF.Code
		course: DF.Link | None
		exercise: DF.Link
		exercise_title: DF.Data | None
		full_code: DF.Check
		member: DF.Link
		member_image: DF.Attach | None
		member_name: DF.Data | None
		status: DF.Literal["", "Passed", "Failed"]
		test_cases: DF.Table[LMSTestCaseSubmission]
	# end: auto-generated types

	def before_insert(self) -> None:
		set_submission_scope(self)

	def validate(self) -> None:
		"""The verdict and the code it was scored on come from record_run, never a request."""
		before = self.get_doc_before_save()
		unrun = before.get_verdict() if before else ("", self.code or "", [])
		if not self.flags.recorded_run and self.get_verdict() != unrun:
			frappe.throw(
				_("A run on the code runner sets the status, test cases and code."), frappe.PermissionError
			)

	def get_verdict(self) -> tuple:
		rows = [(row.input, row.output, row.expected_output, row.status) for row in self.test_cases]
		return (self.status or "", self.code or "", rows)

	def record_run(self, rows: list[dict], code: str) -> None:
		"""Store a run the server made and scored: its rows, status and code."""
		self.flags.recorded_run = True
		self.set("test_cases", rows)
		self.status = "Passed" if rows and all(row["status"] == "Passed" for row in rows) else "Failed"
		self.code = code


class ExerciseCase(TypedDict):
	idx: int
	input: str | None
	hidden: int
	expected_output: str | None


class ExercisePayload(TypedDict):
	name: str
	title: str
	language: str
	problem_statement: str | None
	starter_code: str | None
	test_cases: list[ExerciseCase]


class ScoredCase(ExerciseCase):
	status: str
	output: str


def get_readable_exercise(exercise: str) -> Document:
	"""The learner path: enrolled staff open it here too, not only through REST."""
	doctype = "LMS Programming Exercise"
	# A missing name answers as a forbidden one, so names cannot be probed.
	if not frappe.db.exists(doctype, exercise) or not can_access_assessment(doctype, exercise):
		raise frappe.PermissionError
	return frappe.get_doc(doctype, exercise)


def is_exercise_staff(exercise: str) -> bool:
	"""Whether the caller works on this exercise, and so may see its hidden answers."""
	return can_administer_assessment("LMS Programming Exercise", exercise)


def redact_expected(case: Document, staff: bool) -> str | None:
	"""A hidden case's answer goes to the exercise's staff only."""
	return None if case.hidden and not staff else case.expected_output


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_exercise(exercise: str) -> ExercisePayload:
	"""An exercise the caller may open, with hidden cases' expected output blanked unless
	they work on it."""
	doc = get_readable_exercise(exercise)
	staff = is_exercise_staff(exercise)
	return {
		"name": doc.name,
		"title": doc.title,
		"language": doc.language,
		"problem_statement": doc.problem_statement,
		"starter_code": doc.starter_code,
		"test_cases": [
			{
				"idx": case.idx,
				"input": case.input,
				"hidden": case.hidden,
				"expected_output": redact_expected(case, staff),
			}
			for case in doc.test_cases
		],
	}


@allow_learners
@frappe.whitelist(methods=["POST"])
@frappe.read_only()
@rate_limit(limit=300, seconds=60 * 60, user_based=True)
def score_outputs(exercise: str, outputs: list) -> list[ScoredCase]:
	"""Score the outputs of a run made in the browser, one per test case, without storing it.
	For anyone who may open the exercise; rate limited, as it tells pass or fail per case."""
	refuse_paused_runs()
	return get_scored_cases(get_readable_exercise(exercise), outputs)


def get_scored_cases(doc: Document, outputs: list) -> list[ScoredCase]:
	if len(outputs) != len(doc.test_cases):
		frappe.throw(_("Expected {0} outputs, got {1}").format(len(doc.test_cases), len(outputs)))
	staff = is_exercise_staff(doc.name)
	return [
		{
			"idx": case.idx,
			"input": case.input,
			"hidden": case.hidden,
			"status": "Passed" if cstr(output).strip() == cstr(case.expected_output).strip() else "Failed",
			"output": cstr(output).strip(),
			"expected_output": redact_expected(case, staff),
		}
		for case, output in zip(doc.test_cases, outputs, strict=True)
	]


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60, user_based=True)
def submit_exercise(exercise: str, code: str) -> str:
	"""Run the caller's code on the code runner against every test case, and store the
	verdict as their submission to the exercise. Returns the submission's name."""
	refuse_paused_runs()
	doc = get_readable_exercise(exercise)
	scored = get_scored_cases(doc, run_test_cases(doc.language, code, doc.test_cases))
	rows = [
		{field: row[field] for field in ("input", "output", "expected_output", "status")} for row in scored
	]
	stored_code = code_to_store(doc.language, doc.starter_code, code)

	member = frappe.session.user
	name = frappe.db.get_value(
		"LMS Programming Exercise Submission", {"exercise": exercise, "member": member}
	)
	submission = (
		frappe.get_doc("LMS Programming Exercise Submission", name)
		if name
		else frappe.new_doc("LMS Programming Exercise Submission", exercise=exercise, member=member)
	)
	submission.record_run(rows, stored_code)
	# Nothing stripped: tells the page not to add the boilerplate back on load.
	submission.full_code = stored_code == code
	# nosemgrep: lms-unjustified-ignore-permissions - the caller's own row, graded on the server just above; learners hold no DocPerm
	submission.save(ignore_permissions=True)
	return submission.name


# email-ids: learners may read their submissions through REST again once no user ID is an email.
@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_submission(name: str) -> dict:
	"""A submission the caller may read: their own, or one they review."""
	# A missing name answers as a forbidden one, so names cannot be probed.
	if not frappe.db.exists("LMS Programming Exercise Submission", name) or not can_read(
		"LMS Programming Exercise Submission", name
	):
		frappe.throw(_("You cannot read this submission."), frappe.PermissionError)
	doc = frappe.get_doc("LMS Programming Exercise Submission", name)
	return {
		**{
			field: doc.get(field)
			for field in ("name", "exercise", "member_name", "status", "code", "full_code")
		},
		# email-ids: reviewers may get `member` again once no user ID is an email.
		"username": frappe.db.get_value("User", doc.member, "username"),
		"test_cases": [
			{field: row.get(field) for field in ("input", "output", "expected_output", "status")}
			for row in doc.test_cases
		],
	}


@allow_learners
@frappe.whitelist(methods=["GET"])
def get_own_submission(exercise: str) -> str | None:
	"""The name of the caller's submission to `exercise`."""
	return frappe.db.get_value(
		"LMS Programming Exercise Submission", {"exercise": exercise, "member": frappe.session.user}
	)


@allow_learners
@frappe.whitelist(methods=["POST"])
def get_own_submissions(
	filters: dict | None = None, limit_start: int = 0, limit_page_length: int = 24
) -> list[dict]:
	"""A page of the caller's submissions, newest first, filtered by exercise or status."""
	return frappe.get_all(
		"LMS Programming Exercise Submission",
		own_filters(filters),
		LIST_FIELDS,
		order_by="modified desc",
		start=limit_start,
		page_length=limit_page_length,
	)


@allow_learners
@frappe.whitelist(methods=["POST"])
def get_own_submission_count(filters: dict | None = None) -> int:
	"""The count get_own_submissions pages through."""
	return frappe.db.count("LMS Programming Exercise Submission", own_filters(filters))


def own_filters(filters: dict | None) -> dict:
	"""`filters` narrowed to the exercise and status keys, on the caller's own rows."""
	filters = {key: value for key, value in (filters or {}).items() if key in ("exercise", "status")}
	return {**filters, "member": frappe.session.user}


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	return assessment_submission_has_permission(doc, ptype, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	return submission_query_conditions("LMS Programming Exercise Submission", user)
