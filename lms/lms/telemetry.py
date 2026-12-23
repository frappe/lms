"""Product events sent to Pulse, one per step a site takes from signing up to
running courses, so the step where sites stop can be found.

Sent from the server, mostly through doc_events, so a step counts however it
was taken: the LMS app, the desk, the API or an import.

Every milestone event says whether it is the site's first of its kind
(`is_first`): first course, first published course, first learner. The demo
content the setup wizard creates is neither sent nor counted.

Nothing identifying goes out: no names, titles or content, only the event and
a few flags about it.
"""

from collections.abc import Callable
from functools import wraps
from typing import TYPE_CHECKING, Any

import frappe
from frappe.model.document import Document
from frappe.utils.telemetry import capture
from frappe.utils.telemetry.pulse.client import is_enabled as pulse_enabled

from lms.lms.access.request_memo import memoize_for_request

if TYPE_CHECKING:
	from lms.lms.doctype.course_chapter.course_chapter import CourseChapter
	from lms.lms.doctype.course_lesson.course_lesson import CourseLesson
	from lms.lms.doctype.lms_course.lms_course import LMSCourse
	from lms.lms.doctype.lms_enrollment.lms_enrollment import LMSEnrollment
	from lms.lms.doctype.lms_lesson_evidence.lms_lesson_evidence import LMSLessonEvidence


# Sites set up before the example became an AI course have this one, found by its title.
LEGACY_DEMO_COURSE_TITLE = "A guide to Frappe Learning"
LEGACY_DEMO_QUIZ_TITLE = "Do you know Frappe Learning?"
DEMO_COURSE_KEY = "lms_demo_course"
DEMO_BATCH_KEY = "lms_demo_batch"


def demo_batch() -> str | None:
	"""The batch the demo created, kept by name: a real batch may have the same title."""
	return _existing("LMS Batch", frappe.db.get_default(DEMO_BATCH_KEY))


def _existing(doctype: str, name: str | None) -> str | None:
	"""A saved name, unless its record is gone: defaults are cached past a rolled back setup."""
	return name if name and frappe.db.exists(doctype, name) else None


def forget_demo_batch(batch: str) -> None:
	"""A deleted sample batch frees its name, and a real batch that takes it is not the sample."""
	# Read as saved: this runs after the delete, when `demo_batch` already finds no record.
	if batch == frappe.db.get_default(DEMO_BATCH_KEY):
		frappe.db.set_default(DEMO_BATCH_KEY, None)


def tracking() -> bool:
	if frappe.flags.in_lms_demo or frappe.flags.in_install or frappe.flags.in_migrate:
		return False
	return pulse_enabled()


def tracked(handler: Callable) -> Callable:
	"""Skip the handler, and every lookup it makes, when nothing will be sent."""

	@wraps(handler)
	def run(*args: Any, **kwargs: Any) -> Any:
		if tracking():
			return handler(*args, **kwargs)

	return run


def send(
	event: str,
	doc: Document | None = None,
	earlier: dict | None = None,
	milestone: bool = False,
	**properties: Any,
) -> None:
	"""A milestone says whether it is the site's first (`is_first`), once ever:
	a saved mark stops publishing again or switching a flag back on from
	counting twice. `earlier` selects documents that, if any exist besides `doc`,
	make it not the first, for sites that had them before this was sent."""
	if not tracking():
		return
	if milestone or earlier is not None:
		properties["is_first"] = first_time(event, doc, earlier, properties.get("is_first", True))
	capture(event, "lms", properties=properties)


def first_time(event: str, doc: Document, earlier: dict | None, is_first: bool) -> bool:
	key = f"lms_telemetry_sent:{event}"
	if frappe.db.get_value("DefaultValue", {"parent": "__default", "defkey": key}, "defvalue"):
		return False
	frappe.db.set_default(key, 1)
	return is_first and not (earlier is not None and has_earlier(doc, earlier))


def has_earlier(doc: "LMSCourse", earlier: dict) -> bool:
	conditions = [
		[field, *(value if isinstance(value, list) else ["=", value])] for field, value in earlier.items()
	]
	conditions.append(["name", "!=", doc.name])
	return bool(frappe.get_all(doc.doctype, filters=conditions, pluck="name", limit=1))


def turned_on(doc: Document, fieldname: str) -> bool:
	"""Set by this save, where it was unset before (or the document is new)."""
	previous = doc.get_doc_before_save()
	return bool(doc.get(fieldname)) and not (previous and previous.get(fieldname))


def turned_off(doc: Document, fieldname: str) -> bool:
	previous = doc.get_doc_before_save()
	return bool(previous and previous.get(fieldname)) and not doc.get(fieldname)


@memoize_for_request
def demo_course() -> str | None:
	"""The example course setup made, kept by name: a real course may have the same title."""
	return _existing("LMS Course", frappe.db.get_default(DEMO_COURSE_KEY)) or frappe.db.get_value(
		"LMS Course", {"title": LEGACY_DEMO_COURSE_TITLE}, "name"
	)


def outside_demo(demo: str | None) -> dict:
	"""Leave the demo course's content out of the earlier ones."""
	return {"course": ["!=", demo]} if demo else {}


def own_courses() -> dict:
	"""Every course but the demo."""
	demo = demo_course()
	return {"name": ["!=", demo]} if demo else {}


# Building a course


@tracked
def course_saved(doc: "LMSCourse", method: str | None = None) -> None:
	if doc.name == demo_course():
		return
	own = own_courses()
	if doc.get_doc_before_save() is None:
		send("course_created", doc, own, built_with_ai=bool(doc.get("built_with_ai")))
	if turned_on(doc, "published"):
		# published_on stays set after an unpublish, so publishing any course
		# again, this one included, is not a second first.
		previous = doc.get_doc_before_save()
		published_before = bool(previous and previous.published_on) or has_earlier(
			doc, {**own, "published_on": ["is", "set"]}
		)
		send(
			"course_published",
			doc,
			milestone=True,
			is_first=not published_before,
			built_with_ai=bool(doc.get("built_with_ai")),
		)
	elif turned_off(doc, "published"):
		send("course_unpublished")
	if turned_on(doc, "paid_course"):
		send("paid_course_created", doc, {**own, "paid_course": 1})


@tracked
def chapter_created(doc: "CourseChapter", method: str | None = None) -> None:
	demo = demo_course()
	if doc.course and doc.course == demo:
		return
	send("chapter_created", doc, outside_demo(demo), is_scorm=bool(doc.is_scorm_package))


@tracked
def lesson_created(doc: "CourseLesson", method: str | None = None) -> None:
	demo = demo_course()
	if doc.course and doc.course == demo:
		return
	send("lesson_created", doc, outside_demo(demo), is_scorm=bool(doc.is_scorm_package))


@tracked
def quiz_created(doc: Document, method: str | None = None) -> None:
	demo = demo_course()
	if doc.title == LEGACY_DEMO_QUIZ_TITLE or (demo and doc.course == demo):
		return
	send("quiz_created", doc, {"title": ["!=", LEGACY_DEMO_QUIZ_TITLE], **outside_demo(demo)})


@tracked
def assignment_created(doc: Document, method: str | None = None) -> None:
	send("assignment_created", doc, {})


# Getting learners


@tracked
def batch_saved(doc: Document, method: str | None = None) -> None:
	demo = demo_batch()
	if doc.name == demo:
		return
	own_batches = {"name": ["!=", demo]} if demo else {}
	if doc.get_doc_before_save() is None:
		send("batch_created", doc, own_batches)
	if turned_on(doc, "published"):
		send("batch_published", doc, {**own_batches, "published": 1})
	if turned_on(doc, "paid_batch"):
		send("paid_batch_created", doc, {**own_batches, "paid_batch": 1})


@tracked
def live_class_created(doc: Document, method: str | None = None) -> None:
	send("live_class_created", doc, {})


@tracked
def enrolled_in_course(doc: "LMSEnrollment", method: str | None = None) -> None:
	demo = demo_course()
	if doc.course == demo:
		return
	send("enrolled_in_course", doc, outside_demo(demo))


@tracked
def enrolled_in_batch(doc: Document, method: str | None = None) -> None:
	demo = demo_batch()
	if doc.batch == demo:
		return
	send("enrolled_in_batch", doc, {"batch": ["!=", demo]} if demo else {})


@tracked
def certificate_issued(doc: Document, method: str | None = None) -> None:
	if doc.course and doc.course == demo_course():
		return
	# Not outside_demo(): a batch certificate has no course, and `course != demo`
	# would leave it out of the count.
	send("certificate_issued", doc, {})


# Making money


@tracked
def payment_gateway_saved(doc: Document, method: str | None = None) -> None:
	if turned_on(doc, "payment_gateway"):
		send("payment_gateway_configured", milestone=True)


@tracked
def payment_received(payment: str) -> None:
	"""Called where a payment is marked received. Those writes are direct
	db.set_value calls, which run no doc_events."""
	doc = frappe.db.get_value("LMS Payment", payment, ["name", "payment_for_document_type"], as_dict=True)
	if not doc:
		return
	doc.doctype = "LMS Payment"
	send("payment_received", doc, {"payment_received": 1}, payment_for=doc.payment_for_document_type)


# Courses built with AI. Counts and flags only: no titles, goals or learners' words.


@tracked
def ai_connected(provider: str, source: str | None) -> None:
	"""An admin connected an AI provider, and from where: home, Make it mine or settings."""
	send(
		"ai_connected",
		milestone=True,
		provider=provider,
		source=source if source in AI_CONNECT_SOURCES else "other",
	)


AI_CONNECT_SOURCES = ("home", "make_it_mine", "settings")


@tracked
def ai_course_drafted(course: str, activities: list[dict]) -> None:
	"""Lumi saved a plan into a course: what kinds of lessons, and whether material fed it."""
	kinds = [activity.get("activity_type") for activity in activities]
	send(
		"ai_course_drafted",
		course,
		{"built_with_ai": 1, "ai_status": "Ready", **own_courses()},
		with_material=bool(course.knowledge_base),
		lessons=len(kinds),
		roleplays=kinds.count("Role-play"),
		scenarios=kinds.count("Scenario"),
	)


@tracked
def ai_course_draft_failed() -> None:
	send("ai_course_draft_failed")


@tracked
def example_made_mine(kind: str, with_document: bool) -> None:
	"""The admin turned the example course, or batch, into their own draft."""
	send("example_made_mine", kind=kind, with_document=with_document)


def _learner_events(enrollment: str) -> bool:
	"""A real learner in a real course: not the example's pretend learners, not an author's
	own Student view."""
	from lms.lms.student_view import STAFF_MEMBER_TYPE

	return enrollment.member_type != STAFF_MEMBER_TYPE and enrollment.course != demo_course()


VOICE_MODES = ("speak", "type", "unavailable")


@tracked
def ai_lesson_started(
	enrollment: "LMSEnrollment", kind: str, mode: str | None = None, again: bool = False
) -> None:
	"""A learner began a lesson with Lumi or a role-play, and how they chose to answer: speaking,
	typing, or typing because their browser cannot record."""
	if _learner_events(enrollment):
		send("ai_lesson_started", kind=kind, mode=mode if mode in VOICE_MODES else "unknown", again=again)


@tracked
def ai_reply_failed(kind: str, error: Exception) -> None:
	"""A learner's reply did not reach Lumi or the role-play character: the kind of error only."""
	send("ai_reply_failed", kind=kind, error=type(error).__name__)


@tracked
def ai_lesson_finished(enrollment: str, evidence: "LMSLessonEvidence", **properties: Any) -> None:
	"""A lesson with Lumi, a role-play or a scenario done: how it went, as numbers."""
	if _learner_events(enrollment):
		send("ai_lesson_finished", kind=evidence.kind, passed=bool(evidence.passed), **properties)


@tracked
def ai_course_passed(enrollment: str, score: int) -> None:
	if _learner_events(enrollment):
		send("ai_course_passed", score=score)


# Building a course with AI, step by step, to find where authors get stuck.

MATERIAL_KINDS = ("file", "pdf", "web_page", "course")


@tracked
def ai_material_added(kind: str) -> None:
	send("ai_material_added", kind=kind if kind in MATERIAL_KINDS else "other")


@tracked
def ai_material_read(kind: str, read: bool, pages: int = 0) -> None:
	"""Reading one piece of material ended, read in full or stopped on an error."""
	send("ai_material_read", kind=kind if kind in MATERIAL_KINDS else "other", read=read, pages=pages)


@tracked
def ai_course_draft_started(
	rebuild: bool, reset_progress: bool, with_material: bool, with_goal: bool
) -> None:
	send(
		"ai_course_draft_started",
		rebuild=rebuild,
		reset_progress=reset_progress,
		with_material=with_material,
		with_goal=with_goal,
	)


# What a background helper is asked for, by the event its end sends.
AI_HELPER_EVENTS = {
	"material_search": "ai_material_found",
	"goal": "ai_goal_suggested",
	"key_ideas": "ai_key_ideas_suggested",
	"check_questions": "ai_check_questions_rewritten",
}


def ai_helper_ended(helper: str, session: str, state: dict, **properties: Any) -> None:
	"""A goal, key ideas or check questions Lumi was asked for came, or did not. Polls see the end
	more than once; only the first sends."""
	if state.get("running") or not tracking():
		return
	if not _first(f"lms_ai_helper_ended:{session}", 24 * 60 * 60):
		return
	send(AI_HELPER_EVENTS[helper], came=not state.get("error"), **properties)


PLAN_LESSON_KINDS = ("lumi", "roleplay", "scenario", "quiz", "lesson")


@tracked
def ai_plan_lesson_edited(kind: str) -> None:
	"""An author changed a lesson the plan made. Edits save as they are typed, so an author's
	edits to one kind count once an hour."""
	kind = kind if kind in PLAN_LESSON_KINDS else "other"
	capture_once_in(f"ai_plan_lesson_edited_{kind}", "1h", event="ai_plan_lesson_edited", kind=kind)


@tracked
def ai_plan_lesson_removed(kind: str) -> None:
	send("ai_plan_lesson_removed", kind=kind if kind in PLAN_LESSON_KINDS else "other")


def capture_once_in(key: str, interval: str, event: str, **properties: Any) -> None:
	"""Sent at most once per `interval` for the user: Pulse keeps the last time per event name, so
	`key` names the count apart from others of the same event."""
	if not tracking():
		return
	from frappe.utils.telemetry.pulse.utils import parse_interval

	if _first(f"lms_telemetry_once:{key}:{frappe.session.user}", parse_interval(interval)):
		send(event, **properties)


def _first(key: str, seconds: int) -> bool:
	"""True for the first caller in `seconds`, across workers."""
	# nosemgrep: frappe-cache-breaks-multitenancy - the key is made with make_key, which adds the site
	return bool(frappe.cache.set(frappe.cache.make_key(key), 1, ex=seconds, nx=True))


# Running a course built with AI.


@tracked
def ai_learner_signed_off() -> None:
	send("ai_learner_signed_off")


@tracked
def ai_learner_reset(scope: str) -> None:
	"""An admin started a learner over: the whole course, or one lesson."""
	send("ai_learner_reset", scope=scope)


@tracked
def ai_course_report_viewed() -> None:
	"""An admin opened how a course built with AI is going: once a day each."""
	capture_once_in("ai_course_report_viewed", "1d", event="ai_course_report_viewed")


@tracked
def ai_course_acknowledged(enrollment: "LMSEnrollment") -> None:
	"""A learner confirmed they read and understood a course they passed."""
	if _learner_events(enrollment):
		send("ai_course_acknowledged")
