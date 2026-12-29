from collections import defaultdict

import frappe
from frappe.query_builder.functions import Coalesce

from lms.lms.access.assessment_placements import course_placements, running_batches
from lms.lms.access.submission import SUBMISSION_ASSESSMENT_FIELDS

CHUNK_SIZE = 1000


def execute() -> None:
	"""Store on every submission the course and batch its reviewers are found through,
	resolved as get_submission_scope does. A stored course or batch that does not resolve
	is kept: a stale one reaches no reviewer, and clearing it would lose history."""
	for doctype in SUBMISSION_ASSESSMENT_FIELDS:
		backfill(doctype)


def backfill(doctype: str) -> None:
	assessment_doctype, field = SUBMISSION_ASSESSMENT_FIELDS[doctype]
	placements = {}
	last_name = ""
	while rows := frappe.get_all(
		doctype,
		filters={"name": (">", last_name)},
		fields=["name", "member", field, "course"],
		order_by="name asc",
		limit=CHUNK_SIZE,
	):
		last_name = rows[-1].name
		members = list({row.member for row in rows})
		in_courses = get_enrolments("LMS Enrollment", "course", members)
		in_batches = get_enrolments("LMS Batch Enrollment", "batch", members)
		scopes = defaultdict(list)
		for row in rows:
			assessment = row.get(field)
			if assessment not in placements:
				placements[assessment] = (
					set(course_placements(assessment_doctype, assessment)),
					set(running_batches(assessment_doctype, assessment)),
				)
			courses, batches = placements[assessment]
			course = pick(row.member, courses, in_courses, preferred=row.course)
			scopes[(course, pick(row.member, batches, in_batches))].append(row.name)
		for (course, batch), names in scopes.items():
			table = frappe.qb.DocType(doctype)
			frappe.qb.update(table).set(table.course, Coalesce(course, table.course)).set(
				table.batch, Coalesce(batch, table.batch)
			).where(table.name.isin(names)).run()


def get_enrolments(doctype: str, field: str, members: list) -> dict[tuple, int]:
	"""Each member and what they are enrolled in, numbered from the earliest."""
	rows = frappe.get_all(
		doctype,
		{"member": ("in", members)},
		["member", field],
		order_by="creation asc, name asc",
		as_list=True,
	)
	return {tuple(row): place for place, row in enumerate(rows)}


def pick(member: str, candidates: set, enrolled: dict, preferred: str | None = None) -> str | None:
	"""`preferred` if `member` is enrolled in it among `candidates`, else the earliest such."""
	choices = sorted(
		(name for name in candidates if (member, name) in enrolled),
		key=lambda name: enrolled[(member, name)],
	)
	return preferred if preferred in choices else next(iter(choices), None)
