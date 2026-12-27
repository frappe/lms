# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

import inspect
import os
from collections.abc import Callable
from functools import cache
from typing import Any
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket, Case
from frappe.rate_limiter import rate_limit
from frappe.utils.response import send_private_file
from pypika.terms import LiteralValue
from werkzeug.wrappers import Response

from lms.lms.access.assessment import unplaceable_assessments
from lms.lms.access.course import can_edit_course, render_condition
from lms.lms.access.lesson import (
	can_access_lesson,
	get_locked_lessons_of,
)
from lms.lms.code_runner import refuse_added_exercises
from lms.lms.embeds import get_rejected_embeds
from lms.lms.lessons.assessments import lesson_assessment_rows
from lms.lms.lessons.completion import get_lesson_course
from lms.lms.lessons.content import get_editorjs_blocks, sanitize_editorjs
from lms.lms.lessons.files import (
	_references_vouched_by_owner,
	_resolve_lesson_references,
	get_unvouched_files,
)
from lms.lms.lessons.outline import update_lesson_count
from lms.lms.lessons.progress import (
	recalculate_course_progress,
)
from lms.lms.locking import locked_count
from lms.lms.roles import Member
from lms.lms.utils import (
	delete_discussions,
	guest_access_allowed,
)


class CourseLesson(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lms_lesson_assessment.lms_lesson_assessment import LMSLessonAssessment

		assessments: DF.Table[LMSLessonAssessment]
		body: DF.MarkdownEditor | None
		chapter: DF.Link
		content: DF.Text | None
		course: DF.Link | None
		file_type: DF.Literal["", "Image", "Document", "PDF"]
		include_in_preview: DF.Check
		instructor_content: DF.Text | None
		instructor_notes: DF.MarkdownEditor | None
		is_scorm_package: DF.Check
		question: DF.SmallText | None
		quiz_id: DF.Data | None
		title: DF.Data
		youtube: DF.Data | None
	# end: auto-generated types

	def after_insert(self) -> None:
		self.validate_progress_recalculation()

	def on_trash(self) -> None:
		# Every writer of a learner's progress locks their enrollment before the progress row.
		locked_count("LMS Enrollment", {"course": self.course})
		# Runs before delete_doc's link check, so the discussion topics that link the
		# lesson go first.
		delete_discussions("Course Lesson", self.name)
		frappe.db.delete("LMS Course Progress", {"lesson": self.name})
		frappe.db.delete("LMS Lesson Evidence", {"lesson": self.name})
		frappe.db.delete("LMS Video Watch Duration", {"lesson": self.name})
		self.restamp_removed_quizzes(set())
		cleanup_lesson_backreferences(self.name)

	def after_delete(self) -> None:
		update_lesson_count(self.course)
		if not self.flags.in_chapter_delete:
			self.validate_progress_recalculation()

	def validate(self) -> None:
		self.content = sanitize_editorjs(self.content)
		self.instructor_content = sanitize_editorjs(self.instructor_content)
		self.validate_embeds()
		self.validate_private_files()
		self.sync_lesson_assessments()

	def validate_embeds(self) -> None:
		rejected = get_rejected_embeds(self)
		if rejected:
			frappe.throw(
				_("These embeds are turned off or not from a trusted site: {0}").format(", ".join(rejected))
			)

	def validate_private_files(self) -> None:
		refused = get_unvouched_files(self)
		if refused:
			frappe.throw(
				_("You cannot use the file {0} in this lesson. Upload it yourself.").format(refused[0]),
				frappe.PermissionError,
			)

	def sync_lesson_assessments(self) -> None:
		"""Rebuild this lesson's placement rows from its own content, never hand-edited.
		Runs in validate, not on_update: child rows are written during save, so an
		on_update append would persist nothing."""
		rows = lesson_assessment_rows(self.body, self.content, self.instructor_content)
		self.validate_added_placements(rows)
		self.set("assessments", [])
		for row in rows:
			self.append("assessments", row)

	def validate_added_placements(self, rows: list[dict[str, Any]]) -> None:
		"""A lesson may newly place only assessments its editor can already administer,
		the same rule a batch applies. Placements the lesson already had stay as they are."""
		placements = {(row["assessment_type"], row["assessment_name"]) for row in rows}
		if self.quiz_id and frappe.db.exists("LMS Quiz", self.quiz_id):
			placements.add(("LMS Quiz", self.quiz_id))
		added = placements - self.stored_placements()
		refuse_added_exercises(added)
		refused = unplaceable_assessments(added)
		if refused:
			frappe.throw(
				_("You are not authorized to add {0} to this lesson.").format(next(iter(refused))[1]),
				frappe.PermissionError,
			)

	def stored_placements(self) -> set:
		if self.is_new():
			return set()
		stored = {
			(row.assessment_type, row.assessment_name)
			for row in frappe.get_all(
				"LMS Lesson Assessment",
				filters={"parent": self.name, "parenttype": "Course Lesson"},
				fields=["assessment_type", "assessment_name"],
			)
		}
		quiz_id = frappe.db.get_value("Course Lesson", self.name, "quiz_id")
		if quiz_id:
			stored.add(("LMS Quiz", quiz_id))
		return stored

	def on_update(self) -> None:
		self.validate_quiz_id()
		placed = {row.assessment_name for row in self.assessments if row.assessment_type == "LMS Quiz"}
		self.restamp_removed_quizzes(placed | {self.quiz_id})

	def validate_progress_recalculation(self) -> None:
		if not self.course or not self.chapter:
			return
		enqueue_progress_recalculation(self.course)

	def validate_quiz_id(self) -> None:
		if self.quiz_id and not frappe.db.exists("LMS Quiz", self.quiz_id):
			frappe.throw(_("Invalid Quiz ID"))

		if self.content:
			self.save_lesson_details_in_quiz(self.content)

		if self.instructor_content:
			self.save_lesson_details_in_quiz(self.instructor_content)

	def save_lesson_details_in_quiz(self, content: str) -> None:
		for block in get_editorjs_blocks(content):
			if block.get("type") == "quiz":
				quiz = (block.get("data") or {}).get("quiz")
				if not frappe.db.exists("LMS Quiz", quiz):
					frappe.throw(_("Invalid Quiz ID in content"))
				if not may_restamp_quiz(quiz, self.name):
					continue
				frappe.db.set_value(
					"LMS Quiz",
					quiz,
					{
						"course": self.course,
						"lesson": self.name,
					},
				)

	def restamp_removed_quizzes(self, placed: set[str | None]) -> None:
		stamped = frappe.get_all("LMS Quiz", filters={"lesson": self.name}, pluck="name")
		lesson = frappe.qb.DocType("Course Lesson")
		placement = frappe.qb.DocType("LMS Lesson Assessment")
		for quiz in sorted(set(stamped) - placed):
			legacy = lesson.quiz_id == quiz
			replacement = (
				frappe.qb.from_(lesson)
				.left_join(placement)
				.on(
					(placement.parent == lesson.name)
					& (placement.parenttype == "Course Lesson")
					& (placement.assessment_type == "LMS Quiz")
					& (placement.assessment_name == quiz)
				)
				.select(lesson.name)
				.where((lesson.name != self.name) & (legacy | placement.name.isnotnull()))
				.orderby(Case().when(legacy | (placement.instructor_only == 0), 0).else_(1))
				.orderby(lesson.creation, lesson.name)
				.limit(1)
				.run(pluck=True)
			)
			values = {"lesson": None}
			if replacement:
				values = {"course": get_lesson_course(replacement[0]), "lesson": replacement[0]}
			frappe.db.set_value("LMS Quiz", quiz, values)


def enqueue_progress_recalculation(course: str) -> None:
	members = frappe.get_all("LMS Enrollment", filters={"course": course}, pluck="member")
	if not members:
		return
	# After commit, so the job recounts against the outline this transaction leaves.
	frappe.enqueue(
		recalculate_progress,
		queue="long",
		course=course,
		members=members,
		enqueue_after_commit=True,
	)


# Their `chapter` and `course` are copies of the lesson's.
LESSON_RECORDS = ("LMS Course Progress", "LMS Video Watch Duration")


def refile_lesson_records(lesson: str, chapter: str, source_course: str, target_course: str) -> None:
	"""File a moved lesson's progress and watch time under its new chapter and course, and
	recount both courses."""
	for doctype in LESSON_RECORDS:
		frappe.db.set_value(doctype, {"lesson": lesson}, {"chapter": chapter, "course": target_course})
	if source_course == target_course:
		return
	for course in (source_course, target_course):
		update_lesson_count(course)
		enqueue_progress_recalculation(course)


def recalculate_progress(course: str, members: list[str]) -> None:
	for member in members:
		recalculate_course_progress(course, member)
		# A background job, so commit per learner: each enrolment and its progress rows
		# stay locked only for that learner's recount, not the whole course's.
		frappe.db.commit()  # nosemgrep: frappe-manual-commit - a background job commits per learner


def may_restamp_quiz(quiz: str, lesson: str) -> bool:
	"""Keep the existing quiz stamp while its lesson still places the quiz."""
	stamped = frappe.db.get_value("LMS Quiz", quiz, "lesson")
	if not stamped or stamped == lesson:
		return True
	if frappe.db.get_value("Course Lesson", stamped, "quiz_id") == quiz:
		return False
	return not frappe.db.exists(
		"LMS Lesson Assessment",
		{
			"parent": stamped,
			"parenttype": "Course Lesson",
			"assessment_type": "LMS Quiz",
			"assessment_name": quiz,
		},
	)


def cleanup_lesson_backreferences(lesson: str) -> None:
	"""Clear other docs' references to `lesson` so its deletion isn't blocked by
	LinkExistsError. Notes are deleted; enrollment and assignment submissions are unlinked."""
	for note in frappe.get_all("LMS Lesson Note", {"lesson": lesson}, pluck="name"):
		# nosemgrep: lms-unjustified-ignore-permissions - the lesson delete was authorised; its notes go with it
		frappe.delete_doc("LMS Lesson Note", note, ignore_permissions=True)

	frappe.db.set_value("LMS Enrollment", {"current_lesson": lesson}, "current_lesson", None)
	frappe.db.set_value("LMS Assignment Submission", {"lesson": lesson}, "lesson", None)
	# Timetable rows, in batches and templates alike, schedule the lesson itself.
	frappe.db.delete(
		"LMS Batch Timetable", {"reference_doctype": "Course Lesson", "reference_docname": lesson}
	)


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	"""Authors of the lesson's course write it. Readers: its authors, enrolled members the
	lesson gate leaves it open to, and anyone for a preview lesson of a published course."""
	user = user or frappe.session.user
	if ptype not in ("read", "select", "print"):
		courses = _authoring_courses(doc)
		if not courses:
			# Let _validate_mandatory refuse a new lesson with no chapter.
			return doc.is_new()
		return all(can_edit_course(course, user=user) for course in courses)
	if Member(user).is_instructor and not Member(user).is_moderator:
		# The role reads the instructor-only fields, so it reads only lessons it authors.
		courses = _authoring_courses(doc)
		return bool(courses) and all(can_edit_course(course, user=user) for course in courses)
	return can_access_lesson(doc.name, user=user)


def _authoring_courses(doc: CourseLesson) -> set[str]:
	"""The lesson's course and its chapter's: `course` is fetched from `chapter` only after
	the permission check. `chapter` is set_only_once; update_lesson_index moves a lesson."""
	courses = {doc.get("course")}
	if doc.get("chapter"):
		courses.add(frappe.db.get_value("Course Chapter", doc.chapter, "course"))
	return {course for course in courses if course}


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of :func:`has_permission`'s read branch, as SQL."""
	user = user or frappe.session.user
	if Member(user).is_moderator:
		return ""

	lesson = frappe.qb.DocType("Course Lesson")
	course = frappe.qb.DocType("LMS Course")
	instructor = frappe.qb.DocType("Course Instructor")
	enrollment = frappe.qb.DocType("LMS Enrollment")
	member = LiteralValue(frappe.db.escape(user))
	taught = (
		frappe.qb.from_(instructor)
		.select(instructor.parent)
		.where((instructor.instructor == member) & (instructor.parenttype == "LMS Course"))
	)
	owned = frappe.qb.from_(course).select(course.name).where(course.owner == member)
	if Member(user).is_instructor:
		return render_condition(Bracket(lesson.course.isin(taught) | lesson.course.isin(owned)))
	enrolled = frappe.qb.from_(enrollment).select(enrollment.course).where(enrollment.member == member)
	if locked := get_locked_lessons_of(user):
		enrolled_and_open = lesson.course.isin(enrolled) & lesson.name.notin(list(locked))
	else:
		enrolled_and_open = lesson.course.isin(enrolled)
	condition = lesson.course.isin(taught) | lesson.course.isin(owned) | enrolled_and_open
	if guest_access_allowed(user):
		published = frappe.qb.from_(course).select(course.name).where(course.published == 1)
		condition |= (lesson.include_in_preview == 1) & lesson.course.isin(published)
	return render_condition(Bracket(condition))


# One flat ceiling, deliberately. A per-audience limit does not work here:
# rate_limit's bucket is keyed on the endpoint and the IP alone, so Guest and
# signed-in traffic from one address share a single counter and a lower guest
# threshold is simply applied to a count that authenticated users already drove
# up — locking out the anonymous visitors it was supposed to protect.
#
# The number is high because this endpoint is charged per asset, not per action:
# a lesson costs one request per embedded file plus one per video byte-range on
# every seek, and a whole NAT'd or CDN-fronted school shares the IP. Exceeding it
# is invisible — these URLs load as <img>/<video>, so a 429 renders as a broken
# image with no toast. Enumeration is not held off by this number anyway:
# can_access_lesson gates every hit and _deny() logs each refusal. The limit is
# only a backstop against a runaway scanner.
# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - can_access_lesson gates every file it serves.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=20000, seconds=60 * 60)
def serve_resource(file_url: str) -> Response:
	"""Access-gated streaming of private lesson media for all users.

	Native /private/files/ needs a Course Lesson read role-perm that LMS students and
	guests don't hold, and it hard-refuses Guest, so ALL private lesson media is served
	here instead (get_lesson rewrites embedded URLs to this endpoint for every user).
	The owning lesson is resolved from the lesson content (source of truth) and from any
	File attachment, then gated by the same can_access_lesson rule.
	"""
	if not isinstance(file_url, str):
		frappe.throw(_("file_url must be a string"))

	# URLs are percent-encoded in transit; decode before matching the File row / lesson
	# content (which store the decoded path) and before the traversal check, so encoded
	# spaces (%20) resolve and encoded traversal (%2e%2e) is still caught.
	file_url = unquote(file_url)

	if ".." in file_url:
		frappe.throw(_("Invalid file path"))

	# Just for existence + the filename to serve; ownership is resolved per-reference
	# inside _resolve_lesson_references, not from whichever row this happens to pick.
	file_rows = frappe.db.get_all(
		"File", filters={"file_url": file_url, "is_private": 1}, fields=["file_name", "file_url"]
	)
	file_row = next((row for row in file_rows if row.file_url == file_url), None)
	if not file_row:
		_deny(file_url, "no matching private file")
		raise frappe.PermissionError

	references = _resolve_lesson_references(file_url)
	if not references:
		_deny(file_url, "file not referenced by any lesson")
		raise frappe.PermissionError

	references = _references_vouched_by_owner(references)
	if not references:
		_deny(file_url, "no referencing lesson belongs to a course the file owner authors")
		raise frappe.PermissionError

	# Serve if the caller may reach the bytes through ANY vouched-for referencing lesson.
	if not any(
		can_access_lesson(lesson, instructor_only=instructor_only) for lesson, instructor_only in references
	):
		_deny(file_url, "can_access_lesson denied for all references")
		raise frappe.PermissionError

	# send_private_file expects a path relative to the site's private/ dir.
	relative_path = file_url.split("/private", 1)[1] if "/private" in file_url else file_url
	return _serve_private_file(relative_path, _download_name(file_row.file_name, relative_path))


def _download_name(file_name: str | None, relative_path: str) -> str:
	"""The File's name when it ends in the stored file's own extension, else the stored name.

	send_private_file takes the Content-Type from this name but decides inline or download
	from the stored path. file_name is editable by the File's owner, so a name whose
	extension differs from the stored file could serve its bytes as another type.
	"""
	stored_name = os.path.basename(relative_path)
	if file_name and os.path.splitext(file_name)[1].lower() == os.path.splitext(stored_name)[1].lower():
		return file_name
	return stored_name


@cache
def _accepts_filename(func: Callable) -> bool:
	"""Whether `func` takes a `filename` kwarg. Memoized per function object, so the
	signature is introspected once per Frappe build (and again for a test's stub)."""
	return "filename" in inspect.signature(func).parameters


def _serve_private_file(relative_path: str, filename: str) -> Response:
	"""Version-safe call into Frappe's send_private_file.

	The `filename` kwarg (nicer download name + content-type) was added only in recent
	Frappe; LMS supports frappe>=14 where it may be absent. Passing it there raises
	`TypeError: unexpected keyword argument 'filename'`. Fall back to the path-only form
	(send_private_file derives the name from the path basename, which keeps the .pdf
	extension so inline viewing still works).
	"""
	if _accepts_filename(send_private_file):
		return send_private_file(relative_path, filename=filename)
	return send_private_file(relative_path)


def _deny(file_url: str, reason: str) -> None:
	frappe.logger("lms.security").warning(
		"Lesson resource access denied: user=%s file_url=%s reason=%s",
		frappe.session.user,
		file_url,
		reason,
	)
