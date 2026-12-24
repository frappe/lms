"""Where a quiz, assignment or exercise is used: its lessons, courses and batches."""

import frappe
import frappe.share
from pypika.queries import QueryBuilder

from lms.lms.access.authored import role_parents
from lms.lms.access.lesson import get_locked_lessons, resolve_lesson_course
from lms.lms.access.request_memo import memoize_for_request
from lms.lms.people import GRADER, is_eligible

# Doctypes an assessment placement can name; anything else is refused outright.
ASSESSMENT_DOCTYPES = ("LMS Quiz", "LMS Assignment", "LMS Programming Exercise")


# Doctypes carrying a pre-placement-table course stamp. LMS Programming Exercise
# has no course field at all.
LEGACY_STAMP_DOCTYPES = ("LMS Quiz", "LMS Assignment")


def enrolled_in(courses: set, user: str) -> set:
	"""Which of `courses` `user` is enrolled in -- one query for every candidate
	course, not one per course."""
	if not courses:
		return set()
	return set(
		frappe.get_all(
			"LMS Enrollment",
			filters={"member": user, "course": ("in", list(courses))},
			pluck="course",
		)
	)


def _evaluated_courses(user: str) -> QueryBuilder:
	"""Courses of an existing batch `user` is a Grader of, as a subquery."""
	batch_course = frappe.qb.DocType("Batch Course")
	batch = frappe.qb.DocType("LMS Batch")
	return (
		frappe.qb.from_(batch_course)
		.join(batch)
		.on(batch.name == batch_course.parent)
		.select(batch_course.course)
		.where(
			batch_course.parent.isin(role_parents("LMS Batch", GRADER, user))
			& (batch_course.parenttype == "LMS Batch")
		)
	)


def _member_reaches_a_placement(course: str, lessons: set, user: str) -> bool:
	"""An already-enrolled member reaches it through a lesson the sequential gate
	leaves open."""
	locked = get_locked_lessons(course, user)
	# A placement with no owning lesson cannot be checked against the lock set at all:
	# `None not in locked` is true of every course, which would grant a still-locked
	# assessment to any enrolled member.
	return not locked or any(lesson and lesson not in locked for lesson in lessons)


@memoize_for_request
def running_batches(doctype: str, name: str) -> list:
	"""Batches whose assessment list references this assessment, joined against
	LMS Batch so a deleted batch's stray row is dropped."""
	assessment = frappe.qb.DocType("LMS Assessment")
	batch = frappe.qb.DocType("LMS Batch")
	return (
		frappe.qb.from_(assessment)
		.join(batch)
		.on(batch.name == assessment.parent)
		.select(assessment.parent)
		.where((assessment.assessment_type == doctype) & (assessment.assessment_name == name))
	).run(pluck=True)


def _resolve_lesson_courses(lessons: list) -> dict:
	"""``{lesson: course}`` for every lesson in `lessons`, resolved through its
	chapter like :func:`resolve_lesson_course` -- one query for the whole set."""
	if not lessons:
		return {}
	lesson = frappe.qb.DocType("Course Lesson")
	chapter = frappe.qb.DocType("Course Chapter")
	rows = (
		frappe.qb.from_(lesson)
		.join(chapter)
		.on(chapter.name == lesson.chapter)
		.select(lesson.name, chapter.course)
		.where(lesson.name.isin(lessons))
	).run(as_dict=True)
	return {row.name: row.course for row in rows if row.course}


@memoize_for_request
def course_placements(doctype: str, name: str) -> dict:
	"""``{course: {lesson, ...}}`` for every course a student-visible lesson places
	it in, plus (for a quiz) the lessons naming it by the hand-set `quiz_id`."""
	lessons = _placement_lessons(doctype, name)[0]
	if doctype == "LMS Quiz":
		lessons = lessons + frappe.get_all("Course Lesson", filters={"quiz_id": name}, pluck="name")

	placements = {}
	for lesson, course in _resolve_lesson_courses(lessons).items():
		placements.setdefault(course, set()).add(lesson)
	return placements


@memoize_for_request
def _author_only_courses(doctype: str, name: str) -> set:
	"""Courses that reach this assessment only through authorship: an
	instructor_only placement, or the pre-placement-table course stamp."""
	lessons = _placement_lessons(doctype, name)[1]
	courses = set(_resolve_lesson_courses(lessons).values())
	_add_legacy_stamp_course(doctype, name, courses)
	return courses


@memoize_for_request
def _placement_lessons(doctype: str, name: str) -> tuple[list, list]:
	"""The lessons placing this assessment for learners, then those placing it for instructors
	only, from the table a lesson save rebuilds."""
	rows = frappe.get_all(
		"LMS Lesson Assessment",
		filters={"assessment_type": doctype, "assessment_name": name, "parenttype": "Course Lesson"},
		fields=["parent", "instructor_only"],
		order_by="creation desc",
	)
	return (
		[row.parent for row in rows if not row.instructor_only],
		[row.parent for row in rows if row.instructor_only],
	)


def _add_legacy_stamp_course(doctype: str, name: str, courses: set) -> None:
	"""Fold in the pre-placement-table course stamp, which only ever grants an
	author. The stamp's own lesson wins over the stamped course whenever it
	resolves; the stamped course is the fallback."""
	if doctype not in LEGACY_STAMP_DOCTYPES:
		return
	# LMS Assignment has a course and no lesson: its course is author-picked, so
	# there was never a lesson stamp to resolve through.
	fields = ["course", "lesson"] if doctype == "LMS Quiz" else ["course"]
	stamp = frappe.get_cached_value(doctype, name, fields, as_dict=True)
	resolved = resolve_lesson_course(stamp.lesson) if stamp.get("lesson") else None
	course = resolved or stamp.course
	if course:
		courses.add(course)


def _graded_courses(user: str, courses: set) -> set:
	"""Which of `courses` `user` is a Grader of."""
	if not courses or not is_eligible(user, GRADER, "LMS Course"):
		return set()
	return set(courses) & set(role_parents("LMS Course", GRADER, user).run(pluck=True))
