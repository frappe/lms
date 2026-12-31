# Copyright (c) 2024, Frappe and contributors
# For license information, please see license.txt

from typing import NotRequired, TypedDict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Bracket
from frappe.rate_limiter import rate_limit

from lms.lms.access.assessment_lists import authored_condition
from lms.lms.access.authored import has_authored_content_permission
from lms.lms.access.course import can_access_course, courses_authored_by, render_condition
from lms.lms.access.sharing import SharedWithStaffOnly
from lms.lms.course_details import build_course_cards
from lms.lms.doctype.lms_content_author.lms_content_author import AuthoredDocument
from lms.lms.learner_access import can_read, get_readable_list
from lms.lms.learner_methods import allow_learners
from lms.lms.locking import locked_get_all
from lms.lms.program_progress import get_member_progress, queue_program_recount, queue_progress_recount
from lms.lms.roles import MODERATOR_ROLES, Member, Role
from lms.lms.users.public import get_user_by_username
from lms.lms.utils import guest_access_allowed

# The roles this doctype has always treated as its authoring population. The role
# still admits them to the question; `authors` now decides the answer.
PROGRAM_AUTHORING_ROLES = (*MODERATOR_ROLES, Role.INSTRUCTOR)

# The types the published-or-enrolled rule answers. Everything else -- `email` and
# `share` included -- is an authoring ask.
PROGRAM_READ_PTYPES = ("read", "select", "print")


class LMSProgram(SharedWithStaffOnly, AuthoredDocument, Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lms.lms.doctype.lms_content_author.lms_content_author import LMSContentAuthor
		from lms.lms.doctype.lms_program_course.lms_program_course import LMSProgramCourse
		from lms.lms.doctype.lms_program_member.lms_program_member import LMSProgramMember

		authors: DF.TableMultiSelect[LMSContentAuthor]
		course_count: DF.Int
		enforce_course_order: DF.Check
		member_count: DF.Int
		program_courses: DF.Table[LMSProgramCourse]
		program_members: DF.Table[LMSProgramMember]
		published: DF.Check
		title: DF.Data
	# end: auto-generated types

	def before_validate(self) -> None:
		self.set_members_by_username()

	def set_members_by_username(self) -> None:
		"""New rows carry `member_username` from the editor, which never holds user IDs."""
		for row in self.program_members:
			if row.get("member_username"):
				row.member = get_user_by_username(row.member_username)
				row.full_name = frappe.db.get_value("User", row.member, "full_name")

	def validate(self) -> None:
		self.validate_program_courses()
		self.validate_added_courses()
		self.validate_program_members()
		self.update_count()

	def validate_program_courses(self) -> None:
		courses = [row.course for row in self.program_courses]
		duplicates = {course for course in courses if courses.count(course) > 1}
		if len(duplicates):
			frappe.throw(
				_("Course {0} has already been added to this program.").format(
					frappe.bold(next(iter(duplicates)))
				)
			)

	def validate_added_courses(self) -> None:
		"""An enforced order keeps the program's members out of a course, so only the course's own
		authors put it in such a program. Any other program takes the courses its author can open."""
		user = frappe.session.user
		if Member(user).is_moderator:
			return
		before = self.get_doc_before_save()
		newly_ordered = self.enforce_course_order and not (before and before.enforce_course_order)
		stored = {row.course for row in before.program_courses} if before and not newly_ordered else set()
		added = {row.course for row in self.program_courses} - stored
		if self.enforce_course_order:
			allowed = courses_authored_by(user, added)
		else:
			allowed = {course for course in added if can_access_course(course, user=user)}
		if added - allowed:
			frappe.throw(
				_("You are not authorized to add this course to the program."), frappe.PermissionError
			)

	def validate_program_members(self) -> None:
		members = [row.member for row in self.program_members]
		duplicates = {member for member in members if members.count(member) > 1}
		if len(duplicates):
			frappe.throw(
				_("Member {0} has already been added to this program.").format(
					frappe.bold(frappe.db.get_value("User", next(iter(duplicates)), "full_name"))
				)
			)

	def update_count(self) -> None:
		course_count = len(self.program_courses)
		member_count = len(self.program_members)

		if self.course_count != course_count:
			self.course_count = course_count

		if self.member_count != member_count:
			self.member_count = member_count

	def on_update(self) -> None:
		before = self.get_doc_before_save()
		courses_before = {row.course for row in before.program_courses} if before else set()
		# The order is irrelevant: progress is the mean over the program's courses.
		if courses_before != {row.course for row in self.program_courses}:
			queue_program_recount(self.name)

	def enroll_member(self, member: str) -> None:
		"""Add `member` to this published program. Learners add only themselves; adding twice is a no-op."""
		if member != frappe.session.user:
			frappe.throw(_("You cannot enroll another user."), frappe.PermissionError)
		if not self.published:
			frappe.throw(_("You cannot enroll in an unpublished program."))

		# The program row lock makes a concurrent enrolment wait; only a locking read then sees its row.
		frappe.db.get_value("LMS Program", self.name, "name", for_update=True)
		members = {"parent": self.name, "parenttype": self.doctype, "parentfield": "program_members"}
		enrolled = locked_get_all("LMS Program Member", members, ["member"])
		if any(row.member == member for row in enrolled):
			return

		# Saving the program would rewrite every member row; insert the one row instead.
		member_count = len(enrolled) + 1
		row = frappe.get_doc(
			{
				"doctype": "LMS Program Member",
				**members,
				"member": member,
				"idx": member_count,
				"progress": get_member_progress(self.name, member),
			}
		)
		# nosemgrep: lms-unjustified-ignore-permissions - learners hold no DocPerm on programs; the guards above admit only the caller, into a published program
		row.insert(ignore_permissions=True)
		frappe.db.set_value("LMS Program", self.name, "member_count", member_count)
		queue_progress_recount(member)


def has_authoring_role(user: str) -> bool:
	"""Whether `user` belongs to the population that authors programs at all.

	Read by both halves of this module: two copies of a role test is one that drifts.
	"""
	return Member(user).has_role(*PROGRAM_AUTHORING_ROLES)


def has_program_authoring_permission(doc: Document, ptype: str | None, user: str) -> bool:
	"""The authoring half, narrowed to the people named on the program.

	frappe takes one has_permission hook per doctype and this one already holds the
	read rule below, so the shared predicate is composed here rather than registered.
	"""
	if not has_authoring_role(user):
		return False
	return has_authored_content_permission(doc, ptype, user)


def can_view_program(program: str, user: str) -> bool:
	"""Who opens the program's page, which names no member: whoever authors programs, its
	members, and anyone once it is published."""
	if user == "Guest" and not guest_access_allowed():
		return False
	if has_authoring_role(user):
		return True
	if frappe.db.exists("LMS Program Member", {"parent": program, "member": user}):
		return True
	return bool(frappe.db.get_value("LMS Program", program, "published"))


def has_permission(doc: Document, ptype: str = "read", user: str | None = None) -> bool:
	user = user or frappe.session.user
	if ptype not in PROGRAM_READ_PTYPES:
		return has_program_authoring_permission(doc, ptype, user)
	# Only staff hold a read DocPerm, and the document they would read lists the members:
	# they read, as they write, the programs they author. Its page stays open to them.
	if Member(user).is_staff:
		return has_program_authoring_permission(doc, "write", user)
	return can_view_program(doc.name, user)


def get_permission_query_conditions(user: str | None = None) -> str:
	"""List-read counterpart of has_permission above: authored for staff; for a learner,
	published or joined."""
	user = user or frappe.session.user
	if user == "Administrator" or Member(user).is_moderator:
		return ""

	if user == "Guest" and not guest_access_allowed():
		return "1 = 0"

	if has_authoring_role(user):
		return render_condition(
			Bracket(authored_condition("LMS Program", frappe.qb.DocType("LMS Program"), user))
		)
	if Member(user).is_staff:
		return "1 = 0"

	escaped = frappe.db.escape(user)
	return f"""(`tabLMS Program`.published = 1 or `tabLMS Program`.name in (
		select parent from `tabLMS Program Member` where member = {escaped}
	))"""


def check_course_order(course: str, member: str) -> None:
	"""Refuse `course` while the course before it, in a program of `member`'s that enforces
	course order, is not complete."""
	Program = frappe.qb.DocType("LMS Program")
	ProgramCourse = frappe.qb.DocType("LMS Program Course")
	ProgramMember = frappe.qb.DocType("LMS Program Member")
	rows = (
		frappe.qb.from_(ProgramCourse)
		.join(Program)
		.on(Program.name == ProgramCourse.parent)
		.join(ProgramMember)
		.on(ProgramMember.parent == Program.name)
		.select(ProgramCourse.parent, ProgramCourse.idx)
		.where(ProgramCourse.parenttype == "LMS Program")
		.where(ProgramCourse.course == course)
		.where(Program.enforce_course_order == 1)
		.where(ProgramMember.parenttype == "LMS Program")
		.where(ProgramMember.member == member)
	).run(as_dict=True)
	for row in rows:
		previous = frappe.db.get_value(
			"LMS Program Course",
			{"parent": row.parent, "parenttype": "LMS Program", "idx": ["<", row.idx]},
			"course",
			order_by="idx desc",
		)
		progress = previous and frappe.db.get_value(
			"LMS Enrollment", {"course": previous, "member": member}, "progress"
		)
		if previous and (progress or 0) < 100:
			frappe.throw(_("Please complete the previous course to unlock this one."), frappe.PermissionError)


class ProgramCard(TypedDict):
	name: str
	published: bool
	course_count: int
	member_count: int
	progress: NotRequired[int]
	can_edit: NotRequired[bool]


class Programs(TypedDict):
	enrolled: list[ProgramCard]
	published: list[ProgramCard]


class ProgramList(TypedDict):
	programs: list[ProgramCard]
	total: int


class ProgramDetails(TypedDict):
	name: str
	published: bool
	enforce_course_order: bool
	course_count: int
	member_count: int
	is_member: bool
	progress: int | None
	courses: list[dict]


# email-ids: learners may list and read programs through REST again once no user ID is an email.
@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_programs() -> Programs:
	"""The caller's programs with their progress, and the published programs they have not joined."""
	progress = dict(
		frappe.get_all(
			"LMS Program Member",
			{"member": frappe.session.user, "parenttype": "LMS Program"},
			["parent", "progress"],
			as_list=True,
		)
	)
	# Staff list through REST only the programs they author; here they see what a learner does.
	get_list = frappe.get_all if Member().is_staff else get_readable_list
	programs = get_list(
		"LMS Program",
		or_filters={"published": 1, "name": ["in", list(progress)]},
		fields=["name", "published", "course_count", "member_count"],
		order_by="creation desc",
		limit_page_length=0,
	)
	return {
		"enrolled": [
			{**program, "progress": progress[program.name]}
			for program in programs
			if program.name in progress
		],
		"published": [program for program in programs if program.published and program.name not in progress],
	}


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_program_list(published: bool = True, title: str | None = None, limit: int = 24) -> ProgramList:
	"""For the Programs page of whoever authors programs: every published program, or the
	unpublished ones they author. REST lists only the ones they author, as it can name the members."""
	if not has_authoring_role(frappe.session.user):
		frappe.throw(_("You are not authorized to list programs."), frappe.PermissionError)
	filters = {"published": int(published)}
	if title:
		filters["title"] = ["like", f"%{title}%"]
	if not published:
		drafts = frappe.get_list("LMS Program", filters=filters, pluck="name", limit_page_length=0)
		filters["name"] = ["in", drafts]
	programs = frappe.get_all(
		"LMS Program",
		filters=filters,
		fields=["name", "published", "course_count", "member_count"],
		order_by="creation desc",
		limit_page_length=max(limit, 1),
	)
	return {
		"programs": [
			{**program, "can_edit": frappe.has_permission("LMS Program", "write", doc=program.name)}
			for program in programs
		],
		"total": frappe.db.count("LMS Program", filters),
	}


@allow_learners
@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_program_details(program_name: str) -> ProgramDetails:
	"""A program's courses in order, each marked `eligible` once the one before it is complete,
	and the caller's own progress. For members, visitors of a published program, and staff."""
	user = frappe.session.user
	# Staff read the document only of a program they author; its page is open to them as it was.
	if not frappe.db.exists("LMS Program", program_name) or not (
		can_view_program(program_name, user)
		if Member(user).is_staff
		else can_read("LMS Program", program_name)
	):
		frappe.throw(_("You are not authorized to view the details of this program."), frappe.PermissionError)

	program = frappe.db.get_value(
		"LMS Program",
		program_name,
		["name", "published", "enforce_course_order", "course_count", "member_count"],
		as_dict=True,
	)
	is_member = bool(frappe.db.exists("LMS Program Member", {"parent": program_name, "member": user}))
	return {
		**program,
		"is_member": is_member,
		"progress": get_member_progress(program_name, user) if is_member else None,
		"courses": get_course_cards(program_name),
	}


def get_course_cards(program: str) -> list[dict]:
	"""Course cards the caller may read, in program order. A hidden course still counts as
	unfinished for the one after it, as check_course_order does."""
	courses = frappe.get_all(
		"LMS Program Course", {"parent": program, "parenttype": "LMS Program"}, pluck="course", order_by="idx"
	)
	readable = {card["name"]: card for card in build_course_cards(courses)}
	cards = []
	previous_progress = 100
	for course in courses:
		details = readable.get(course)
		if details:
			details.eligible = previous_progress == 100
			cards.append(details)
		previous_progress = details.membership.progress if details and details.membership else 0
	return cards


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60 * 60, user_based=True)
def enroll_in_program(program: str) -> None:
	"""Join a published program as the caller. Joining does not enroll in its courses."""
	# Hidden and missing read the same, so the answer does not tell which names exist.
	if not frappe.db.get_value("LMS Program", program, "published"):
		frappe.throw(_("You cannot enroll in an unpublished program."))
	frappe.get_doc("LMS Program", program).enroll_member(frappe.session.user)
