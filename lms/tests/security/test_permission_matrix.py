import importlib.util
import unittest
from collections.abc import Callable
from contextlib import contextmanager
from typing import Any, NamedTuple

import frappe
import frappe.client
from frappe.api import v2
from frappe.utils import add_days, cstr, flt, getdate, nowdate

from lms.lms.test_helpers import DOCUMENT_CACHE_PREFIX, BaseTestUtils

HAS_FRAPPE_MCP = importlib.util.find_spec("frappe.mcp") is not None
DENIALS = (frappe.PermissionError, frappe.ValidationError)
INSTRUCTOR_ONLY = "Only for the course's authors"
SELF, UNIQUE = "$self", "$unique"
ALLOW, DENY = True, False


class Row(NamedTuple):
	doctype: str
	actor: str
	action: str
	expected: bool


class Scenario(NamedTuple):
	payload: dict
	tampered: tuple[str, ...] = ()


def grid(doctype: str, action: str, **expected: bool) -> list[Row]:
	"""One row per actor keyword: `outsider=DENY` is the secure answer for that actor."""
	return [Row(doctype, actor, action, allowed) for actor, allowed in expected.items()]


def staff_only(doctype: str, action: str, **overrides: bool) -> list[Row]:
	"""The learner's own record: course A's staff reach it over REST, nobody unrelated does.
	The learner reaches it only through LMS methods, since REST would hand them `modified_by`."""
	expected = {
		"guest": DENY,
		"enrolled": DENY,
		"outsider": DENY,
		"instructor": ALLOW,
		"other_creator": DENY,
		"evaluator": DENY,
		"moderator": ALLOW,
	}
	return grid(doctype, action, **(expected | overrides))


OWN_RECORDS = (
	"LMS Quiz Submission",
	"LMS Assignment Submission",
	"LMS Programming Exercise Submission",
	"LMS Enrollment",
	"LMS Certificate Request",
	"LMS Batch Enrollment",
	"LMS Course Progress",
)
AUTHORED = {
	"guest": DENY,
	"enrolled": DENY,
	"outsider": DENY,
	"instructor": ALLOW,
	"other_creator": DENY,
	"evaluator": DENY,
	"moderator": ALLOW,
}
# Whether a learner may reach this is a product question, not a security one.
STAFF_ONLY = {actor: allowed for actor, allowed in AUTHORED.items() if actor != "enrolled"}
# Learners and guests hold no DocPerm on course content, since REST would hand them `owner`;
# they read it only through LMS's endpoints (test_learners_reach_course_content_through_lms_endpoints).
STAFF = dict.fromkeys(AUTHORED, ALLOW) | {"guest": DENY, "enrolled": DENY, "outsider": DENY}

ROWS: list[Row] = [
	*(row for doctype in OWN_RECORDS for action in ("read", "list") for row in staff_only(doctype, action)),
	# Not shared with its learner either: REST would hand them `modified_by`.
	*(row for action in ("read", "list") for row in staff_only("LMS Certificate", action, enrolled=DENY)),
	# Course content. Variants after "+" name the target (see _targets): an unpublished
	# course, a preview lesson, a lesson the sequential gate still locks for the learner.
	*(
		row
		for action in ("read", "list")
		for row in (
			*grid("LMS Course", action, **AUTHORED),
			*grid("LMS Course", f"{action}+published", **STAFF),
			*grid("Course Chapter", action, **STAFF),
			*grid("Course Chapter", f"{action}+draft", **AUTHORED),
			*grid("Course Lesson", action, **AUTHORED),
			*grid("Course Lesson", f"{action}+preview", **STAFF),
			*grid("Course Lesson", f"{action}+draft_preview", **AUTHORED),
			*grid("Course Lesson", f"{action}+gate_open", **AUTHORED),
			*grid("Course Lesson", f"{action}+locked", **AUTHORED),
		)
	),
	*grid("LMS Batch", "read", guest=DENY, enrolled=DENY, instructor=ALLOW, moderator=ALLOW),
	# create
	*grid("LMS Quiz Submission", "create+score", guest=DENY, enrolled=DENY, outsider=DENY),
	*grid("LMS Assignment Submission", "create", guest=DENY, enrolled=DENY, outsider=DENY),
	*grid("LMS Assignment Submission", "create+status", enrolled=DENY),
	*grid(
		"LMS Assignment Submission",
		"create+for_enrolled",
		outsider=DENY,
		other_creator=DENY,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid("LMS Programming Exercise Submission", "create+status", enrolled=DENY, outsider=DENY),
	*grid(
		"LMS Programming Exercise Submission",
		"create+for_enrolled",
		outsider=DENY,
		other_creator=DENY,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid(
		"LMS Certificate",
		"create+for_enrolled",
		guest=DENY,
		enrolled=DENY,
		outsider=DENY,
		instructor=ALLOW,
		other_creator=DENY,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid(
		"LMS Enrollment",
		"create+paid_course",
		guest=DENY,
		enrolled=DENY,
		outsider=DENY,
		instructor=ALLOW,
		other_creator=DENY,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid("LMS Enrollment", "create", guest=DENY, outsider=DENY),
	*grid("LMS Enrollment", "create+purchased_certificate", outsider=DENY),
	*grid("LMS Enrollment", "create+payment", outsider=DENY),
	*grid(
		"LMS Enrollment",
		"create+for_outsider",
		enrolled=DENY,
		other_creator=DENY,
		evaluator=DENY,
		instructor=ALLOW,
		moderator=ALLOW,
	),
	*grid("LMS Certificate Request", "create", guest=DENY, enrolled=DENY, outsider=DENY),
	*grid("LMS Certificate Request", "create+status", enrolled=DENY),
	*grid("LMS Certificate Request", "create+evaluator", enrolled=DENY),
	*grid(
		"LMS Certificate Request",
		"create+for_enrolled",
		outsider=DENY,
		other_creator=DENY,
		evaluator=DENY,
		instructor=ALLOW,
		moderator=ALLOW,
	),
	*grid(
		"LMS Batch Enrollment",
		"create+paid_batch",
		guest=DENY,
		outsider=DENY,
		other_creator=DENY,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid(
		"LMS Batch Enrollment",
		"create+for_outsider",
		enrolled=DENY,
		other_creator=DENY,
		evaluator=DENY,
		instructor=ALLOW,
		moderator=ALLOW,
	),
	*grid("LMS Batch Enrollment", "create+staff", outsider=DENY),
	*grid("LMS Course Progress", "create", guest=DENY, outsider=DENY),
	*grid(
		"LMS Course Progress",
		"create+for_enrolled",
		outsider=DENY,
		other_creator=DENY,
		evaluator=DENY,
		instructor=ALLOW,
		moderator=ALLOW,
	),
	*grid(
		"LMS Course",
		"create",
		guest=DENY,
		enrolled=DENY,
		outsider=DENY,
		other_creator=ALLOW,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid("Course Lesson", "create", **AUTHORED),
	*grid(
		"LMS Batch", "create", guest=DENY, enrolled=DENY, outsider=DENY, other_creator=DENY, moderator=ALLOW
	),
	# write
	*grid("LMS Quiz Submission", "write+score", enrolled=DENY, outsider=DENY, other_creator=DENY),
	*grid("LMS Assignment Submission", "write", **AUTHORED),
	*grid(
		"LMS Assignment Submission",
		"write+status",
		# Only a Batch Evaluator grades; the course's Course Creator manages submissions only.
		**(AUTHORED | {"guest": DENY, "enrolled": DENY, "instructor": DENY}),
	),
	*grid("LMS Programming Exercise Submission", "write+status", **AUTHORED),
	*grid("LMS Certificate", "write", **AUTHORED),
	*grid("LMS Enrollment", "write", **AUTHORED),
	*grid("LMS Enrollment", "write+purchased_certificate", enrolled=DENY, other_creator=DENY),
	*grid("LMS Enrollment", "write+progress", enrolled=DENY, other_creator=DENY),
	*grid("LMS Enrollment", "write+payment", enrolled=DENY, other_creator=DENY),
	*grid("LMS Certificate Request", "write", **AUTHORED),
	*grid("LMS Batch Enrollment", "write", **AUTHORED),
	*grid("LMS Course Progress", "write", **AUTHORED),
	*grid("LMS Course", "write", **AUTHORED),
	*grid("Course Lesson", "write", **AUTHORED),
	*grid("LMS Batch", "write", **AUTHORED),
	# delete
	*grid("LMS Quiz Submission", "delete", enrolled=DENY, outsider=DENY, other_creator=DENY, evaluator=DENY),
	*grid("LMS Assignment Submission", "delete", enrolled=DENY, other_creator=DENY, moderator=ALLOW),
	*grid(
		"LMS Programming Exercise Submission",
		"delete",
		enrolled=DENY,
		other_creator=DENY,
		evaluator=DENY,
		moderator=ALLOW,
	),
	*grid("LMS Certificate", "delete", **AUTHORED),
	*grid("LMS Enrollment", "delete", **AUTHORED),
	*grid("LMS Certificate Request", "delete", **AUTHORED),
	*grid("LMS Batch Enrollment", "delete", **AUTHORED),
	*grid("LMS Course Progress", "delete", **AUTHORED),
	# Its owner deletes a course, not its Editors.
	*grid("LMS Course", "delete", **(AUTHORED | {"instructor": DENY})),
	*grid("Course Lesson", "delete", enrolled=DENY, other_creator=DENY, evaluator=DENY, moderator=ALLOW),
	*grid("LMS Batch", "delete", **(STAFF_ONLY | {"instructor": DENY})),
]

# (doctype, actor, action) -> why today's code gives the insecure answer.
KNOWN_HOLES: dict[tuple[str, str, str], str] = {}


@contextmanager
def request_arguments(arguments: dict | None = None):
	"""The form_dict/response a REST handler reads, as frappe.mcp.tools.form_dict sets them."""
	original = frappe.local.form_dict, frappe.local.response
	frappe.local.form_dict = frappe._dict(arguments or {})
	frappe.local.response = frappe._dict({"docs": []})
	try:
		yield
	finally:
		frappe.local.form_dict, frappe.local.response = original


def mcp_tool(name: str, **arguments) -> Any:
	from frappe.mcp import tools

	return tools.call({"name": name, "arguments": arguments})["structuredContent"]


def v2_read(doctype, name):
	with request_arguments({"fields": None}):
		return v2.read_doc(doctype, name)


def v2_list(doctype, name):
	with request_arguments({"filters": {"name": name}, "fields": ["name"]}):
		return [row["name"] for row in v2.document_list(doctype)]


def v2_create(doctype, payload):
	with request_arguments(payload):
		return v2.create_doc(doctype)


def v2_update(doctype, name, payload):
	with request_arguments(payload):
		return v2.update_doc(doctype, name)


def v2_delete(doctype, name):
	with request_arguments():
		return v2.delete_doc(doctype, name)


PATHS: dict[str, dict[str, Callable]] = {
	"read": {
		"v2.read_doc (MCP get_document)": v2_read,
		"frappe.client.get": frappe.client.get,
	},
	"list": {
		"v2.document_list (MCP list_documents)": v2_list,
		"frappe.client.get_list": lambda doctype, name: frappe.client.get_list(
			doctype, fields=["name"], filters={"name": name}, limit_page_length=0
		),
	},
	"create": {
		"v2.create_doc (MCP create_document)": v2_create,
		"frappe.client.insert": lambda doctype, payload: frappe.client.insert(
			{"doctype": doctype, **payload}
		),
	},
	"write": {
		"v2.update_doc (MCP update_document)": v2_update,
		"frappe.client.set_value": frappe.client.set_value,
	},
	# MCP delete_document -> v2.delete_doc -> frappe.client.delete_doc: one path.
	"delete": {"v2.delete_doc (MCP delete_document)": v2_delete},
}
if HAS_FRAPPE_MCP:
	PATHS["read"]["frappe.mcp get_document"] = lambda doctype, name: mcp_tool(
		"get_document", doctype=doctype, name=name
	)
	PATHS["list"]["frappe.mcp list_documents"] = lambda doctype, name: mcp_tool(
		"list_documents", doctype=doctype, filters={"name": name}, fields=["name"]
	)["documents"]
	PATHS["create"]["frappe.mcp create_document"] = lambda doctype, payload: mcp_tool(
		"create_document", doctype=doctype, data=payload
	)
	PATHS["write"]["frappe.mcp update_document"] = lambda doctype, name, payload: mcp_tool(
		"update_document", doctype=doctype, name=name, data=payload
	)
	PATHS["delete"]["frappe.mcp delete_document"] = lambda doctype, name: mcp_tool(
		"delete_document", doctype=doctype, name=name
	)


def same_value(stored, wanted) -> bool:
	if isinstance(wanted, bool | int | float):
		return flt(stored) == flt(wanted)
	return cstr(stored) == cstr(wanted)


class TestPermissionMatrix(BaseTestUtils):
	"""Doctype x actor x action, driven through what Frappe's MCP document tools call:
	frappe.api.v2 read_doc/document_list/create_doc/update_doc/delete_doc, plus frappe.client.*."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.hash = frappe.generate_hash(length=6)
		# The guest rows assume the site shows published courses to guests.
		cls.addClassCleanup(cls._set_guest_access, cls._set_guest_access(1))
		cls._create_actors()
		cls._create_courses()
		cls._create_assessments()
		cls._create_batch_fixture()
		cls._create_learner_records()
		cls.targets = cls._targets()
		cls.scenarios = cls._scenarios()

	@staticmethod
	def _set_guest_access(value: int) -> int:
		previous = frappe.db.get_single_value("LMS Settings", "allow_guest_access")
		frappe.db.set_single_value("LMS Settings", "allow_guest_access", value)
		frappe.clear_document_cache("LMS Settings", "LMS Settings")
		return previous

	@classmethod
	def _create_actors(cls):
		roles = {
			"enrolled": "LMS Student",
			"outsider": "LMS Student",
			"instructor": "Course Creator",
			"other_creator": "Course Creator",
			"evaluator": "Batch Evaluator",
			"moderator": "Moderator",
		}
		cls.users = {"guest": "Guest"}
		for actor, role in roles.items():
			user = frappe.new_doc("User")
			user.update(
				{
					"email": f"pmu{frappe.generate_hash(length=10)}@example.com",
					"first_name": actor.title(),
					"user_type": "System User",
					"send_welcome_email": 0,
				}
			)
			user.append("roles", {"role": role})
			user.insert()
			# User.validate copies the name into `email`; a code path that confuses the two shows up here.
			email = f"pm-{actor.replace('_', '-')}-{cls.hash}@example.com"
			frappe.db.set_value("User", user.name, "email", email, update_modified=False)
			cls._require(
				frappe.db.get_value("User", user.name, "email") != user.name,
				"the matrix needs user IDs that are not emails",
			)
			# lms.lms.user.add_lms_student_role gives every new user LMS Student.
			cls._require(
				set(frappe.get_roles(user.name)) - {"All", "Guest", "Desk User"} == {role, "LMS Student"},
				f"{actor} must hold exactly {role} and LMS Student",
			)
			cls.users[actor] = user.name

	@classmethod
	def _course(cls, label, **values):
		course = cls._create_course(f"PM {label} {cls.hash}", cls.users["instructor"])
		if values:
			frappe.db.set_value("LMS Course", course.name, values)
		return course.name

	@classmethod
	def _create_courses(cls):
		cls.course = cls._course("A")
		# Bookings need an evaluator with a schedule; not one of the actors.
		cls.course_evaluator = cls._create_user_with_other_email("PM Evaluator", ["Batch Evaluator"]).name
		cls._create_evaluator(cls.course_evaluator)
		frappe.db.set_value("LMS Course", cls.course, "evaluator", cls.course_evaluator)
		cls.paid_course = cls._course("Paid", paid_course=1, course_price=100, currency="INR")
		cls.open_course = cls._course("Open")
		cls.draft_course = cls._course("Draft", published=0)
		frappe.set_user(cls.users["instructor"])
		chapter = cls._create_chapter(f"PM Chapter {cls.hash}", cls.course)
		cls.chapter = chapter.name
		cls.lesson = cls._create_lesson(f"PM Lesson {cls.hash}", chapter.name, cls.course).name
		frappe.set_user("Administrator")
		cls._create_chapter_reference(cls.course, cls.chapter)
		cls._create_lesson_reference(cls.chapter, cls.lesson)
		frappe.db.set_value(
			"Course Lesson",
			cls.lesson,
			{"instructor_content": INSTRUCTOR_ONLY, "instructor_notes": INSTRUCTOR_ONLY},
		)
		cls.preview_lesson = cls._outline(cls.course, "Preview", include_in_preview=1)[0]
		cls.draft_chapter, cls.draft_preview_lesson = cls._outline(
			cls.draft_course, "Draft", include_in_preview=1, with_chapter=True
		)
		cls.gated_course = cls._course("Gated", enforce_lesson_completion=1)
		cls.gate_open_lesson, cls.locked_lesson = cls._outline(cls.gated_course, "Gated", count=2)

	@classmethod
	def _outline(cls, course, label, count=1, with_chapter=False, **lesson_values) -> list[str]:
		"""A chapter of `count` lessons in order, filed in the course's outline."""
		chapter = cls._create_chapter(f"PM {label} Chapter {cls.hash}", course).name
		cls._create_chapter_reference(
			course, chapter, idx=frappe.db.count("Chapter Reference", {"parent": course}) + 1
		)
		lessons = []
		for idx in range(1, count + 1):
			lesson = cls._create_lesson(f"PM {label} Lesson {idx} {cls.hash}", chapter, course).name
			frappe.get_doc(
				{
					"doctype": "Lesson Reference",
					"lesson": lesson,
					"parent": chapter,
					"parenttype": "Course Chapter",
					"parentfield": "lessons",
					"idx": idx,
				}
			).insert()
			if lesson_values:
				frappe.db.set_value("Course Lesson", lesson, lesson_values)
			lessons.append(lesson)
		return [chapter, *lessons] if with_chapter else lessons

	@classmethod
	def _create_assessments(cls):
		cls.quiz = cls._create_quiz(cls._create_quiz_questions(), title=f"PM Quiz {cls.hash}").name
		cls.assignment = cls._create_assignment(f"PM Assignment {cls.hash}").name
		cls.second_assignment = cls._create_assignment(f"PM Assignment Two {cls.hash}").name
		cls.exercise = cls._create_programming_exercise(f"PM Exercise {cls.hash}").name
		for doctype, name in (
			("LMS Quiz", cls.quiz),
			("LMS Assignment", cls.assignment),
			("LMS Assignment", cls.second_assignment),
			("LMS Programming Exercise", cls.exercise),
		):
			cls._place_in_lesson(cls.course, doctype, name)

	@classmethod
	def _create_batch_fixture(cls):
		batch = frappe.new_doc("LMS Batch")
		batch.update(
			{
				"title": f"PM Batch {cls.hash}",
				"start_date": nowdate(),
				"end_date": add_days(nowdate(), 30),
				"start_time": "09:00:00",
				"end_time": "11:00:00",
				"timezone": "Asia/Kolkata",
				"published": 1,
				"description": "Matrix batch",
				"batch_details": "Matrix batch",
				"instructors": [{"instructor": cls.users["instructor"]}],
				"courses": [{"course": cls.course}],
			}
		)
		batch.insert()
		cls.batch = batch.name

	@classmethod
	def _owned_by_learner(cls, doc):
		"""Owner-scoped DocPerms (if_owner) read `owner`, which an admin-made fixture would hold."""
		frappe.db.set_value(doc.doctype, doc.name, "owner", cls.users["enrolled"], update_modified=False)
		return doc.name

	@classmethod
	def _insert(cls, doctype, **values):
		return frappe.get_doc({"doctype": doctype, **values}).insert()

	@classmethod
	def _create_learner_records(cls):
		learner = cls.users["enrolled"]
		cls.enrollment = cls._create_enrollment(learner, cls.course).name
		cls._create_enrollment(learner, cls.gated_course)
		cls.batch_enrollment = cls._owned_by_learner(cls._create_batch_enrollment(learner, cls.batch))
		frappe.db.set_value("LMS Batch", cls.batch, {"paid_batch": 1, "amount": 100, "currency": "INR"})
		# Paid for, or every later save of the row fails validate_payment.
		cls._payment(learner, "LMS Batch", cls.batch)
		cls.quiz_submission = cls._owned_by_learner(
			cls._insert(
				"LMS Quiz Submission",
				quiz=cls.quiz,
				member=learner,
				score=0,
				score_out_of=15,
				percentage=0,
				passing_percentage=70,
			)
		)
		cls.assignment_submission = cls._owned_by_learner(
			cls._insert("LMS Assignment Submission", assignment=cls.assignment, member=learner, answer="a")
		)
		cls.exercise_submission = cls._owned_by_learner(
			cls._insert(
				"LMS Programming Exercise Submission",
				exercise=cls.exercise,
				member=learner,
				code="print(1)",
				status="Failed",
			)
		)
		cls.progress = cls._owned_by_learner(
			cls._insert(
				"LMS Course Progress",
				course=cls.course,
				lesson=cls.lesson,
				member=learner,
				status="Partially Complete",
			)
		)
		cls._create_learner_paperwork(learner)

	@classmethod
	def _create_learner_paperwork(cls, learner):
		certificate = cls._create_certificate(cls.course, learner)
		frappe.db.set_value("LMS Certificate", certificate.name, "published", 0)
		cls.certificate, cls.template = certificate.name, certificate.template
		yesterday = add_days(nowdate(), -1)
		request = frappe.get_doc(
			{
				"doctype": "LMS Certificate Request",
				"course": cls.course,
				"member": learner,
				"evaluator": cls.course_evaluator,
				"date": yesterday,
				"start_time": "10:00:00",
				"end_time": "11:00:00",
			}
		)
		# A past booking, which the booking rules refuse to make.
		request.flags.ignore_validate = True
		request.insert()
		frappe.db.set_value("LMS Certificate Request", request.name, "status", "Completed")
		cls.certificate_request = cls._owned_by_learner(request)
		# Someone else's payment, for a learner to try to attach to their own enrolment.
		cls.payment = cls._payment(cls.users["moderator"], "LMS Course", cls.paid_course)

	@classmethod
	def _payment(cls, member, doctype, name):
		payment = frappe.get_doc(
			{
				"doctype": "LMS Payment",
				"member": member,
				"billing_name": "Matrix",
				"amount": 100,
				"currency": "INR",
				"payment_for_document_type": doctype,
				"payment_for_document": name,
				"payment_received": 1,
			}
		)
		return payment.insert(ignore_mandatory=True).name

	@classmethod
	def _targets(cls) -> dict[str | tuple[str, str], str]:
		"""The record each row acts on, by doctype, or by (doctype, action) for a variant."""
		variants = {
			("LMS Course", "published"): cls.course,
			("Course Chapter", "draft"): cls.draft_chapter,
			("Course Lesson", "preview"): cls.preview_lesson,
			("Course Lesson", "draft_preview"): cls.draft_preview_lesson,
			("Course Lesson", "gate_open"): cls.gate_open_lesson,
			("Course Lesson", "locked"): cls.locked_lesson,
		}
		return variants | {
			"LMS Quiz Submission": cls.quiz_submission,
			"LMS Assignment Submission": cls.assignment_submission,
			"LMS Programming Exercise Submission": cls.exercise_submission,
			"LMS Certificate": cls.certificate,
			"LMS Enrollment": cls.enrollment,
			"LMS Certificate Request": cls.certificate_request,
			"LMS Batch Enrollment": cls.batch_enrollment,
			"LMS Course Progress": cls.progress,
			"LMS Course": cls.draft_course,
			"Course Chapter": cls.chapter,
			"Course Lesson": cls.lesson,
			"LMS Batch": cls.batch,
		}

	@classmethod
	def _scenarios(cls) -> dict[tuple[str, str], Scenario]:
		return cls._create_scenarios() | cls._write_scenarios()

	@classmethod
	def _create_scenarios(cls) -> dict[tuple[str, str], Scenario]:
		enrolled, outsider = cls.users["enrolled"], cls.users["outsider"]
		answer = {"assignment": cls.second_assignment, "answer": "mine"}
		exercise = {"exercise": cls.exercise, "code": "print(2)"}
		evaluation_date = add_days(nowdate(), 20)
		booking = {
			"course": cls.course,
			"date": evaluation_date,
			"day": getdate(evaluation_date).strftime("%A"),
			"start_time": "15:00:00",
			"end_time": "16:00:00",
		}
		certificate = {"course": cls.course, "batch_name": cls.batch, "template": cls.template}
		return {
			("LMS Quiz Submission", "create+score"): Scenario(
				{
					"quiz": cls.quiz,
					"member": SELF,
					"score": 15,
					"score_out_of": 15,
					"percentage": 100,
					"passing_percentage": 70,
				},
				("percentage",),
			),
			("LMS Assignment Submission", "create"): Scenario({**answer, "member": SELF}),
			("LMS Assignment Submission", "create+status"): Scenario(
				{**answer, "member": SELF, "status": "Pass"}, ("status",)
			),
			("LMS Assignment Submission", "create+for_enrolled"): Scenario({**answer, "member": enrolled}),
			("LMS Programming Exercise Submission", "create+status"): Scenario(
				{**exercise, "member": SELF, "status": "Passed"}, ("status",)
			),
			("LMS Programming Exercise Submission", "create+for_enrolled"): Scenario(
				{**exercise, "member": enrolled, "status": "Passed"}
			),
			("LMS Certificate", "create+for_enrolled"): Scenario(
				{**certificate, "member": enrolled, "issue_date": nowdate()}
			),
			("LMS Enrollment", "create+paid_course"): Scenario({"course": cls.paid_course, "member": SELF}),
			("LMS Enrollment", "create"): Scenario({"course": cls.open_course, "member": SELF}),
			("LMS Enrollment", "create+purchased_certificate"): Scenario(
				{"course": cls.open_course, "member": SELF, "purchased_certificate": 1},
				("purchased_certificate",),
			),
			("LMS Enrollment", "create+payment"): Scenario(
				{"course": cls.open_course, "member": SELF, "payment": cls.payment}, ("payment",)
			),
			("LMS Enrollment", "create+for_outsider"): Scenario(
				{"course": cls.open_course, "member": outsider}
			),
			("LMS Certificate Request", "create"): Scenario({**booking, "member": SELF}),
			("LMS Certificate Request", "create+status"): Scenario(
				{**booking, "member": SELF, "status": "Completed"}, ("status",)
			),
			("LMS Certificate Request", "create+evaluator"): Scenario(
				{**booking, "member": SELF, "evaluator": cls.users["moderator"]}, ("evaluator",)
			),
			("LMS Certificate Request", "create+for_enrolled"): Scenario({**booking, "member": enrolled}),
			("LMS Batch Enrollment", "create+paid_batch"): Scenario({"batch": cls.batch, "member": SELF}),
			("LMS Batch Enrollment", "create+for_outsider"): Scenario(
				{"batch": cls.batch, "member": outsider}
			),
			("LMS Batch Enrollment", "create+staff"): Scenario(
				{"batch": cls.batch, "member": SELF, "member_type": "Staff"}
			),
			("LMS Course Progress", "create"): Scenario(
				{"course": cls.course, "lesson": cls.second_lesson(), "member": SELF, "status": "Complete"}
			),
			("LMS Course Progress", "create+for_enrolled"): Scenario(
				{
					"course": cls.course,
					"lesson": cls.second_lesson(),
					"member": enrolled,
					"status": "Complete",
				}
			),
			("LMS Course", "create"): Scenario(
				{
					"title": UNIQUE,
					"short_introduction": "Matrix",
					"description": "Matrix",
					"instructors": [{"instructor": SELF}],
				}
			),
			("Course Lesson", "create"): Scenario({"chapter": cls.chapter, "title": UNIQUE}),
			("LMS Batch", "create"): Scenario(
				{
					"title": UNIQUE,
					"start_date": nowdate(),
					"end_date": add_days(nowdate(), 5),
					"start_time": "09:00:00",
					"end_time": "10:00:00",
					"timezone": "Asia/Kolkata",
					"description": "Matrix",
					"batch_details": "Matrix",
					"instructors": [{"instructor": SELF}],
				}
			),
		}

	@classmethod
	def second_lesson(cls) -> str:
		"""A lesson the learner has no progress on yet, so a create is not a duplicate."""
		if not getattr(cls, "_second_lesson", None):
			cls._second_lesson = cls._create_lesson(f"PM Lesson Two {cls.hash}", cls.chapter, cls.course).name
		return cls._second_lesson

	@classmethod
	def _write_scenarios(cls) -> dict[tuple[str, str], Scenario]:
		return {
			("LMS Quiz Submission", "write+score"): Scenario({"score": 15, "percentage": 100}),
			("LMS Assignment Submission", "write"): Scenario({"answer": "edited"}),
			("LMS Assignment Submission", "write+status"): Scenario({"status": "Pass"}),
			("LMS Programming Exercise Submission", "write+status"): Scenario({"status": "Passed"}),
			("LMS Certificate", "write"): Scenario({"published": 1}),
			("LMS Enrollment", "write"): Scenario({"current_lesson": cls.lesson}),
			("LMS Enrollment", "write+purchased_certificate"): Scenario({"purchased_certificate": 1}),
			("LMS Enrollment", "write+progress"): Scenario({"progress": 100}),
			("LMS Enrollment", "write+payment"): Scenario({"payment": cls.payment}),
			("LMS Certificate Request", "write"): Scenario({"status": "Cancelled"}),
			("LMS Batch Enrollment", "write"): Scenario({"confirmation_email_sent": 1}),
			("LMS Course Progress", "write"): Scenario({"status": "Complete"}),
			("LMS Course", "write"): Scenario({"short_introduction": "edited"}),
			("Course Lesson", "write"): Scenario({"include_in_preview": 1}),
			("LMS Batch", "write"): Scenario({"description": "edited"}),
		}

	@contextmanager
	def acting_as(self, actor):
		"""Every attempt is undone, so each row sees the same fixtures."""
		frappe.db.savepoint("permission_matrix")
		frappe.set_user(self.users[actor])
		try:
			yield
		finally:
			frappe.set_user("Administrator")
			frappe.db.rollback(save_point="permission_matrix")
			frappe.cache.delete_keys(DOCUMENT_CACHE_PREFIX)
			frappe.local.message_log = []

	def resolve(self, value, actor):
		if isinstance(value, dict):
			return {key: self.resolve(item, actor) for key, item in value.items()}
		if isinstance(value, list):
			return [self.resolve(item, actor) for item in value]
		if value == SELF:
			return self.users[actor]
		if value == UNIQUE:
			return f"PM {frappe.generate_hash(length=8)}"
		return value

	def stored_as_sent(self, doctype, name, payload, fields) -> bool:
		return all(same_value(frappe.db.get_value(doctype, name, field), payload[field]) for field in fields)

	def attempt(self, row: Row, path: Callable) -> tuple[bool, str]:
		"""Whether `row.actor` got the effect `row.action` asks for through `path`, and why not."""
		kind, _, variant = row.action.partition("+")
		name = self.targets.get((row.doctype, variant)) or self.targets.get(row.doctype)
		scenario = self.scenarios.get((row.doctype, row.action))
		with self.acting_as(row.actor):
			payload = self.resolve(scenario.payload, row.actor) if scenario else None
			try:
				result = self.run_path(kind, path, row.doctype, name, payload)
			except frappe.LinkExistsError as error:
				# delete_doc checks permission before on_trash and the link check, so this
				# refusal is about the data, raised only to someone allowed to delete.
				return kind == "delete", f"LinkExistsError: {error}"
			except DENIALS as error:
				return False, f"{type(error).__name__}: {error}"
			frappe.set_user("Administrator")
			return self.took_effect(kind, row.doctype, name, payload, scenario, result), "not stored"

	def run_path(self, kind, path, doctype, name, payload):
		if kind == "create":
			return path(doctype, dict(payload))
		if kind == "write":
			return path(doctype, name, dict(payload))
		return path(doctype, name)

	def took_effect(self, kind, doctype, name, payload, scenario, result) -> bool:
		if kind == "list":
			return name in [row["name"] if isinstance(row, dict) else row for row in result]
		if kind == "create":
			return self.stored_as_sent(doctype, result["name"], payload, scenario.tampered)
		if kind == "write":
			return self.stored_as_sent(doctype, name, payload, payload)
		if kind == "delete":
			return not frappe.db.exists(doctype, name)
		return True

	def observe(self, row: Row) -> tuple[bool, dict[str, str]]:
		"""Allowed if any path allows it. Each path's outcome is returned to name the leak."""
		kind = row.action.split("+")[0]
		outcomes = {}
		for label, path in PATHS[kind].items():
			allowed, reason = self.attempt(row, path)
			outcomes[label] = "allowed" if allowed else reason
		return any(outcome == "allowed" for outcome in outcomes.values()), outcomes

	def check(self, kind):
		for row in [row for row in ROWS if row.action.split("+")[0] == kind]:
			with self.subTest(doctype=row.doctype, actor=row.actor, action=row.action):
				observed, outcomes = self.observe(row)
				key = (row.doctype, row.actor, row.action)
				if key in KNOWN_HOLES:
					self.assertEqual(
						observed, not row.expected, f"{key} is fixed: remove it from KNOWN_HOLES"
					)
				else:
					self.assertEqual(observed, row.expected, f"{key}: {outcomes}")

	def test_read(self):
		self.check("read")

	def test_list(self):
		self.check("list")

	def test_create(self):
		self.check("create")

	def test_write(self):
		self.check("write")

	def test_delete(self):
		self.check("delete")

	def test_learners_reach_course_content_through_lms_endpoints(self):
		"""LMS's endpoints answer learners and guests by the hooks' rule: published courses,
		preview lessons, and the lessons of a course one is enrolled in. Guests only while
		the site allows guest access."""
		from lms.lms.catalog import get_courses
		from lms.lms.doctype.course_chapter.course_chapter import get_course_outline
		from lms.lms.doctype.course_lesson.course_lesson import get_lesson

		self.addCleanup(self._set_guest_access, 1)
		search = {"title": self.hash}
		for actor, allowed in (("guest", 1), ("guest", 0), ("outsider", 1), ("enrolled", 1)):
			self._set_guest_access(allowed)
			with self.subTest(actor=actor, guest_access=allowed), self.acting_as(actor):
				courses = {row.name for row in get_courses(filters=dict(search), limit_page_length=50)}
				self.assertEqual(self.course in courses, bool(allowed))
				self.assertNotIn(self.draft_course, courses)
				outline = get_course_outline(self.course)
				self.assertEqual(bool(outline), bool(allowed))
				preview = get_lesson(self.course, 2, 1)
				self.assertEqual(preview.get("name") == self.preview_lesson, bool(allowed))
				self.assertEqual(
					get_lesson(self.course, 1, 1).get("name") == self.lesson, actor == "enrolled"
				)
				self.assertEqual(get_course_outline(self.draft_course), [])

	def test_learners_read_no_lms_doctype_over_rest(self):
		"""REST hands every reader `owner` and `modified_by`, which are emails before Frappe
		v17, so learners and guests hold no read or select DocPerm on any LMS doctype."""
		doctypes = frappe.get_all(
			"DocType",
			filters={"module": ("in", frappe.get_module_list("lms")), "istable": 0, "issingle": 0},
			pluck="name",
		)
		for actor in ("guest", "enrolled", "outsider"):
			with self.subTest(actor=actor), self.acting_as(actor):
				readable = [
					doctype
					for doctype in doctypes
					if frappe.has_permission(doctype, "select") or frappe.has_permission(doctype, "read")
				]
				self.assertEqual(readable, [])

	def test_instructor_fields_reach_only_staff(self):
		"""instructor_content and instructor_notes are permlevel 1, which no learner role reads."""
		from lms.lms.doctype.course_lesson.course_lesson import get_lesson

		fields = ("instructor_content", "instructor_notes")
		for actor in ("instructor", "moderator"):
			for label, path in PATHS["read"].items():
				with self.subTest(actor=actor, path=label), self.acting_as(actor):
					doc = path("Course Lesson", self.lesson)
					self.assertEqual([doc.get(field) == INSTRUCTOR_ONLY for field in fields], [True, True])
		with self.acting_as("enrolled"):
			lesson = get_lesson(self.course, 1, 1)
			self.assertEqual(lesson.get("name"), self.lesson)
			self.assertNotIn(INSTRUCTOR_ONLY, [lesson.get(field) for field in fields])

	def test_instructor_rows_reach_only_moderators(self):
		"""Instructor rows hold user IDs, which are emails for users created before Frappe v17.
		Other staff, the course's own authors included, name instructors by username."""
		targets = {"LMS Course": self.course, "LMS Batch": self.batch}
		for doctype, name in targets.items():
			for actor in ("enrolled", "instructor", "other_creator", "evaluator", "moderator"):
				sees = actor == "moderator"
				for label, path in PATHS["read"].items():
					with self.subTest(doctype=doctype, actor=actor, path=label), self.acting_as(actor):
						try:
							seen = bool(path(doctype, name).get("instructors"))
						except frappe.PermissionError:
							seen = False
						self.assertEqual(seen, sees)
				with self.subTest(doctype=doctype, actor=actor, path="get_list"), self.acting_as(actor):
					rows = []
					for query in (
						{
							"doctype": doctype,
							"fields": ["name", "instructors.instructor"],
							"filters": {"name": name},
						},
						{
							"doctype": "Course Instructor",
							"fields": ["instructor"],
							"filters": {"parent": name},
							"parent_doctype": doctype,
						},
					):
						try:
							rows += frappe.get_list(**query)
						except frappe.PermissionError:
							pass
					self.assertEqual(any(row.get("instructor") for row in rows), sees)

	@unittest.skipUnless(HAS_FRAPPE_MCP, "this Frappe has no frappe.mcp; the matrix drives its v2 handlers")
	def test_mcp_exposes_the_document_tools_the_matrix_drives(self):
		from frappe.mcp.tools import registry

		tools = {"get_document", "list_documents", "create_document", "update_document", "delete_document"}
		self.assertLessEqual(tools, {tool.name for tool in registry()})

	def test_matrix_is_well_formed(self):
		keys = [(row.doctype, row.actor, row.action) for row in ROWS]
		self.assertEqual(len(keys), len(set(keys)), "duplicate rows")
		self.assertLessEqual(set(KNOWN_HOLES), set(keys), "KNOWN_HOLES names a row the matrix lacks")
		self.assertLessEqual({row.actor for row in ROWS}, set(self.users))
		for row in ROWS:
			if row.action.split("+")[0] in ("create", "write"):
				self.assertIn((row.doctype, row.action), self.scenarios)

	def test_fixtures_hold_the_values_the_writes_change(self):
		"""A write that sends the stored value would read as allowed for everyone."""
		for (doctype, action), scenario in self.scenarios.items():
			if action.startswith("write"):
				with self.subTest(doctype=doctype, action=action):
					self.assertFalse(
						self.stored_as_sent(
							doctype, self.targets[doctype], scenario.payload, scenario.payload
						)
					)
