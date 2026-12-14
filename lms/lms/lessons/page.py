"""The lesson page and the lesson editor."""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from lms.lms.access.course import can_author_course
from lms.lms.access.lesson import resolve_lesson_course
from lms.lms.lessons.outline import gate_redirect, get_lesson_icon, get_lesson_index
from lms.lms.lessons.progress import get_neighbour_lesson, get_progress, get_video_details
from lms.lms.private_media import rewrite_private_media
from lms.lms.users.public import get_public_instructors
from lms.lms.utils import answers_as_student, can_read_course, get_membership, guest_access_required


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - guests are served only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(dict)
@answers_as_student("LMS Course")
def get_lesson(course: str, chapter: int, lesson: int, student_view: str | None = None) -> dict:
	"""Lesson `chapter`-`lesson` of a course, with its neighbours and the caller's progress.
	Locked lessons answer `locked` and where to resume; lessons the caller may not open
	answer `no_preview`. Instructor fields come back only to the course's authors."""
	# An unpublished course is authoring-only: its lesson and course titles stay with
	# its authors and learners, so the locked and no-preview answers below never run.
	if not can_read_course(course):
		return {}

	ChapterReference = frappe.qb.DocType("Chapter Reference")
	CourseChapter = frappe.qb.DocType("Course Chapter")

	chapter_row = (
		frappe.qb.from_(ChapterReference)
		.join(CourseChapter)
		.on(CourseChapter.name == ChapterReference.chapter)
		.select(ChapterReference.chapter.as_("name"), CourseChapter.title.as_("title"))
		.where(ChapterReference.parent == course)
		.where(ChapterReference.idx == chapter)
		.limit(1)
	).run(as_dict=1)
	if not chapter_row:
		return gate_redirect(course)

	chapter_name = chapter_row[0].name
	chapter_title = chapter_row[0].title

	lesson_name = frappe.db.get_value("Lesson Reference", {"parent": chapter_name, "idx": lesson}, "lesson")
	if not lesson_name:
		return gate_redirect(course)

	lesson_details = frappe.db.get_value(
		"Course Lesson",
		lesson_name,
		[
			"name",
			"title",
			"include_in_preview",
			"is_scorm_package",
			"body",
			"creation",
			"youtube",
			"quiz_id",
			"question",
			"file_type",
			"instructor_notes",
			"course",
			"content",
			"instructor_content",
		],
		as_dict=1,
	)

	if not lesson_details:
		return gate_redirect(course)

	# Local import: permissions imports from utils at module load, so importing it
	# at the top of utils would create a cycle.
	from lms.lms.access.lesson import get_lesson_gate

	locked, resume = get_lesson_gate(course)
	if lesson_name in locked:
		return {
			"locked": 1,
			"title": lesson_details.title,
			"course_title": frappe.get_cached_value("LMS Course", course, "title"),
			"redirect_to": get_lesson_index(resume) if resume else "1-1",
		}

	if lesson_details.is_scorm_package:
		return {
			"is_scorm_package": True,
			"chapter_name": chapter_name,
		}

	membership = get_membership(course)
	course_info = frappe.get_cached_value(
		"LMS Course",
		course,
		["title", "paid_certificate", "disable_self_learning"],
		as_dict=True,
	)

	# Local import: permissions imports from utils at module load, so importing it
	# at the top of utils would create a cycle.
	from lms.lms.access.lesson import resolve_lesson_access

	# Resolve instructor status (governs instructor-only field visibility) and overall
	# access in one pass, so the instructor check isn't computed twice.
	is_instructor, can_access = resolve_lesson_access(lesson_name)
	if not can_access:
		return {
			"no_preview": 1,
			"title": lesson_details.title,
			"course_title": course_info.title,
			"disable_self_learning": course_info.disable_self_learning,
		}

	# instructor_content / instructor_notes are instructor-only (lms.lms.access.lesson.INSTRUCTOR_FIELDS).
	# Never leak them to students or preview guests, who also pass the gate above.
	if not is_instructor:
		lesson_details.instructor_content = None
		lesson_details.instructor_notes = None
		# A scenario's right answer and a role-play's rubric stay on the server.
		from lms.lms.ai.course_learning import learner_content

		lesson_details.content = learner_content(lesson_details.content)

	if frappe.session.user == "Guest":
		progress = 0
	else:
		progress = get_progress(course, lesson_details.name)

	neighbours = get_neighbour_lesson(course, chapter, lesson)

	lesson_details.chapter_title = chapter_title
	lesson_details.next = neighbours["next"]
	lesson_details.progress = progress
	lesson_details.prev = neighbours["prev"]
	lesson_details.membership = membership
	lesson_details.icon = get_lesson_icon(lesson_details.body, lesson_details.content)
	lesson_details.instructors = get_public_instructors("LMS Course", course)
	lesson_details.course_title = course_info.title
	lesson_details.paid_certificate = course_info.paid_certificate
	lesson_details.disable_self_learning = course_info.disable_self_learning
	lesson_details.videos = get_video_details(lesson_name, course)

	# Rewrite for EVERYONE, not just guests: native /private/files/ needs a Course
	# Lesson read role-perm that students/guests lack, so all private media is routed
	# through the access-gated serve_resource endpoint.
	lesson_details.content = rewrite_private_media(lesson_details.content)
	lesson_details.instructor_content = rewrite_private_media(lesson_details.instructor_content)

	return lesson_details


@frappe.whitelist(methods=["GET"])
def get_lesson_creation_details(course: str, chapter: int, lesson: int) -> dict:
	"""Lesson `chapter`-`lesson` with its instructor fields, for the course's authors to edit."""
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to edit this course."), frappe.PermissionError)
	chapter_name = frappe.db.get_value("Chapter Reference", {"parent": course, "idx": chapter}, "chapter")
	lesson_name = frappe.db.get_value("Lesson Reference", {"parent": chapter_name, "idx": lesson}, "lesson")

	lesson_details = None
	if lesson_name:
		if not can_author_course(resolve_lesson_course(lesson_name)):
			frappe.throw(_("You do not have permission to edit this lesson."), frappe.PermissionError)
		lesson_details = frappe.db.get_value(
			"Course Lesson",
			lesson_name,
			[
				"name",
				"title",
				"include_in_preview",
				"body",
				"content",
				"instructor_notes",
				"instructor_content",
				"youtube",
				"quiz_id",
			],
			as_dict=1,
		)

	return {
		"course_title": frappe.db.get_value("LMS Course", course, "title"),
		"chapter": frappe.db.get_value("Course Chapter", chapter_name, ["title", "name"], as_dict=True),
		"lesson": lesson_details,
	}
