"""API methods for the LMS."""

import json

import frappe
from frappe import _
from frappe.query_builder.functions import Cast_
from frappe.utils import (
	cint,
	flt,
)
from pypika import functions as fn

from lms.lms.access.batch import can_instruct_batch
from lms.lms.access.course import can_author_course
from lms.lms.roles import (
	LMS_ROLES,
	MODERATOR_ROLES,
	STAFF_ROLES,
	Member,
)
from lms.lms.utils import (
	require_existing,
)


def check_app_permission():
	"""Check if the user has permission to access the app."""
	if frappe.session.user == "Administrator":
		return True

	return Member().has_lms_role


@frappe.whitelist(methods=["POST"])
def delete_course(course: str) -> None:
	"""Delete a course with its outline and learner records, for its authors."""
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to delete this course."), frappe.PermissionError)
	require_existing("LMS Course", course)
	frappe.delete_doc("LMS Course", course)


@frappe.whitelist(methods=["POST"])
def delete_batch(batch: str) -> None:
	"""Delete a batch with its enrollments and classes, for its instructors."""
	if not can_instruct_batch(batch):
		frappe.throw(_("You do not have permission to delete this batch."), frappe.PermissionError)
	require_existing("LMS Batch", batch)
	# nosemgrep: lms-unjustified-ignore-permissions - can_instruct_batch is the gate; a tagged Course Creator holds no delete DocPerm
	frappe.delete_doc("LMS Batch", batch, ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def delete_programming_exercise(exercise: str) -> None:
	"""Delete an exercise and every submission to it, for those who may delete the exercise."""
	frappe.has_permission("LMS Programming Exercise", "delete", doc=exercise, throw=True)
	# The rows link to the exercise, so they go first. The exercise's authors may
	# clear every learner's row under it; the hook on each row agrees.
	submissions = frappe.get_all("LMS Programming Exercise Submission", {"exercise": exercise}, pluck="name")
	for submission in submissions:
		frappe.delete_doc("LMS Programming Exercise Submission", submission)
	frappe.delete_doc("LMS Programming Exercise", exercise)


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_lesson_completion_stats(course: str) -> list[dict]:
	"""Per lesson, how many learners completed it and their average watch time, for the course's authors."""
	if not can_author_course(course):
		frappe.throw(
			_("You do not have permission to access lesson completion stats."), frappe.PermissionError
		)

	CourseProgress = frappe.qb.DocType("LMS Course Progress")
	LessonReference = frappe.qb.DocType("Lesson Reference")
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	Lesson = frappe.qb.DocType("Course Lesson")

	rows = (
		frappe.qb.from_(LessonReference)
		.join(ChapterReference)
		.on(LessonReference.parent == ChapterReference.chapter)
		.join(Lesson)
		.on(LessonReference.lesson == Lesson.name)
		.left_join(CourseProgress)
		.on(
			(CourseProgress.lesson == LessonReference.lesson)
			& (CourseProgress.course == course)
			& (CourseProgress.status == "Complete")
		)
		.select(
			LessonReference.idx,
			ChapterReference.idx.as_("chapter_idx"),
			CourseProgress.lesson,
			Lesson.title,
			Lesson.name.as_("lesson_name"),
			fn.Count(CourseProgress.name).as_("completion_count"),
		)
		.where(ChapterReference.parent == course)
		.groupby(LessonReference.lesson)
		.orderby(ChapterReference.idx, LessonReference.idx)
		.run(as_dict=True)
	)

	watch_seconds = _average_watch_seconds(course)
	for row in rows:
		row.watch_seconds = watch_seconds.get(row.lesson_name)
	return rows


def _average_watch_seconds(course: str) -> dict:
	"""Seconds of video a student who watched the lesson watched in it, on average.

	A lesson can hold several videos, so each student's time is summed first."""
	Watch = frappe.qb.DocType("LMS Video Watch Duration")
	per_member = (
		frappe.qb.from_(Watch)
		.select(
			Watch.lesson,
			fn.Sum(Cast_(Watch.watch_time, "DECIMAL(12,2)")).as_("seconds"),
		)
		.where(Watch.course == course)
		.groupby(Watch.lesson, Watch.member)
		.as_("per_member")
	)
	return {
		lesson: round(flt(seconds))
		for lesson, seconds in frappe.qb.from_(per_member)
		.select(per_member.lesson, fn.Avg(per_member.seconds))
		.groupby(per_member.lesson)
		.run()
	}


@frappe.whitelist(methods=["POST"])
def clear_demo_data() -> None:
	"""Remove the example course, batch and sample learners setup created. Moderators only."""
	frappe.only_for(MODERATOR_ROLES)
	if not frappe.db.get_single_value("LMS Settings", "demo_data_present"):
		frappe.throw(_("This site has no demo data to clear."))
	from lms.demo.demo_data import clear_demo_data as clear

	clear()


@frappe.whitelist(methods=["GET", "POST"])
def search_users_by_role(
	txt: str = "",
	roles: str | list | None = None,
	page_length: int = 10,
	names: str | list | None = None,
) -> list[dict]:
	"""Users with `roles` in search_link format, each named by username, never by user ID
	or email: for users created before Frappe v17 the ID is the email. `txt` matches the full
	name or username; `names`, a list of usernames, skips the match and returns those users."""
	frappe.only_for(STAFF_ROLES)
	if not roles:
		return []

	if isinstance(roles, str):
		roles = json.loads(roles)

	if isinstance(names, str):
		names = json.loads(names)

	invalid_roles = set(roles) - set(LMS_ROLES)
	if invalid_roles:
		frappe.throw(_("Cannot search for roles: {0}").format(", ".join(invalid_roles)))

	users_with_roles = frappe.get_all(
		"Has Role",
		filters={"role": ["in", roles], "parenttype": "User"},
		pluck="parent",
		distinct=True,
	)

	if not users_with_roles:
		return []

	filters = [
		["name", "in", users_with_roles],
		["name", "not in", ["Administrator", "Guest"]],
		["enabled", "=", 1],
		["username", "is", "set"],
	]
	or_filters = None
	limit = min(cint(page_length) or 10, 50)
	if names:
		filters.append(["username", "in", names[:50]])
	else:
		or_filters = [
			["full_name", "like", f"%{txt}%"],
			["username", "like", f"%{txt}%"],
		]

	results = frappe.get_all(
		"User",
		filters=filters,
		or_filters=or_filters,
		fields=["username", "full_name", "user_image"],
		limit_page_length=limit,
		order_by="full_name asc",
	)

	return [
		{
			"value": r.username,
			"description": r.full_name or r.username,
			"label": r.full_name or r.username,
			"user_image": r.user_image,
		}
		for r in results
	]


@frappe.whitelist(methods=["POST"])
def delete_category(category: str):
	"""Unlink a category from every course and batch, then delete it.

	LMS Course.category and LMS Batch.category are Link fields, so Frappe
	refuses to delete a category that is still in use. Clearing the references
	first keeps the two steps in one transaction.
	"""
	frappe.only_for(MODERATOR_ROLES)

	if not category or not isinstance(category, str):
		frappe.throw(_("Category is required."))

	if not frappe.db.exists("LMS Category", category):
		frappe.throw(_("Category {0} does not exist.").format(category))

	unlinked = {}
	for doctype in ("LMS Course", "LMS Batch"):
		names = frappe.get_all(doctype, filters={"category": category}, pluck="name")
		for name in names:
			frappe.db.set_value(doctype, name, "category", None)
		unlinked[doctype] = len(names)

	frappe.delete_doc("LMS Category", category)
	return unlinked
