"""The lists on home: live classes, evaluations, and what the caller made."""

import frappe
from frappe.utils import add_days, cint, getdate

from lms.lms.access.batch import can_run_live_classes
from lms.lms.course_details import build_course_details
from lms.lms.learner_methods import allow_learners
from lms.lms.list_filters import resolve_page_length
from lms.lms.people import EDITOR, is_eligible
from lms.lms.roles import Member
from lms.lms.schedule_utils import class_has_ended
from lms.lms.users.public import hide_user_emails


@allow_learners
@frappe.whitelist(methods=["GET"])
def get_my_live_classes() -> list[dict]:
	"""The next two live classes in the caller's batches; the host link and `can_start` only
	for those who run the batch's live classes."""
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
			# A class west of the site's timezone can run past the site's midnight.
			"date": [">=", add_days(getdate(), -1)],
			"batch_name": ["in", batches],
		},
		fields=[
			"name",
			"title",
			"description",
			"time",
			"date",
			"duration",
			"timezone",
			"attendees",
			"start_url",
			"join_url",
			"owner",
			"batch_name",
		],
		order_by="date, time",
	)

	upcoming = [live_class for live_class in live_class_details if not class_has_ended(live_class)][:2]
	for live_class in upcoming:
		# The start link opens the class as its host; learners join with join_url.
		live_class.can_start = can_run_live_classes(live_class.batch_name)
		if not live_class.can_start:
			live_class.start_url = None

	return hide_user_emails(upcoming, "owner")


@frappe.whitelist(methods=["GET"])
def get_created_courses(start: int = 0, limit_page_length: int | str | None = None) -> list[dict]:
	"""Courses the user instructs, newest published first. A Moderator who instructs none gets
	every course. Three at a time unless `limit_page_length` asks for more."""
	if not is_eligible(frappe.session.user, EDITOR, "LMS Course"):
		return []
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
def get_admin_live_classes(start: int = 0, limit_page_length: int | str | None = None) -> list[dict]:
	"""Upcoming live classes in batches the user instructs, soonest first. Four at a time unless
	`limit_page_length` asks for more."""
	if not is_eligible(frappe.session.user, EDITOR, "LMS Batch"):
		return []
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
	rows = query.run(as_dict=True)
	for row in rows:
		row.can_start = can_run_live_classes(row.batch_name)
	return hide_user_emails(rows, "owner")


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
