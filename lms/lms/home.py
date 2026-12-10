"""What a learner is working through, for the home page: courses and batches in one list."""

import frappe
from frappe import _
from frappe.utils import add_days, cint, date_diff, flt, formatdate, getdate, nowdate, pretty_date

from lms.lms.access.batch import can_author_batch
from lms.lms.batches.details import build_batch_details
from lms.lms.course_details import build_course_details
from lms.lms.roles import Member
from lms.lms.telemetry import demo_batch, demo_course
from lms.lms.utils import hide_user_emails, resolve_page_length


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
	from lms.lms.student_view import STAFF_MEMBER_TYPE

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


def _start_line(minutes: int, lessons: int, due_date) -> str:
	bits = [
		_("About {0} minutes").format(minutes) if minutes else "",
		_("{0} lessons").format(lessons) if lessons else "",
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
	return [details for details in (build_course_details(name) for name in names) if details]


def _upcoming_batches(limit: int = 3) -> list[dict]:
	"""Published batches that have not started, in the same shape the batch list cards use."""
	from lms.lms.batches.details import BATCH_CARD_FIELDS, get_batch_card_details

	rows = frappe.get_all(
		"LMS Batch",
		filters={"published": 1, "start_date": [">=", nowdate()]},
		fields=BATCH_CARD_FIELDS,
		order_by="start_date asc",
		limit=limit,
	)
	return get_batch_card_details(rows)


# What an instructor made


@frappe.whitelist(methods=["GET"])
def admin_home() -> dict:
	"""The caller's own courses and batches, newest change first, with the draft they touched last.
	Someone who runs Learning but teaches nothing sees the site's latest instead (`scope` "site"),
	so a site with courses never greets its admin as if it were empty."""
	from lms.lms.roles import is_learning_admin

	user = frappe.session.user
	if user == "Guest":
		return {"items": [], "resume": None}
	items = [*_course_items(_taught_by(user, "LMS Course")), *_batch_items(_taught_by(user, "LMS Batch"))]
	scope = "own"
	if not any(not item["example"] for item in items) and is_learning_admin(user):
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

	def newest(**more) -> list[str]:
		return frappe.get_all(
			doctype, filters={**filters, **more}, order_by="modified desc", limit=SITE_ITEMS, pluck="name"
		)

	return set(newest(published=1) or newest())


def _course_items(names: set[str]) -> list[dict]:
	from lms.lms.course_details import build_course_details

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


def _batch_items(names: set[str]) -> list[dict]:
	from lms.lms.batches.details import BATCH_CARD_FIELDS, get_batch_card_details

	if not names:
		return []
	rows = frappe.get_all(
		"LMS Batch",
		filters={"name": ["in", list(names)]},
		fields=[*BATCH_CARD_FIELDS, "modified"],
	)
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


@frappe.whitelist(methods=["GET"])
def get_my_live_classes() -> list[dict]:
	"""The next two live classes in the caller's batches; the host link only for their staff."""
	my_live_classes = []

	batches = frappe.get_all(
		"LMS Batch Enrollment",
		{
			"member": frappe.session.user,
		},
		order_by="creation desc",
		pluck="batch",
	)

	live_class_details = frappe.get_all(
		"LMS Live Class",
		filters={
			"date": [">=", getdate()],
			"batch_name": ["in", batches],
		},
		fields=[
			"name",
			"title",
			"description",
			"time",
			"date",
			"duration",
			"attendees",
			"start_url",
			"join_url",
			"owner",
			"batch_name",
		],
		limit=2,
		order_by="date",
	)

	if len(live_class_details):
		for live_class in live_class_details:
			# The start link opens the class as its host; learners join with join_url.
			if not can_author_batch(live_class.batch_name):
				live_class.start_url = None

			my_live_classes.append(live_class)

	return hide_user_emails(my_live_classes, "owner")


@frappe.whitelist(methods=["GET"])
def get_created_courses(start: int = 0, limit_page_length: int | str | None = None) -> list[dict]:
	"""Courses the user instructs, newest published first. A Moderator who instructs none gets
	every course. Three at a time unless `limit_page_length` asks for more."""
	created_courses = []

	CourseInstructor = frappe.qb.DocType("Course Instructor")
	Course = frappe.qb.DocType("LMS Course")

	base_query = (
		frappe.qb.from_(CourseInstructor)
		.join(Course)
		.on(CourseInstructor.parent == Course.name)
		.select(Course.name)
		.distinct()
		.where(CourseInstructor.parenttype == "LMS Course")
		.orderby(Course.published_on, order=frappe.qb.desc)
		.orderby(Course.name)
		.limit(resolve_page_length(limit_page_length, default=3))
		.offset(cint(start))
	)

	instructs_any = frappe.db.exists(
		"Course Instructor", {"parenttype": "LMS Course", "instructor": frappe.session.user}
	)
	if instructs_any or not Member().is_moderator:
		base_query = base_query.where(CourseInstructor.instructor == frappe.session.user)
	results = base_query.run(as_dict=True)

	courses = [row["name"] for row in results]
	for course in courses:
		course_details = build_course_details(course)
		created_courses.append(course_details)

	return created_courses


@frappe.whitelist(methods=["GET"])
def get_created_batches(
	start: int = 0, limit_page_length: int | str | None = None, upcoming: bool = True
) -> list[dict]:
	"""Batches the user instructs. Upcoming ones, soonest first, unless `upcoming` is 0. Four at a
	time unless `limit_page_length` asks for more."""
	created_batches = []

	CourseInstructor = frappe.qb.DocType("Course Instructor")
	Batch = frappe.qb.DocType("LMS Batch")

	query = (
		frappe.qb.from_(CourseInstructor)
		.join(Batch)
		.on(CourseInstructor.parent == Batch.name)
		.select(Batch.name)
		.distinct()
		.where(CourseInstructor.instructor == frappe.session.user)
		.where(CourseInstructor.parenttype == "LMS Batch")
		.orderby(Batch.start_date, order=frappe.qb.asc if cint(upcoming) else frappe.qb.desc)
		.orderby(Batch.name)
		.limit(resolve_page_length(limit_page_length, default=4))
		.offset(cint(start))
	)
	if cint(upcoming):
		query = query.where(Batch.start_date >= getdate())

	results = query.run(as_dict=True)
	batches = [row["name"] for row in results]

	for batch in batches:
		batch_details = build_batch_details(batch)
		created_batches.append(batch_details)

	return created_batches


@frappe.whitelist(methods=["GET"])
def get_admin_live_classes(start: int = 0, limit_page_length: int | str | None = None) -> list[dict]:
	"""Upcoming live classes in batches the user instructs, soonest first. Four at a time unless
	`limit_page_length` asks for more."""
	CourseInstructor = frappe.qb.DocType("Course Instructor")
	LMSLiveClass = frappe.qb.DocType("LMS Live Class")

	query = (
		frappe.qb.from_(CourseInstructor)
		.join(LMSLiveClass)
		.on(CourseInstructor.parent == LMSLiveClass.batch_name)
		.select(
			LMSLiveClass.name,
			LMSLiveClass.title,
			LMSLiveClass.description,
			LMSLiveClass.time,
			LMSLiveClass.date,
			LMSLiveClass.duration,
			LMSLiveClass.attendees,
			LMSLiveClass.start_url,
			LMSLiveClass.join_url,
			LMSLiveClass.owner,
			LMSLiveClass.batch_name,
			LMSLiveClass.timezone,
			LMSLiveClass.conferencing_provider,
		)
		.where(CourseInstructor.instructor == frappe.session.user)
		.where(CourseInstructor.parenttype == "LMS Batch")
		.where(LMSLiveClass.date >= getdate())
		.orderby(LMSLiveClass.date, order=frappe.qb.asc)
		.orderby(LMSLiveClass.name)
		.limit(resolve_page_length(limit_page_length, default=4))
		.offset(cint(start))
	)
	return hide_user_emails(query.run(as_dict=True), "owner")


@frappe.whitelist(methods=["GET"])
def get_admin_evals(start: int = 0, limit_page_length: int | str | None = None) -> list[dict]:
	"""The user's upcoming evaluations, soonest first. Four at a time unless `limit_page_length`
	asks for more."""
	evals = frappe.get_all(
		"LMS Certificate Request",
		{
			"evaluator": frappe.session.user,
			"date": [">=", getdate()],
			"status": "Upcoming",
		},
		[
			"name",
			"date",
			"start_time",
			"timezone",
			"course",
			"evaluator",
			"google_meet_link",
			"member",
			"member_name",
		],
		start=cint(start),
		limit=resolve_page_length(limit_page_length, default=4),
		order_by="date asc, start_time asc, name asc",
	)

	for evaluation in evals:
		evaluation.course_title = frappe.db.get_value("LMS Course", evaluation.course, "title")

	return hide_user_emails(evals, "member")
