"""When a lesson counts as complete, and recording it."""

import frappe
from frappe import _
from frappe.query_builder.functions import Count
from frappe.utils import cint, flt

from lms.lms.doctype.lms_enrollment.lms_enrollment import (
	LMSEnrollment,
	batched_enrollment_updates,
	update_enrollment,
)
from lms.lms.embeds import get_embed_config, is_tracked_video_block
from lms.lms.lesson_content import get_editorjs_blocks
from lms.lms.lessons import compute_locked_lessons, get_course_progress, get_ordered_lesson_rows
from lms.lms.md import find_macros
from lms.lms.utils import PRIVILEGED_ROLES

# Item -> (the toggle that gates it, the toggle that asks for a pass, what a site without
# the pass toggle requires). Every quiz, open-ended or not, is gated by the one quiz toggle.
COMPLETION_ITEMS = {
	"quiz": ("enforce_quiz_completion", "enforce_quiz_passing", 1),
	"open_ended_quiz": ("enforce_quiz_completion", "enforce_open_ended_quiz_passing", 1),
	"assignment": ("enforce_assignment_completion", "enforce_assignment_passing", 0),
	"programming_exercise": (
		"enforce_programming_exercise_completion",
		"enforce_programming_exercise_passing",
		0,
	),
}


# A pre-migrate site, which has none of the fields, still gates what it always gated.
ENFORCED_BEFORE_MIGRATE = {"enforce_quiz_completion", "enforce_assignment_completion"}


PASSED_STATUS = {"LMS Assignment Submission": "Pass", "LMS Programming Exercise Submission": "Passed"}


def get_completion_rules() -> dict[str, str | None]:
	"""What each completion item must reach, "Attempted" or "Passed", or None where the
	item does not gate completion."""
	fields = list(dict.fromkeys(field for item in COMPLETION_ITEMS.values() for field in item[:2]))
	# A field the meta lacks comes back None; one it has reads 0 even when never stored.
	stored = frappe.get_cached_value("LMS Settings", None, fields, as_dict=True) or {}
	rules = {}
	for item, (toggle, passing_toggle, passing_default) in COMPLETION_ITEMS.items():
		enforced = _stored_or(stored, toggle, int(toggle in ENFORCED_BEFORE_MIGRATE))
		passing = _stored_or(stored, passing_toggle, passing_default)
		rules[item] = ("Passed" if passing else "Attempted") if enforced else None
	return rules


def _stored_or(stored: dict, field: str, default: int) -> int:
	value = stored.get(field)
	return default if value is None else cint(value)


def lesson_requirements_met(lesson: str, member: str, rules: dict) -> bool:
	from lms.lms.ai.course_learning import ai_lesson_done

	return (
		ai_lesson_done(lesson, member)
		and get_quiz_progress(lesson, member, rules["quiz"], rules["open_ended_quiz"])
		and get_assignment_progress(lesson, member, rules["assignment"])
		and get_programming_exercise_progress(lesson, member, rules["programming_exercise"])
	)


def submission_meets_rule(doctype: str, filters: dict, rule: str) -> bool:
	if rule == "Passed":
		filters = {**filters, "status": PASSED_STATUS[doctype]}
	return bool(frappe.db.exists(doctype, filters))


@frappe.whitelist(methods=["POST"])
def save_progress(lesson: str, course: str | None = None) -> float:
	"""Complete `lesson` for the caller once its quizzes, assignments, exercises and enforced
	video are done. Returns the caller's course progress, 0 when not enrolled."""
	# The completion writes the enrollment twice (progress recount, current_lesson): one on_update.
	with batched_enrollment_updates():
		enrollment = get_own_enrollment(lesson, course)
		return enrollment.complete_lesson(lesson) if enrollment else 0


@frappe.whitelist(methods=["POST"])
def save_scorm_progress(
	lesson: str, values: dict | None = None, scorm_content: str | None = None, is_complete: bool = False
) -> float:
	"""Store the CMI values a SCORM package set for the caller; the server completes the lesson
	from them. Returns the caller's course progress, 0 when not enrolled."""
	from lms.lms.scorm.tracking import SUSPEND_DATA, save_progress

	if is_complete:
		# Sent by players from before completion moved to the server; never trusted.
		frappe.logger("lms.security").warning(
			"SCORM is_complete ignored: user=%s lesson=%s", frappe.session.user, lesson
		)
	values = dict(values or {})
	# Those players also post an empty scorm_content with is_complete, which would erase the place.
	if scorm_content is not None and not is_complete:
		values.setdefault(SUSPEND_DATA, scorm_content)
	with batched_enrollment_updates():
		enrollment = get_own_enrollment(lesson)
		return save_progress(enrollment, lesson, values) if enrollment else 0


def get_own_enrollment(lesson: str, course: str | None = None) -> LMSEnrollment | None:
	"""The caller's enrollment in the lesson's own course, locked, so their completions run in
	turn and each recount sees the lessons the earlier ones recorded. `course`, when passed,
	must be that course."""
	if not isinstance(lesson, str) or not isinstance(course, str | None):
		frappe.throw(_("Lesson and course must be strings."))
	lesson_course = get_lesson_course(lesson)
	if not lesson_course:
		frappe.throw(_("Invalid lesson."))
	if course and course != lesson_course:
		frappe.throw(_("This lesson does not belong to the course."))
	name = frappe.db.get_value(
		"LMS Enrollment", {"course": lesson_course, "member": frappe.session.user}, "name", for_update=True
	)
	return frappe.get_doc("LMS Enrollment", name) if name else None


def can_complete_lesson(lesson: str, member: str) -> bool:
	"""The lesson's quizzes, assignments, exercises and enforced video are done."""
	return lesson_requirements_met(lesson, member, get_completion_rules()) and not video_holds_completion(
		lesson, member
	)


def is_scorm_lesson(lesson: str) -> bool:
	chapter = frappe.db.get_value("Course Lesson", lesson, "chapter")
	return bool(chapter and frappe.db.get_value("Course Chapter", chapter, "is_scorm_package"))


def complete_lessons_after_grading(member: str, assessment_type: str, assessment_name: str):
	"""Complete each lesson a new grade was the last thing holding back, since the learner
	is not on the page to ask."""
	# Progress is recorded for the session user unless a privileged role writes it.
	if not PRIVILEGED_ROLES & set(frappe.get_roles()):
		return
	for lesson in _student_placements(assessment_type, assessment_name):
		course = get_lesson_course(lesson)
		if course and _can_complete_for(course, lesson, member):
			_record_graded_completion(course, lesson, member)


def _student_placements(assessment_type: str, assessment_name: str) -> list[str]:
	lessons = frappe.get_all(
		"LMS Lesson Assessment",
		filters={
			"parenttype": "Course Lesson",
			"assessment_type": assessment_type,
			"assessment_name": assessment_name,
			"instructor_only": 0,
		},
		pluck="parent",
		distinct=True,
	)
	if assessment_type == "LMS Quiz":
		# The legacy quiz_id field has no placement row; get_lesson_quizzes counts it
		# only on a lesson without block content.
		legacy = frappe.get_all(
			"Course Lesson",
			filters={"quiz_id": assessment_name, "content": ["is", "not set"]},
			pluck="name",
		)
		lessons = list(dict.fromkeys(lessons + legacy))
	return lessons


def _can_complete_for(course: str, lesson: str, member: str) -> bool:
	if not frappe.db.exists("LMS Enrollment", {"course": course, "member": member}):
		return False
	if frappe.db.exists("LMS Course Progress", {"lesson": lesson, "member": member}):
		return False
	return not is_lesson_locked_for(course, lesson, member) and can_complete_lesson(lesson, member)


def _record_graded_completion(course: str, lesson: str, member: str):
	enrollment = frappe.db.get_value(
		"LMS Enrollment", {"course": course, "member": member}, ["name", "current_lesson"], as_dict=True
	)
	with batched_enrollment_updates():
		try:
			# nosemgrep: lms-unjustified-ignore-permissions - the grader records the learner's own progress; a privileged role is checked above
			frappe.get_doc(
				{"doctype": "LMS Course Progress", "lesson": lesson, "status": "Complete", "member": member}
			).insert(ignore_permissions=True)
		except frappe.UniqueValidationError:
			return
		# Only a learner still parked on this lesson is moved; one who went on stays put.
		if enrollment.current_lesson == lesson:
			update_enrollment(enrollment.name, {"current_lesson": get_next_lesson(course, lesson) or lesson})
	frappe.publish_realtime(
		event="update_lesson_progress",
		user=member,
		message={"course": course, "lesson": lesson, "progress": get_course_progress(course, member)},
		after_commit=True,
	)


def video_holds_completion(lesson: str, member: str) -> bool:
	"""With enforce_video_completion, a lesson with a video waits until the member's player
	recorded a watch time at the end of one of its videos."""
	if not cint(frappe.get_cached_value("LMS Settings", None, "enforce_video_completion")):
		return False
	if not lesson_has_video(lesson):
		return False
	# shortcut: watch time and duration are what the browser reports, so this stops a bare
	# completion call, not a forged watch report; a server-known video length would close that.
	watched = frappe.get_all(
		"LMS Video Watch Duration", {"lesson": lesson, "member": member}, ["watch_time", "duration"]
	)
	return not any(row.duration and flt(row.watch_time) >= row.duration - 1 for row in watched)


VIDEO_FILE_TYPES = {"mp4", "webm", "ogg", "mov"}


def lesson_has_video(lesson: str) -> bool:
	"""The videos get_lesson_icon recognises, plus the legacy YouTube field."""
	details = frappe.db.get_value("Course Lesson", lesson, ["body", "content", "youtube"], as_dict=True)
	if details.youtube:
		return True
	if details.content:
		config = get_embed_config()
		return any(_is_video_block(block, config) for block in get_editorjs_blocks(details.content))
	return any(name in ("YouTubeVideo", "Video") for name, _value in find_macros(details.body or ""))


def _is_video_block(block: dict, config: dict) -> bool:
	data = block.get("data") or {}
	if block.get("type") == "upload":
		return (data.get("file_type") or "").lower() in VIDEO_FILE_TYPES
	return is_tracked_video_block(block, config)


def is_lesson_locked_for(course: str, lesson: str, member: str) -> bool:
	"""get_locked_lessons for a member other than the session user."""
	if not frappe.db.get_value("LMS Course", course, "enforce_lesson_completion"):
		return False
	completed = set(
		frappe.get_all(
			"LMS Course Progress",
			filters={"course": course, "member": member, "status": "Complete"},
			pluck="lesson",
		)
	)
	names = [row.name for row in get_ordered_lesson_rows(course)]
	return lesson in compute_locked_lessons(names, completed)


def get_lesson_course(lesson: str) -> str | None:
	"""The course LMS Course Progress fetches for this lesson (lesson.chapter.course)."""
	chapter = frappe.db.get_value("Course Lesson", lesson, "chapter")
	return chapter and frappe.db.get_value("Course Chapter", chapter, "course")


def get_next_lesson(course: str, lesson: str):
	lesson_reference = frappe.db.get_value(
		"Lesson Reference", {"lesson": lesson}, ["idx", "parent"], as_dict=1
	)
	if not lesson_reference:
		return None

	total_lessons = frappe.db.count("Lesson Reference", {"parent": lesson_reference.parent})
	if lesson_reference.idx < total_lessons:
		return frappe.db.get_value(
			"Lesson Reference", {"parent": lesson_reference.parent, "idx": lesson_reference.idx + 1}, "lesson"
		)

	total_chapters = frappe.db.count("Chapter Reference", {"parent": course})
	current_chapter_reference = frappe.db.get_value(
		"Chapter Reference", {"parent": course, "chapter": lesson_reference.parent}, ["idx"], as_dict=1
	)

	if current_chapter_reference.idx >= total_chapters:
		return None

	next_chapter = frappe.db.get_value(
		"Chapter Reference", {"parent": course, "idx": current_chapter_reference.idx + 1}, "chapter"
	)
	return frappe.db.get_value("Lesson Reference", {"parent": next_chapter, "idx": 1}, "lesson")


def get_quiz_progress(
	lesson: str,
	member: str | None = None,
	rule: str | None = "Passed",
	open_ended_rule: str | None = "Passed",
) -> bool:
	"""A quiz with an open-ended question is held to `open_ended_rule`, any other to `rule`."""
	if not rule and not open_ended_rule:
		return True
	member = member or frappe.session.user
	for quiz in get_lesson_quizzes(lesson):
		if not get_valid_question_count(quiz):
			continue
		quiz_rule = open_ended_rule if is_open_ended_quiz(quiz) else rule
		if quiz_rule and not quiz_meets_rule(quiz, member, quiz_rule):
			return False
	return True


def get_lesson_quizzes(lesson: str) -> list:
	lesson_details = frappe.db.get_value("Course Lesson", lesson, ["body", "content", "quiz_id"], as_dict=1)
	quizzes = []

	if lesson_details.content:
		for block in get_editorjs_blocks(lesson_details.content):
			data = block.get("data") or {}
			if block.get("type") == "quiz":
				quizzes.append(data.get("quiz"))
			if block.get("type") == "upload":
				quizzes_in_video = data.get("quizzes")
				if isinstance(quizzes_in_video, list):
					for row in quizzes_in_video:
						if isinstance(row, dict):
							quizzes.append(row.get("quiz"))

	elif lesson_details.body:
		macros = find_macros(lesson_details.body)
		quizzes = [value for name, value in macros if name == "Quiz"]
		# The lesson page renders the legacy quiz_id field only beside a markdown body.
		if lesson_details.quiz_id:
			quizzes.append(lesson_details.quiz_id)

	return quizzes


def is_open_ended_quiz(quiz: str) -> bool:
	row = frappe.qb.DocType("LMS Quiz Question")
	question = frappe.qb.DocType("LMS Question")
	return bool(
		(
			frappe.qb.from_(row)
			.join(question)
			.on(question.name == row.question)
			.where((row.parent == quiz) & (row.parenttype == "LMS Quiz") & (question.type == "Open Ended"))
			.select(row.name)
			.limit(1)
		).run()
	)


def quiz_meets_rule(quiz: str, member: str, rule: str) -> bool:
	filters = {"quiz": quiz, "member": member}
	if rule == "Passed":
		passing_percentage = frappe.db.get_value("LMS Quiz", quiz, "passing_percentage")
		filters["percentage"] = [">=", passing_percentage]
	return bool(frappe.db.exists("LMS Quiz Submission", filters))


def get_valid_question_count(quiz: str) -> int:
	"""Rows whose LMS Question still exists; the quiz page drops the rest, so a quiz
	with none cannot be submitted."""
	row = frappe.qb.DocType("LMS Quiz Question")
	question = frappe.qb.DocType("LMS Question")
	return (
		frappe.qb.from_(row)
		.join(question)
		.on(question.name == row.question)
		.where((row.parent == quiz) & (row.parenttype == "LMS Quiz"))
		.select(Count("*"))
	).run()[0][0]


def get_programming_exercise_progress(
	lesson: str, member: str | None = None, rule: str | None = "Attempted"
) -> bool:
	"""Only block content renders an exercise; no legacy body macro does."""
	if not rule:
		return True
	member = member or frappe.session.user
	content = frappe.db.get_value("Course Lesson", lesson, "content")
	exercises = {
		(block.get("data") or {}).get("exercise")
		for block in get_editorjs_blocks(content)
		if block.get("type") == "program"
	}
	return all(
		submission_meets_rule(
			"LMS Programming Exercise Submission", {"exercise": exercise, "member": member}, rule
		)
		for exercise in exercises
		if exercise
	)


def get_assignment_progress(lesson: str, member: str | None = None, rule: str | None = "Attempted") -> bool:
	if not rule:
		return True
	member = member or frappe.session.user
	lesson_details = frappe.db.get_value("Course Lesson", lesson, ["body", "content"], as_dict=1)
	assignments = []

	if lesson_details.content:
		for block in get_editorjs_blocks(lesson_details.content):
			if block.get("type") == "assignment":
				assignments.append((block.get("data") or {}).get("assignment"))

	elif lesson_details.body:
		macros = find_macros(lesson_details.body)
		assignments = [value for name, value in macros if name == "Assignment"]

	for assignment in assignments:
		if not submission_meets_rule(
			"LMS Assignment Submission", {"assignment": assignment, "member": member}, rule
		):
			return False
	return True


@frappe.whitelist(methods=["POST"])
def mark_lesson_progress(course: str, chapter_number: int, lesson_number: int) -> bool:
	"""Complete lesson `chapter_number`-`lesson_number` for the caller; True once it is complete."""
	chapter_name = frappe.get_value("Chapter Reference", {"parent": course, "idx": chapter_number}, "chapter")
	lesson_name = frappe.get_value(
		"Lesson Reference", {"parent": chapter_name, "idx": lesson_number}, "lesson"
	)
	save_progress(lesson_name, course)
	# save_progress can decline without raising: no enrollment, or the lesson's
	# requirements are not met yet. Report whether the lesson is now complete.
	return bool(
		frappe.db.exists(
			"LMS Course Progress",
			{"lesson": lesson_name, "member": frappe.session.user, "status": "Complete"},
		)
	)
