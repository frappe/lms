"""The lists on home: live classes, evaluations, and what the caller made."""

from datetime import timedelta

import frappe
from frappe.utils import cint, get_datetime, getdate, now_datetime

from lms.lms.access.batch import can_author_batch
from lms.lms.batches.details import build_batch_details
from lms.lms.course_details import build_course_details
from lms.lms.list_filters import resolve_page_length
from lms.lms.roles import Member
from lms.lms.users.public import hide_user_emails


@frappe.whitelist(methods=["GET"])
def get_my_live_classes() -> list[dict]:
	"""The next two live classes in the caller's batches; the host link only for their staff."""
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
		order_by="date, time",
	)

	upcoming = [live_class for live_class in live_class_details if not has_ended(live_class)][:2]
	for live_class in upcoming:
		# The start link opens the class as its host; learners join with join_url.
		if not can_author_batch(live_class.batch_name):
			live_class.start_url = None

	return hide_user_emails(upcoming, "owner")


def has_ended(live_class: dict) -> bool:
	start = get_datetime(f"{live_class.date} {live_class.time}")
	return start + timedelta(minutes=cint(live_class.duration)) < now_datetime()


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
		.orderby(LMSLiveClass.time, order=frappe.qb.asc)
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
