"""A drafted plan, written into a course: one chapter of lessons in plan order. A lesson with Lumi,
a scenario and a role-play are each a lesson whose content is one block of that kind, holding what
the plan drafted for it. A check is an LMS Quiz drawn from the plan's question bank, placed in its
own lesson as a quiz block."""

import json
import re

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from lms.lms import telemetry
<<<<<<< HEAD
from lms.lms.ai import characters, learner, material, owner, setup
=======
from lms.lms.ai import characters, course_builder, learner, material, owner, setup
from lms.lms.ai.tools import MAX_KEY_IDEAS, MIN_KEY_IDEAS
>>>>>>> 141695b (refactor(ai): one Course Builder agent with a skill per step)

UNTITLED = "Untitled course"
# The name a course made without a title gets: untitled-course, untitled-course-2, and so on.
UNTITLED_NAME = re.compile(r"^untitled-course(-\d+)?$")
# How long an old name points at the new one, for a page still open on it.
RENAMED_FOR_SECONDS = 24 * 60 * 60

# A plan's activity type, by the block a lesson carries for it. A check becomes a quiz block.
BLOCK_TYPES = {"Lesson": "lumi", "Scenario": "scenario", "Role-play": "roleplay"}
AI_BLOCKS = set(BLOCK_TYPES.values())

# What a plan activity carries besides its content, kept beside it in the block.
ACTIVITY_KEYS = ("activity_type", "title", "summary", "minutes")

DEFAULT_PASSING_SCORE = 80


def create(title: str | None = None, goal: str | None = None) -> str:
	"""A draft course built with AI, owned by the person creating it. Its knowledge base is made
	when material is first read into it, so a site with no embedding model can still build one."""
	title = (title or "").strip() or UNTITLED
	# Both are required; the plan rewrites them from the goal once it is drafted.
	placeholder = (goal or "").strip() or title
	course = frappe.get_doc(
		{
			"doctype": "LMS Course",
			"title": title,
			"short_introduction": placeholder,
			"description": f"<p>{frappe.utils.escape_html(placeholder)}</p>",
			"built_with_ai": 1,
			"ai_goal": goal,
			"published": 0,
			"instructors": [{"instructor": frappe.session.user}],
		}
	).insert()
	return course.name


# Drafting


def draft(course_name: str, reset_progress: bool = False) -> str:
	"""Ask the plan drafter for this course's lessons. Returns the Flow Session it works in.

	A course learners have started is rebuilt only when the author agrees to `reset_progress`:
	the new plan replaces the lessons they took, so their progress is undone when it lands."""
<<<<<<< HEAD
	# tools loads Flow, which Frappe 16 has only from 16.60.0.
	from frappe.flow.lib.session import new_session

	from lms.lms.ai.tools import MAX_KEY_IDEAS, MIN_KEY_IDEAS

=======
>>>>>>> 141695b (refactor(ai): one Course Builder agent with a skill per step)
	course = frappe.get_doc("LMS Course", course_name)
	require_built_with_ai(course)
	# Asked before the drafter works, so the plan in place stays on the page and nothing is spent.
	if reset_progress:
		frappe.cache.set_value(_reset_agreed_key(course.name), 1, expires_in_sec=RESET_AGREED_FOR)
	else:
		frappe.cache.delete_value(_reset_agreed_key(course.name))
		refuse_if_started(course.name)
	if material.is_reading(course.name):
		frappe.throw(
			_("Still reading your material. Build the plan once it's done."), title=_("Still Reading")
		)
	sources = material_for(course)
	if not sources and not (course.ai_goal or "").strip():
		frappe.throw(
			_("Say what people should be able to do, or add your material, then build the plan."),
			title=_("Nothing to Build From"),
		)
	telemetry.ai_course_draft_started(
		rebuild=bool(frappe.db.exists("Course Lesson", {"course": course.name})),
		reset_progress=reset_progress,
		with_material=bool(sources),
		with_goal=bool((course.ai_goal or "").strip()),
	)
	with owner.as_system():
		setup.ensure_agents()
	session = course_builder.open_session(course.title)
	course.db_set({"ai_status": "Drafting", "drafting_session": session.name, "draft_error": None})
	course_builder.send(
		session,
		course_builder.DRAFT_PLAN,
		"\n".join(
			[
				f"Goal: {course.name}",
				f"Title: {course.title if course.title != UNTITLED else 'Not set; give it a short title.'}",
				f"The admin's request, in their words: {course.ai_goal or 'Not given; infer it from the material.'}",
				f"Admin notes: {course.ai_notes or 'None'}",
				"Plan for: the people who will take this, practising the situations they will face.",
				# Every lesson with Lumi is taught in conversation; a reading mode is not built yet.
				"Starts with the Lumi tutor: Yes",
				f"Key ideas in the Lesson: {MIN_KEY_IDEAS} to {MAX_KEY_IDEAS}, as many as the request and material need",
				"",
				*request_part_lines(course.ai_goal),
				*material_lines(sources),
				*goal_passages(course, sources),
			]
		),
	)
	return session.name


def require_built_with_ai(course) -> None:
	"""A plan replaces the lessons it made, so only a course built with AI is drafted. A course
	written by hand keeps its chapters, whoever asks."""
	if not course.built_with_ai:
		frappe.throw(_("Only a course built with AI can be drafted."), title=_("Not an AI Course"))


def drafting_state(course_name: str) -> frappe._dict:
	"""Whether the drafter is still working, and its error if it stopped without saving a plan."""
	from frappe.flow.lib.session import sync_with_retry

	fields = ["ai_status", "drafting_session", "draft_error"]
	course = frappe.db.get_value("LMS Course", course_name, fields, as_dict=True)
	if course.ai_status == "Drafting" and course.drafting_session:
		sync_with_retry(frappe.get_doc("Flow Session", course.drafting_session))
		course.ai_status = frappe.db.get_value("LMS Course", course_name, "ai_status")
	if course.ai_status == "Drafting" and course.drafting_session:
		run = frappe.db.get_value(
			"Flow Run",
			{"session": course.drafting_session},
			["status", "error"],
			as_dict=True,
			order_by="creation desc",
		)
		if run and run.status in ("Completed", "Failed", "Denied"):
			error = setup.friendly_error(run.error) or _("The plan did not come through. Press Build again.")
			# A rebuild that failed left the earlier lessons in place, so that plan is still ready.
			status = "Ready" if frappe.db.exists("Course Lesson", {"course": course_name}) else "Draft"
			frappe.db.set_value("LMS Course", course_name, {"ai_status": status, "draft_error": error})
			course.ai_status, course.draft_error = status, error
			telemetry.ai_course_draft_failed()
	return frappe._dict(status=course.ai_status, draft_error=course.draft_error)


# The draft-plan skill looks for "Material: None" and builds from the goal alone.
NO_MATERIAL = "None. Build from the admin's request alone."


def material_lines(sources: str) -> list[str]:
	return ["Material:", sources] if sources else [f"Material: {NO_MATERIAL}"]


def cites_sources(course) -> bool:
	"""A compliance course asks people to follow a written policy, so Lumi names the source of
	each rule. Anywhere else a citation is noise: the learner knows Lumi, not the documents."""
	return bool(course.require_acknowledgement or course.require_sign_off or course.recurrence == "Yearly")


# Each search round resends the whole conversation, which free model tiers cap per minute, so
# the drafter gets the material up front.
MATERIAL_LIMIT = 9000


# The sample above is thin on any one page, so each part of the admin's request also brings the
# passages that best match it: a goal that asks for retention gets the retention section, not only
# the first lines of its page. Bounded, so the request stays inside free model tiers' caps.
PASSAGES_PER_PART = 2
GOAL_PASSAGES_LIMIT = 8000


def request_parts(goal: str | None) -> list[str]:
	"""The admin's request, sentence by sentence. The plan covers each part with a key idea, or says
	the material has nothing on it, so no part of what the admin asked for is dropped unseen."""
	# tools loads Flow, which Frappe 16 has only from 16.60.0.
	from lms.lms.ai.tools import MAX_KEY_IDEAS

	parts = [part.strip() for part in re.split(r"(?<=[.!?;])\s+|\n+", goal or "")]
	return [part for part in parts if len(part.split()) >= 3][:MAX_KEY_IDEAS]


def request_part_lines(goal: str | None) -> list[str]:
	parts = request_parts(goal)
	if not parts:
		return []
	return [
		"",
		"Parts of the request: cover each with a key idea, and list every one in the plan's parts:",
		*(f"{number}. {part}" for number, part in enumerate(parts, 1)),
	]


def goal_passages(course, sample: str) -> list[str]:
	"""The material's best passages for each part of the admin's request, as request lines. Taken a
	round at a time, the best passage of every part before the second of any, so the last part
	still gets one when the limit is reached."""
	from lms.lms.ai.tools import _search

	parts = request_parts(course.ai_goal)
	if not parts or not course.knowledge_base:
		return []
	hits_by_part = []
	for part in parts:
		try:
			hits_by_part.append(_search(course.knowledge_base, part)[:PASSAGES_PER_PART])
		except Exception:
			# The passages only add detail: a search that fails never stops the plan.
			frappe.log_error(title="Goal passages for a plan")
			break
	seen = " ".join(sample.split())
	passages, used = [], 0
	for rank in range(PASSAGES_PER_PART):
		for number, hits in enumerate(hits_by_part, 1):
			if rank >= len(hits):
				continue
			text = " ".join(hits[rank]["content"].split())
			if not text or text[:120] in seen:
				continue
			passage = f"[Part {number}, {hits[rank]['source']}]\n{text}"
			if used + len(passage) > GOAL_PASSAGES_LIMIT:
				continue
			passages.append(passage)
			seen += " " + text
			used += len(passage)
	if not passages:
		return []
	return ["", "What the material says on each part of the admin's request:", "\n\n".join(passages)]


def material_for(course, limit: int = MATERIAL_LIMIT) -> str:
	"""A fair share of every source, in reading order, so long material is covered end to end."""
	sources = frappe.get_all(
		"Flow Knowledge Source",
		filters={"knowledge_base": course.knowledge_base, "status": "Completed"},
		fields=["name", "title"],
		order_by="creation asc",
	)
	if not sources:
		return ""
	share = limit // len(sources)
	parts = []
	for source in sources:
		text = " ".join(
			frappe.get_all(
				"Flow Knowledge Chunk",
				filters={"source": source.name},
				pluck="content",
				order_by="chunk_index asc",
			)
		)
		parts.append(f"[{source.title}]\n{' '.join(text.split())[:share]}")
	return "\n\n".join(parts)


def name_after_title(course_name: str) -> str:
	"""A course made without a title is named after the placeholder, untitled-course-3, and its
	address keeps saying so. When its plan lands it takes a name from its title, the plan's or one
	the author typed; with material still being read, once the reading ends, since a reading job
	holds the name. Never a course that was ever published: people have its address. The old name
	points at the new one for a day, and the course page open on it moves there with its unsaved
	edits. A title with no Latin letters makes no name, and the course keeps its own."""
	from frappe.model.rename_doc import rename_doc

	from lms.lms.utils import generate_slug

	if not UNTITLED_NAME.match(course_name):
		return course_name
	title, published_on = frappe.db.get_value("LMS Course", course_name, ["title", "published_on"]) or (
		"",
		None,
	)
	if published_on or not (title or "").strip() or title == UNTITLED:
		return course_name
	if material.is_reading(course_name):
		# The reading job renames it once done; till then the page open on it keeps asking.
		frappe.cache.set_value(_rename_due_key(course_name), 1, expires_in_sec=RENAMED_FOR_SECONDS)
		return course_name
	frappe.cache.delete_value(_rename_due_key(course_name))
	new_name = generate_slug(title, "LMS Course")
	if not new_name:
		return course_name
	# nosemgrep: lms-unjustified-ignore-permissions - the callers have checked that the user builds this course; the plan also lands from the Flow worker, which has no admin session
	rename_doc("LMS Course", course_name, new_name, ignore_permissions=True)
	_move_meta_tags(course_name, new_name)
	frappe.cache.set_value(_renamed_key(course_name), new_name, expires_in_sec=RENAMED_FOR_SECONDS)
	return new_name


def name_once_read(course_name: str) -> None:
	"""Material read in after the plan landed: the course takes its title's name now. The rename is
	no longer due either way, such as for a course published meanwhile, which keeps its name."""
	if not frappe.cache.get_value(_rename_due_key(course_name)):
		return
	try:
		name_after_title(course_name)
	finally:
		frappe.cache.delete_value(_rename_due_key(course_name))


def _move_meta_tags(old: str, new: str) -> None:
	"""Settings' meta tags live under the course's route, which a rename does not move: left there,
	they vanished from the course and showed on the next course given the old name."""
	from frappe.model.rename_doc import rename_doc

	if frappe.db.exists("Website Route Meta", f"courses/{old}"):
		# A deleted course leaves its route meta behind, and the rename would refuse to land on it.
		# nosemgrep: lms-unjustified-ignore-permissions - meta left behind by a course that no longer has this name
		frappe.delete_doc(
			"Website Route Meta", f"courses/{new}", ignore_permissions=True, ignore_missing=True
		)
		# nosemgrep: lms-unjustified-ignore-permissions - the course's own meta, moved with the course the caller builds
		rename_doc("Website Route Meta", f"courses/{old}", f"courses/{new}", ignore_permissions=True)
	else:
		frappe.db.set_value("Website Meta Tag", {"parent": f"courses/{old}"}, "parent", f"courses/{new}")


def is_busy(course_name: str) -> bool:
	"""Whether a rename may still come: the plan is drafting, material is being read, or a plan that
	landed while it was read is about to rename the course as the reading ends."""
	if frappe.db.get_value("LMS Course", course_name, "ai_status") == "Drafting":
		return True
	return material.is_reading(course_name) or bool(frappe.cache.get_value(_rename_due_key(course_name)))


def _rename_due_key(course_name: str) -> str:
	"""Set while reading holds back a rename the plan brought, cleared when the rename runs."""
	return f"lms:rename-due:{course_name}"


def current_name(course_name: str) -> str:
	"""The course's name now: the name it was given when it was named after its title."""
	if frappe.db.exists("LMS Course", course_name):
		return course_name
	return frappe.cache.get_value(_renamed_key(course_name)) or course_name


def renamed_away() -> frozenset[str]:
	"""Names courses were renamed from, while they still lead to the new name."""
	prefix = _renamed_key("")
	names = set()
	for key in frappe.cache.get_keys(prefix):
		key = frappe.safe_decode(key)
		if prefix in key:
			names.add(key.split(prefix, 1)[1])
	return frozenset(names)


def _renamed_key(course_name: str) -> str:
	return f"lms:course-renamed:{course_name}"


def apply_plan(course_name: str, plan: dict) -> str:
	"""Write the plan into the course, replacing an earlier draft, and return the course's name,
	which its title gives a course made untitled. Learners' progress belongs to lessons the new
	plan replaces, so it is undone, but only when the author agreed to that when the draft
	started. Undone here, as the plan lands, a draft that fails leaves everything as it was."""
	course = frappe.get_doc("LMS Course", course_name)
	require_built_with_ai(course)
	if frappe.cache.get_value(_reset_agreed_key(course.name)):
		reset_progress(course.name)
	else:
		# Someone who started while a draft nobody agreed to reset ran keeps what they did, and a
		# sign-off given before anyone started stays.
		refuse_if_started(course.name)
	kept = clear_drafted(course.name)
	course.reload()

	if course.title == UNTITLED and plan.get("title"):
		course.title = plan["title"]
	# The goal is the instructor's own words; what learners read on the course is drafted from it.
	course.short_introduction = plan["outcome"]
	# The About section says more than the outcome above it; an older plan has only the outcome.
	about = (plan.get("about") or "").strip() or plan["outcome"]
	course.description = f"<p>{frappe.utils.escape_html(about)}</p>"
	course.acknowledgement_text = course.acknowledgement_text or plan.get("acknowledgement_text")
	course.estimated_minutes = sum(cint(a.get("minutes")) for a in plan["activities"])
	course.uncovered_goal = json.dumps(uncovered_parts(course.ai_goal, plan.get("parts") or []))
	course.ai_status = "Ready"
	course.draft_error = None
	# nosemgrep: lms-unjustified-ignore-permissions - the plan comes back from the Flow worker, which has no admin session; the admin asked for it
	course.save(ignore_permissions=True)
	telemetry.ai_course_drafted(course, plan["activities"])

	chapter = kept.chapter or _add_chapter(course)
	drafted = [
		_add_lesson(course, chapter, index, activity) for index, activity in enumerate(plan["activities"], 1)
	]
	_put_back(chapter, drafted, kept.own)

	# The yes is used up only once the lessons are in: a save that fails and rolls back leaves it
	# for the drafter's retry.
	frappe.cache.delete_value(_reset_agreed_key(course.name))
	# Last, once the lessons are in: the course page open on the old name asks, and moves.
	name = name_after_title(course.name)
	frappe.publish_realtime("lms_course_drafted", {"course": course.name}, user=course.owner)
	return name


def has_started(course: str) -> bool:
	return bool(started_learners(course))


def started_learners(course: str) -> list[str]:
	"""The learners enrolled in the course now who have done anything in it. The authors' own
	student view runs do not count: they rebuild while trying it out. Nor do people no longer
	enrolled: what they left behind would lock the plan with no one in the list to show for it."""
	from lms.lms.student_view import STAFF_MEMBER_TYPE

	enrolled = frappe.get_all(
		"LMS Enrollment", {"course": course}, ["member", "member_type", "signed_off_by"]
	)
	learners = [row for row in enrolled if row.member_type != STAFF_MEMBER_TYPE]
	if not learners:
		return []
	filters = {"course": course, "member": ("in", [row.member for row in learners])}
	progress = frappe.get_all("LMS Course Progress", filters, pluck="member", distinct=True)
	evidence = frappe.get_all("LMS Lesson Evidence", filters, pluck="member", distinct=True)
	# A sign-off given in person, before any lesson, is undone by a rebuild too, so it counts.
	signed_off = [row.member for row in learners if row.signed_off_by]
	return sorted(set(progress) | set(evidence) | set(signed_off))


# How long an author's yes to resetting progress waits for the plan it was given for.
RESET_AGREED_FOR = 24 * 60 * 60


def _reset_agreed_key(course: str) -> str:
	return f"lms:rebuild-resets-progress:{course}"


def reset_progress(course: str) -> None:
	"""Start every enrollment in the course over: lesson results, progress, quiz attempts and
	sign-offs. Run before the outline goes, while its quizzes still say whose attempts to remove.
	Rows left by people no longer enrolled go too, so nothing of the old plan is counted."""
	from lms.lms.ai.course_learning import EVIDENCE, reset

	for enrollment in frappe.get_all("LMS Enrollment", {"course": course}, pluck="name"):
		reset(enrollment)
	frappe.db.delete(EVIDENCE, {"course": course})
	frappe.db.delete("LMS Course Progress", {"course": course})


def refuse_if_started(course: str) -> None:
	if has_started(course):
		frappe.throw(
			_(
				"Learners have started this course. Rebuilding resets their progress, so confirm that to rebuild it."
			),
			title=_("Learners Have Started"),
		)


def clear_outline(course: str) -> None:
	"""Remove the drafted chapters, their lessons, and the quizzes the plan made for them."""
	quizzes = drafted_quizzes(course)
	for chapter in frappe.get_all("Course Chapter", filters={"course": course}, pluck="name"):
		# nosemgrep: lms-unjustified-ignore-permissions - replacing the AI's own draft for the admin who asked
		frappe.delete_doc("Course Chapter", chapter, ignore_permissions=True, force=True)
	for quiz in quizzes:
		delete_quiz(quiz)


def plan_kind(outline, lesson: str) -> str | None:
	"""The kind of a lesson the plan made: its AI block's, or quiz for a check drafted for the
	course. None for a lesson the author added, which a rebuild keeps."""
	if kind := outline.kind(lesson) or outline.block(lesson, "finish")[0]:
		return kind
	quiz = outline.quiz(lesson)
	if quiz and frappe.db.get_value("LMS Quiz", quiz, "drafted_for_course") == outline.course:
		return "quiz"
	return None


def clear_drafted(course: str) -> frappe._dict:
	"""Remove the lessons the plan made and the quizzes it made for them, for a new plan. The
	author's own lessons and chapters stay. Returns the plan's chapter, and each of the author's
	lessons in it with the plan lesson it followed, as its kind and which one of that kind, so the
	new plan's lessons can go around it the same way."""
	from lms.lms.doctype.course_lesson.course_lesson import enqueue_progress_recalculation

	quizzes = drafted_quizzes(course)
	outline = learner.Outline(course)
	kinds = {lesson.name: plan_kind(outline, lesson.name) for lesson in outline.lessons}
	chapter = next((lesson.chapter for lesson in outline.lessons if kinds[lesson.name]), None)

	own, seen, after = [], {}, None
	for lesson in outline.lessons:
		if lesson.chapter != chapter:
			continue
		if kind := kinds[lesson.name]:
			seen[kind] = seen.get(kind, 0) + 1
			after = (kind, seen[kind])
		else:
			own.append(frappe._dict(lesson=lesson.name, after=after))

	drafted = [lesson for lesson in outline.lessons if kinds[lesson.name]]
	for lesson in drafted:
		frappe.db.delete("Lesson Reference", {"parent": lesson.chapter, "lesson": lesson.name})
		# nosemgrep: lms-unjustified-ignore-permissions - replacing the AI's own draft for the admin who asked
		frappe.delete_doc(
			"Course Lesson",
			lesson.name,
			ignore_permissions=True,
			force=True,
			flags={"in_chapter_delete": True},
		)
	for quiz in quizzes:
		delete_quiz(quiz)
	# A lesson's address is its place in its chapter: another chapter that lost a plan lesson closes
	# the gap, or a lesson added there later would share a number with one that stayed. The plan's
	# own chapter is ordered again once the new plan is in.
	for other in {lesson.chapter for lesson in drafted} - {chapter}:
		_renumber(other)
	if drafted:
		# Once for the course, not once per lesson.
		enqueue_progress_recalculation(course)
	return frappe._dict(chapter=chapter, own=own)


def _renumber(chapter: str) -> None:
	"""Number a chapter's lessons 1, 2, 3 in their order."""
	rows = frappe.get_all(
		"Lesson Reference", filters={"parent": chapter}, fields=["name"], order_by="idx asc"
	)
	for idx, row in enumerate(rows, 1):
		frappe.db.set_value("Lesson Reference", row.name, "idx", idx, update_modified=False)


def _put_back(chapter: str, drafted: list[tuple[str, str]], own: list[frappe._dict]) -> None:
	"""Order the plan's chapter: the new plan's lessons, with each of the author's lessons after the
	plan lesson of the kind it followed before, such as the second role-play. When the new plan has
	fewer of that kind it follows the last one, and when it has none, it goes to the end."""
	if not own:
		return
	start, after = [], {}
	for row in own:
		if not row.after:
			start.append(row.lesson)
			continue
		kind, nth = row.after
		of_kind = [i for i, (_name, k) in enumerate(drafted) if k == kind]
		slot = of_kind[min(nth, len(of_kind)) - 1] if of_kind else len(drafted) - 1
		after.setdefault(slot, []).append(row.lesson)
	order = list(start)
	if -1 in after:
		order += after.pop(-1)
	for i, (name, _kind) in enumerate(drafted):
		order.append(name)
		order += after.get(i, [])
	for idx, lesson in enumerate(order, 1):
		frappe.db.set_value("Lesson Reference", {"parent": chapter, "lesson": lesson}, "idx", idx)


def uncovered_parts(goal: str | None, covered: list[dict]) -> list[str]:
	"""The parts of the request the plan found nothing on in the material, in the admin's words."""
	parts = request_parts(goal)
	return [
		parts[row["part"] - 1]
		for row in covered
		if not (row.get("key_idea") or "").strip() and 0 < cint(row.get("part")) <= len(parts)
	]


def drafted_quizzes(course: str) -> list[str]:
	"""Quizzes placed in this course's lessons that were drafted for it, that nobody has taken and
	that nothing else uses: a batch's assessments or another course's lesson keep theirs."""
	from lms.lms.utils import get_editorjs_blocks

	names = []
	for content in frappe.get_all("Course Lesson", filters={"course": course}, pluck="content"):
		for block in get_editorjs_blocks(content):
			quiz = (block.get("data") or {}).get("quiz") if block.get("type") == "quiz" else None
			if quiz and frappe.db.get_value("LMS Quiz", quiz, "drafted_for_course") == course:
				names.append(quiz)
	return [
		q
		for q in names
		if not frappe.db.exists("LMS Quiz Submission", {"quiz": q}) and not _used_elsewhere(q, course)
	]


def _used_elsewhere(quiz: str, course: str) -> bool:
	if frappe.db.exists("LMS Assessment", {"assessment_type": "LMS Quiz", "assessment_name": quiz}):
		return True
	if frappe.db.exists("LMS Batch Timetable", {"reference_doctype": "LMS Quiz", "reference_docname": quiz}):
		return True
	if frappe.db.exists("Course Lesson", {"quiz_id": quiz, "course": ("!=", course)}):
		return True
	lessons = frappe.get_all(
		"LMS Lesson Assessment",
		filters={"assessment_type": "LMS Quiz", "assessment_name": quiz, "parenttype": "Course Lesson"},
		pluck="parent",
	)
	return any(frappe.db.get_value("Course Lesson", lesson, "course") != course for lesson in lessons)


def delete_quiz(quiz: str) -> None:
	questions = frappe.get_all("LMS Quiz Question", filters={"parent": quiz}, pluck="question")
	# nosemgrep: lms-unjustified-ignore-permissions - the quiz was drafted for this course and nobody took it
	frappe.delete_doc("LMS Quiz", quiz, ignore_permissions=True, force=True)
	for question in questions:
		if not frappe.db.exists("LMS Quiz Question", {"question": question}):
			# nosemgrep: lms-unjustified-ignore-permissions - the question belonged only to the deleted quiz
			frappe.delete_doc("LMS Question", question, ignore_permissions=True, force=True)


def _add_chapter(course) -> str:
	chapter = frappe.get_doc({"doctype": "Course Chapter", "title": course.title, "course": course.name})
	# nosemgrep: lms-unjustified-ignore-permissions - written by the Flow worker for the admin's draft
	chapter.insert(ignore_permissions=True)
	course.reload()
	course.append("chapters", {"chapter": chapter.name})
	# nosemgrep: lms-unjustified-ignore-permissions - written by the Flow worker for the admin's draft
	course.save(ignore_permissions=True)
	return chapter.name


def _add_lesson(course, chapter: str, index: int, activity: dict) -> tuple[str, str]:
	"""Add the plan activity as a lesson at the end of the chapter: its name and its kind."""
	block = _block_for(course, activity)
	lesson = frappe.get_doc(
		{
			"doctype": "Course Lesson",
			"title": activity["title"],
			"chapter": chapter,
			"course": course.name,
			"content": json.dumps(
				{"time": int(now_datetime().timestamp() * 1000), "blocks": [block], "version": "2.29.0"},
				ensure_ascii=False,
			),
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - written by the Flow worker for the admin's draft
	lesson.insert(ignore_permissions=True)
	# nosemgrep: lms-unjustified-ignore-permissions - written by the Flow worker for the admin's draft
	frappe.get_doc(
		{
			"doctype": "Lesson Reference",
			"lesson": lesson.name,
			"idx": index,
			"parent": chapter,
			"parenttype": "Course Chapter",
			"parentfield": "lessons",
		}
	).insert(ignore_permissions=True)
	return lesson.name, block["type"]


def _block_for(course, activity: dict) -> dict:
	block_id = frappe.generate_hash(length=10)
	if activity["activity_type"] == "Check":
		return {"id": block_id, "type": "quiz", "data": {"quiz": _make_quiz(course, activity)}}
	content = {
		key: value for key, value in activity.items() if key not in ACTIVITY_KEYS and value is not None
	}
	characters.name_cast(content)
	return {
		"id": block_id,
		"type": BLOCK_TYPES[activity["activity_type"]],
		"data": {"summary": activity.get("summary"), "minutes": cint(activity.get("minutes")), **content},
	}


def _make_quiz(course, activity: dict) -> str:
	"""The check as a quiz: the whole question bank, of which each learner gets `check_questions`."""
	questions = activity.get("questions") or []
	quiz = frappe.get_doc(
		{
			"doctype": "LMS Quiz",
			"title": activity["title"],
			"course": course.name,
			"drafted_for_course": course.name,
			"passing_percentage": cint(course.passing_score) or DEFAULT_PASSING_SCORE,
			"shuffle_questions": 1,
			# A limit must be below the bank's size; at or above it everyone gets every question.
			"limit_questions_to": limit
			if 0 < (limit := cint(course.check_questions)) < len(questions)
			else 0,
			"max_attempts": 0,
			"show_answers": 1,
			"questions": [{"question": _make_question(q), "marks": 1} for q in questions],
		}
	)
	# nosemgrep: lms-unjustified-ignore-permissions - written by the Flow worker for the admin's draft
	quiz.insert(ignore_permissions=True)
	return quiz.name


def _make_question(question: dict) -> str:
	doc = frappe.get_doc(
		{
			"doctype": "LMS Question",
			"question": frappe.utils.escape_html(question["question"]),
			"type": "Choices",
			"key_idea": cint(question.get("idea")),
		}
	)
	for i, option in enumerate(question["options"][:10], 1):
		doc.set(f"option_{i}", option)
		doc.set(f"is_correct_{i}", int(i - 1 == cint(question["answer_index"])))
		if i - 1 == cint(question["answer_index"]):
			doc.set(f"explanation_{i}", question.get("explanation"))
	# nosemgrep: lms-unjustified-ignore-permissions - written by the Flow worker for the admin's draft
	doc.insert(ignore_permissions=True)
	return doc.name
