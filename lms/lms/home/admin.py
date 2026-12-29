"""The home of someone who runs courses and batches."""

from typing import Any

import frappe
from frappe import _
from frappe.utils import add_days, getdate, nowdate, pretty_date

from lms.lms.access.course import can_access_course
from lms.lms.batches.details import BATCH_CARD_FIELDS, get_batch_card_details, get_learner_counts
from lms.lms.course_details import build_course_cards
from lms.lms.home.learner import _when, get_next_class_dates
from lms.lms.people import EDITOR, is_eligible
from lms.lms.roles import Member
from lms.lms.student_view import STAFF_MEMBER_TYPE
from lms.lms.telemetry import demo_batch, demo_course


@frappe.whitelist(methods=["GET"])
def admin_home() -> dict:
	"""The caller's own courses and batches, newest change first, with the draft they touched last.
	Someone who runs Learning but teaches nothing sees the site's latest instead (`scope` "site"),
	so a site with courses never greets its admin as if it were empty."""
	user = frappe.session.user
	if user == "Guest":
		return {"items": [], "resume": None}
	items = [*_course_items(_taught_by(user, "LMS Course")), *_batch_items(_taught_by(user, "LMS Batch"))]
	scope = "own"
	if not any(not item["example"] for item in items) and Member(user).is_moderator:
		site = [*_course_items(_latest("LMS Course")), *_batch_items(_latest("LMS Batch"))]
		if any(not item["example"] for item in site):
			examples = {item["name"] for item in items}
			items = [item for item in site if item["name"] not in examples] + items
			scope = "site"
	# Their own work first, newest change first; the examples setup made come after it.
	items.sort(key=lambda item: item["modified"], reverse=True)
	items.sort(key=lambda item: item["example"])
	drafts = [item for item in items if not item["published"] and not item["example"]]
	return {
		"items": items,
		"scope": scope,
		"resume": drafts[0] if scope == "own" and drafts else None,
		"example": _example_course(),
	}


# How many of the site's latest courses, and of its batches, an admin who teaches none sees.
SITE_ITEMS = 6


def _latest(doctype: str) -> set[str]:
	"""The site's most recently changed published courses or batches, the example setup made left
	out. Drafts show only when nothing is published: an admin who teaches none came to see what
	learners can take."""
	example = demo_course() if doctype == "LMS Course" else demo_batch()
	filters = {"name": ["!=", example]} if example else {}

	def newest(**more: Any) -> list[str]:
		return frappe.get_all(
			doctype, filters={**filters, **more}, order_by="modified desc", limit=SITE_ITEMS, pluck="name"
		)

	return set(newest(published=1) or newest())


def _course_items(names: set[str]) -> list[dict]:
	if not names:
		return []
	rows = frappe.get_all(
		"LMS Course",
		filters={"name": ["in", list(names)]},
		fields=["name", "title", "published", "modified"],
	)
	cards = {card["name"]: card for card in build_course_cards([row.name for row in rows])}
	counts = _learner_counts([row.name for row in rows if row.published])
	chapter_counts = _chapter_counts([row.name for row in rows if not row.published])
	demo = demo_course()
	items = []
	for row in rows:
		if row.published:
			enrolled, finished = counts.get(row.name, (0, 0))
			if not enrolled:
				meta = _("No one enrolled yet")
			elif finished:
				meta = _("{0} finished this week · {1} enrolled").format(finished, enrolled)
			else:
				meta = _("{0} enrolled").format(enrolled)
		else:
			chapters = chapter_counts.get(row.name, 0)
			meta = _("{0} chapters").format(chapters) if chapters else _("No chapters yet")
			meta += " · " + _("edited {0}").format(pretty_date(row.modified))
		items.append(
			_made(
				"Course",
				row,
				bool(row.published),
				meta,
				{"name": "CourseDetail", "params": {"courseName": row.name}},
				example=row.name == demo,
				# The author's own run through it, from Student view, is not progress to show here.
				card=cards.get(row.name, {}) | {"membership": None},
			)
		)
	return items


def _learner_counts(courses: list[str]) -> dict[str, tuple[int, int]]:
	"""Each course's learners, and how many of them finished it this week."""
	if not courses:
		return {}
	learners = {"course": ["in", courses], "member_type": ["!=", STAFF_MEMBER_TYPE]}
	week_ago = add_days(nowdate(), -7)

	def count(filters: dict[str, object]) -> dict[str, int]:
		fields = ["course", {"COUNT": "*", "as": "count"}]
		return dict(
			frappe.get_all("LMS Enrollment", filters=filters, fields=fields, group_by="course", as_list=True)
		)

	enrolled = count(learners)
	finished = count({**learners, "progress": [">=", 100], "modified": [">=", week_ago]})
	return {course: (enrolled[course], finished.get(course, 0)) for course in enrolled}


def _chapter_counts(courses: list[str]) -> dict[str, int]:
	if not courses:
		return {}
	fields = ["course", {"COUNT": "*", "as": "count"}]
	rows = frappe.get_all(
		"Course Chapter", {"course": ["in", courses]}, fields, group_by="course", as_list=True
	)
	return dict(rows)


def _batch_items(names: set[str]) -> list[dict]:
	if not names:
		return []
	rows = frappe.get_all(
		"LMS Batch",
		filters={"name": ["in", list(names)]},
		fields=[*BATCH_CARD_FIELDS, "modified"],
	)
	cards = {card.name: card for card in get_batch_card_details(rows)}
	people_counts = get_learner_counts(list(names))
	next_classes = get_next_class_dates([row.name for row in rows if row.published])
	today = getdate(nowdate())
	demo = demo_batch()
	items = []
	for row in rows:
		people = people_counts.get(row.name, 0)
		if row.published:
			next_class = next_classes.get(row.name)
			if row.end_date and getdate(row.end_date) < today:
				meta = _("Ended {0}").format(_when(row.end_date))
			elif row.start_date and getdate(row.start_date) > today:
				meta = _("Starts {0}").format(_when(row.start_date))
			elif next_class:
				meta = _("Next live class {0}").format(_when(next_class))
			else:
				meta = _("In progress")
			meta += " · " + (_("1 person") if people == 1 else _("{0} people").format(people))
		else:
			meta = _("edited {0}").format(pretty_date(row.modified))
		items.append(
			_made(
				"Batch",
				row,
				bool(row.published),
				meta,
				{"name": "BatchDetail", "params": {"batchName": row.name}},
				example=row.name == demo,
				card=cards.get(row.name),
			)
		)
	return items


def _taught_by(user: str, doctype: str) -> set[str]:
	"""What the user teaches. The instructors are the makers; whoever saved the record counts only
	when it has no instructors, so a course set up by Administrator for someone else is theirs."""
	if not is_eligible(user, EDITOR, doctype):
		return set()
	names = set(
		frappe.get_all(
			"Course Instructor", filters={"instructor": user, "parenttype": doctype}, pluck="parent"
		)
	)
	saved = frappe.get_all(doctype, filters={"owner": user}, pluck="name")
	if saved:
		taught = frappe.get_all(
			"Course Instructor", filters={"parenttype": doctype, "parent": ["in", saved]}, pluck="parent"
		)
		names.update(set(saved) - set(taught))
	return names


def _example_course(lessons: int = 3) -> dict | None:
	"""The demo course, shown on the first-time home as an example of a course: its title, its
	first lessons in order and whether it ends in a certificate."""
	demo = demo_course()
	if not demo or not can_access_course(demo):
		return None
	course = frappe.db.get_value("LMS Course", demo, ["title", "enable_certification"], as_dict=True)
	steps = []
	for chapter in frappe.get_all(
		"Chapter Reference", filters={"parent": demo}, fields=["chapter"], order_by="idx asc"
	):
		titles = frappe.get_all(
			"Lesson Reference",
			filters={"parent": chapter.chapter},
			fields=["lesson.title as title"],
			order_by="idx asc",
		)
		steps.extend(row.title for row in titles if row.title)
		if len(steps) >= lessons:
			break
	return {
		"name": demo,
		"title": course.title,
		"lessons": steps[:lessons],
		"certificate": bool(course.enable_certification),
		"route": {"name": "CourseDetail", "params": {"courseName": demo}},
	}


def _made(
	kind: str,
	row: frappe._dict,
	published: bool | int,
	meta: Any,
	route: str | dict,
	example: bool = False,
	card: dict | None = None,
) -> dict:
	"""`example` marks the course and batch setup made, which the admin teaches but did not make.
	`card` is the item in the shape its list page's card reads."""
	return {
		"type": kind,
		"name": row.name,
		"title": row.title,
		"meta": meta,
		"published": published,
		"modified": row.modified,
		"route": route,
		"example": example,
		"card": card,
	}
