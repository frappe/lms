# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from lms.lms.access.course import (
	COURSE_READ_PTYPES,
	_course_read_condition,
	can_access_course,
	can_author_course,
	render_condition,
)
from lms.lms.doctype.course_lesson.course_lesson import enqueue_progress_recalculation
from lms.lms.scorm_player import get_play_url
from lms.lms.utils import get_lesson_count


class CourseChapter(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lesson_reference.lesson_reference import LessonReference

		course: DF.Link
		course_title: DF.Data | None
		is_scorm_package: DF.Check
		launch_file: DF.Code | None
		lessons: DF.Table[LessonReference]
		manifest_file: DF.Code | None
		scorm_package: DF.Link | None
		scorm_package_path: DF.Code | None
		title: DF.Data
	# end: auto-generated types

	def on_update(self):
		self.update_lesson_count()

	def update_lesson_count(self):
		"""Update lesson count in the course"""
		frappe.db.set_value("LMS Course", self.course, "lessons", get_lesson_count(self.course))

	def on_trash(self):
		if self.is_scorm_package:
			from lms.lms.api import delete_scorm_package

			delete_scorm_package(self.name)
		self._remove_from_course_outline()
		self._delete_lessons()

	def after_delete(self):
		# Once for the chapter, not once per lesson it took.
		enqueue_progress_recalculation(self.course)

	def _remove_from_course_outline(self):
		frappe.db.delete("Chapter Reference", {"chapter": self.name})
		remaining = frappe.get_all(
			"Chapter Reference",
			{"parent": self.course, "parenttype": "LMS Course"},
			pluck="name",
			order_by="idx",
		)
		for idx, name in enumerate(remaining, start=1):
			frappe.db.set_value("Chapter Reference", name, "idx", idx)

	def _delete_lessons(self):
		# The lesson references link each lesson, so they go before the lessons.
		frappe.db.delete("Lesson Reference", {"parent": self.name, "parenttype": self.doctype})
		for lesson in frappe.get_all("Course Lesson", {"chapter": self.name}, pluck="name"):
			# nosemgrep: lms-unjustified-ignore-permissions - the chapter delete was authorised; its lessons go with it
			frappe.delete_doc(
				"Course Lesson", lesson, ignore_permissions=True, flags={"in_chapter_delete": True}
			)


def resolve_scorm_access(course: str, lesson: str | None) -> frappe._dict:
	"""``can_access`` and ``locked``: the pair SCORMRenderer._check_permission refuses the
	package bytes on, named once so the player's answer and the byte gate cannot drift."""
	# Local import: lms.lms.access.lesson reaches utils at module load and utils reaches back at
	# call time, so a top-level import would close that cycle.
	from lms.lms.access.lesson import can_access_lesson, get_locked_lessons

	if not lesson:
		return frappe._dict(can_access=False, locked=False)
	if not can_access_lesson(lesson):
		# locked cannot be True here: can_access is False only for a non-member, and
		# enforces_lesson_completion is False without a membership. The early return keeps
		# the short-circuit _check_permission had — it runs on every asset of a package.
		return frappe._dict(can_access=False, locked=False)
	return frappe._dict(can_access=True, locked=lesson in get_locked_lessons(course))


def get_scorm_lesson(chapter: str) -> str | None:
	"""The lesson a SCORM chapter's access is decided by. upsert_chapter creates exactly
	one; order_by keeps the answer deterministic if that ever changes."""
	return frappe.db.get_value("Lesson Reference", {"parent": chapter}, "lesson", order_by="idx asc")


@frappe.whitelist()
def get_scorm_playback(chapter: str) -> dict:
	"""What the SCORM player may render for this chapter, resolved server side. launch_file
	is permlevel 1, so the /api/resource read the player used to make no longer carries it;
	locked, can_access and lesson travel along because only the server knows which of the
	page's four states applies."""
	if not isinstance(chapter, str) or not chapter:
		frappe.throw(_("chapter must be a non-empty string"))

	row = frappe.db.get_value(
		"Course Chapter",
		chapter,
		["name", "course", "title", "course_title", "launch_file"],
		as_dict=True,
	)
	# Answered before the permission check so a name that resolves to nothing does not
	# reach frappe.get_doc, and it discloses nothing: every account here holds read.
	if not row:
		frappe.throw(_("Chapter {0} not found").format(chapter), frappe.DoesNotExistError)
	frappe.has_permission("Course Chapter", ptype="read", doc=row.name, throw=True)

	lesson = get_scorm_lesson(row.name)
	return _scorm_playback_payload(row, lesson, resolve_scorm_access(row.course, lesson))


def _scorm_playback_payload(row: frappe._dict, lesson: str | None, access: frappe._dict) -> dict:
	"""The answer, and the one withholding worth recording: only `locked` is logged, since
	it is reachable only for someone already enrolled and so is the one state that says a
	student went around a gate holding shut for them."""
	if access.locked:
		frappe.logger("lms.security").warning(
			"SCORM launch file withheld from a locked chapter: user=%s chapter=%s",
			frappe.session.user,
			row.name,
		)
	playable = access.can_access and not access.locked
	return {
		"chapter": row.name,
		"course": row.course,
		"title": row.title,
		"course_title": row.course_title,
		"lesson": lesson,
		"locked": 1 if access.locked else 0,
		"can_access": 1 if access.can_access else 0,
		# Behind a play token: the package runs sandboxed, without the session cookie.
		"launch_file": get_play_url(row.launch_file, lesson) if playable else None,
	}


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	"""Single-document counterpart of :func:`get_permission_query_conditions`: the
	``LMS Course`` rule applied to ``doc.course``. Author is checked first so a
	Moderator keeps access to a chapter whose course is gone."""
	course = doc.get("course")
	if not course:
		# A new row defers to validate()'s mandatory check; a saved one is denied
		# unless the list layer doesn't narrow this user either.
		return doc.is_new() or not get_permission_query_conditions(user)

	# Authorise against the stored course too, or a submitted `course` moves the row.
	stored = None if doc.is_new() else frappe.db.get_value("Course Chapter", doc.name, "course")
	courses = (course, stored) if stored and stored != course else (course,)
	if all(can_author_course(c, user=user) for c in courses):
		return True

	if ptype in COURSE_READ_PTYPES:
		return can_access_course(stored or course, user=user)

	frappe.logger("lms.security").warning(
		"Chapter authoring denied: user=%s chapter=%s course=%s ptype=%s",
		user or frappe.session.user,
		doc.name,
		course,
		ptype,
	)
	return False


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of :func:`has_permission`'s read branch, as SQL.
	A chapter whose course row is gone matches nothing."""
	condition = _course_read_condition(user)
	if not condition:
		return ""

	chapter = frappe.qb.DocType("Course Chapter")
	course = frappe.qb.DocType("LMS Course")
	readable = frappe.qb.from_(course).select(course.name).where(condition)
	return render_condition(chapter.course.isin(readable))
