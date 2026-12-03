"""Make it mine: a new AI course drafted from the example course setup made, with the same kinds of
lessons, about the admin's own topic, and from the example batch, a draft batch that runs it. The
examples stay as they are."""

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, getdate

from lms.lms.ai import course_plan, learner, material

# The settings an admin sets on the course's Settings tab, carried over from the example.
SETTINGS = (
	"tutor_first",
	"key_ideas",
	"check_questions",
	"require_passing_score",
	"passing_score",
	"require_acknowledgement",
)

# A plan activity, by the block its lesson carries.
ACTIVITY_TYPES = {"lumi": "Lesson", "scenario": "Scenario", "roleplay": "Role-play"}


def make_mine(example: str, goal: str, file_url: str | None = None) -> str:
	"""Start the new course. With a file, the plan waits until the file is read; see `state`."""
	goal = (goal or "").strip()
	if not goal:
		frappe.throw(_("Say what your learners should be able to do."), title=_("Nothing to Build From"))
	name = course_plan.create(None, goal)
	values = {field: frappe.db.get_value("LMS Course", example, field) for field in SETTINGS}
	values["ai_notes"] = shape_note(example)
	frappe.db.set_value("LMS Course", name, values)
	if file_url:
		material.add_sources(name, [file_url])
	else:
		course_plan.draft(name)
	return name


# A new batch is called this until its course has a title to lend it.
UNTITLED_BATCH = "Untitled batch"

# What the new batch keeps from the example: how it runs, not who is in it.
BATCH_SETTINGS = ("start_time", "end_time", "timezone", "seat_count", "medium")


def make_batch_mine(example_batch: str, example_course: str, goal: str, file_url: str | None = None) -> dict:
	"""A new course like `make_mine`, and a draft batch that runs it on the example's schedule,
	starting next Monday."""
	course = make_mine(example_course, goal, file_url)
	example = frappe.db.get_value(
		"LMS Batch", example_batch, [*BATCH_SETTINGS, "start_date", "end_date"], as_dict=True
	)
	today = getdate()
	start = add_days(today, 7 - today.weekday())
	batch = frappe.get_doc(
		{
			"doctype": "LMS Batch",
			"title": UNTITLED_BATCH,
			"description": goal.strip(),
			"batch_details": f"<p>{frappe.utils.escape_html(goal.strip())}</p>",
			"start_date": start,
			"end_date": add_days(start, max(date_diff(example.end_date, example.start_date), 1)),
			**{field: example.get(field) for field in BATCH_SETTINGS},
			"published": 0,
			"instructors": [{"instructor": frappe.session.user}],
			"courses": [{"course": course}],
		}
	).insert()
	return {"course": course, "batch": batch.name}


def shape_note(example: str) -> str:
	"""Tell the drafter to keep the example's kinds of lessons, in its order."""
	outline = learner.Outline(example)
	kinds = []
	for lesson in outline.lessons:
		kind = outline.kind(lesson.name)
		if kind in ACTIVITY_TYPES:
			kinds.append(ACTIVITY_TYPES[kind])
		elif outline.quiz(lesson.name):
			kinds.append("Check")
	return f"Plan exactly these activities, in this order: {', '.join(kinds)}."


def state(course: str, batch: str | None = None) -> dict:
	"""Where the new course is: reading the file, drafting, ready, or stopped with an error. Once
	the file is read, this starts the draft; once the course has its title, `batch` takes it."""
	doc = frappe.db.get_value(
		"LMS Course", course, ["title", "ai_status", "drafting_session", "draft_error"], as_dict=True
	)
	if material.is_reading(course):
		return {"status": "Reading", "title": doc.title}
	if not doc.drafting_session and not doc.draft_error and doc.ai_status != "Ready":
		course_plan.draft(course)
		return {"status": "Drafting", "title": doc.title}
	drafting = course_plan.drafting_state(course)
	title = frappe.db.get_value("LMS Course", course, "title")
	if batch and drafting.status == "Ready" and title != course_plan.UNTITLED:
		if frappe.db.get_value("LMS Batch", batch, "title") == UNTITLED_BATCH:
			frappe.db.set_value("LMS Batch", batch, "title", title)
	return {"status": drafting.status, "title": title, "error": drafting.draft_error}
