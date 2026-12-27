# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from pypika.terms import LiteralValue

from lms.lms.access.course import (
	COURSE_READ_PTYPES,
	can_access_course,
	can_edit_course,
	course_read_condition,
	refuse_foreign_outline_rows,
	render_condition,
)
from lms.lms.access.lesson import can_access_lesson, enforces_lesson_completion, get_locked_lessons
from lms.lms.doctype.course_lesson.course_lesson import LESSON_RECORDS, enqueue_progress_recalculation
from lms.lms.learner_access import can_read
from lms.lms.learner_methods import allow_learners
from lms.lms.lessons.outline import (
	OutlineChapter,
	build_outline,
	get_outline_chapter,
	get_outline_lessons,
	get_scorm_files,
	update_lesson_count,
)
from lms.lms.lessons.progress import get_completed_lessons
from lms.lms.roles import Member
from lms.lms.scorm import package, serve
from lms.lms.utils import answers_as_student, can_read_course, guest_access_required, views_as_author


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
		scorm: DF.Link | None
		scorm_package: DF.Link | None
		scorm_package_path: DF.Code | None
		title: DF.Data
	# end: auto-generated types

	def validate(self) -> None:
		before = self.get_doc_before_save()
		stored = {row.lesson for row in before.lessons} if before else set()
		added = {row.lesson for row in self.lessons} - stored
		refuse_foreign_outline_rows(self.course, "Course Lesson", added)
		if self.scorm and self.has_value_changed("scorm"):
			refuse_foreign_outline_rows(self.course, "LMS SCORM Package", [self.scorm])

	def on_update(self) -> None:
		self.update_lesson_count()

	def update_lesson_count(self) -> None:
		update_lesson_count(self.course)

	def on_trash(self) -> None:
		package.release(self.scorm, self.name)
		self._remove_from_course_outline()
		self._delete_lessons()
		# Records of a lesson that moved away before the move took its records along.
		for doctype in LESSON_RECORDS:
			frappe.db.set_value(doctype, {"chapter": self.name}, "chapter", None)

	def after_delete(self) -> None:
		# Once for the chapter, not once per lesson it took.
		enqueue_progress_recalculation(self.course)

	def _remove_from_course_outline(self) -> None:
		frappe.db.delete("Chapter Reference", {"chapter": self.name})
		remaining = frappe.get_all(
			"Chapter Reference",
			{"parent": self.course, "parenttype": "LMS Course"},
			pluck="name",
			order_by="idx",
		)
		for idx, name in enumerate(remaining, start=1):
			frappe.db.set_value("Chapter Reference", name, "idx", idx)

	def _delete_lessons(self) -> None:
		# The lesson references link each lesson, so they go before the lessons.
		frappe.db.delete("Lesson Reference", {"parent": self.name, "parenttype": self.doctype})
		for lesson in frappe.get_all("Course Lesson", {"chapter": self.name}, pluck="name"):
			# nosemgrep: lms-unjustified-ignore-permissions - the chapter delete was authorised; its lessons go with it
			frappe.delete_doc(
				"Course Lesson", lesson, ignore_permissions=True, flags={"in_chapter_delete": True}
			)


def resolve_scorm_access(course: str, lesson: str | None) -> frappe._dict:
	"""``can_access`` and ``locked``: the pair serve.check_access refuses the
	package bytes on, named once so the player's answer and the byte gate cannot drift."""
	if not lesson:
		return frappe._dict(can_access=False, locked=False)
	# A locked lesson is one its member may not open yet, so can_access_lesson refuses it too.
	if lesson in get_locked_lessons(course):
		return frappe._dict(can_access=True, locked=True)
	return frappe._dict(can_access=can_access_lesson(lesson), locked=False)


def get_scorm_lesson(chapter: str) -> str | None:
	"""The lesson a SCORM chapter's access is decided by. upsert_chapter creates exactly
	one; order_by keeps the answer deterministic if that ever changes."""
	return frappe.db.get_value("Lesson Reference", {"parent": chapter}, "lesson", order_by="idx asc")


@allow_learners
@frappe.whitelist(methods=["GET"])
def get_scorm_playback(chapter: str) -> dict:
	"""What the SCORM player may render for this chapter, resolved server side: the package's
	status, and a play URL once it is Ready. locked, can_access and lesson travel along because
	only the server knows which of the page's states applies."""
	if not isinstance(chapter, str) or not chapter:
		frappe.throw(_("chapter must be a non-empty string"))

	row = frappe.db.get_value(
		"Course Chapter", chapter, ["name", "course", "title", "course_title", "scorm"], as_dict=True
	)
	# Answered before the permission check so a name that resolves to nothing does not
	# reach frappe.get_doc.
	if not row:
		frappe.throw(_("Chapter {0} not found").format(chapter), frappe.DoesNotExistError)
	if not can_read("Course Chapter", row.name):
		raise frappe.PermissionError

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
	scorm = row.scorm and frappe.db.get_value(
		"LMS SCORM Package",
		row.scorm,
		["name", "status", "error", "package_file", "launch_path"],
		as_dict=True,
	)
	status = package.ensure_extracted(scorm) if scorm else "Missing"
	playable = access.can_access and not access.locked and status == "Ready" and scorm.launch_path
	return {
		"chapter": row.name,
		"course": row.course,
		"title": row.title,
		"course_title": row.course_title,
		"lesson": lesson,
		"locked": 1 if access.locked else 0,
		"can_access": 1 if access.can_access else 0,
		"status": status,
		# Why a package failed is for the people who can upload another.
		"error": scorm.error if scorm and views_as_author(row.course) else None,
		# Behind a play token: the package runs sandboxed, without the session cookie.
		"launch_file": serve.get_play_url(scorm, lesson) if playable else None,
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

	# `course` is set_only_once, so a save cannot move the row to another course.
	if can_edit_course(course, user=user):
		return True

	if ptype in COURSE_READ_PTYPES:
		# The Instructor role reads the SCORM fields, so it reads only chapters it authors.
		return not Member(user).is_instructor and can_access_course(course, user=user)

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
	condition = course_read_condition(user)
	if not condition:
		return ""

	chapter = frappe.qb.DocType("Course Chapter")
	course = frappe.qb.DocType("LMS Course")
	user = user or frappe.session.user
	if Member(user).is_instructor:
		member = LiteralValue(frappe.db.escape(user))
		instructor = frappe.qb.DocType("Course Instructor")
		taught = (
			frappe.qb.from_(instructor)
			.select(instructor.parent)
			.where((instructor.instructor == member) & (instructor.parenttype == "LMS Course"))
		)
		condition = (course.owner == member) | course.name.isin(taught)
	readable = frappe.qb.from_(course).select(course.name).where(condition)
	return render_condition(chapter.course.isin(readable))


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - guests are served only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=20000, seconds=60 * 60)
@guest_access_required(list)
@answers_as_student("LMS Course")
def get_course_outline(
	course: str, progress: bool = False, student_view: str | None = None
) -> list[OutlineChapter]:
	"""Chapters with their lesson titles, numbers and icons; with `progress`, which lessons
	the caller completed and which the lesson gate locks. Readers of the course see every
	lesson title; the lesson itself comes from get_lesson."""
	if not isinstance(course, str):
		frappe.throw(_("Course must be a string."))

	if not can_read_course(course):
		return []

	chapters = get_outline_chapter(course)
	if not chapters:
		return []

	# get_outline_chapter reads through frappe.qb, which consults no permission layer at
	# all — not the DocPerm rows, not the permlevel — and this endpoint answers guests.
	# can_edit_course is the predicate the only reader's own save is refused on.
	if any(c.is_scorm_package and c.scorm for c in chapters) and not views_as_author(course):
		for chapter in chapters:
			chapter.scorm = None

	lesson_rows = get_outline_lessons([c.name for c in chapters])
	files_by_name = get_scorm_files(chapters)
	completed = get_completed_lessons(course, lesson_rows) if progress else set()

	enforce = enforces_lesson_completion(course) if progress else False

	return build_outline(chapters, lesson_rows, files_by_name, completed, progress, enforce)
