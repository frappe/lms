from typing import Any

import frappe
from frappe import _

from lms.lms.access.batch import authored_batch_condition
from lms.lms.access.course import courses_authored_by
from lms.lms.learner_access import get_readable_list
from lms.lms.learner_methods import allow_learners
from lms.lms.roles import MODERATOR_ROLES, Member
from lms.sqlite import LearningSearch

# The categories the palette may narrow a search to. SQLiteSearch binds filter
# *values* but interpolates the column name, so the doctype has to come from this
# table rather than from anything the caller sent.
CATEGORY_DOCTYPES = {
	"courses": "LMS Course",
	"batches": "LMS Batch",
	"jobs": "Job Opportunity",
	"quizzes": "LMS Quiz",
	"assignments": "LMS Assignment",
	"programs": "LMS Program",
}

# Which group each doctype lands in, and the order the groups come back in.
DOCTYPE_GROUPS = {
	"LMS Course": "Courses",
	"LMS Batch": "Batches",
	"Job Opportunity": "Job Opportunities",
	"LMS Quiz": "Quizzes",
	"LMS Assignment": "Assignments",
	"LMS Program": "Programs",
}

# Batches and jobs keep their hand-written visibility rules below; a course answers to both.
PERMISSION_CHECKED_DOCTYPES = ("LMS Course", "LMS Quiz", "LMS Assignment", "LMS Program")

# What decides who sees a row. The index lags a save until the next reindex, so these are
# read from the document at search time.
CURRENT_FIELDS = {
	"LMS Course": ("published",),
	"LMS Batch": ("published",),
	"Job Opportunity": ("status", "owner"),
}

# All of an index row that a palette row draws, and so all of it that leaves the
# server. `title_only` makes frappe select the raw `content` column rather than a
# snippet of it, so an unprojected row carries a whole course description or
# assignment question — up to 100 of them per keystroke, for a UI that renders
# the title and a relative date.
RESULT_FIELDS = ("doctype", "name", "title", "modified")


@allow_learners
@frappe.whitelist(methods=["GET"])
def search_sqlite(query: str, category: str | None = None) -> list[dict]:
	"""Command palette search over what the caller may read, optionally in one category."""
	from frappe.search.sqlite_search import SQLiteSearchIndexMissingError

	if not isinstance(query, str):
		frappe.throw(_("Search query must be text."))

	filters = {}
	if category is not None:
		if not isinstance(category, str):
			frappe.throw(_("Search category must be text."))
		if category not in CATEGORY_DOCTYPES:
			frappe.throw(_("Unknown search category: {0}").format(category))
		filters["doctype"] = CATEGORY_DOCTYPES[category]

	search = LearningSearch()

	try:
		# Title only. The index matches descriptions too, so "cour" returned every
		# course whose blurb said "course" — and since a row renders its title and
		# nothing else, the reason for the match was invisible and the hit read as
		# unrelated. 53 matches across 10 titles became 6 across 4 on the dev site.
		result = search.search(query, title_only=True, filters=filters)
	except SQLiteSearchIndexMissingError:
		# The scheduler's `all` event rebuilds a missing index.
		return []

	return prepare_search_results(result)


def prepare_search_results(result: dict) -> list[dict[str, Any]]:
	groups = get_grouped_results(result)

	out = []
	for key in DOCTYPE_GROUPS.values():
		if key not in groups:
			continue
		items = remove_duplicates(groups[key])
		items.sort(key=lambda x: x.get("modified"), reverse=True)
		out.append({"title": key, "items": [as_palette_item(item) for item in items]})

	return out


def as_palette_item(row: dict[str, Any]) -> dict[str, Any]:
	return {field: row.get(field) for field in RESULT_FIELDS}


def get_grouped_results(result: dict[str, Any]) -> dict[str, Any]:
	roles = frappe.get_roles()
	rows = with_current_state([row for row in result["results"] if describes_its_own_doc(row)])
	permitted = get_permitted_names(rows)
	authored = get_authored_drafts(rows)

	groups = {}
	for r in rows:
		doctype = r["doctype"]
		group = DOCTYPE_GROUPS.get(doctype)
		if not group or not is_visible(r, doctype, roles, permitted, authored):
			continue
		groups.setdefault(group, []).append(r)
	return groups


def with_current_state(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
	"""`rows` with the fields in CURRENT_FIELDS read now; a row whose document is gone drops out."""
	current = {}
	for doctype, fields in CURRENT_FIELDS.items():
		names = [row["name"] for row in rows if row["doctype"] == doctype]
		if names:
			documents = frappe.get_all(doctype, filters={"name": ("in", names)}, fields=["name", *fields])
			current[doctype] = {document.name: document for document in documents}
	return [
		{**row, **current[row["doctype"]][row["name"]]}
		for row in rows
		if row["doctype"] not in current or row["name"] in current[row["doctype"]]
	]


def describes_its_own_doc(row: dict[str, Any]) -> bool:
	"""Whether an index row still stands for the document it names.

	Course Instructor rows used to be indexed and then rewritten to look like
	their parent course, which left `id` naming the child row while `doctype`
	and `name` named the course. They stopped being indexed, but every
	`learning.db` built before that still holds them, frozen at whatever
	`published` said when they were written — and `remove_duplicates` runs after
	the visibility check, so an unpublished course kept surfacing through its
	stale twin. `remove_doc` deletes by `LMS Course:<name>` and never reaches
	one, so they outlive the course itself until the index is rebuilt.
	"""
	return row.get("id") == f"{row.get('doctype')}:{row.get('name')}"


def is_visible(
	row: dict[str, Any],
	doctype: str,
	roles: list[str],
	permitted: dict,
	authored: dict[str, set] | None = None,
) -> bool:
	drafts = (authored or {}).get(doctype, ())
	is_permitted = row.get("name") in permitted.get(doctype, ())
	if doctype == "LMS Course":
		return is_permitted and can_access_course(row, drafts)
	if doctype == "LMS Batch":
		return can_access_batch(row, drafts)
	if doctype == "Job Opportunity":
		return can_access_job(row, roles)
	return is_permitted


def get_permitted_names(rows: list) -> dict[str, set]:
	"""Names the session user may read, one query per doctype rather than one per row.

	Going through get_readable_list means the doctype's own role permissions decide, and a
	permission_query_conditions hook still applies — LMS Program registers one.
	A user with no read access to the doctype at all raises, which is that user
	seeing none of it, not the whole search failing.
	"""
	wanted = {}
	for row in rows:
		if row["doctype"] in PERMISSION_CHECKED_DOCTYPES:
			wanted.setdefault(row["doctype"], set()).add(row["name"])

	permitted = {}
	for doctype, names in wanted.items():
		try:
			permitted[doctype] = set(
				get_readable_list(
					doctype,
					filters={"name": ("in", list(names))},
					pluck="name",
					limit_page_length=0,
				)
			)
		except frappe.PermissionError:
			permitted[doctype] = set()
	# Staff read only the programs they author, but the page of a published one is open to them.
	if (programs := wanted.get("LMS Program")) and Member().is_staff:
		filters = {"name": ("in", list(programs)), "published": 1}
		permitted["LMS Program"].update(frappe.get_all("LMS Program", filters, pluck="name"))
	return permitted


def get_authored_drafts(rows: list) -> dict[str, set]:
	"""Unpublished courses and batches the session user authors, one query per
	doctype rather than a can_edit_* read per row on every keystroke."""
	drafts = {}
	for row in rows:
		if row["doctype"] in ("LMS Course", "LMS Batch") and not row.get("published"):
			drafts.setdefault(row["doctype"], set()).add(row["name"])

	user = frappe.session.user
	authored = {}
	if courses := drafts.get("LMS Course"):
		authored["LMS Course"] = courses_authored_by(user, courses)
	if batches := drafts.get("LMS Batch"):
		authored["LMS Batch"] = get_authored_batches(batches, user)
	return authored


def get_authored_batches(names: set[str], user: str) -> set:
	"""The set form of is_batch_staff."""
	if Member(user).is_moderator:
		return set(names)
	batch = frappe.qb.DocType("LMS Batch")
	return set(
		frappe.qb.from_(batch)
		.select(batch.name)
		.where(batch.name.isin(list(names)) & authored_batch_condition(batch.name, user))
		.run(pluck=True)
	)


def remove_duplicates(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
	seen = set()
	unique_items = []
	for item in items:
		if item["name"] not in seen:
			seen.add(item["name"])
			unique_items.append(item)
	return unique_items


def can_access_course(course: dict[str, Any], authored: set | tuple) -> bool:
	if course.get("published"):
		return True
	# A draft is authoring-only: holding LMS Instructor is not authoring this one.
	return course.get("name") in authored


def can_access_batch(batch: dict[str, Any], authored: set) -> bool:
	return bool(batch.get("published")) or batch.get("name") in authored


def can_access_job(job: dict[str, str], roles: list[str]) -> bool:
	if not set(roles).isdisjoint(MODERATOR_ROLES):
		return True
	return job.get("status") == "Open" or job.get("owner") == frappe.session.user
