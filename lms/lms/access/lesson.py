# Copyright (c) 2026, Frappe and Contributors
# For license information, please see license.txt

"""Lesson access, the sequential lesson gate, and the File hook for instructor-only lesson media."""

import frappe
from frappe.model.document import Document

from lms.lms.utils import get_membership, guest_access_allowed, views_as_author

# File fields that hold instructor-only lesson media (never served to students).
INSTRUCTOR_FIELDS = {"instructor_content", "instructor_notes"}


def resolve_lesson_access(lesson: str, *, user: str | None = None) -> tuple[bool, bool]:
	"""Return ``(is_instructor, can_access)`` for a lesson, computed in a single pass.

	- ``is_instructor``: can author the lesson's course → all media, incl. instructor files.
	- ``can_access``: ``is_instructor`` OR enrolled member the lesson gate leaves it open to
	  OR (published course AND include_in_preview AND guest access allowed).

	Callers needing only one flag should use :func:`can_access_lesson`; this exists so a
	caller needing both (e.g. get_lesson, which decides instructor-field visibility on top
	of the access gate) resolves the instructor check once instead of twice.
	"""
	if not isinstance(lesson, str) or not lesson:
		return False, False

	lesson_row = frappe.db.get_value("Course Lesson", lesson, ["course", "include_in_preview"], as_dict=True)
	if not lesson_row:
		return False, False

	original_user = frappe.session.user
	user = user or original_user
	try:
		# views_as_author / get_membership / guest_access_allowed read session.user.
		frappe.session.user = user
		if views_as_author(lesson_row.course):
			return True, True
		if get_membership(lesson_row.course, user):
			return False, lesson not in get_locked_lessons(lesson_row.course)
		# Preview is for prospective students of a LIVE course. Require the course to be
		# published so draft lessons don't leak via this gate (matches get_course_details,
		# which already hides unpublished courses from non-authors). Instructors/members
		# are handled above, so unpublishing never locks them out.
		if (
			lesson_row.include_in_preview
			and frappe.db.get_value("LMS Course", lesson_row.course, "published")
			and guest_access_allowed()
		):
			return False, True
		return False, False
	finally:
		frappe.session.user = original_user


def can_access_lesson(lesson: str, *, instructor_only: bool = False, user: str | None = None) -> bool:
	"""Single source of truth for who may read a lesson's resources.

	- instructors / moderators (can_author_course) → all media (incl. instructor files)
	- instructor_only=True → only the above; enrolled students denied
	- else (student media): enrolled member OR (published course AND include_in_preview
	  AND guest access allowed)
	"""
	is_instructor, can_access = resolve_lesson_access(lesson, user=user)
	return is_instructor if instructor_only else can_access


def resolve_lesson_course(lesson: str) -> str | None:
	"""The course a stored lesson is filed under, resolved through its chapter.

	Never `Course Lesson.course`: it is a read-only `fetch_from: chapter.course` mirror,
	and fetch_from is copy-on-save, so re-pointing a chapter at another course leaves
	every lesson under it naming the course it has already left. The chapter is the
	field that moves, so the chapter is the field to read.

	Returns None when the lesson is gone, has no chapter, or names no existing chapter.
	Anything built on this reads that as "no course", which denies everyone but a
	Moderator. The type guard is not decoration: get_value's second argument is
	`filters`, so a mapping would be matched against the whole table and resolve an
	arbitrary lesson.
	"""
	if not isinstance(lesson, str) or not lesson:
		return None

	chapter = frappe.db.get_value("Course Lesson", lesson, "chapter")
	if not chapter:
		return None
	return frappe.db.get_value("Course Chapter", chapter, "course") or None


def enforces_lesson_completion(course: str) -> bool:
	"""Whether the sequential lesson gate applies to the current user on this course.

	Course authors and moderators are exempt (they have no enrollment, so gating would
	park them on the first lesson), unless in student view, and so is anyone who is not
	enrolled — sequencing is meaningless without progress, and their access is already
	decided by include_in_preview.
	"""
	if not isinstance(course, str) or not course:
		return False
	if not frappe.db.get_value("LMS Course", course, "enforce_lesson_completion"):
		return False
	if views_as_author(course):
		return False
	return bool(get_membership(course))


def _lock_state(course: str) -> tuple[set, list, set]:
	"""``(locked names, every name in course order, completed names)``.

	Reads no enrollment pointer: SCORMRenderer runs the lock check on every asset
	request of a package, and only needs the lock set.
	"""
	if not enforces_lesson_completion(course):
		return set(), [], set()

	# Local import: utils imports from lms.lms.access at call time, so importing utils at
	# module load would create a cycle (same reason get_lesson imports this lazily).
	from lms.lms.lessons.progress import (
		compute_locked_lessons,
		get_completed_lessons,
		get_ordered_lesson_rows,
	)

	rows = get_ordered_lesson_rows(course)
	completed = get_completed_lessons(course, rows)
	names = [row.name for row in rows]
	return compute_locked_lessons(names, completed), names, completed


def get_lesson_gate(course: str) -> tuple[set, str | None]:
	"""``(locked lesson names, the lesson to resume at)`` for the current user.

	The resume lesson is derived from the same ordered list that produced the lock set:
	the first incomplete lesson, which the rule leaves open by construction. The
	LMS Enrollment pointer is only a hint and is used only when it is itself unlocked —
	save_progress wrote it under whatever rules applied at the time (the setting may
	have been off, the chapters may have been reordered since), so trusting it blindly
	can redirect a student to a lesson that is locked, which is a dead end.

	Both values are empty/None when the gate does not apply to this user.
	"""
	locked, names, completed = _lock_state(course)
	if not names:
		return locked, None

	resume = None
	for name in names:
		if name not in completed:
			resume = name
			break
	# Every lesson is complete, so nothing is locked and the first lesson is as good a
	# landing spot as any.
	if resume is None:
		resume = names[0]

	pointer = frappe.db.get_value(
		"LMS Enrollment", {"course": course, "member": frappe.session.user}, "current_lesson"
	)
	if pointer and pointer not in locked:
		resume = pointer

	return locked, resume


def get_locked_lessons(course: str) -> set:
	"""Lesson names the current user may not open yet. Empty when the gate does not apply."""
	return _lock_state(course)[0]


def get_locked_lessons_of(user: str) -> set[str]:
	"""Every lesson the gate holds back from `user`, across the gated courses they are enrolled in."""
	enrollment = frappe.qb.DocType("LMS Enrollment")
	course = frappe.qb.DocType("LMS Course")
	gated = (
		frappe.qb.from_(enrollment)
		.join(course)
		.on(course.name == enrollment.course)
		.select(course.name)
		.where((enrollment.member == user) & (course.enforce_lesson_completion == 1))
		.run(pluck=True)
	)
	if not gated:
		return set()

	original_user = frappe.session.user
	try:
		# The gate reads session.user, as resolve_lesson_access does.
		frappe.session.user = user
		return set().union(*(get_locked_lessons(name) for name in gated))
	finally:
		frappe.session.user = original_user


def file_has_permission(doc: Document, ptype: str = "read", user: str | None = None) -> bool:
	"""File has_permission hook: deny-only tightening for instructor-only lesson files.

	For private Files attached to a Course Lesson via instructor_content /
	instructor_notes, deny ALL access (read and authoring) to anyone who cannot
	author the course. For every other File, return True (no opinion) so the
	student/native serving path is unaffected.

	Instructor-only access == can author the course == can_access_lesson with
	instructor_only=True, so delegate to it (the single source of truth) rather
	than re-implementing the course lookup / session swap. This is fail-closed: a
	missing/deleted owning lesson makes can_access_lesson return False, denying the
	orphaned instructor file.
	"""
	user = user or frappe.session.user

	if doc.attached_to_doctype != "Course Lesson":
		return True
	if doc.attached_to_field not in INSTRUCTOR_FIELDS:
		return True

	if can_access_lesson(doc.attached_to_name, instructor_only=True, user=user):
		return True

	frappe.logger("lms.security").warning(
		"Lesson resource access denied: user=%s file=%s field=%s lesson=%s",
		user,
		doc.name,
		doc.attached_to_field,
		doc.attached_to_name,
	)
	return False
