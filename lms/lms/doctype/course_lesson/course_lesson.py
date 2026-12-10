# Copyright (c) 2021, FOSS United and contributors
# For license information, please see license.txt

import inspect
import os
from functools import cache
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.rate_limiter import rate_limit
from frappe.utils.response import send_private_file
from pypika.terms import LiteralValue

from lms.lms.access.assessment import can_author_assessment, unplaceable_assessments
from lms.lms.access.course import can_author_course, render_condition
from lms.lms.access.lesson import (
	can_access_lesson,
	get_locked_lessons_of,
)
from lms.lms.embeds import get_rejected_embeds
from lms.lms.lesson_assessments import lesson_assessment_rows
from lms.lms.lesson_content import get_editorjs_blocks, sanitize_editorjs
from lms.lms.lesson_files import _references_vouched_by_owner, _resolve_lesson_references
from lms.lms.lessons import (
	gate_redirect,
	get_lesson_icon,
	get_lesson_index,
	get_neighbour_lesson,
	get_progress,
	get_video_details,
	recalculate_course_progress,
	update_lesson_count,
)
from lms.lms.roles import Member
from lms.lms.utils import (
	answers_as_student,
	can_read_course,
	delete_discussions,
	get_membership,
	get_public_instructors,
	guest_access_allowed,
	guest_access_required,
	rewrite_private_media,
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

	def after_insert(self):
		self.validate_progress_recalculation()

	def on_trash(self):
		# Runs before delete_doc's link check, so the discussion topics that link the
		# lesson go first.
		delete_discussions("Course Lesson", self.name)
		frappe.db.delete("LMS Course Progress", {"lesson": self.name})
		frappe.db.delete("LMS Lesson Evidence", {"lesson": self.name})
		frappe.db.delete("LMS Video Watch Duration", {"lesson": self.name})
		self.restamp_removed_quizzes(set())
		cleanup_lesson_backreferences(self.name)

	def after_delete(self):
		update_lesson_count(self.course)
		if not self.flags.in_chapter_delete:
			self.validate_progress_recalculation()

	def validate(self):
		self.content = sanitize_editorjs(self.content)
		self.instructor_content = sanitize_editorjs(self.instructor_content)
		self.validate_embeds()
		self.sync_lesson_assessments()

	def validate_embeds(self):
		rejected = get_rejected_embeds(self)
		if rejected:
			frappe.throw(
				_("These embeds are turned off or not from a trusted site: {0}").format(", ".join(rejected))
			)

	def sync_lesson_assessments(self):
		"""Rebuild this lesson's placement rows from its own content, never hand-edited.
		Runs in validate, not on_update: child rows are written during save, so an
		on_update append would persist nothing."""
		rows = lesson_assessment_rows(self.body, self.content, self.instructor_content)
		self.validate_added_placements(rows)
		self.set("assessments", [])
		for row in rows:
			self.append("assessments", row)

	def validate_added_placements(self, rows):
		"""A lesson may newly place only assessments its editor can already administer,
		the same rule a batch applies. Placements the lesson already had stay as they are."""
		placements = {(row["assessment_type"], row["assessment_name"]) for row in rows}
		if self.quiz_id and frappe.db.exists("LMS Quiz", self.quiz_id):
			placements.add(("LMS Quiz", self.quiz_id))
		refused = unplaceable_assessments(placements - self.stored_placements())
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

	def on_update(self):
		self.validate_quiz_id()
		placed = {row.assessment_name for row in self.assessments if row.assessment_type == "LMS Quiz"}
		self.restamp_removed_quizzes(placed | {self.quiz_id})

	def validate_progress_recalculation(self):
		if not self.course or not self.chapter:
			return
		enqueue_progress_recalculation(self.course)

	def validate_quiz_id(self):
		if self.quiz_id and not frappe.db.exists("LMS Quiz", self.quiz_id):
			frappe.throw(_("Invalid Quiz ID"))

		if self.content:
			self.save_lesson_details_in_quiz(self.content)

		if self.instructor_content:
			self.save_lesson_details_in_quiz(self.instructor_content)

	def save_lesson_details_in_quiz(self, content):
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

	def restamp_removed_quizzes(self, placed):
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


def enqueue_progress_recalculation(course: str):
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


def refile_lesson_records(lesson: str, source_course: str, target_course: str) -> None:
	"""File a moved lesson's progress and watch time under its new course, and recount both courses."""
	# Raw writes: `course` on these rows is a copy of the lesson's, which just moved.
	for doctype in ("LMS Course Progress", "LMS Video Watch Duration"):
		frappe.db.set_value(doctype, {"lesson": lesson}, "course", target_course)
	for course in (source_course, target_course):
		update_lesson_count(course)
		enqueue_progress_recalculation(course)


def recalculate_progress(course: str, members: list[str]):
	for member in members:
		recalculate_course_progress(course, member)
		# A background job, so commit per learner: each enrolment and its progress rows
		# stay locked only for that learner's recount, not the whole course's.
		frappe.db.commit()  # nosemgrep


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


def cleanup_lesson_backreferences(lesson: str):
	"""Clear other docs' references to `lesson` so its deletion isn't blocked by
	LinkExistsError. Notes are deleted; enrollment and assignment submissions are unlinked."""
	for note in frappe.get_all("LMS Lesson Note", {"lesson": lesson}, pluck="name"):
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
		return all(can_author_course(course, user=user) for course in courses)
	return can_access_lesson(doc.name, user=user)


def _authoring_courses(doc) -> set[str]:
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
	enrolled = frappe.qb.from_(enrollment).select(enrollment.course).where(enrollment.member == member)
	if locked := get_locked_lessons_of(user):
		enrolled_and_open = lesson.course.isin(enrolled) & lesson.name.notin(list(locked))
	else:
		enrolled_and_open = lesson.course.isin(enrolled)
	condition = lesson.course.isin(taught) | enrolled_and_open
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
def serve_resource(file_url: str):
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
def _accepts_filename(func) -> bool:
	"""Whether `func` takes a `filename` kwarg. Memoized per function object, so the
	signature is introspected once per Frappe build (and again for a test's stub)."""
	return "filename" in inspect.signature(func).parameters


def _serve_private_file(relative_path: str, filename: str):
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


def _deny(file_url, reason):
	frappe.logger("lms.security").warning(
		"Lesson resource access denied: user=%s file_url=%s reason=%s",
		frappe.session.user,
		file_url,
		reason,
	)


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
			"course_title": frappe.db.get_value("LMS Course", course, "title"),
			"redirect_to": get_lesson_index(resume) if resume else "1-1",
		}

	if lesson_details.is_scorm_package:
		return {
			"is_scorm_package": True,
			"chapter_name": chapter_name,
		}

	membership = get_membership(course)
	course_info = frappe.db.get_value(
		"LMS Course",
		course,
		["title", "paid_certificate", "disable_self_learning"],
		as_dict=1,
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
