"""Who may read and post in a lesson's or batch's discussion."""

from typing import Any

import frappe
from frappe import _
from frappe.model.document import Document
from pypika.queries import Table
from pypika.terms import Criterion, LiteralValue

from lms.lms.access.batch import authored_batch_condition, is_batch_staff, taught_by
from lms.lms.access.course import can_edit_course, render_condition
from lms.lms.access.lesson import can_access_lesson, get_locked_lessons_of, resolve_lesson_course
from lms.lms.roles import Member

REFERENCE_DOCTYPES = ("Course Lesson", "LMS Batch")


def get_topic(topic: str | None) -> frappe._dict | None:
	if not isinstance(topic, str) or not topic:
		return None
	return frappe.db.get_value(
		"Discussion Topic",
		topic,
		["name", "title", "owner", "reference_doctype", "reference_docname"],
		as_dict=True,
	)


def can_participate(
	reference_doctype: str | None, reference_docname: str | None, user: str | None = None
) -> bool:
	"""Learners enrolled in the lesson's course or in the batch, and the people who run it."""
	user = user or frappe.session.user
	if user == "Guest" or not isinstance(reference_docname, str) or not reference_docname:
		return False
	if reference_doctype == "Course Lesson":
		course = resolve_lesson_course(reference_docname)
		if not course:
			return False
		if can_edit_course(course, user=user):
			return True
		return bool(
			frappe.db.exists("LMS Enrollment", {"course": course, "member": user})
			and can_access_lesson(reference_docname, user=user)
		)
	if reference_doctype == "LMS Batch":
		return bool(frappe.db.exists("LMS Batch", reference_docname)) and bool(
			frappe.db.exists("LMS Batch Enrollment", {"batch": reference_docname, "member": user})
			or is_batch_staff(reference_docname, user=user)
		)
	return False


def check_can_participate(reference_doctype: str | None, reference_docname: str | None) -> None:
	if reference_doctype not in REFERENCE_DOCTYPES:
		frappe.throw(_("Discussions belong to a lesson or a batch."), frappe.PermissionError)
	if not can_participate(reference_doctype, reference_docname):
		frappe.throw(_("You do not have access to this discussion."), frappe.PermissionError)


def has_permission(doc: Document, ptype: str | None = None, user: str | None = None) -> bool:
	"""Participants read and post; authors change their own; Moderators everything."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return True
	topic = doc if doc.doctype == "Discussion Topic" else get_topic(doc.topic)
	if not topic or not can_participate(topic.reference_doctype, topic.reference_docname, user):
		return False
	return ptype not in ("write", "delete") or doc.owner == user


def add_discussion_indexes() -> None:
	"""Frappe ships no index on the columns the Discussion permission queries and the image check
	(images.get_topics_citing_upload, by uploader) filter on. After migrate, as these are Frappe's
	doctypes; add_index skips an index that exists."""
	frappe.db.add_index("Discussion Reply", ["topic"])
	frappe.db.add_index("Discussion Reply", ["owner"])
	frappe.db.add_index("Discussion Topic", ["reference_doctype", "reference_docname"])


def get_topic_query_conditions(user: str | None = None, **kwargs: Any) -> str:
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""
	return render_condition(participant_topics_condition(frappe.qb.DocType("Discussion Topic"), user))


def get_reply_query_conditions(user: str | None = None, **kwargs: Any) -> str:
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""
	topic = frappe.qb.DocType("Discussion Topic")
	topics = frappe.qb.from_(topic).select(topic.name).where(participant_topics_condition(topic, user))
	return render_condition(frappe.qb.DocType("Discussion Reply").topic.isin(topics))


def participant_topics_condition(topic: Table, user: str) -> Criterion:
	"""SQL counterpart of :func:`can_participate`.
	shortcut: a course owner counts without the LMS Instructor role can_edit_course asks for."""
	member = LiteralValue(frappe.db.escape(user))
	lesson = frappe.qb.DocType("Course Lesson")
	course = frappe.qb.DocType("LMS Course")
	enrollment = frappe.qb.DocType("LMS Enrollment")
	batch = frappe.qb.DocType("LMS Batch")
	batch_enrollment = frappe.qb.DocType("LMS Batch Enrollment")

	enrolled_courses = (
		frappe.qb.from_(enrollment).select(enrollment.course).where(enrollment.member == member)
	)
	owned_courses = frappe.qb.from_(course).select(course.name).where(course.owner == member)
	enrolled_lessons = lesson.course.isin(enrolled_courses)
	if locked := get_locked_lessons_of(user):
		enrolled_lessons &= lesson.name.notin(list(locked))
	lessons = (
		frappe.qb.from_(lesson)
		.select(lesson.name)
		.where(
			enrolled_lessons
			| lesson.course.isin(taught_by("LMS Course", user))
			| lesson.course.isin(owned_courses)
		)
	)
	enrolled_batches = (
		frappe.qb.from_(batch_enrollment)
		.select(batch_enrollment.batch)
		.where(batch_enrollment.member == member)
	)
	batches = (
		frappe.qb.from_(batch)
		.select(batch.name)
		.where(batch.name.isin(enrolled_batches) | authored_batch_condition(batch.name, user))
	)
	return ((topic.reference_doctype == "Course Lesson") & topic.reference_docname.isin(lessons)) | (
		(topic.reference_doctype == "LMS Batch") & topic.reference_docname.isin(batches)
	)
