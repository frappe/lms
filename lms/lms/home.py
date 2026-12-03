"""What a learner is working through, for the home page: courses and batches in one list."""

import frappe
from frappe import _
from frappe.utils import add_days, cint, date_diff, flt, formatdate, getdate, nowdate, pretty_date

from lms.lms.telemetry import demo_batch, demo_course


@frappe.whitelist()
def my_learning_home() -> list[dict]:
	"""The caller's own courses and batches, most recently touched first."""
	user = frappe.session.user
	if user == "Guest":
		return []
	items = [*_courses(user), *_batches(user)]
	items.sort(key=lambda item: item["modified"], reverse=True)
	return items


def _courses(user: str) -> list[dict]:
	from lms.lms.student_view import STAFF_MEMBER_TYPE

	# The authors' own student view of a course is not something they are learning.
	rows = frappe.get_all(
		"LMS Enrollment",
		filters={"member": user, "member_type": ["!=", STAFF_MEMBER_TYPE]},
		fields=["course", "progress", "due_date", "passed_on", "modified"],
	)
	# A course that names the learner in its audience was assigned to them by its author.
	assigned = set(
		frappe.get_all(
			"LMS Course Audience", filters={"parenttype": "LMS Course", "user": user}, pluck="parent"
		)
	)
	# Each course's title, length and lesson count, and the authors' names, in one query each.
	names = [row.course for row in rows] or [""]
	courses = {
		course.name: course
		for course in frappe.get_all(
			"LMS Course", {"name": ("in", names)}, ["name", "title", "estimated_minutes", "owner"]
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
	authors = dict(
		frappe.get_all(
			"User",
			{"name": ("in", [course.owner for course in courses.values()] or [""])},
			["name", "full_name"],
			as_list=True,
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
		assigned_by = course.owner if row.course in assigned and course.owner != user else None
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
				start_line=_start_line(
					cint(course.estimated_minutes),
					lessons,
					assigned_by and authors.get(assigned_by),
					row.due_date,
				),
				route=_next_lesson_route(row.course, user),
			)
		)
	return items


def _next_lesson_route(course: str, user: str) -> dict:
	"""The first lesson the learner has not finished, in course order, so Continue picks up there.
	The course page when there is nothing to open."""
	chapters = frappe.get_all(
		"Chapter Reference", filters={"parent": course}, fields=["chapter", "idx"], order_by="idx asc"
	)
	done = set(
		frappe.get_all(
			"LMS Course Progress",
			filters={"course": course, "member": user, "status": "Complete"},
			pluck="lesson",
		)
	)
	first = None
	for chapter in chapters:
		lessons = frappe.get_all(
			"Lesson Reference",
			filters={"parent": chapter.chapter},
			fields=["lesson", "idx"],
			order_by="idx asc",
		)
		for lesson in lessons:
			spot = {"chapterNumber": chapter.idx, "lessonNumber": lesson.idx}
			first = first or spot
			if lesson.lesson not in done:
				return {"name": "Lesson", "params": {"courseName": course, **spot}}
	if first:
		return {"name": "Lesson", "params": {"courseName": course, **first}}
	return {"name": "CourseDetail", "params": {"courseName": course}}


def _batches(user: str) -> list[dict]:
	rows = frappe.get_all(
		"LMS Batch Enrollment",
		filters={"member": user},
		fields=["batch", "modified"],
	)
	today = getdate(nowdate())
	items = []
	for row in rows:
		batch = frappe.db.get_value("LMS Batch", row.batch, ["title", "start_date", "end_date"], as_dict=True)
		if not batch:
			continue
		finished = bool(batch.end_date and getdate(batch.end_date) < today)
		next_class = frappe.db.get_value(
			"LMS Live Class",
			{"batch_name": row.batch, "date": [">=", today]},
			"date",
			order_by="date asc",
		)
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


def _when(date) -> str:
	"""A weekday when it is within the week ahead, else a short date such as 30 Nov."""
	days = date_diff(date, nowdate())
	if days == 0:
		return _("today")
	if days == 1:
		return _("tomorrow")
	if 1 < days < 7:
		return formatdate(date, "EEEE")
	return formatdate(date, "d MMM")


def _start_line(minutes: int, lessons: int, assigned_by: str | None, due_date) -> str:
	bits = [
		_("About {0} minutes").format(minutes) if minutes else "",
		_("{0} lessons").format(lessons) if lessons else "",
		_("assigned by {0}").format(assigned_by) if assigned_by else "",
		_("due {0}").format(_when(due_date)) if due_date else "",
	]
	return " · ".join(bit for bit in bits if bit)


def _item(kind, title, meta, finished, modified, **extra) -> dict:
	return {
		"type": kind,
		"title": title,
		"meta": meta,
		"done": finished,
		"modified": modified,
		**extra,
	}


# A learner with nothing yet


@frappe.whitelist()
def discover_home() -> dict:
	"""What someone with nothing to learn yet can start: popular courses and public batches that
	start soon."""
	if frappe.session.user == "Guest":
		return {"courses": [], "batches": []}
	return {"courses": _popular_courses(), "batches": _upcoming_batches()}


def _popular_courses(limit: int = 3) -> list[dict]:
	"""Published courses with the most learners, in the same shape the course list cards use."""
	from lms.lms.utils import get_course_details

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
	return [details for details in (get_course_details(name) for name in names) if details]


# What the batch list card shows.
BATCH_CARD_FIELDS = [
	"name",
	"title",
	"description",
	"seat_count",
	"paid_batch",
	"amount",
	"amount_usd",
	"currency",
	"start_date",
	"end_date",
	"start_time",
	"end_time",
	"timezone",
	"published",
	"category",
]


def _upcoming_batches(limit: int = 3) -> list[dict]:
	"""Published batches that have not started, in the same shape the batch list cards use."""
	from lms.lms.utils import get_batch_card_details

	rows = frappe.get_all(
		"LMS Batch",
		filters={"published": 1, "start_date": [">=", nowdate()]},
		fields=BATCH_CARD_FIELDS,
		order_by="start_date asc",
		limit=limit,
	)
	return get_batch_card_details(rows)


# What an instructor made


@frappe.whitelist()
def admin_home() -> dict:
	"""The caller's own courses and batches, newest change first, with the draft they touched last."""
	user = frappe.session.user
	if user == "Guest":
		return {"items": [], "resume": None}
	items = [*_made_courses(user), *_made_batches(user)]
	# Their own work first, newest change first; the examples setup made come after it.
	items.sort(key=lambda item: item["modified"], reverse=True)
	items.sort(key=lambda item: item["example"])
	drafts = [item for item in items if not item["published"] and not item["example"]]
	return {
		"items": items,
		"resume": drafts[0] if drafts else None,
		"example": _example_course(),
	}


def _made_courses(user: str) -> list[dict]:
	from lms.lms.utils import build_course_details

	names = _taught_by(user, "LMS Course")
	if not names:
		return []
	rows = frappe.get_all(
		"LMS Course",
		filters={"name": ["in", list(names)]},
		fields=["name", "title", "published", "modified"],
	)
	week_ago = add_days(nowdate(), -7)
	demo = demo_course()
	items = []
	for row in rows:
		if row.published:
			enrolled = frappe.db.count("LMS Enrollment", {"course": row.name})
			finished = frappe.db.count(
				"LMS Enrollment", {"course": row.name, "progress": [">=", 100], "modified": [">=", week_ago]}
			)
			if not enrolled:
				meta = _("No one enrolled yet")
			elif finished:
				meta = _("{0} finished this week · {1} enrolled").format(finished, enrolled)
			else:
				meta = _("{0} enrolled").format(enrolled)
		else:
			chapters = frappe.db.count("Course Chapter", {"course": row.name})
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
				card=build_course_details(row.name) | {"membership": None},
			)
		)
	return items


def _made_batches(user: str) -> list[dict]:
	names = _taught_by(user, "LMS Batch")
	if not names:
		return []
	rows = frappe.get_all(
		"LMS Batch",
		filters={"name": ["in", list(names)]},
		fields=[*BATCH_CARD_FIELDS, "modified"],
	)
	from lms.lms.utils import get_batch_card_details

	cards = {card.name: card for card in get_batch_card_details(rows)}
	today = getdate(nowdate())
	demo = demo_batch()
	items = []
	for row in rows:
		people = frappe.db.count("LMS Batch Enrollment", {"batch": row.name})
		if row.published:
			next_class = frappe.db.get_value(
				"LMS Live Class",
				{"batch_name": row.name, "date": [">=", today]},
				"date",
				order_by="date asc",
			)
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
	names = set(
		frappe.get_all(
			"Course Instructor", filters={"instructor": user, "parenttype": doctype}, pluck="parent"
		)
	)
	taught = set(frappe.get_all("Course Instructor", filters={"parenttype": doctype}, pluck="parent"))
	saved = frappe.get_all(doctype, filters={"owner": user}, pluck="name")
	names.update(name for name in saved if name not in taught)
	return names


def _example_course(lessons: int = 3) -> dict | None:
	"""The demo course, shown on the first-time home as an example of a course: its title, its
	first lessons in order and whether it ends in a certificate."""
	demo = demo_course()
	if not demo:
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


def _made(kind, row, published, meta, route, example=False, card=None) -> dict:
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
