# Copyright (c) 2021, Frappe and contributors
# For license information, please see license.txt

import random
import re

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, comma_and, escape_html, flt, strip_html, today

from lms.lms.access.authored import owns
from lms.lms.access.course import (
	COURSE_READ_PTYPES,
	can_access_course,
	can_author_course,
	course_read_condition,
	render_condition,
)
from lms.lms.course_details import build_course_details
from lms.lms.doctype.course_lesson.course_lesson import get_valid_question_count
from lms.lms.doctype.lms_program.lms_program import queue_program_recount
from lms.lms.files import validate_attachable_file, validate_image
from lms.lms.lesson_content import get_editorjs_blocks
from lms.lms.lessons import get_lesson_count
from lms.lms.payment_callbacks import update_payment_record
from lms.lms.people import GRADER, PeopleTable, can_grade
from lms.lms.pricing import check_moderator_fields, get_primary_currency, validate_prices
from lms.lms.roles import Member, get_email_addresses

from ...utils import (
	answers_as_student,
	can_read_course,
	generate_slug,
	get_average_rating,
	get_instructors,
	get_lms_route,
	guest_access_required,
	require_existing,
	set_instructors_by_username,
)

# Rows that die with the course; each one links it, so a leftover blocks the delete.
# Certificates are not here: they outlive the course (see _unlink_authored_work).
COURSE_OWNED_DOCTYPES = (
	"LMS Lesson Evidence",
	"LMS Enrollment",
	"LMS Course Progress",
	"LMS Video Watch Duration",
	"LMS Certificate Request",
	"LMS Certificate Evaluation",
	"LMS Course Interest",
	"LMS Course Mentor Mapping",
	"Batch Course",
	"LMS Course Review",
	"LMS Lesson Note",
	"Related Courses",
)

# Counted by the server: the enrollment, review and lesson hooks.
SERVER_COUNTED_FIELDS = ("enrollments", "lessons", "rating", "notification_sent")

# Written by Learning's own code alone: see keep_ai_material.
AI_MATERIAL_FIELDS = ("source_files", "source_urls", "knowledge_base", "drafting_session")

# A lucide icon name; frontend/src/utils/courseIcons.ts mirrors this.
ICON_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


class LMSCourse(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.chapter_reference.chapter_reference import ChapterReference
		from lms.lms.doctype.course_instructor.course_instructor import CourseInstructor
		from lms.lms.doctype.lms_course_source.lms_course_source import LMSCourseSource
		from lms.lms.doctype.lms_price.lms_price import LMSPrice
		from lms.lms.doctype.lms_role_assignment.lms_role_assignment import LMSRoleAssignment
		from lms.lms.doctype.related_courses.related_courses import RelatedCourses

		acknowledgement_text: DF.SmallText | None
		ai_goal: DF.SmallText | None
		ai_notes: DF.SmallText | None
		ai_status: DF.Literal["Draft", "Drafting", "Ready"]
		built_with_ai: DF.Check
		card_gradient: DF.Literal[
			"Red",
			"Blue",
			"Green",
			"Amber",
			"Cyan",
			"Orange",
			"Pink",
			"Purple",
			"Teal",
			"Violet",
			"Yellow",
			"Gray",
		]
		category: DF.Link | None
		chapters: DF.Table[ChapterReference]
		check_questions: DF.Int
		course_price: DF.Currency
		currency: DF.Link | None
		description: DF.TextEditor
		disable_self_learning: DF.Check
		draft_error: DF.SmallText | None
		drafting_session: DF.Link | None
		enable_certification: DF.Check
		enable_country_prices: DF.Check
		enforce_lesson_completion: DF.Check
		enrollments: DF.Int
		estimated_minutes: DF.Int
		evaluation: DF.Check
		featured: DF.Check
		icon: DF.Data | None
		image: DF.AttachImage | None
		instructors: DF.TableMultiSelect[CourseInstructor]
		key_ideas: DF.Int
		knowledge_base: DF.Link | None
		lessons: DF.Int
		notification_sent: DF.Check
		paid_certificate: DF.Check
		paid_course: DF.Check
		passing_score: DF.Percent
		people: DF.Table[LMSRoleAssignment]
		prices: DF.Table[LMSPrice]
		published: DF.Check
		published_on: DF.Date | None
		rating: DF.Data | None
		recurrence: DF.Literal["Once", "Yearly"]
		related_courses: DF.Table[RelatedCourses]
		require_acknowledgement: DF.Check
		require_passing_score: DF.Check
		require_sign_off: DF.Check
		short_introduction: DF.SmallText
		source_courses: DF.Table[LMSCourseSource]
		source_files: DF.JSON | None
		source_urls: DF.JSON | None
		status: DF.Literal["In Progress", "Under Review", "Approved"]
		tags: DF.Data | None
		timezone: DF.Data | None
		title: DF.Data
		upcoming: DF.Check
		video_link: DF.Data | None
	# end: auto-generated types

	def before_insert(self):
		# Frappe fills an unset currency with the system default; a free one starts in the primary.
		if not (self.paid_course or self.paid_certificate):
			self.currency = get_primary_currency()

	def before_validate(self):
		set_instructors_by_username(self)

	def validate(self):
		check_moderator_fields(self)
		self.keep_server_owned_fields()
		self.keep_ai_material()
		self.validate_published()
		self.warn_quizzes_without_questions()
		self.validate_instructors()
		PeopleTable(self).sync()
		self.validate_video_link()
		self.validate_status()
		self.validate_payments_app()
		self.validate_certification()
		self.validate_amount_and_currency()
		validate_prices(self, self.course_price, self.currency)
		validate_attachable_file(self, "image")
		self.image = validate_image(self.image)
		self.validate_card_gradient()
		self.validate_icon()

	def keep_server_owned_fields(self) -> None:
		"""Statistics stay as the server counted them, and only a Moderator features a course."""
		stored = self.get_doc_before_save()
		for field in SERVER_COUNTED_FIELDS:
			self.set(field, stored.get(field) if stored else None)
		if not Member().is_moderator:
			self.featured = stored.featured if stored else 0

	def validate_published(self):
		if not self.published:
			return
		if self.is_new() or self.has_value_changed("published") or not self.published_on:
			self.published_on = today()

	def warn_quizzes_without_questions(self):
		"""Learners pass these quizzes by default, so tell the instructor on publish."""
		if not self.published or not (self.is_new() or self.has_value_changed("published")):
			return
		quizzes = get_quizzes_without_questions(self.name)
		if not quizzes:
			return
		self.set_onload("quizzes_without_questions", quizzes)
		frappe.msgprint(
			_("These quizzes have no questions, so learners skip them: {0}").format(
				comma_and([escape_html(title) for title in quizzes])
			),
			title=_("Quizzes without questions"),
			indicator="orange",
		)

	def validate_instructors(self):
		if self.is_new() and not self.instructors:
			self.append("instructors", {"instructor": self.owner})

	def validate_video_link(self):
		# Store video_link exactly as entered: a YouTube/Vimeo link or an uploaded
		# file path. The frontend normalizes links for rendering (it handles full
		# URLs and bare ids alike), so there's no need to strip URLs down to a bare
		# id here. Stripping was lossy: it mangled uploaded /files paths and turned
		# some YouTube urls into ids that don't round-trip cleanly.
		return

	def validate_status(self):
		"""Follows `published`: nothing reviews a course, so authors never set it."""
		self.status = "Approved" if self.published else "In Progress"

	def validate_payments_app(self):
		if self.paid_course:
			installed_apps = frappe.get_installed_apps()
			if "payments" not in installed_apps:
				documentation_link = "https://docs.frappe.io/learning/setting-up-payment-gateway"
				frappe.throw(
					_(
						"Please install the Payments App to create a paid course. Refer to the documentation for more details. {0}"
					).format(documentation_link)
				)

	def validate_certification(self):
		if (self.paid_certificate or self.evaluation) and not self.enable_certification:
			frappe.throw(_("Turn on the certificate to sell it or to evaluate learners for it."))

		if self.paid_certificate and self.paid_course:
			frappe.throw(_("A paid course includes its certificate, so it cannot be sold separately."))

		if self.evaluation and not any(row.role == GRADER and can_grade(row.member) for row in self.people):
			frappe.throw(_("Add a Grader under People to turn on evaluation."))

		if self.evaluation and not self.timezone:
			frappe.throw(_("Timezone is required for evaluations."))

	def validate_amount_and_currency(self):
		if self.paid_course and (cint(self.course_price) <= 0 or not self.currency):
			frappe.throw(_("Amount and currency are required for paid courses."))

		if self.paid_certificate and (cint(self.course_price) <= 0 or not self.currency):
			frappe.throw(_("Amount and currency are required for paid certificates."))

	def validate_card_gradient(self):
		if not self.image and not self.card_gradient:
			colors = [
				"Red",
				"Blue",
				"Green",
				"Yellow",
				"Orange",
				"Pink",
				"Amber",
				"Violet",
				"Cyan",
				"Teal",
				"Gray",
				"Purple",
			]
			self.card_gradient = random.choice(colors)

	def validate_icon(self):
		self.icon = (self.icon or "").strip()
		if self.icon and (len(self.icon) > 64 or not ICON_NAME.fullmatch(self.icon)):
			frappe.throw(_("{0} is not a Lucide icon name.").format(frappe.bold(self.icon)))

	def on_update(self):
		if not self.upcoming and self.has_value_changed("upcoming"):
			self.send_email_to_interested_users()
		if self.published and self.has_value_changed("published") and not self.notification_sent:
			if frappe.db.get_single_value("LMS Settings", "send_notification_for_published_courses"):
				frappe.enqueue(
					send_notification_for_published_course, course=self.name, enqueue_after_commit=True
				)

	def keep_ai_material(self):
		"""Material reaches a course only through Learning's own code, which checks each file is
		the author's and writes these fields directly. A save never changes them: a file named
		here is one learners can download, so it cannot be someone else's private file."""
		before = self.get_doc_before_save()
		for field in AI_MATERIAL_FIELDS:
			kept = before.get(field) if before else None
			if self.get(field) != kept:
				self.set(field, kept)

	def on_trash(self):
		self._delete_drafted_quizzes()
		for doctype in COURSE_OWNED_DOCTYPES:
			frappe.db.delete(doctype, {"course": self.name})
		self._remove_from_programs()
		self._unlink_authored_work()
		self._delete_outline()

	def _remove_from_programs(self):
		# Child rows fire no doc_events and the program is not saved, so recount here.
		programs = frappe.get_all(
			"LMS Program Course", {"course": self.name, "parenttype": "LMS Program"}, pluck="parent"
		)
		frappe.db.delete("LMS Program Course", {"course": self.name})
		for program in set(programs):
			count = frappe.db.count("LMS Program Course", {"parent": program, "parenttype": "LMS Program"})
			frappe.db.set_value("LMS Program", program, "course_count", count)
			queue_program_recount(program)

	def _delete_drafted_quizzes(self):
		"""The checks Lumi drafted for a course AI built belong to it and go with it, as a rebuild
		of its plan takes them; one somebody took stays, unlinked below, with their results. Read
		while the lessons that place them are still there."""
		from lms.lms.ai import course_plan

		for quiz in course_plan.drafted_quizzes(self.name):
			course_plan.delete_quiz(quiz)

	def _unlink_authored_work(self):
		"""Authored assessments, graded work and certificates outlive the course. A certificate
		keeps the course title it stored; badges never link a course."""
		frappe.db.set_value("LMS Certificate", {"course": self.name}, "course", None)
		frappe.db.set_value("LMS Quiz", {"course": self.name}, {"course": None, "lesson": None})
		frappe.db.set_value("LMS Quiz", {"drafted_for_course": self.name}, "drafted_for_course", None)
		frappe.db.set_value("LMS Quiz Submission", {"course": self.name}, "course", None)
		frappe.db.set_value("LMS Programming Exercise Submission", {"course": self.name}, "course", None)
		frappe.db.set_value(
			"LMS Assignment Submission", {"course": self.name}, {"course": None, "lesson": None}
		)
		frappe.db.set_value("LMS Assignment", {"course": self.name}, "course", None)

	def _delete_outline(self):
		for chapter in frappe.get_all("Course Chapter", {"course": self.name}, pluck="name"):
			# nosemgrep: lms-unjustified-ignore-permissions - the course delete was authorised; its chapters go with it
			frappe.delete_doc("Course Chapter", chapter, ignore_permissions=True)

	def on_payment_authorized(self, payment_status):
		if payment_status in ["Authorized", "Completed"]:
			update_payment_record("LMS Course", self.name)

	def send_email_to_interested_users(self):
		interested_users = frappe.get_all(
			"LMS Course Interest", {"course": self.name, "email_sent": 0}, ["name", "user"]
		)
		subject = self.title + " is available!"
		args = {
			"title": self.title,
			"course_link": get_lms_route(f"courses/{self.name}"),
			"app_name": frappe.db.get_single_value("System Settings", "app_name"),
			"site_url": frappe.utils.get_url(),
		}

		for user in interested_users:
			email, first_name = frappe.db.get_value("User", user.user, ["email", "first_name"])
			# sendmail only writes the Email Queue row, so the email commits or rolls
			# back together with email_sent below.
			try:
				frappe.sendmail(
					recipients=email,
					subject=subject,
					header=[subject, "green"],
					template="lms_course_interest",
					args={**args, "first_name": first_name},
				)
			except frappe.OutgoingEmailError:
				# No outgoing email account: launch the course anyway and leave the
				# remaining users unmarked, so a later launch emails them.
				frappe.log_error(
					title=f"Could not email interested users about {self.name}",
					reference_doctype=self.doctype,
					reference_name=self.name,
				)
				return
			frappe.db.set_value("LMS Course Interest", user.name, "email_sent", True)

	def autoname(self):
		if not self.name:
			from lms.lms.ai.course_plan import renamed_away

			# A name a course was renamed from stays out of use while it still leads to the new one:
			# a tab open on it would otherwise save into a different course.
			self.name = generate_slug(self.title, "LMS Course", reserved=renamed_away())

	def __repr__(self):
		return f"<Course#{self.name}>"


def get_quizzes_without_questions(course: str) -> list[str]:
	"""Titles of quizzes placed in the course's lessons that have no valid question."""
	placement = frappe.qb.DocType("LMS Lesson Assessment")
	lesson = frappe.qb.DocType("Course Lesson")
	quiz = frappe.qb.DocType("LMS Quiz")
	placed = (
		frappe.qb.from_(placement)
		.join(lesson)
		.on(lesson.name == placement.parent)
		.join(quiz)
		.on(quiz.name == placement.assessment_name)
		.where(
			(lesson.course == course)
			& (placement.parenttype == "Course Lesson")
			& (placement.assessment_type == "LMS Quiz")
			& (placement.instructor_only == 0)
		)
		.select(quiz.name, quiz.title)
		.distinct()
	).run(as_dict=True)
	return [row.title for row in placed if not get_valid_question_count(row.name)]


def send_notification_for_published_course(course: str) -> None:
	"""Announce a newly published course once, by email or notification as LMS Settings asks."""
	send_notification = frappe.db.get_single_value("LMS Settings", "send_notification_for_published_courses")
	details = frappe.db.get_value(
		"LMS Course",
		course,
		["name", "title", "short_introduction", "owner", "published", "notification_sent"],
		as_dict=True,
	)
	if not send_notification or not details or not details.published or details.notification_sent:
		return
	if send_notification == "Email":
		send_email_notification_for_published_course(details)
	else:
		send_system_notification_for_published_course(details)
	frappe.db.set_value("LMS Course", course, "notification_sent", 1, update_modified=False)


def send_email_notification_for_published_course(course: frappe._dict) -> None:
	brand_name = frappe.db.get_single_value("Website Settings", "app_name")
	brand_logo = frappe.db.get_single_value("Website Settings", "banner_image")
	subject = _("A new course has been published on {0}").format(brand_name)
	students = frappe.get_all(
		"User", {"enabled": 1, "name": ("not in", frappe.STANDARD_USERS)}, pluck="email"
	)
	instructors = get_instructors("LMS Course", course.name)
	args = {
		"brand_logo": brand_logo,
		"brand_name": brand_name,
		"title": course.title,
		"short_introduction": course.short_introduction,
		"instructors": instructors,
		"course_url": frappe.utils.get_url(get_lms_route(f"courses/{course.name}")),
	}
	frappe.sendmail(
		recipients=list(get_email_addresses(instructor.name for instructor in instructors)),
		bcc=students,
		subject=subject,
		template="published_course_notification",
		args=args,
	)


def send_system_notification_for_published_course(course: frappe._dict) -> None:
	students = frappe.get_all("User", {"enabled": 1}, pluck="name")
	instructors = frappe.get_all(
		"Course Instructor", {"parent": course.name, "parenttype": "LMS Course"}, pluck="instructor"
	)
	publisher = instructors[0] if instructors else course.owner
	instructor_name = frappe.db.get_value("User", publisher, "full_name")
	notification = frappe._dict(
		{
			"subject": _("{0} has published a new course {1}").format(
				frappe.bold(instructor_name), frappe.bold(course.title)
			),
			"email_content": _(
				"A new course '{0}' has been published that might interest you. Check it out!"
			).format(course.title),
			"document_type": "LMS Course",
			"document_name": course.name,
			"from_user": publisher,
			"type": "Alert",
			"link": get_lms_route(f"courses/{course.name}"),
		}
	)
	make_notification_logs(notification, students)


def update_course_statistics():
	"""Recount every course's card numbers. The hooks keep them current; this repairs drift."""
	for course in frappe.get_all("LMS Course", pluck="name"):
		enrollments = frappe.db.count("LMS Enrollment", {"course": course, "member_type": "Student"})
		frappe.db.set_value(
			"LMS Course", course, {"lessons": get_lesson_count(course), "enrollments": enrollments}
		)
		update_course_rating(course)


def update_course_rating(course: str) -> None:
	rating = flt(get_average_rating(course) or 0, frappe.get_system_settings("float_precision") or 3)
	frappe.db.set_value("LMS Course", course, "rating", rating)


def has_permission(doc: Document, ptype: str | None = "read", user: str | None = None) -> bool:
	"""Single-document counterpart of :func:`get_permission_query_conditions`."""
	user = user or frappe.session.user

	if doc.is_new():
		# frappe checks "create" at model/document.py:731, before set_new_name() at
		# :735 -- there is no name and no Course Instructor row yet (that is written
		# later, in validate()). Creation stays governed by the DocPerm grant.
		return True

	if ptype in COURSE_READ_PTYPES:
		return can_access_course(doc.name, user=user)

	# Editors change a course; only its owner or a Moderator deletes it.
	if ptype == "delete":
		return owns("LMS Course", doc.name, user=user)

	if can_author_course(doc.name, user=user):
		return True

	frappe.logger("lms.security").warning(
		"Course authoring denied: user=%s course=%s ptype=%s", user, doc.name, ptype
	)
	return False


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of :func:`has_permission`'s read branch, as SQL."""
	condition = course_read_condition(user)
	return render_condition(condition) if condition else ""


@frappe.whitelist(methods=["GET"])
def get_course_to_continue() -> dict | None:
	"""The unpublished course the caller edited last, with the steps left before it can
	be published. None once the site has a published course of its own, since the panel
	exists to get the first course out; the demo course does not count. Only the
	course's instructors see it, so the draft is always the caller's own work."""
	if site_has_published_course():
		# The panel stops asking once the site is past its first course.
		return {"done": True}

	draft = last_edited_draft(frappe.session.user)
	if not draft:
		return None

	lesson = last_edited_lesson(draft.name)
	return {
		"course": draft.name,
		"title": draft.title,
		"last_edited": draft.last_edit,
		"lesson": lesson.name if lesson else None,
		"steps": continue_steps(draft.name),
	}


def site_has_published_course() -> bool:
	from lms.lms.telemetry import own_courses

	return bool(frappe.db.exists("LMS Course", {"published": 1, **own_courses()}))


def last_edited_draft(user: str):
	"""The draft `user` instructs whose course, chapters or lessons changed most recently,
	with that moment as `last_edit`.

	Editing a lesson does not touch the course document, so the course's own
	`modified` alone would point at the wrong draft."""
	from lms.lms.telemetry import demo_course

	drafts = frappe.get_all(
		"LMS Course",
		filters=[
			["published", "=", 0],
			["name", "!=", demo_course() or ""],
			["Course Instructor", "instructor", "=", user],
		],
		fields=["name", "title", "modified"],
		distinct=True,
	)
	if not drafts:
		return None

	by_name = {}
	for draft in drafts:
		draft.last_edit = draft.modified
		by_name[draft.name] = draft
	for doctype in ("Course Chapter", "Course Lesson"):
		for row in latest_change_per_course(doctype, list(by_name)):
			draft = by_name[row.course]
			draft.last_edit = max(draft.last_edit, row.modified)

	return max(drafts, key=lambda draft: draft.last_edit)


def latest_change_per_course(doctype: str, courses: list) -> list:
	from frappe.query_builder.functions import Max

	Table = frappe.qb.DocType(doctype)
	return (
		frappe.qb.from_(Table)
		.select(Table.course, Max(Table.modified).as_("modified"))
		.where(Table.course.isin(courses))
		.groupby(Table.course)
	).run(as_dict=True)


def last_edited_lesson(course: str):
	rows = frappe.get_all(
		"Course Lesson",
		filters={"course": course},
		fields=["name", "modified"],
		order_by="modified desc",
		limit=1,
	)
	return rows[0] if rows else None


def continue_steps(course: str) -> list:
	"""The mandatory steps between a new course and a published one. Title, description
	and instructors are required at creation, so they are never open."""
	has_chapter = bool(frappe.db.exists("Chapter Reference", {"parent": course}))
	return [
		{"name": "chapter", "done": has_chapter},
		{"name": "lesson", "done": has_chapter and has_lesson_with_content(course)},
		{"name": "publish", "done": False},
	]


def has_lesson_with_content(course: str) -> bool:
	"""A lesson counts once it carries something a learner can open: editor blocks,
	a video, a quiz, a SCORM package, or legacy markdown."""
	lessons = frappe.get_all(
		"Course Lesson",
		filters={"course": course},
		fields=["body", "content", "youtube", "quiz_id", "is_scorm_package"],
	)
	for lesson in lessons:
		if lesson.youtube or lesson.quiz_id or lesson.is_scorm_package:
			return True
		if strip_html(lesson.body or "").strip():
			return True
		if any(block_has_data(block) for block in get_editorjs_blocks(lesson.content)):
			return True
	return False


def block_has_data(block: dict) -> bool:
	return any(value for value in (block.get("data") or {}).values())


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method - guests are served only when guest access is on.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(dict)
@answers_as_student("LMS Course")
def get_course_details(course: str, student_view: str | None = None) -> dict:
	"""The course page: card fields, public instructors, the caller's membership and resume point.
	{} when the caller may not read the course."""
	return build_course_details(course)


# nosemgrep: security.guest-whitelisted-method - pre-existing grant, unchanged by this branch; guests are served only when guest access is on. Flagged only because the body changed.
@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=500, seconds=60 * 60)
@guest_access_required(list)
def get_related_courses(course: str) -> list[dict]:
	"""Cards of the related courses the caller may read, for a course they may read."""
	if not can_read_course(course):
		return []
	related_course_details = []
	related_courses = frappe.get_all("Related Courses", {"parent": course}, order_by="idx", pluck="course")

	for related_course in related_courses:
		# get_course_details returns {} for courses the viewer can't see (e.g. a
		# related course that was unpublished after being tagged); skip those so
		# the frontend doesn't render a blank card.
		details = build_course_details(related_course)
		if details:
			related_course_details.append(details)
	return related_course_details


@frappe.whitelist(methods=["POST"])
def delete_course(course: str) -> None:
	"""Delete a course with its outline and learner records, for its authors."""
	if not can_author_course(course):
		frappe.throw(_("You do not have permission to delete this course."), frappe.PermissionError)
	require_existing("LMS Course", course)
	frappe.delete_doc("LMS Course", course)
