"""A member's progress through a course, and which lessons are locked for them."""

import frappe
from frappe.utils import cint, flt

from lms.lms.doctype.lms_enrollment.lms_enrollment import update_enrollment
from lms.lms.locking import locked_get_all
from lms.lms.program_progress import queue_progress_recount
from lms.lms.utils import hides_own_enrollment


def get_progress(course: str, lesson: str, member: str = None) -> str | None:
	if not member:
		member = frappe.session.user
	if hides_own_enrollment(course, member):
		return None

	return frappe.db.exists(
		"LMS Course Progress",
		{"course": course, "member": member, "lesson": lesson, "status": "Complete"},
		["status"],
	)


def get_course_progress(course: str, member: str = None, for_update: bool = False) -> float:
	"""Returns the course progress of the session user. Pass for_update when the result is
	written back, so the count sees lessons other requests completed meanwhile."""
	chapters = frappe.get_all("Chapter Reference", {"parent": course}, pluck="chapter")
	if not chapters:
		return 0
	lessons = frappe.get_all("Lesson Reference", {"parent": ("in", chapters)}, pluck="lesson")
	if not lessons:
		return 0
	member = member or frappe.session.user
	if for_update:
		completed_lessons = count_completed_lessons_locked(course, member, lessons)
	else:
		completed_lessons = frappe.db.count(
			"LMS Course Progress",
			{"course": course, "member": member, "status": "Complete", "lesson": ("in", lessons)},
		)
	precision = cint(frappe.db.get_default("float_precision")) or 3
	return flt(min(completed_lessons / len(lessons) * 100, 100), precision)


def count_completed_lessons_locked(course: str, member: str, lessons: list[str]) -> int:
	# Locked through the (member, course) index, so a recount locks only this
	# enrolment's rows: two learners in one course, or one learner in two courses,
	# lock disjoint ranges and cannot deadlock.
	rows = locked_get_all("LMS Course Progress", {"member": member, "course": course}, ["lesson", "status"])
	outline = set(lessons)
	return sum(1 for row in rows if row.lesson in outline and row.status == "Complete")


def get_completed_lessons(course: str, lesson_rows: list, user: str | None = None) -> set:
	user = user or frappe.session.user
	if user == "Guest" or not lesson_rows or hides_own_enrollment(course, user):
		return set()
	return set(
		frappe.get_all(
			"LMS Course Progress",
			filters={
				"course": course,
				"member": user,
				"status": "Complete",
				"lesson": ("in", [lr.name for lr in lesson_rows]),
			},
			pluck="lesson",
		)
	)


def compute_locked_lessons(ordered_lesson_names: list, completed: set) -> set:
	"""Lesson names a student may not open yet, given the course order and what they finished.

	A lesson is open when it is at or before the first incomplete lesson, or when the
	student already completed it (so enabling the setting mid-cohort never revokes
	access to work already done).

	Names are deduped on first occurrence: a lesson reachable from two chapters would
	otherwise be locked by its later occurrence and, since the return value is a set of
	names, lock its earlier one too — with lesson one locked, even the redirect target
	is locked and the course is a dead end.
	"""
	locked = set()
	seen = set()
	past_first_incomplete = False
	for name in ordered_lesson_names:
		if name in seen:
			continue
		seen.add(name)
		if name in completed:
			continue
		if past_first_incomplete:
			locked.add(name)
		else:
			past_first_incomplete = True
	return locked


def get_ordered_lesson_rows(course: str) -> list:
	"""Lesson identity rows for a course, in (chapter idx, lesson idx) order."""
	return get_ordered_lesson_rows_of([course])


def get_ordered_lesson_rows_of(courses: list[str]) -> list:
	"""Lesson identity rows for each course, in (chapter idx, lesson idx) order, one query for all.

	Deliberately narrow. The lock rule needs nothing but names and order, so this must
	not reuse get_outline_lessons: that selects body and content, the two largest text
	columns, and every gated lesson view would then transfer the whole course.

	The joins mirror get_outline_chapter / get_outline_lessons exactly (both reference
	tables inner-joined to their target doctype) so this list and the one build_outline
	derives its locks from can never diverge over a dangling reference row.
	"""
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	CourseChapter = frappe.qb.DocType("Course Chapter")
	LessonReference = frappe.qb.DocType("Lesson Reference")
	CourseLesson = frappe.qb.DocType("Course Lesson")
	return (
		frappe.qb.from_(ChapterReference)
		.join(CourseChapter)
		.on(CourseChapter.name == ChapterReference.chapter)
		.join(LessonReference)
		.on(LessonReference.parent == CourseChapter.name)
		.join(CourseLesson)
		.on(CourseLesson.name == LessonReference.lesson)
		.select(
			CourseLesson.name.as_("name"),
			ChapterReference.parent.as_("course"),
			ChapterReference.chapter.as_("chapter_name"),
			ChapterReference.idx.as_("chapter_idx"),
			LessonReference.idx.as_("lesson_idx"),
		)
		.where(ChapterReference.parent.isin(courses))
		.orderby(ChapterReference.idx)
		.orderby(LessonReference.idx)
	).run(as_dict=True)


def get_video_details(lesson_name: str, course: str) -> list:
	if hides_own_enrollment(course):
		return []
	return frappe.get_all(
		"LMS Video Watch Duration",
		{"lesson": lesson_name, "member": frappe.session.user},
		["source", "watch_time"],
	)


def get_neighbour_lesson(course: str, chapter: int, lesson: int) -> dict:
	ChapterReference = frappe.qb.DocType("Chapter Reference")
	LessonReference = frappe.qb.DocType("Lesson Reference")

	rows = (
		frappe.qb.from_(ChapterReference)
		.join(LessonReference)
		.on(LessonReference.parent == ChapterReference.chapter)
		.select(
			ChapterReference.idx.as_("chapter_idx"),
			LessonReference.idx.as_("lesson_idx"),
		)
		.where(ChapterReference.parent == course)
		.orderby(ChapterReference.idx)
		.orderby(LessonReference.idx)
	).run(as_dict=True)

	numbers = [f"{r.chapter_idx}.{r.lesson_idx}" for r in rows]
	current = f"{chapter}.{lesson}"
	try:
		index = numbers.index(current)
	except ValueError:
		return {"prev": None, "next": None}

	return {
		"prev": numbers[index - 1] if index > 0 else None,
		"next": numbers[index + 1] if index + 1 < len(numbers) else None,
	}


def recalculate_course_progress(course: str, member: str) -> None:
	# Locked before counting, so two completions for one enrollment recompute one after
	# the other and the second counts the first's lesson.
	membership = frappe.db.get_value(
		"LMS Enrollment",
		{
			"member": member,
			"course": course,
		},
		"name",
		for_update=True,
	)
	if not membership:
		# No enrollment to write, but the member's programs still need rolling up.
		queue_progress_recount(member)
		return

	progress = get_course_progress(course, member, for_update=True)

	# A raw set_value here fired no doc events at all, so On Update webhooks and
	# DocType Event scripts never ran. update_enrollment() writes outside the version
	# guard but dispatches the save events; on_update rolls up program progress.
	update_enrollment(membership, {"progress": progress})
