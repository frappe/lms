"""A learner's home: what they are working through, and what they could start."""

import datetime
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, date_diff, flt, formatdate, getdate, nowdate

from lms.lms.batches.details import BATCH_CARD_FIELDS, get_batch_card_details
from lms.lms.course_details import build_course_cards
from lms.lms.learner_methods import allow_learners
from lms.lms.student_view import STAFF_MEMBER_TYPE


@allow_learners
@frappe.whitelist(methods=["GET"])
def my_learning_home() -> list[dict]:
	"""The caller's own courses and batches, most recently touched first."""
	user = frappe.session.user
	if user == "Guest":
		return []
	items = [*_courses(user), *_batches(user)]
	items.sort(key=lambda item: item["modified"], reverse=True)
	return items


def _courses(user: str) -> list[dict]:
	# The authors' own student view of a course is not something they are learning.
	rows = frappe.get_all(
		"LMS Enrollment",
		filters={"member": user, "member_type": ["!=", STAFF_MEMBER_TYPE]},
		fields=["course", "progress", "due_date", "passed_on", "modified"],
	)
	# Each course's title, length and lesson count, in one query each.
	names = [row.course for row in rows] or [""]
	courses = {
		course.name: course
		for course in frappe.get_all(
			"LMS Course", {"name": ("in", names)}, ["name", "title", "estimated_minutes"]
		)
	}
	lesson_counts = dict(
		frappe.get_all(
			"Course Lesson",
			filters={"course": ("in", names)},
			fields=["course", {"COUNT": "*", "as": "count"}],
			group_by="course",
			as_list=True,
		)
	)
	outlines = get_lesson_outlines(names)
	completed = set(
		frappe.get_all(
			"LMS Course Progress",
			filters={"course": ("in", names), "member": user, "status": "Complete"},
			pluck="lesson",
		)
	)
	items = []
	for row in rows:
		course = courses.get(row.course)
		if not course:
			continue
		lessons = cint(lesson_counts.get(row.course))
		done = round(flt(row.progress) * lessons / 100) if lessons else 0
		finished = flt(row.progress) >= 100
		if finished:
			meta = _("Finished {0}").format(_when(row.passed_on)) if row.passed_on else _("Finished")
		elif not done:
			meta = _("Not started · {0} lessons").format(lessons)
		else:
			meta = _("{0} of {1} lessons").format(done, lessons)
		if not finished and row.due_date:
			meta += " · " + _("due {0}").format(_when(row.due_date))
		items.append(
			_item(
				"Course",
				course.title,
				meta,
				finished,
				row.modified,
				progress=row.progress,
				summary=_("{0} of {1} lessons").format(done, lessons),
				due_date=row.due_date,
				start_line=_start_line(cint(course.estimated_minutes), lessons, row.due_date),
				route=_next_lesson_route(row.course, outlines.get(row.course, []), completed),
			)
		)
	return items


def get_lesson_outlines(courses: list[str]) -> dict[str, list[dict[str, Any]]]:
	"""Each course's lessons in course order, as {chapterNumber, lessonNumber, lesson}, in two queries."""
	chapters = frappe.get_all(
		"Chapter Reference",
		filters={"parent": ("in", courses)},
		fields=["parent", "chapter", "idx"],
		order_by="idx asc",
	)
	lessons: dict[str, list] = {}
	for row in frappe.get_all(
		"Lesson Reference",
		filters={"parent": ("in", [chapter.chapter for chapter in chapters] or [""])},
		fields=["parent", "lesson", "idx"],
		order_by="idx asc",
	):
		lessons.setdefault(row.parent, []).append(row)
	outlines: dict[str, list[dict[str, Any]]] = {}
	for chapter in chapters:
		outlines.setdefault(chapter.parent, []).extend(
			{"chapterNumber": chapter.idx, "lessonNumber": lesson.idx, "lesson": lesson.lesson}
			for lesson in lessons.get(chapter.chapter, [])
		)
	return outlines


def _next_lesson_route(course: str, outline: list[dict[str, Any]], completed: set[str]) -> dict[str, Any]:
	"""The first lesson the learner has not finished, in course order, so Continue picks up there.
	The course page when there is nothing to open."""
	spot = next(
		(spot for spot in outline if spot["lesson"] not in completed), outline[0] if outline else None
	)
	if not spot:
		return {"name": "CourseDetail", "params": {"courseName": course}}
	params = {"chapterNumber": spot["chapterNumber"], "lessonNumber": spot["lessonNumber"]}
	return {"name": "Lesson", "params": {"courseName": course, **params}}


def _batches(user: str) -> list[dict]:
	rows = frappe.get_all(
		"LMS Batch Enrollment",
		filters={"member": user, "member_type": ["!=", STAFF_MEMBER_TYPE]},
		fields=["batch", "modified"],
	)
	today = getdate(nowdate())
	names = [row.batch for row in rows] or [""]
	batches = {
		batch.name: batch
		for batch in frappe.get_all(
			"LMS Batch", {"name": ("in", names)}, ["name", "title", "start_date", "end_date"]
		)
	}
	next_classes = get_next_class_dates(names)
	items = []
	for row in rows:
		batch = batches.get(row.batch)
		if not batch:
			continue
		finished = bool(batch.end_date and getdate(batch.end_date) < today)
		next_class = next_classes.get(row.batch)
		if finished:
			meta = _("Ended {0}").format(_when(batch.end_date))
		elif batch.start_date and getdate(batch.start_date) > today:
			meta = _("Starts {0}").format(_when(batch.start_date))
		elif next_class:
			meta = _("Next live class {0}").format(_when(next_class))
		elif batch.end_date:
			meta = _("Ends {0}").format(_when(batch.end_date))
		else:
			meta = _("In progress")
		items.append(
			_item(
				"Batch",
				batch.title,
				meta,
				finished,
				row.modified,
				route={"name": "BatchDetail", "params": {"batchName": row.batch}},
			)
		)
	return items


def get_next_class_dates(batches: list[str]) -> dict[str, datetime.date]:
	"""The date of each batch's next live class, from today on, in one query."""
	if not batches:
		return {}
	return dict(
		frappe.get_all(
			"LMS Live Class",
			filters={"batch_name": ("in", batches), "date": [">=", getdate(nowdate())]},
			fields=["batch_name", {"MIN": "date", "as": "date"}],
			group_by="batch_name",
			as_list=True,
		)
	)


def _when(date: datetime.date | str) -> str:
	"""A weekday when it is within the week ahead, else a short date such as 30 Nov."""
	days = date_diff(date, nowdate())
	if days == 0:
		return _("today")
	if days == 1:
		return _("tomorrow")
	if 1 < days < 7:
		return formatdate(date, "EEEE")
	return formatdate(date, "d MMM")


def _start_line(minutes: int, lessons: int, due_date: datetime.date | str | None) -> str:
	bits = [
		_("About {0} minutes").format(minutes) if minutes else "",
		_("{0} lessons").format(lessons) if lessons else "",
		_("due {0}").format(_when(due_date)) if due_date else "",
	]
	return " · ".join(bit for bit in bits if bit)


def _item(
	kind: str, title: str, meta: Any, finished: bool, modified: datetime.datetime | str, **extra: Any
) -> dict:
	return {
		"type": kind,
		"title": title,
		"meta": meta,
		"done": finished,
		"modified": modified,
		**extra,
	}


@allow_learners
@frappe.whitelist(methods=["GET"])
def discover_home() -> dict:
	"""What someone with nothing to learn yet can start: popular courses and public batches that
	start soon."""
	if frappe.session.user == "Guest":
		return {"courses": [], "batches": []}
	return {"courses": _popular_courses(), "batches": _upcoming_batches()}


def _popular_courses(limit: int = 3) -> list[dict]:
	"""Published courses with the most learners, in the same shape the course list cards use."""
	Course = frappe.qb.DocType("LMS Course")
	Enrollment = frappe.qb.DocType("LMS Enrollment")
	names = (
		frappe.qb.from_(Course)
		.left_join(Enrollment)
		.on(Enrollment.course == Course.name)
		.select(Course.name)
		.where(Course.published == 1)
		.where(Course.upcoming == 0)
		.groupby(Course.name)
		.orderby(frappe.query_builder.functions.Count(Enrollment.name), order=frappe.qb.desc)
		.orderby(Course.name)
		.limit(limit)
		.run(pluck=True)
	)
	return build_course_cards(names)


def _upcoming_batches(limit: int = 3) -> list[dict]:
	"""Published batches that have not started, in the same shape the batch list cards use."""
	rows = frappe.get_all(
		"LMS Batch",
		filters={"published": 1, "start_date": [">=", nowdate()]},
		fields=BATCH_CARD_FIELDS,
		order_by="start_date asc",
		limit=limit,
	)
	return get_batch_card_details(rows)
