"""Endpoints for courses built with AI: building them, and learners taking their lessons."""

import json
import os

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, cstr

from lms.lms import telemetry
from lms.lms.access.batch import can_edit_batch
from lms.lms.access.course import can_edit_course
from lms.lms.ai import (
	check_questions,
	connect,
	conversation,
	course_learning,
	course_material,
	course_plan,
	example,
	find_material,
	ideas,
	learner_summary,
	lesson_authoring,
	material,
	more_ideas,
	outcome,
	owner,
	transcripts,
	tts,
)
from lms.lms.files import get_upload
from lms.lms.learner_methods import allow_learners
from lms.lms.roles import Member, require_learning_admin
from lms.lms.telemetry import demo_batch, demo_course

# What an author can teach from, as the upload button offers it.
MATERIAL_TYPES = (".pdf", ".docx", ".txt", ".md")
MAX_SOURCE_FILES = 50
INLINE_TYPES = (".pdf", ".txt")


def _extension(file_name: str | None) -> str:
	return os.path.splitext(file_name or "")[1].lower()


def _require_admin() -> None:
	require_learning_admin()


def _require_builder(course: str) -> str:
	"""Refuse anyone who does not build the course, and return its name now: a course renamed after
	its title when its plan landed still answers to the old name, for a page open on it."""
	course = course_plan.current_name(course)
	owner.require_builder(course)
	return course


def _require_course_creator() -> None:
	if not (Member().is_instructor or Member().is_moderator):
		frappe.throw(_("Only course creators can build courses."), frappe.PermissionError)


def _require_own_material(file_url: str) -> None:
	"""Material is read into the course and cited to its learners, so it is only a file the
	author uploaded themselves, never another file on the site found by its address."""
	file = get_upload(file_url)
	if not file or file.owner != frappe.session.user or not frappe.has_permission("File", "read", doc=file):
		frappe.throw(_("Add a file you uploaded."), frappe.PermissionError)
	if _extension(file.file_name) not in MATERIAL_TYPES:
		frappe.throw(_("Add a PDF, Word, text or Markdown file."), title=_("File Type Not Supported"))


def _require_session_owner(session: str) -> None:
	"""Someone following a suggestion they started, or a Learning admin."""
	if frappe.db.get_value("Flow Session", session, "owner") != frappe.session.user:
		_require_admin()


# Setup


@frappe.whitelist(methods=["POST"])
def ai_status() -> dict:
	"""What is still missing before AI works on this site. Course creators read it too, so the
	page can tell them AI is off; only an admin can connect it."""
	_require_course_creator()
	state = connect.status()
	if state["ready"] and not state["search"] and Member().is_moderator:
		# Chat set up in Flow directly: bring search along from a key it already holds, in a job,
		# since providers are called over the network.
		frappe.enqueue(
			"lms.lms.ai.connect.ensure_search", queue="short", job_id="lms-ensure-search", deduplicate=True
		)
	return state


@frappe.whitelist(methods=["GET"])
def ai_providers() -> list[dict]:
	"""The services an admin can connect with one key, and which of them also cover search."""
	_require_admin()
	return connect.providers()


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60)
def connect_ai(provider: str, api_key: str, source: str | None = None) -> dict:
	"""One key in, chat and search set up: Flow checks the key, Learning picks the models.
	`source` names the screen it was connected from, for product events only."""
	return connect.connect(provider, api_key, source=cstr(source) or None)


# Building


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=60, seconds=3600, user_based=True)
def add_source(
	course: str, file_url: str | None = None, file_urls: list[str] | str | None = None
) -> list[dict]:
	"""Read one uploaded file, or several in one go, one after another, into the course's
	material. Returns the course's sources."""
	course = _require_builder(course)
	course_plan.require_built_with_ai(frappe.get_doc("LMS Course", course))
	urls = frappe.parse_json(file_urls) if file_urls else [file_url]
	if not urls or not all(isinstance(url, str) and url for url in urls):
		frappe.throw(_("Pick a file to add."), title=_("No File"))
	if len(urls) > MAX_SOURCE_FILES:
		frappe.throw(_("Add at most {0} files at once.").format(MAX_SOURCE_FILES))
	for url in urls:
		_require_own_material(url)
	material.add_sources(course, urls)
	for url in urls:
		telemetry.ai_material_added("pdf" if url.lower().endswith(".pdf") else "file")
	return material.course_sources(course)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=3600, user_based=True)
def add_url(course: str, url: str) -> list[dict]:
	"""Teach the course from a web page, such as a page of the product docs."""
	course = _require_builder(course)
	course_plan.require_built_with_ai(frappe.get_doc("LMS Course", course))
	material.add_url(course, url)
	telemetry.ai_material_added("web_page")
	return material.course_sources(course)


@frappe.whitelist(methods=["POST"])
def add_course(course: str, source_course: str) -> list[dict]:
	"""Teach the course from another course's lessons, published or still a draft."""
	course = _require_builder(course)
	course_plan.require_built_with_ai(frappe.get_doc("LMS Course", course))
	course_material.add_course(course, source_course)
	telemetry.ai_material_added("course")
	return material.course_sources(course)


@frappe.whitelist(methods=["POST"])
def reread_course(course: str, source_course: str) -> list[dict]:
	"""Read a linked course again, for lessons that failed the first time."""
	course = _require_builder(course)
	# The worker reads the linked course as Administrator, so its builder must be the caller too.
	if not can_edit_course(source_course):
		frappe.throw(_("Add a course you build."), frappe.PermissionError)
	course_material.enqueue_sync(course, source_course)
	return material.course_sources(course)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=20, seconds=60 * 60)
def find_material_for(course: str, query: str | None = None) -> dict:
	"""Search the web for pages to teach the course from. Returns the session to follow and the search."""
	course = _require_builder(course)
	return find_material.search(course, query)


# It syncs the search's latest turns from Flow, which writes, so it takes POST only.
@frappe.whitelist(methods=["POST"])
def found_material(session: str) -> dict:
	"""How a web search for material is going, and the pages it found once it ends."""
	_require_session_owner(session)
	state = find_material.state(session)
	telemetry.ai_helper_ended("material_search", session, state, pages=len(state.get("pages") or []))
	return state


@frappe.whitelist(methods=["POST"])
def suggest_outcome(course: str) -> str:
	"""Draft what people should be able to do from the course's material. Returns the session to follow."""
	course = _require_builder(course)
	return outcome.suggest(course)


# It syncs the suggestion's latest turns from Flow, which writes, so it takes POST only.
@frappe.whitelist(methods=["POST"])
def outcome_state(session: str) -> dict:
	"""How a suggested goal is going, and the options once it is written."""
	_require_session_owner(session)
	state = outcome.state(session)
	telemetry.ai_helper_ended("goal", session, state, options=len(state.get("options") or []))
	return state


@frappe.whitelist(methods=["POST"])
def remove_source(course: str, document: str) -> list[dict]:
	"""Forget a document, so the tutor stops citing it. Returns the course's sources."""
	course = _require_builder(course)
	material.remove_source(course, document)
	return material.course_sources(course)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=20, seconds=3600, user_based=True)
def draft_plan(course: str, reset_progress: bool | int = False) -> str:
	"""Draft the course's lessons. Returns the Flow Session the drafter works in. A course learners
	have started is rebuilt only with `reset_progress`, which undoes their progress."""
	course = _require_builder(course)
	return course_plan.draft(course, reset_progress=bool(cint(reset_progress)))


# Conversations


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=200, seconds=3600, user_based=True)
def lesson_reply(session: str, message: str, spoken: bool | int = False) -> dict:
	"""Send the learner's reply in a lesson conversation. `spoken`: they said it aloud, whichever
	engine wrote the words down."""
	try:
		reply = conversation.lesson_reply(session, message)
	except Exception as e:
		telemetry.ai_reply_failed("lumi", e)
		raise
	if cint(spoken):
		conversation.record_spoken(session)
	return reply


@allow_learners
@frappe.whitelist(methods=["GET", "POST"])
def session_entries(session: str, since: int | str = 0, path: str = "active") -> dict:
	"""A lesson's transcript, from Flow; Flow checks that the session is the caller's to read."""
	from frappe.flow.api.api import entries

	return entries(session, since=since, path=path)


@allow_learners
@frappe.whitelist(methods=["POST"])
def checked_turn(session: str) -> dict:
	"""Called when a turn ends: the replies to show instead, when it asked more than one thing."""
	return conversation.checked_turn(session)


@allow_learners
@frappe.whitelist(methods=["GET"])
def roleplay_points(session: str) -> list[int]:
	"""The points of the learner's role-play covered so far."""
	return conversation.roleplay_points(session)


@allow_learners
@frappe.whitelist(methods=["GET"])
def source_file(document: str, course: str) -> None:
	"""Open a cited document, for a learner of the course or someone building it."""
	_require_citation_reader(course)
	file_url = material.source_file_url(course, document)
	elsewhere = (
		None
		if file_url
		else (material.source_url(course, document) or course_material.lesson_link(course, document))
	)
	if elsewhere:
		frappe.local.response.update({"type": "redirect", "location": elsewhere})
		return
	if not file_url:
		frappe.throw(_("This document is no longer available."), frappe.DoesNotExistError)
	file = get_upload(file_url)
	# As serve_resource does for lesson files: only a file an author of this course uploaded.
	if not file or not can_edit_course(course, user=file.owner):
		frappe.throw(_("This document is no longer available."), frappe.DoesNotExistError)
	# Only a PDF or plain text opens in the browser; anything else is saved, never rendered on the
	# site, so a file can never run script in the reader's session.
	inline = _extension(file.file_name) in INLINE_TYPES
	frappe.local.response.update(
		{
			"type": "download",
			"filename": file.file_name,
			"filecontent": file.get_content(),
			"display_content_as": "inline" if inline else "attachment",
		}
	)


@allow_learners
@frappe.whitelist(methods=["GET"])
def source_excerpt(
	document: str,
	page: int | None = None,
	near: str = "",
	course: str = "",
) -> str | None:
	"""The passage a citation points to, shown when someone hovers it."""
	_require_citation_reader(course)
	return material.excerpt(course, document, int(page) if page else None, near[:500])


def _require_citation_reader(course: str) -> None:
	"""Citations open for the course's learners and for the people building it."""
	if not owner.can_build(course):
		course_learning.get_enrollment(course)


@allow_learners
@frappe.whitelist(methods=["GET"])
def speech_providers() -> list[str]:
	"""The hosted voices this site can speak with; empty means the browser voice. Any signed-in
	user may ask: the voice of every lesson conversation needs it, and it names providers only."""
	return tts.providers()


@allow_learners
@frappe.whitelist(methods=["GET"])
def transcription_available() -> bool:
	"""Whether this site can write speech down (the local sidecar, or DeepInfra's Whisper); without
	either the browser's own engine does. Any signed-in user may ask: every learner's mic
	button needs the yes or no."""
	return bool(transcripts.speech_service())


@allow_learners
@frappe.whitelist(methods=["GET"])
def spoken_names(session: str) -> list[str]:
	"""The names a conversation of the learner's uses; empty for anyone else's."""
	return conversation.spoken_names(session, frappe.session.user)


def _require_voice_user() -> None:
	"""Voice runs on paid services: for the learners of an AI course and those who build courses."""
	member = Member()
	if member.is_moderator or member.is_instructor:
		return
	learns_with_ai = frappe.get_all(
		"LMS Enrollment", {"member": member.user, "course.built_with_ai": 1}, pluck="name", limit=1
	)
	if member.user == "Guest" or not learns_with_ai:
		frappe.throw(_("Voice is for the learners of an AI course."), frappe.PermissionError)


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60)
def transcribe(session: str | None = None) -> dict:
	"""The learner's recorded turn as text, from the same Whisper that reads video lessons.

	With the conversation's session, Whisper is primed with the course's own words.
	"""
	_require_voice_user()
	upload = frappe.request.files.get("audio")
	if not upload:
		frappe.throw(_("Nothing was recorded."), frappe.ValidationError)
	data = upload.read()
	if len(data) > 10 * 1024 * 1024:
		frappe.throw(_("This recording is too long."), frappe.ValidationError)
	service = transcripts.speech_service()
	if not service:
		frappe.throw(_("No transcription service is configured on this site."), frappe.ValidationError)
	hint = conversation.transcription_hint(session, frappe.session.user) if session else ""
	try:
		text = transcripts.transcribe_audio(service, data, hint)
	except Exception as e:
		frappe.log_error("Speech recognition failed", str(e)[:1000])
		frappe.throw(_("We could not transcribe that. Try again."))
	return {"text": text}


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=40, seconds=60)
def speech(text: str, character: str = "lumi", provider: str | None = None) -> None:
	"""One sentence of a reply as audio, in the character's voice."""
	_require_voice_user()
	audio, mimetype = tts.synthesize(text, character, provider)
	frappe.local.response.update(
		{
			"type": "download",
			"filename": "speech",
			"filecontent": audio,
			"content_type": mimetype,
			"display_content_as": "inline",
		}
	)


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=200, seconds=3600, user_based=True)
def roleplay_reply(session: str, message: str, spoken: bool | int = False) -> dict:
	"""Send the learner's reply to a role-play. `spoken`: they said it aloud."""
	try:
		reply = conversation.roleplay_reply(session, message)
	except Exception as e:
		telemetry.ai_reply_failed("roleplay", e)
		raise
	if cint(spoken):
		conversation.record_spoken(session)
	return reply


# AI courses: building


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=3600, user_based=True)
def create_ai_course(title: str | None = None, goal: str | None = None) -> str:
	"""A draft course the AI builds from material and a goal."""
	_require_course_creator()
	return course_plan.create(title, goal)


@frappe.whitelist(methods=["GET"])
def example_content() -> dict:
	"""The example course and batch setup made, so their pages can offer to make them the admin's
	own, and whether the caller already teaches a course of their own, when the offer stops."""
	_require_course_creator()
	course = demo_course()
	own = {"instructor": frappe.session.user, "parenttype": "LMS Course"}
	if course:
		own["parent"] = ["!=", course]
	return {
		"course": course,
		"batch": demo_batch(),
		"has_own_course": bool(frappe.db.exists("Course Instructor", own)),
	}


@frappe.whitelist(methods=["POST"])
def make_example_mine(goal: str, file_url: str | None = None) -> str:
	"""A new course like the example, about the caller's own topic."""
	_require_course_creator()
	if file_url:
		_require_own_material(file_url)
	course = example_content()["course"]
	if not course:
		frappe.throw(_("The example course is gone. Start a new course instead."), title=_("No Example"))
	made = example.make_mine(course, goal, file_url)
	telemetry.example_made_mine("course", with_document=bool(file_url))
	return made


@frappe.whitelist(methods=["POST"])
def make_example_batch_mine(goal: str, file_url: str | None = None) -> dict:
	"""A new course like the example's, about the caller's own topic, and a draft batch that runs it."""
	_require_course_creator()
	if file_url:
		_require_own_material(file_url)
	found = example_content()
	if not found["course"] or not found["batch"]:
		frappe.throw(_("The example batch is gone. Start a new batch instead."), title=_("No Example"))
	made = example.make_batch_mine(found["batch"], found["course"], goal, file_url)
	telemetry.example_made_mine("batch", with_document=bool(file_url))
	return made


@frappe.whitelist(methods=["POST"])
def example_copy_state(course: str, batch: str | None = None) -> dict:
	"""Where a course made from the example is, for its builder; `batch` takes it once it has a title."""
	course = _require_builder(course)
	if batch and not can_edit_batch(batch):
		frappe.throw(_("Only the people who run this batch can change it."), frappe.PermissionError)
	# The panel keeps the course by the name it was made with; once the plan renames it, it moves on.
	return {**example.state(course, batch), "course": course}


AI_COURSE_FIELDS = (
	"title",
	"short_introduction",
	"category",
	"description",
	"ai_goal",
	"ai_notes",
	"check_questions",
	"require_passing_score",
	"passing_score",
	"require_acknowledgement",
	"acknowledgement_text",
	"require_sign_off",
	"recurrence",
)


# It brings the drafting state up to date, which writes, so it takes POST only.
@frappe.whitelist(methods=["POST"])
def get_ai_course(course: str) -> dict:
	"""What the course page's Plan and Settings tabs show for a course built with AI. A course that
	was renamed after its title answers to its old name for a while; `name` is the new one."""
	course = _require_builder(course)
	doc = frappe.get_doc("LMS Course", course)
	state = course_plan.drafting_state(course)
	# The page asks every few seconds while a draft runs: the learners are counted once it is done.
	learners = [] if state.status == "Drafting" else course_plan.started_learners(course)
	started = bool(learners)
	data = {field: doc.get(field) for field in AI_COURSE_FIELDS}
	data.update(
		{
			"name": doc.name,
			"published": doc.published,
			"estimated_minutes": doc.estimated_minutes,
			"status": state.status,
			# Also on a started course: its rebuild can fail too, and the author must know.
			"draft_error": state.draft_error,
			# Parts of the goal the last plan found nothing on in the material.
			"uncovered": json.loads(doc.uncovered_goal or "[]"),
			"started": started,
			# How many: an author who sees no one in the learner list can tell what locks the plan.
			"started_learners": len(learners),
			"sources": material.course_sources(course),
			"documents": material.documents(doc),
			# Each uploaded file's address by its name, so the author can open it or read it again.
			"files": json.loads(doc.source_files or "{}"),
			"lessons": lesson_authoring.plan_lessons(course),
			"knowledge_base": doc.knowledge_base,
			"built_with_ai": doc.built_with_ai,
		}
	)
	return data


@frappe.whitelist(methods=["POST"])
def save_ai_course(course: str, values: dict | str) -> dict:
	"""Set the plan and settings fields of a course built with AI. Returns the course as get_ai_course does."""
	course = _require_builder(course)
	values = frappe.parse_json(values)
	doc = frappe.get_doc("LMS Course", course)
	if "title" in values:
		values["title"] = (values["title"] or "").strip() or course_plan.UNTITLED
	if (
		"ai_goal" in values
		and values["ai_goal"] != doc.ai_goal
		and course_plan.drafting_state(course).status == "Drafting"
	):
		# The draft checks its plan against the goal it was sent, part by part.
		frappe.throw(
			_("The plan is being drafted from this goal. Change it once the draft is done."),
			title=_("Draft in Progress"),
		)
	for field in AI_COURSE_FIELDS:
		if field in values:
			doc.set(field, values[field])
	doc.save()
	return get_ai_course(doc.name)


@frappe.whitelist(methods=["GET"])
def current_course_name(course: str) -> dict:
	"""The course's name now, and whether it may yet change: only while its plan drafts or material
	is read, so a page open on it asks no longer than that."""
	course = _require_builder(course)
	return {"name": course, "busy": course_plan.is_busy(course)}


@frappe.whitelist(methods=["POST"])
def publish_ai_course(course: str) -> None:
	"""Publish a course built with AI: a Moderator who builds it, as for any course."""
	course = _require_builder(course)
	if not Member().is_moderator:
		frappe.throw(_("Only a Moderator can publish a course."), frappe.PermissionError)
	course_learning.publish(course)


@frappe.whitelist(methods=["POST"])
def sign_off_enrollment(enrollment: str) -> dict:
	"""Confirm a learner's course was checked with them in person, for the people who build it."""
	_require_builder(frappe.db.get_value("LMS Enrollment", enrollment, "course") or "")
	summary = course_learning.sign_off(enrollment)
	telemetry.ai_learner_signed_off()
	return summary


@frappe.whitelist(methods=["POST"])
def reset_enrollment(enrollment: str) -> None:
	"""Start a learner's enrollment over, for the people who build the course."""
	_require_builder(frappe.db.get_value("LMS Enrollment", enrollment, "course") or "")
	course_learning.reset(enrollment)
	telemetry.ai_learner_reset("course")


@frappe.whitelist(methods=["POST"])
def reset_enrollment_lesson(enrollment: str, lesson: str) -> None:
	"""Start one lesson over for a learner, for the people who build the course."""
	_require_builder(frappe.db.get_value("LMS Enrollment", enrollment, "course") or "")
	course_learning.reset_lesson(enrollment, lesson)
	telemetry.ai_learner_reset("lesson")


# AI courses: learning


# It brings the learner's course result up to date, which writes, so it takes POST only.
@allow_learners
@frappe.whitelist(methods=["POST"])
def ai_lesson_state(lesson: str) -> dict:
	"""The lesson's AI part as the learner sees it, their result so far, and the course's state."""
	return course_learning.lesson_state(lesson)


@allow_learners
@frappe.whitelist(methods=["POST"])
def submit_scenario(lesson: str, choice: int) -> dict:
	"""Grade the learner's choice in a lesson's scenario; the first answer counts."""
	return course_learning.submit_scenario(lesson, int(choice))


@allow_learners
@frappe.whitelist(methods=["POST"])
def prepare_lesson_conversation(lesson: str, poll: int = 0) -> dict:
	"""Open the lesson's conversation while the learner reads its start screen; a `poll` only reads."""
	return course_learning.prepare_conversation(lesson, poll=bool(cint(poll)))


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=3600, user_based=True)
def start_lesson_teaching(lesson: str, mode: str | None = None) -> str:
	"""Open the lesson with Lumi. Returns the session. `mode` is how the learner chose to answer:
	speak, type, or unavailable without a microphone."""
	return course_learning.start_teaching(lesson, mode=mode)


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=3600, user_based=True)
def start_lesson_roleplay(lesson: str, mode: str | None = None) -> str:
	"""Open the lesson's role-play. Returns the session."""
	return course_learning.start_roleplay(lesson, mode=mode)


@allow_learners
@frappe.whitelist(methods=["POST"])
@rate_limit(limit=20, seconds=3600, user_based=True)
def finish_lesson_roleplay(lesson: str) -> None:
	"""Send the lesson's role-play transcript to the grader."""
	course_learning.finish_roleplay(lesson)


@allow_learners
@frappe.whitelist(methods=["POST"])
def record_lesson_moment(lesson: str, idea: int | None = None, correct: bool = False) -> None:
	"""Count a moment the learner answered in a lesson with Lumi against its key idea."""
	evidence = frappe.db.get_value(
		"LMS Lesson Evidence", {"lesson": lesson, "member": frappe.session.user}, "name"
	)
	if not evidence:
		frappe.throw(_("Start the lesson first."), frappe.PermissionError)
	ideas.record_moment(evidence, None if idea in (None, "") else int(idea), bool(frappe.parse_json(correct)))


@allow_learners
@frappe.whitelist(methods=["POST"])
def acknowledge_course(course: str) -> dict:
	"""Record that the learner, done with every lesson, confirms they understand the course."""
	return course_learning.acknowledge(course)


# It brings the learner's course result up to date, which writes, so it takes POST only.
@allow_learners
@frappe.whitelist(methods=["POST"])
def my_course_summary(course: str) -> dict:
	"""The learner's own results in the course, for its Finish lesson."""
	return learner_summary.learner_summary(course_learning.my_enrollment(course))


# It brings the learner's course result up to date, which writes, so it takes POST only.
@frappe.whitelist(methods=["POST"])
def course_learner_summary(enrollment: str) -> dict:
	"""A learner's results, for the people who build the course."""
	_require_builder(frappe.db.get_value("LMS Enrollment", enrollment, "course") or "")
	return learner_summary.learner_summary(enrollment)


@frappe.whitelist(methods=["POST"])
def save_ai_lesson(lesson: str, data: dict | str, title: str | None = None) -> dict:
	"""Change a lesson's AI part from the Plan tab."""
	course = frappe.db.get_value("Course Lesson", lesson, "course") or ""
	course = _require_builder(course)
	lesson_authoring.save_lesson_block(lesson, title, frappe.parse_json(data))
	return get_ai_course(course)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=20, seconds=3600, user_based=True)
def suggest_key_ideas(lesson: str, points: list | str) -> str:
	"""Draft key ideas a lesson with Lumi does not have yet, from the course's material. `points` are
	the key ideas the Change dialog holds, saved or not. Returns the session to follow."""
	_require_builder(frappe.db.get_value("Course Lesson", lesson, "course") or "")
	points = frappe.parse_json(points)
	if not isinstance(points, list) or not all(isinstance(point, dict) for point in points):
		frappe.throw(_("Key ideas must be a list."), title=_("Invalid Key Ideas"))
	return more_ideas.suggest(lesson, points)


# It syncs the key idea writer's latest turns from Flow, which writes, so it takes POST only.
@frappe.whitelist(methods=["POST"])
def key_ideas_state(session: str) -> dict:
	"""The key ideas suggested for a lesson, once the writer ends, or a plain error if none came."""
	_require_session_owner(session)
	state = more_ideas.state(session)
	telemetry.ai_helper_ended("key_ideas", session, state, ideas=len(state.get("ideas") or []))
	return state


@frappe.whitelist(methods=["POST"])
def save_ai_check(lesson: str, title: str, questions: int) -> dict:
	"""Rename a check and set how many questions each learner gets, from the Plan tab."""
	course = frappe.db.get_value("Course Lesson", lesson, "course") or ""
	course = _require_builder(course)
	title = cstr(title).strip()
	if not title:
		frappe.throw(_("A lesson needs a title."), title=_("Missing Title"))
	lesson_authoring.save_check(lesson, title, cint(questions))
	return get_ai_course(course)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=20, seconds=60 * 60)
def rewrite_check_questions(lesson: str) -> str:
	"""Write a check's question bank again, from the Plan tab. Returns the session to follow."""
	_require_builder(frappe.db.get_value("Course Lesson", lesson, "course") or "")
	return check_questions.rewrite(lesson)


# It syncs the question writer's latest turns from Flow, which writes, so it takes POST only.
@frappe.whitelist(methods=["POST"])
def check_questions_state(session: str) -> dict:
	"""Whether the rewritten questions are still being written, and a plain error if none came."""
	_require_session_owner(session)
	state = check_questions.state(session)
	telemetry.ai_helper_ended("check_questions", session, state)
	return state
